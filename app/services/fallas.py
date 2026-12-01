"""Reporte de fallas (RF-013, RF-014), prioridad (RF-015) y tiempo de detección (RF-016)."""
from ..extensions import db
from ..models import PRIORIDADES, Falla, ahora
from . import activos as svc_activos
from . import alertas, auditoria, mantenimiento, reglas
from .activos import ErrorValidacion


def validar(activo, inicio, sintomas, deteccion):
    errores = {}
    if activo is None:
        errores['activo_id'] = 'Elige el equipo afectado.'
    if not (sintomas or '').strip():
        errores['sintomas'] = 'Describe lo que notaste.'
    if inicio is None:
        errores['inicio_estimado'] = 'Indica la hora aproximada en que empezó.'
    elif inicio > deteccion:
        errores['inicio_estimado'] = 'La hora de inicio no puede ser posterior a la hora de detección.'
    if errores:
        raise ErrorValidacion(errores)


def reportar(activo, usuario, inicio_estimado, sintomas, detenido, origen='formulario', client_uuid=None,
             detectada_en=None):
    """Registra la falla, asigna la prioridad, crea la orden correctiva y avisa a todos los usuarios."""
    if client_uuid:
        previa = Falla.query.filter_by(client_uuid=client_uuid).first()
        if previa:
            return previa  # RF-034: ya se sincronizó antes
    deteccion = detectada_en or ahora()
    validar(activo, inicio_estimado, sintomas, deteccion)
    nivel, motivo = reglas.prioridad_falla(svc_activos.nivel(activo), sintomas, detenido)
    f = Falla(activo_id=activo.id, reportado_por=usuario.id, inicio_estimado=inicio_estimado, detectada_en=deteccion,
              sintomas=sintomas.strip(), equipo_detenido=bool(detenido), prioridad=nivel, prioridad_motivo=motivo,
              estado='reportada', origen=origen, client_uuid=client_uuid)
    db.session.add(f)
    db.session.flush()
    ot = mantenimiento.crear_orden(activo, 'correctiva', deteccion.date(), usuario,
                                   descripcion=f'Atender falla: {sintomas.strip()[:180]}', falla=f)
    if detenido and activo.estado == 'operativo':
        svc_activos.cambiar_estado(activo, 'en_reparacion', usuario, 'falla con equipo detenido')
    alertas.crear(activo.empresa_id, 'falla', f'Falla reportada · {activo.nombre}',
                  f'{sintomas.strip()} Reportada por {usuario.nombre}.', nivel, clave=f'falla:{f.id}',
                  activo_id=activo.id, ref_tipo='falla', ref_id=f.id, leida_por=[usuario.id])
    alertas.atender_por_activo(activo.id, ['posible_falla'], usuario.id)
    auditoria.cambio(activo.id, usuario.id, 'Falla reportada', '', f'{sintomas.strip()[:120]} (prioridad {nivel})')
    auditoria.registrar(activo.empresa_id, usuario.id, 'Reportó una falla',
                        f'{activo.codigo} · prioridad {nivel} · {ot.codigo}' + (' · vía asistente' if origen == 'asistente' else ''))
    return f


def cambiar_prioridad(falla, nueva, motivo, usuario):
    """RF-015: el propietario puede cambiar la prioridad indicando el motivo."""
    if nueva not in PRIORIDADES:
        raise ErrorValidacion({'prioridad': 'Prioridad no válida.'})
    if not (motivo or '').strip():
        raise ErrorValidacion({'motivo': 'Indica el motivo del cambio.'})
    if nueva == falla.prioridad:
        return
    auditoria.cambio(falla.activo_id, usuario.id, 'Prioridad de falla', falla.prioridad, f'{nueva} ({motivo.strip()})')
    falla.prioridad = nueva
    falla.prioridad_motivo = f'Cambio manual: {motivo.strip()}'


def de_empresa(empresa_id):
    from ..models import Activo
    return Falla.query.join(Activo).filter(Activo.empresa_id == empresa_id)


def abiertas(empresa_id):
    return de_empresa(empresa_id).filter(Falla.estado.in_(['reportada', 'en_atencion']))
