"""Control de acceso por rol (RNF-08) y separación por empresa (RF-003)."""
from functools import wraps

from flask import abort
from flask_login import current_user, login_required

from ..extensions import db
from ..models import (Activo, Alerta, ConteoFisico, Documento, Falla, OrdenTrabajo, ProgramaMantenimiento,
                      Propuesta, Repuesto, Tecnico, Usuario, Vencimiento)


def rol_requerido(*roles):
    """Permite la ruta solo a los roles indicados (el operario no ve montos ni aprueba propuestas)."""
    def decorador(func):
        @wraps(func)
        @login_required
        def envoltura(*args, **kwargs):
            if current_user.rol not in roles:
                abort(403)
            return func(*args, **kwargs)
        return envoltura
    return decorador


solo_propietario = rol_requerido('propietario')


def empresa_id():
    return current_user.empresa_id


# Consultas siempre filtradas por la empresa del usuario ------------------------------
def activos_q(eid=None):
    return Activo.query.filter(Activo.empresa_id == (eid or empresa_id()))


def por_activo(modelo, eid=None):
    """Consulta de tablas que heredan la empresa a través de activo_id."""
    return modelo.query.join(Activo, modelo.activo_id == Activo.id).filter(Activo.empresa_id == (eid or empresa_id()))


def obtener_activo(activo_id):
    a = db.session.get(Activo, activo_id)
    if not a or a.empresa_id != empresa_id():
        abort(404)
    return a


def _por_activo_o_404(modelo, oid):
    obj = db.session.get(modelo, oid)
    if not obj or not obj.activo or obj.activo.empresa_id != empresa_id():
        abort(404)
    return obj


def obtener_falla(fid):
    return _por_activo_o_404(Falla, fid)


def obtener_orden(oid):
    return _por_activo_o_404(OrdenTrabajo, oid)


def obtener_programa(pid):
    return _por_activo_o_404(ProgramaMantenimiento, pid)


def obtener_vencimiento(vid):
    return _por_activo_o_404(Vencimiento, vid)


def obtener_documento(did):
    return _por_activo_o_404(Documento, did)


def _directo_o_404(modelo, oid):
    obj = db.session.get(modelo, oid)
    if not obj or obj.empresa_id != empresa_id():
        abort(404)
    return obj


def obtener_tecnico(tid):
    return _directo_o_404(Tecnico, tid)


def obtener_repuesto(rid):
    return _directo_o_404(Repuesto, rid)


def obtener_usuario(uid):
    return _directo_o_404(Usuario, uid)


def obtener_alerta(aid):
    return _directo_o_404(Alerta, aid)


def obtener_propuesta(pid):
    return _directo_o_404(Propuesta, pid)


def obtener_conteo(cid):
    return _directo_o_404(ConteoFisico, cid)
