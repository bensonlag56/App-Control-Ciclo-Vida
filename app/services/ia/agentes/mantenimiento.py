"""Agente de mantenimiento (determinista): propone órdenes preventivas y responde por los planes."""
from datetime import timedelta

from ....models import OrdenTrabajo, Propuesta, ahora
from ... import mantenimiento as svc_mant
from ... import propuestas as svc_prop
from ..base import Respuesta, enlace, propuesta, sugerencias

AGENTE = 'mantenimiento'


def proponer(programa, est):
    """Deja una propuesta de orden preventiva si el plan está por vencer y no hay orden abierta."""
    abierta = OrdenTrabajo.query.filter(OrdenTrabajo.programa_id == programa.id,
                                        OrdenTrabajo.estado.in_(['pendiente', 'en_proceso'])).first()
    if abierta:
        return None
    a = programa.activo
    hoy = ahora().date()
    fecha = est.get('fecha') or hoy
    if fecha < hoy:
        fecha = hoy
    if programa.disparador == 'fecha':
        motivo = f"se cumplen {programa.frecuencia_dias} días desde el último mantenimiento"
    else:
        motivo = f"lleva {est.get('pct', 0):.0f} % del umbral de {float(programa.umbral_uso):g} {a.unidad_uso}"
    return svc_prop.crear(
        a.empresa_id, AGENTE, 'crear_orden', f'{programa.descripcion} · {a.nombre}',
        f'Fecha sugerida: {fecha:%d/%m/%Y}. Motivo: {motivo}.',
        {'activo_id': a.id, 'programa_id': programa.id, 'fecha_programada': fecha.isoformat(),
         'descripcion': programa.descripcion},
        clave=f'mant:{programa.id}:{est.get("ciclo")}')


def pendientes_de(activo):
    return [p for p in Propuesta.query.filter_by(empresa_id=activo.empresa_id, estado='pendiente', tipo='crear_orden').all()
            if int((p.datos or {}).get('activo_id', 0)) == activo.id]


def responder(analisis, usuario):
    a = analisis.activo
    if a:
        lineas = []
        for p in svc_mant.programas_de(a):
            est = svc_mant.estado_programa(p)
            if p.disparador == 'fecha' and est.get('fecha'):
                cuando = f"el **{est['fecha']:%d/%m/%Y}**" + (f" (en {est['dias']} días)" if est['dias'] >= 0 else f" (vencido hace {-est['dias']} días)")
            elif est.get('pct') is not None:
                cuando = f"al llegar a {float(p.umbral_uso):g} {a.unidad_uso} de uso; lleva **{est['pct']:.0f} %**"
                if est.get('fecha'):
                    cuando += f", aprox. el {est['fecha']:%d/%m/%Y}"
            else:
                cuando = 'sin datos de uso suficientes para estimarlo'
            lineas.append(f'- {p.descripcion}: le toca {cuando}.')
        ots = OrdenTrabajo.query.filter(OrdenTrabajo.activo_id == a.id, OrdenTrabajo.estado.in_(['pendiente', 'en_proceso'])).all()
        for o in ots:
            lineas.append(f"- Orden {o.codigo} ({o.tipo}) programada para el {o.fecha_programada:%d/%m/%Y}, estado {o.estado.replace('_', ' ')}.")
        if not lineas:
            texto = f'**{a.nombre}** no tiene planes de mantenimiento preventivo ni órdenes abiertas.'
            if usuario.es_propietario:
                texto += ' Puedes crear un plan desde Mantenimiento → Planes.'
        else:
            texto = f'Mantenimiento de **{a.nombre}**:\n' + '\n'.join(lineas)
        bloques = [propuesta(p) for p in pendientes_de(a)] if usuario.es_propietario else []
        bloques.append(enlace('Ver ficha del equipo', f'/activos/{a.id}'))
        return Respuesta(texto=texto, bloques=bloques, agente=AGENTE, redactar=True,
                         fuente='Planes preventivos y órdenes de trabajo registrados.')
    hoy = ahora().date()
    proximos = []
    for p, est in svc_mant.programas_con_estado(usuario.empresa_id):
        if est.get('fecha') and est['fecha'] <= hoy + timedelta(days=45):
            proximos.append((est['fecha'], p))
    proximos.sort(key=lambda x: x[0])
    if not proximos:
        return Respuesta(texto='No hay mantenimientos preventivos en los próximos 45 días.', agente=AGENTE,
                         bloques=[sugerencias('¿Qué equipo tiene más riesgo de fallar?')])
    texto = 'Mantenimientos de los próximos 45 días:\n' + '\n'.join(
        f'- **{p.activo.nombre}**: {p.descripcion}, el {f:%d/%m/%Y}.' for f, p in proximos[:10])
    bloques = [propuesta(x) for x in svc_prop.pendientes(usuario) if x.tipo == 'crear_orden'][:3]
    return Respuesta(texto=texto, bloques=bloques, agente=AGENTE, redactar=True, fuente='Planes preventivos.')
