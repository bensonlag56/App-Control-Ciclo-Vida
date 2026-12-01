"""Aprobación de las acciones propuestas por los agentes (RF-030).

Ninguna acción que cree, modifique o elimine datos se aplica sin la decisión de una persona:
- crear_activo y crear_orden: las aprueba el propietario.
- reportar_falla: la confirma quien la pidió (o el propietario), como en RF-014.
"""
from ..extensions import db
from ..models import Activo, Propuesta, ProgramaMantenimiento, ahora
from . import auditoria
from .activos import ErrorValidacion
from .formato import parse_fecha, parse_fecha_hora


def crear(empresa_id, agente, tipo, titulo, detalle, datos, solicitada_por=None, clave=None):
    if clave:
        previa = Propuesta.query.filter_by(empresa_id=empresa_id, clave=clave).first()
        if previa:
            return previa
    p = Propuesta(empresa_id=empresa_id, agente=agente, tipo=tipo, titulo=titulo[:200], detalle=detalle, datos=datos,
                  solicitada_por=solicitada_por, clave=clave, creada_en=ahora())
    db.session.add(p)
    db.session.flush()
    return p


def puede_decidir(p, usuario):
    if p.estado != 'pendiente' or p.empresa_id != usuario.empresa_id:
        return False
    if p.tipo == 'reportar_falla':
        return usuario.es_propietario or p.solicitada_por == usuario.id
    return usuario.es_propietario


def pendientes(usuario):
    q = Propuesta.query.filter_by(empresa_id=usuario.empresa_id, estado='pendiente').order_by(Propuesta.creada_en.desc())
    return [p for p in q.all() if puede_decidir(p, usuario)]


def aprobar(p, usuario):
    if not puede_decidir(p, usuario):
        raise ErrorValidacion({'permiso': 'No puedes aprobar esta propuesta.'})
    resultado = _aplicar(p, usuario)
    p.estado = 'aprobada'
    p.decidida_por = usuario.id
    p.decidida_en = ahora()
    p.resultado = resultado
    auditoria.registrar(p.empresa_id, usuario.id, 'Aprobó una propuesta del asistente', f'{p.titulo} → {resultado}')
    return resultado


def rechazar(p, usuario, motivo=''):
    if not puede_decidir(p, usuario):
        raise ErrorValidacion({'permiso': 'No puedes rechazar esta propuesta.'})
    p.estado = 'rechazada'
    p.decidida_por = usuario.id
    p.decidida_en = ahora()
    p.motivo = (motivo or '').strip()[:255] or None
    auditoria.registrar(p.empresa_id, usuario.id, 'Rechazó una propuesta del asistente',
                        p.titulo + (f' · motivo: {p.motivo}' if p.motivo else ''))


def _activo(p, activo_id):
    a = db.session.get(Activo, int(activo_id))
    if not a or a.empresa_id != p.empresa_id:
        raise ErrorValidacion({'activo': 'El activo ya no existe.'})
    return a


def _aplicar(p, usuario):
    d = p.datos or {}
    if p.tipo == 'crear_activo':
        from . import activos
        a = activos.guardar(dict(d), usuario)
        return f'activo:{a.id}'
    if p.tipo == 'reportar_falla':
        from . import fallas
        a = _activo(p, d['activo_id'])
        inicio = parse_fecha_hora(d.get('inicio_estimado'))
        detectada = parse_fecha_hora(d.get('detectada_en'))
        f = fallas.reportar(a, usuario, inicio, d.get('sintomas', ''), bool(d.get('equipo_detenido')),
                            origen='asistente', detectada_en=detectada)
        return f'falla:{f.id}'
    if p.tipo == 'crear_orden':
        from . import mantenimiento
        a = _activo(p, d['activo_id'])
        programa = db.session.get(ProgramaMantenimiento, int(d['programa_id'])) if d.get('programa_id') else None
        ot = mantenimiento.crear_orden(a, 'preventiva', parse_fecha(d.get('fecha_programada')), usuario,
                                       descripcion=d.get('descripcion', ''), programa=programa)
        return f'orden:{ot.id}'
    raise ErrorValidacion({'tipo': f'Tipo de propuesta desconocido: {p.tipo}'})


def url_resultado(p):
    if not p.resultado or ':' not in p.resultado:
        return None
    tipo, rid = p.resultado.split(':', 1)
    return {'activo': f'/activos/{rid}', 'falla': f'/fallas/{rid}', 'orden': f'/mantenimiento/ordenes/{rid}'}.get(tipo)
