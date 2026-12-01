"""Mantenimiento preventivo (RF-019), órdenes de trabajo (RF-020) y cierre (RF-021)."""
import calendar
from datetime import date, datetime, timedelta

from ..extensions import db
from ..models import Activo, Falla, MovimientoRepuesto, OrdenTrabajo, ProgramaMantenimiento, Repuesto, ahora
from . import activos as svc_activos
from . import alertas, auditoria
from .activos import ErrorValidacion
from .formato import a_float, parse_fecha


# ---------------------------------------------------------------- Programas preventivos
def programas_de(activo):
    return ProgramaMantenimiento.query.filter_by(activo_id=activo.id, vigente=True).all()


def programas_con_estado(empresa_id):
    progs = (ProgramaMantenimiento.query.join(Activo)
             .filter(Activo.empresa_id == empresa_id, ProgramaMantenimiento.vigente.is_(True))
             .order_by(Activo.codigo).all())
    return [(p, estado_programa(p)) for p in progs]


def estado_programa(p, hoy=None):
    hoy = hoy or ahora().date()
    if p.disparador == 'fecha':
        if not p.proxima_fecha:
            return {}
        return {'fecha': p.proxima_fecha, 'dias': (p.proxima_fecha - hoy).days, 'ciclo': p.proxima_fecha.isoformat()}
    a = p.activo
    uso = svc_activos.uso_actual(a)
    umbral = float(p.umbral_uso or 0)
    if uso is None or umbral <= 0:
        return {'pct': None, 'ciclo': f'u{float(p.uso_referencia or 0):g}'}
    usado = max(0.0, uso - float(p.uso_referencia or 0))
    restante = umbral - usado
    pct = usado / umbral * 100
    ritmo = svc_activos.ritmo_mensual(a)
    fecha = None
    if ritmo and ritmo > 0:
        fecha = hoy + timedelta(days=max(0, restante) / (ritmo / 30.4))
    return {'pct': pct, 'usado': usado, 'restante': restante, 'fecha': fecha,
            'dias': (fecha - hoy).days if fecha else None, 'ciclo': f'u{float(p.uso_referencia or 0):g}'}


def guardar_programa(activo, datos, usuario, programa=None):
    errores = {}
    descripcion = (datos.get('descripcion') or '').strip()
    disparador = datos.get('disparador')
    if not descripcion:
        errores['descripcion'] = 'Describe el mantenimiento.'
    if disparador not in ('fecha', 'uso'):
        errores['disparador'] = 'Elige si se programa por fecha o por uso.'
    frecuencia = a_float(datos.get('frecuencia_dias'))
    umbral = a_float(datos.get('umbral_uso'))
    proxima = parse_fecha(datos.get('proxima_fecha'))
    if disparador == 'fecha' and (not frecuencia or frecuencia <= 0):
        errores['frecuencia_dias'] = 'Indica cada cuántos días.'
    if disparador == 'uso':
        if activo.unidad_uso == 'meses':
            errores['disparador'] = 'Este activo no registra uso; prográmalo por fecha.'
        elif not umbral or umbral <= 0:
            errores['umbral_uso'] = f'Indica cada cuántos {activo.unidad_uso}.'
    if errores:
        raise ErrorValidacion(errores)
    nuevo = programa is None
    if nuevo:
        programa = ProgramaMantenimiento(activo_id=activo.id)
        db.session.add(programa)
    programa.descripcion = descripcion
    programa.disparador = disparador
    programa.anticipacion_dias = int(a_float(datos.get('anticipacion_dias'), 7))
    if disparador == 'fecha':
        programa.frecuencia_dias = int(frecuencia)
        programa.umbral_uso = None
        programa.proxima_fecha = proxima or (ahora().date() + timedelta(days=int(frecuencia)))
    else:
        programa.umbral_uso = umbral
        programa.frecuencia_dias = None
        programa.proxima_fecha = None
        if nuevo or datos.get('uso_referencia') not in (None, ''):
            ref = a_float(datos.get('uso_referencia'))
            programa.uso_referencia = ref if ref is not None else (svc_activos.uso_actual(activo) or 0)
    auditoria.cambio(activo.id, usuario.id, 'Plan preventivo', '' if nuevo else 'editado', descripcion)
    return programa


# ---------------------------------------------------------------- Órdenes de trabajo
def siguiente_codigo(empresa_id):
    n = (db.session.query(db.func.count(OrdenTrabajo.id)).join(Activo)
         .filter(Activo.empresa_id == empresa_id).scalar() or 0) + 1
    existentes = {c for (c,) in db.session.query(OrdenTrabajo.codigo).join(Activo).filter(Activo.empresa_id == empresa_id)}
    while f'OT-{n:03d}' in existentes:
        n += 1
    return f'OT-{n:03d}'


