"""Alertas dentro de la aplicación (RF-031) y escalamiento (RN12)."""
from datetime import timedelta

from sqlalchemy import or_

from ..extensions import db
from ..models import Alerta, Empresa, Repuesto, Vencimiento, Activo, ahora
from .formato import etiqueta


def crear(empresa_id, tipo, titulo, detalle='', prioridad='media', clave=None, activo_id=None,
          ref_tipo=None, ref_id=None, leida_por=None):
    """Crea una alerta salvo que ya exista una abierta con la misma clave."""
    clave = clave or f'{tipo}:{ref_tipo}:{ref_id}:{titulo}'[:120]
    existente = Alerta.query.filter_by(empresa_id=empresa_id, clave=clave, atendida=False).first()
    if existente:
        return existente
    a = Alerta(empresa_id=empresa_id, tipo=tipo, titulo=titulo[:150], detalle=detalle, prioridad=prioridad,
               clave=clave, activo_id=activo_id, ref_tipo=ref_tipo, ref_id=ref_id, creada_en=ahora(),
               leida_por=list(leida_por or []))
    db.session.add(a)
    return a


def de_empresa(empresa_id):
    return Alerta.query.filter_by(empresa_id=empresa_id)


def no_leidas(usuario):
    alertas = de_empresa(usuario.empresa_id).filter_by(atendida=False).all()
    return [a for a in alertas if usuario.id not in (a.leida_por or [])]


def marcar_leida(alerta, usuario):
    if usuario.id not in (alerta.leida_por or []):
        alerta.leida_por = list(alerta.leida_por or []) + [usuario.id]


def atender(alerta, usuario):
    marcar_leida(alerta, usuario)
    alerta.atendida = True
    alerta.atendida_por = usuario.id
    alerta.atendida_en = ahora()


def atender_por_ref(empresa_id, ref_tipo, ref_id, usuario_id=None, tipos=None):
    q = Alerta.query.filter_by(empresa_id=empresa_id, ref_tipo=ref_tipo, ref_id=ref_id, atendida=False)
    if tipos:
        q = q.filter(Alerta.tipo.in_(tipos))
    for a in q.all():
        a.atendida = True
        a.atendida_por = usuario_id
        a.atendida_en = ahora()


def atender_por_activo(activo_id, tipos, usuario_id=None):
    for a in Alerta.query.filter(Alerta.activo_id == activo_id, Alerta.tipo.in_(tipos), Alerta.atendida.is_(False)):
        a.atendida = True
        a.atendida_por = usuario_id
        a.atendida_en = ahora()


def refrescar(empresa):
    """Genera alertas de mantenimiento, vencimiento y stock; escala las altas sin atender.
    También deja las propuestas del agente de mantenimiento. Se llama desde la tarea programada
    y al abrir el inicio, para no depender de que el servidor esté despierto."""
    from . import mantenimiento
    from .ia.agentes import mantenimiento as agente_mant

    hoy = ahora().date()
    anticipacion = int(empresa.cfg('anticipacion_dias'))
    umbral_pct = float(empresa.cfg('umbral_uso_pct'))

    # Mantenimientos por vencer (RF-019)
    for p, est in mantenimiento.programas_con_estado(empresa.id):
        a = p.activo
        if a.estado == 'baja':
            continue
        avisar = False
        if p.disparador == 'fecha' and est.get('dias') is not None:
            avisar = est['dias'] <= max(anticipacion, p.anticipacion_dias or 0)
            detalle = f"{p.descripcion}: toca el {est['fecha']:%d/%m/%Y} " + (
                f"(en {est['dias']} días)." if est['dias'] >= 0 else f"(vencido hace {-est['dias']} días).")
            prioridad = 'alta' if est['dias'] <= 0 else 'media'
        elif p.disparador == 'uso' and est.get('pct') is not None:
            avisar = est['pct'] >= umbral_pct
            detalle = f"{p.descripcion}: lleva {est['pct']:.0f} % del umbral de {float(p.umbral_uso):g} {a.unidad_uso}."
            prioridad = 'alta' if est['pct'] >= 100 else 'media'
        if avisar:
            crear(empresa.id, 'mantenimiento', f'Mantenimiento por vencer · {a.nombre}', detalle, prioridad,
                  clave=f'mant:{p.id}:{est.get("ciclo")}', activo_id=a.id, ref_tipo='programa', ref_id=p.id)
            agente_mant.proponer(p, est)

    # Vencimientos (RF-025)
    venc = (Vencimiento.query.join(Activo).filter(Activo.empresa_id == empresa.id).all())
    for v in venc:
        dias = (v.fecha_vencimiento - hoy).days
        if dias <= (v.anticipacion_dias or anticipacion):
            crear(empresa.id, 'vencimiento', f'{etiqueta(v.tipo)} por vencer · {v.activo.nombre}',
                  f"{v.descripcion}: vence el {v.fecha_vencimiento:%d/%m/%Y} " + (f'(en {dias} días).' if dias >= 0 else '(vencido).'),
                  'alta' if dias < 0 else 'media', clave=f'venc:{v.id}:{v.fecha_vencimiento}', activo_id=v.activo_id,
                  ref_tipo='vencimiento', ref_id=v.id)

    # Stock mínimo (RF-027)
    for r in Repuesto.query.filter_by(empresa_id=empresa.id).all():
        if float(r.stock) < float(r.stock_minimo):
            crear(empresa.id, 'stock', f'Stock bajo · {r.nombre}',
                  f'Quedan {float(r.stock):g} {r.unidad}; el mínimo es {float(r.stock_minimo):g}.',
                  'alta' if float(r.stock) <= 0 else 'baja', clave=f'stock:{r.id}', ref_tipo='repuesto', ref_id=r.id)
        else:
            atender_por_ref(empresa.id, 'repuesto', r.id, tipos=['stock'])

    escalar(empresa)


def escalar(empresa):
    """RN12: una alerta alta sin atender después de N horas se escala al propietario."""
    horas = int(empresa.cfg('escalamiento_horas'))
    limite = ahora() - timedelta(hours=horas)
    for a in Alerta.query.filter(Alerta.empresa_id == empresa.id, Alerta.prioridad == 'alta',
                                 Alerta.atendida.is_(False), Alerta.escalada.is_(False),
                                 Alerta.creada_en <= limite).all():
        a.escalada = True
        a.escalada_en = ahora()
        # vuelve a aparecer como no leída para todos
        a.leida_por = []


def refrescar_todas():
    for e in Empresa.query.all():
        refrescar(e)
    db.session.commit()


def filtrar(empresa_id, estado=None, tipo=None, prioridad=None):
    q = de_empresa(empresa_id)
    if estado == 'abiertas':
        q = q.filter(Alerta.atendida.is_(False))
    elif estado == 'atendidas':
        q = q.filter(Alerta.atendida.is_(True))
    elif estado == 'escaladas':
        q = q.filter(Alerta.escalada.is_(True), Alerta.atendida.is_(False))
    if tipo:
        q = q.filter(Alerta.tipo == tipo)
    if prioridad:
        q = q.filter(Alerta.prioridad == prioridad)
    return q.order_by(Alerta.atendida.asc(), or_(Alerta.prioridad == 'alta').desc(), Alerta.creada_en.desc())
