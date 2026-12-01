"""Centro de alertas (RF-031)."""
from flask import Blueprint, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import Lectura
from ..services import alertas as svc
from ..services.seguridad import obtener_alerta

bp = Blueprint('alertas', __name__, url_prefix='/alertas')

DESTINOS = {'falla': 'fallas.detalle', 'programa': 'mantenimiento.planes', 'vencimiento': 'recursos.vencimientos',
            'repuesto': 'recursos.repuestos', 'conteo': 'conteo.inicio', 'lectura': None}


@bp.route('/')
@login_required
def lista():
    estado = request.args.get('estado', 'abiertas')
    alertas = svc.filtrar(current_user.empresa_id, estado, request.args.get('tipo') or None,
                          request.args.get('prioridad') or None).limit(200).all()
    lecturas = {}
    for a in alertas:
        if a.ref_tipo == 'lectura' and a.ref_id:
            lec = db.session.get(Lectura, a.ref_id)
            if lec:
                lecturas[a.id] = lec
    return render_template('alertas/lista.html', alertas=alertas, estado=estado, args=request.args, lecturas=lecturas)


@bp.route('/<int:aid>/ver')
@login_required
def ver(aid):
    a = obtener_alerta(aid)
    svc.marcar_leida(a, current_user)
    db.session.commit()
    if a.ref_tipo == 'falla' and a.ref_id:
        return redirect(url_for('fallas.detalle', fid=a.ref_id))
    if a.activo_id and a.ref_tipo in ('lectura', None, 'programa'):
        return redirect(url_for('activos.ficha', aid=a.activo_id, tab='lecturas' if a.ref_tipo == 'lectura' else 'resumen'))
    destino = DESTINOS.get(a.ref_tipo)
    return redirect(url_for(destino) if destino and 'detalle' not in destino else url_for('alertas.lista'))


@bp.route('/<int:aid>/leida', methods=['POST'])
@login_required
def leida(aid):
    svc.marcar_leida(obtener_alerta(aid), current_user)
    db.session.commit()
    return redirect(request.referrer or url_for('alertas.lista'))


@bp.route('/<int:aid>/atendida', methods=['POST'])
@login_required
def atendida(aid):
    svc.atender(obtener_alerta(aid), current_user)
    db.session.commit()
    return redirect(request.referrer or url_for('alertas.lista'))


@bp.route('/leer-todas', methods=['POST'])
@login_required
def leer_todas():
    for a in svc.no_leidas(current_user):
        svc.marcar_leida(a, current_user)
    db.session.commit()
    return redirect(url_for('alertas.lista'))