def crear_orden(activo, tipo, fecha_programada, usuario, descripcion='', falla=None, programa=None,
                tecnico_id=None, usuario_asignado=None):
    if tipo not in ('preventiva', 'correctiva'):
        raise ErrorValidacion({'tipo': 'Tipo no válido.'})
    if not fecha_programada:
        raise ErrorValidacion({'fecha_programada': 'Indica la fecha programada.'})
    ot = OrdenTrabajo(activo_id=activo.id, tipo=tipo, estado='pendiente', fecha_programada=fecha_programada,
                      codigo=siguiente_codigo(activo.empresa_id), descripcion=(descripcion or '')[:255],
                      falla_id=falla.id if falla else None, programa_id=programa.id if programa else None,
                      tecnico_id=tecnico_id, usuario_asignado=usuario_asignado,
                      creado_por=usuario.id if usuario else None, creado_en=ahora())
    db.session.add(ot)
    db.session.flush()
    if usuario:
        auditoria.cambio(activo.id, usuario.id, 'Orden de trabajo', '', f'{ot.codigo} {tipo} creada')
        auditoria.registrar(activo.empresa_id, usuario.id, 'Creó una orden de trabajo', f'{ot.codigo} · {activo.codigo}')
    return ot


def puede_operar(orden, usuario):
    return usuario.es_propietario or orden.usuario_asignado == usuario.id


def asignar(orden, tecnico_id, usuario_asignado, usuario):
    antes = (orden.tecnico.nombre if orden.tecnico else '', orden.asignado.nombre if orden.asignado else '')
    orden.tecnico_id = tecnico_id or None
    orden.usuario_asignado = usuario_asignado or None
    db.session.flush()
    db.session.refresh(orden)
    despues = (orden.tecnico.nombre if orden.tecnico else '', orden.asignado.nombre if orden.asignado else '')
    auditoria.cambio(orden.activo_id, usuario.id, f'Asignación {orden.codigo}', ' / '.join(antes), ' / '.join(despues))


def iniciar(orden, usuario):
    if orden.estado != 'pendiente':
        raise ErrorValidacion({'estado': 'Solo se inicia una orden pendiente.'})
    orden.estado = 'en_proceso'
    if orden.falla and orden.falla.estado == 'reportada':
        orden.falla.estado = 'en_atencion'
    auditoria.cambio(orden.activo_id, usuario.id, f'Estado {orden.codigo}', 'pendiente', 'en_proceso')


def cancelar(orden, usuario, motivo=''):
    if orden.estado == 'cerrada':
        raise ErrorValidacion({'estado': 'La orden ya está cerrada.'})
    auditoria.cambio(orden.activo_id, usuario.id, f'Estado {orden.codigo}', orden.estado, f'cancelada {motivo}'.strip())
    orden.estado = 'cancelada'


