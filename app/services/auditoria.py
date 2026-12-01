"""Trazabilidad: historial de cambios por activo (RF-008) y registro de actividad (RNF-10)."""
from ..extensions import db
from ..models import Auditoria, HistorialCambio, ahora


def _texto(valor):
    if valor is None:
        return ''
    if isinstance(valor, bool):
        return 'Sí' if valor else 'No'
    return str(valor)


def cambio(activo_id, usuario_id, campo, anterior, nuevo):
    """Registra un cambio en el historial del activo (solo lectura para los usuarios)."""
    if _texto(anterior) == _texto(nuevo):
        return None
    h = HistorialCambio(activo_id=activo_id, usuario_id=usuario_id, campo=campo[:50],
                        valor_anterior=_texto(anterior), valor_nuevo=_texto(nuevo), fecha=ahora())
    db.session.add(h)
    return h


def registrar(empresa_id, usuario_id, accion, detalle=''):
    a = Auditoria(empresa_id=empresa_id, usuario_id=usuario_id, accion=accion[:80], detalle=detalle, fecha=ahora())
    db.session.add(a)
    return a
