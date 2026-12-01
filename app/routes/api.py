"""Rutas de apoyo: QR que abre la ficha, sincronización sin conexión (RF-034) y token CSRF."""
from flask import Blueprint, abort, current_app, jsonify, redirect, request, send_from_directory, url_for
from flask_login import current_user, login_required
from flask_wtf.csrf import generate_csrf

from ..extensions import db
from ..models import Activo
from ..services import fallas, lecturas
from ..services.activos import ErrorValidacion
from ..services.formato import parse_fecha_hora
from ..services.seguridad import activos_q

bp = Blueprint('api', __name__)


@bp.route('/qr/<codigo>')
@login_required
def qr(codigo):
    """La cámara del celular abre esta URL; si no hay sesión, primero pide iniciar sesión."""
    a = activos_q().filter(Activo.codigo_qr == codigo).first()
    if not a:
        abort(404)
    return redirect(url_for('activos.ficha', aid=a.id))


@bp.route('/api/csrf')
@login_required
def csrf_token():
    return jsonify({'token': generate_csrf()})


@bp.route('/api/sincronizar', methods=['POST'])
@login_required
def sincronizar():
    """Recibe fallas y lecturas guardadas en el dispositivo. Cada una lleva un identificador
    (client_uuid) para no duplicarse si se envía más de una vez."""
    datos = request.get_json(silent=True) or {}
    resultados = []
    for item in datos.get('pendientes', [])[:100]:
        uid = str(item.get('client_uuid') or '')[:40]
        try:
            a = activos_q().filter(Activo.id == int(item.get('activo_id') or 0)).first()
            if not a or not uid:
                raise ErrorValidacion({'activo_id': 'Activo no válido.'})
            if item.get('tipo') == 'falla':
                f = fallas.reportar(a, current_user, parse_fecha_hora(item.get('inicio_estimado')), item.get('sintomas', ''),
                                    bool(item.get('equipo_detenido')), client_uuid=uid,
                                    detectada_en=parse_fecha_hora(item.get('detectada_en')))
                resultados.append({'client_uuid': uid, 'ok': True, 'id': f.id})
            elif item.get('tipo') == 'lectura':
                lec, _ = lecturas.registrar(a, current_user, item, confirmar_menor=True, client_uuid=uid,
                                            fecha=parse_fecha_hora(item.get('fecha')))
                resultados.append({'client_uuid': uid, 'ok': True, 'id': lec.id})
            else:
                raise ErrorValidacion({'tipo': 'Tipo no válido.'})
            db.session.commit()
        except ErrorValidacion as e:
            db.session.rollback()
            resultados.append({'client_uuid': uid, 'ok': False, 'error': str(e)})
    return jsonify({'resultados': resultados})


@bp.route('/api/activos')
@login_required
def activos():
    """Lista mínima para los formularios sin conexión."""
    return jsonify([{'id': a.id, 'codigo': a.codigo, 'nombre': a.nombre, 'unidad': a.unidad_uso, 'qr': a.codigo_qr}
                    for a in activos_q().filter(Activo.estado != 'baja').order_by(Activo.codigo)])


@bp.route('/sw.js')
def service_worker():
    resp = send_from_directory(current_app.static_folder + '/js', 'sw.js', mimetype='application/javascript')
    resp.headers['Service-Worker-Allowed'] = '/'
    resp.headers['Cache-Control'] = 'no-cache'
    return resp


@bp.route('/salud')
def salud():
    """Para el monitor externo de disponibilidad (RNF-04)."""
    try:
        db.session.execute(db.text('SELECT 1'))
        return {'estado': 'ok'}
    except Exception:
        return {'estado': 'sin base de datos'}, 503