def cerrar(orden, usuario, trabajo_realizado, fecha_cierre=None, costo_mano_obra=0, repuestos=None):
    """RF-021: registra el trabajo, descuenta repuestos, devuelve el activo a operativo,
    reinicia el plan preventivo y cierra la falla vinculada con sus alertas.
    repuestos: lista de (repuesto, cantidad)."""
    if orden.estado in ('cerrada', 'cancelada'):
        raise ErrorValidacion({'estado': 'La orden ya está cerrada o cancelada.'})
    if not (trabajo_realizado or '').strip():
        raise ErrorValidacion({'trabajo_realizado': 'Describe el trabajo realizado.'})
    fecha_cierre = fecha_cierre or ahora()
    if isinstance(fecha_cierre, date) and not isinstance(fecha_cierre, datetime):
        fecha_cierre = datetime.combine(fecha_cierre, ahora().time())
    repuestos = [(r, float(c)) for r, c in (repuestos or []) if c and float(c) > 0]
    faltan = [f'{r.nombre} (hay {float(r.stock):g})' for r, c in repuestos if float(r.stock) < c]
    if faltan:
        raise ErrorValidacion({'repuestos': 'No hay stock suficiente de: ' + ', '.join(faltan) + '.'})
    costo = a_float(costo_mano_obra, 0) or 0
    if costo < 0:
        raise ErrorValidacion({'costo_mano_obra': 'El costo no puede ser negativo.'})

    for r, cant in repuestos:
        r.stock = float(r.stock) - cant
        db.session.add(MovimientoRepuesto(repuesto_id=r.id, orden_id=orden.id, tipo='salida', cantidad=cant,
                                          fecha=fecha_cierre, usuario_id=usuario.id, costo_unitario=r.costo_unitario))
    orden.estado = 'cerrada'
    orden.fecha_cierre = fecha_cierre
    orden.trabajo_realizado = trabajo_realizado.strip()
    orden.costo_mano_obra = costo
    activo = orden.activo
    if activo.estado == 'en_reparacion':
        svc_activos.cambiar_estado(activo, 'operativo', usuario, f'cierre de {orden.codigo}')
    if orden.programa:
        p = orden.programa
        if p.disparador == 'fecha' and p.frecuencia_dias:
            p.proxima_fecha = fecha_cierre.date() + timedelta(days=p.frecuencia_dias)
        elif p.disparador == 'uso':
            p.uso_referencia = svc_activos.uso_actual(activo) or p.uso_referencia
        alertas.atender_por_ref(activo.empresa_id, 'programa', p.id, usuario.id)
    elif orden.tipo == 'preventiva':
        # preventiva sin plan: reinicia los planes por fecha vencidos del activo
        for p in programas_de(activo):
            if p.disparador == 'fecha' and p.proxima_fecha and p.proxima_fecha <= fecha_cierre.date() and p.frecuencia_dias:
                p.proxima_fecha = fecha_cierre.date() + timedelta(days=p.frecuencia_dias)
    if orden.falla:
        orden.falla.estado = 'cerrada'
        orden.falla.parada_fin = fecha_cierre if orden.falla.equipo_detenido else orden.falla.parada_fin
        alertas.atender_por_ref(activo.empresa_id, 'falla', orden.falla.id, usuario.id)
    auditoria.cambio(activo.id, usuario.id, f'Cierre {orden.codigo}', '', trabajo_realizado.strip()[:200])
    auditoria.registrar(activo.empresa_id, usuario.id, 'Cerró una orden de trabajo', f'{orden.codigo} · {activo.codigo}')
    for r, _ in repuestos:
        if float(r.stock) < float(r.stock_minimo):
            alertas.crear(activo.empresa_id, 'stock', f'Stock bajo · {r.nombre}',
                          f'Quedan {float(r.stock):g} {r.unidad}; el mínimo es {float(r.stock_minimo):g}.',
                          'alta' if float(r.stock) <= 0 else 'baja', clave=f'stock:{r.id}', ref_tipo='repuesto', ref_id=r.id)
    return orden


def ordenes_de_empresa(empresa_id):
    return OrdenTrabajo.query.join(Activo).filter(Activo.empresa_id == empresa_id)


# ---------------------------------------------------------------- Calendario
def calendario(empresa_id, anio, mes):
    primer = date(anio, mes, 1)
    ultimo = date(anio, mes, calendar.monthrange(anio, mes)[1])
    eventos = {}
    for ot in ordenes_de_empresa(empresa_id).filter(OrdenTrabajo.fecha_programada >= primer,
                                                     OrdenTrabajo.fecha_programada <= ultimo).all():
        if ot.estado == 'cancelada':
            continue
        eventos.setdefault(ot.fecha_programada, []).append({
            'tipo': 'cerrada' if ot.estado == 'cerrada' else ot.tipo, 'texto': f'{ot.codigo} {ot.activo.nombre}',
            'url': f'/mantenimiento/ordenes/{ot.id}'})
    con_ot = {(o.programa_id) for o in ordenes_de_empresa(empresa_id).filter(
        OrdenTrabajo.estado.in_(['pendiente', 'en_proceso']), OrdenTrabajo.programa_id.isnot(None))}
    for p, est in programas_con_estado(empresa_id):
        f = est.get('fecha')
        if f and primer <= f <= ultimo and p.id not in con_ot:
            eventos.setdefault(f, []).append({'tipo': 'plan', 'texto': f'Plan: {p.activo.nombre}',
                                              'url': f'/activos/{p.activo_id}'})
    semanas = calendar.Calendar(firstweekday=0).monthdatescalendar(anio, mes)
    return semanas, eventos


def preventivas_cerradas(activo_id):
    return OrdenTrabajo.query.filter_by(activo_id=activo_id, tipo='preventiva', estado='cerrada').count()


def falla_abierta(activo_id):
    return Falla.query.filter(Falla.activo_id == activo_id, Falla.estado.in_(['reportada', 'en_atencion'])).first()


def repuesto_de_empresa(empresa_id, rid):
    r = db.session.get(Repuesto, rid)
    return r if r and r.empresa_id == empresa_id else None
