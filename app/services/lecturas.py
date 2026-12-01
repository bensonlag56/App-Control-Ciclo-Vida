"""Lecturas de uso (RF-018) y alerta de posible falla (RF-017)."""
from ..extensions import db
from ..models import Lectura, ahora
from . import activos as svc_activos
from . import alertas, auditoria, reglas
from .activos import ErrorValidacion
from .formato import a_float

CAMPO_UNIDAD = {'horas': 'horas', 'ciclos': 'ciclos', 'km': 'kilometraje'}


def registrar(activo, usuario, valores, confirmar_menor=False, client_uuid=None, fecha=None):
    """valores: {'uso', 'consumo_energia', 'observacion', 'horas', 'ciclos', 'kilometraje'}.

    Devuelve (lectura, motivos_anomalia). Si el valor acumulado es menor que el anterior y no se
    confirmó, lanza ErrorValidacion con la clave 'confirmar'.
    """
    if client_uuid:
        previa = Lectura.query.filter_by(client_uuid=client_uuid).first()
        if previa:
            return previa, []
    unidad = activo.unidad_uso
    lec = Lectura(activo_id=activo.id, usuario_id=usuario.id, fecha=fecha or ahora(), client_uuid=client_uuid,
                  observacion=(valores.get('observacion') or '').strip() or None)
    uso = a_float(valores.get('uso'))
    campo = CAMPO_UNIDAD.get(unidad)
    if campo and uso is not None:
        setattr(lec, campo, uso)
    for extra in ('horas', 'ciclos', 'kilometraje'):
        v = a_float(valores.get(extra))
        if v is not None and extra != campo:
            setattr(lec, extra, v)
    consumo = a_float(valores.get('consumo_energia'))
    if consumo is not None:
        lec.consumo_energia = consumo
    if all(getattr(lec, c) is None for c in ('horas', 'ciclos', 'kilometraje', 'consumo_energia')) and not lec.observacion:
        raise ErrorValidacion({'uso': 'Ingresa al menos un valor o una observación.'})
    for c in ('horas', 'ciclos', 'kilometraje', 'consumo_energia'):
        v = getattr(lec, c)
        if v is not None and float(v) < 0:
            raise ErrorValidacion({'uso': 'Los valores no pueden ser negativos.'})

    historial = svc_activos.lecturas_de(activo)
    anterior = svc_activos.uso_actual(activo, historial)
    actual = lec.valor_uso(unidad)
    if actual is not None and anterior is not None and actual < anterior and not confirmar_menor:
        raise ErrorValidacion({'confirmar': f'El valor ({actual:g}) es menor que la lectura anterior ({anterior:g}). '
                                            '¿Es correcto? Si se reinició el contador, confírmalo.'})
    db.session.add(lec)
    db.session.flush()

    puntos = [{'fecha': h.fecha, 'uso': h.valor_uso(unidad),
               'consumo': float(h.consumo_energia) if h.consumo_energia is not None else None} for h in historial]
    nueva = {'fecha': lec.fecha, 'uso': actual, 'observacion': lec.observacion,
             'consumo': float(lec.consumo_energia) if lec.consumo_energia is not None else None}
    motivos = reglas.detectar_anomalia(puntos, nueva)
    if motivos:
        texto = '; '.join(motivos)
        alertas.crear(activo.empresa_id, 'posible_falla', f'Posible falla · {activo.nombre}',
                      texto[0].upper() + texto[1:] + '.', 'media', clave=f'lectura:{lec.id}',
                      activo_id=activo.id, ref_tipo='lectura', ref_id=lec.id)
    auditoria.registrar(activo.empresa_id, usuario.id, 'Registró una lectura',
                        f'{activo.codigo}' + (f' · {actual:g} {unidad}' if actual is not None else ''))
    return lec, motivos


def pendientes_hoy(empresa_id):
    """Activos operativos sin lectura de hoy (inicio del operario)."""
    from datetime import datetime, timedelta
    from ..models import Activo
    inicio = datetime.combine(ahora().date(), datetime.min.time())
    activos = Activo.query.filter(Activo.empresa_id == empresa_id, Activo.estado.in_(['operativo', 'en_reparacion']),
                                  Activo.unidad_uso != 'meses').order_by(Activo.codigo).all()
    con_lectura = {lid for (lid,) in db.session.query(Lectura.activo_id).join(Activo)
                   .filter(Activo.empresa_id == empresa_id, Lectura.fecha >= inicio,
                           Lectura.fecha < inicio + timedelta(days=1)).distinct()}
    return activos, [a for a in activos if a.id not in con_lectura]
