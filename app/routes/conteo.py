"""Conteo físico con QR y cálculo del IRA (RF-012)."""
from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..services import conteo as svc
from ..services.activos import ErrorValidacion
from ..services.seguridad import obtener_conteo

bp = Blueprint('conteo', __name__, url_prefix='/conteo')


@bp.route('/', methods=['GET', 'POST'])
@login_required
def inicio():
    e = current_user.empresa
    c = svc.abierto(e.id)
    if request.method == 'POST' and not c:
        try:
            c = svc.iniciar(e.id, current_user, request.form.get('ubicacion'))
            db.session.commit()
        except ErrorValidacion as err:
            flash(str(err), 'error')
    historial = svc.cerrados(e.id).all()[::-1][:10]
    return render_template('conteo/conteo.html', c=c, resumen=svc.resumen(c) if c else None,
                           ubicaciones=e.cfg('ubicaciones'), historial=historial)


@bp.route('/<int:cid>/marcar', methods=['POST'])
@login_required
def marcar(cid):
    c = obtener_conteo(cid)
    try:
        d = svc.marcar(c, request.form.get('codigo'))
        db.session.commit()
        mensaje, ok = f'{d.activo.nombre} encontrado.', True
    except ErrorValidacion as err:
        mensaje, ok = str(err), False
    if request.accept_mimetypes.best == 'application/json' or request.is_json:
        return jsonify({'ok': ok, 'mensaje': mensaje, 'resumen': svc.resumen(c)}), (200 if ok else 400)
    flash(mensaje, 'exito' if ok else 'error')
    return redirect(url_for('conteo.inicio'))


@bp.route('/<int:cid>/no-registrado', methods=['POST'])
@login_required
def no_registrado(cid):
    c = obtener_conteo(cid)
    try:
        svc.agregar_no_registrado(c, request.form.get('descripcion'))
        db.session.commit()
        flash('Equipo no registrado anotado.', 'exito')
    except ErrorValidacion as err:
        flash(str(err), 'error')
    return redirect(url_for('conteo.inicio'))


@bp.route('/<int:cid>/cerrar', methods=['POST'])
@login_required
def cerrar(cid):
    c = obtener_conteo(cid)
    try:
        r = svc.cerrar(c, current_user)
        db.session.commit()
        flash(f"Conteo cerrado. IRA: {r['ira']:.1f} % ({r['encontrados']} de {r['registrados']} activos).", 'exito')
    except ErrorValidacion as err:
        flash(str(err), 'error')
    return redirect(url_for('conteo.inicio'))


@bp.route('/<int:cid>/cancelar', methods=['POST'])
@login_required
def cancelar(cid):
    c = obtener_conteo(cid)
    svc.cancelar(c, current_user)
    db.session.commit()
    flash('Conteo cancelado.', 'info')
    return redirect(url_for('conteo.inicio'))
