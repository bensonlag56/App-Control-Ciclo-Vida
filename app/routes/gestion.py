"""Usuarios y roles (RF-002), configuración, actividad (RNF-10), propuestas y ayuda."""
import re

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import Activo, Auditoria, Empresa, Propuesta, Usuario, ahora
from ..services import activos as svc_activos
from ..services import auditoria, reglas
from ..services import propuestas as svc_prop
from ..services.formato import a_float
from ..services.seguridad import obtener_usuario, solo_propietario

bp = Blueprint('gestion', __name__)


@bp.route('/usuarios')
@solo_propietario
def usuarios():
    lista = Usuario.query.filter_by(empresa_id=current_user.empresa_id).order_by(Usuario.rol.desc(), Usuario.nombre).all()
    return render_template('gestion/usuarios.html', usuarios=lista)


@bp.route('/usuarios/nuevo', methods=['GET', 'POST'])
@bp.route('/usuarios/<int:uid>/editar', methods=['GET', 'POST'])
@solo_propietario
def usuario_form(uid=None):
    u = obtener_usuario(uid) if uid else None
    errores = {}
    if request.method == 'POST':
        nombre = (request.form.get('nombre') or '').strip()
        login = (request.form.get('usuario') or '').strip().lower()
        rol = request.form.get('rol')
        clave = request.form.get('contrasena') or ''
        if not nombre:
            errores['nombre'] = 'El nombre es obligatorio.'
        if not re.fullmatch(r'[a-z0-9._-]{4,50}', login):
            errores['usuario'] = 'Usa de 4 a 50 letras minúsculas, números, punto o guion.'
        else:
            otro = Usuario.query.filter(db.func.lower(Usuario.usuario) == login).first()
            if otro and (not u or otro.id != u.id):
                errores['usuario'] = 'Ese usuario ya existe.'
        if rol not in ('propietario', 'operario'):
            errores['rol'] = 'Elige un rol.'
        if u and u.id == current_user.id and rol != 'propietario':
            errores['rol'] = 'No puedes quitarte el rol de propietario.'
        if (not u or clave) and len(clave) < 8:
            errores['contrasena'] = 'La contraseña debe tener al menos 8 caracteres.'
        if not errores:
            nuevo = u is None
            if nuevo:
                u = Usuario(empresa_id=current_user.empresa_id)
                db.session.add(u)
            u.nombre, u.usuario, u.rol = nombre, login, rol
            u.telefono = (request.form.get('telefono') or '').strip() or None
            if clave:
                u.set_password(clave)
            auditoria.registrar(current_user.empresa_id, current_user.id,
                                'Creó un usuario' if nuevo else 'Editó un usuario', f'{login} ({rol})')
            db.session.commit()
            flash('Usuario guardado. Al ingresar por primera vez deberá aceptar el aviso de privacidad.' if nuevo else 'Usuario guardado.', 'exito')
            return redirect(url_for('gestion.usuarios'))
    return render_template('gestion/usuario_form.html', u=u, errores=errores)


@bp.route('/usuarios/<int:uid>/estado', methods=['POST'])
@solo_propietario
def usuario_estado(uid):
    u = obtener_usuario(uid)
    if u.id == current_user.id:
        flash('No puedes desactivar tu propia cuenta.', 'error')
    else:
        u.activo = not u.activo
        auditoria.registrar(current_user.empresa_id, current_user.id,
                            'Reactivó un usuario' if u.activo else 'Desactivó un usuario', u.usuario)
        db.session.commit()
        flash('Usuario ' + ('reactivado.' if u.activo else 'desactivado.'), 'exito')
    return redirect(url_for('gestion.usuarios'))


@bp.route('/configuracion', methods=['GET', 'POST'])
@solo_propietario
def configuracion():
    e = db.session.get(Empresa, current_user.empresa_id)
    errores = {}
    if request.method == 'POST':
        cfg = dict(e.configuracion or {})
        for campo, minimo in (('anticipacion_dias', 1), ('escalamiento_horas', 1), ('umbral_uso_pct', 50),
                              ('tolerancia_cumplimiento_dias', 0)):
            v = a_float(request.form.get(campo))
            if v is None or v < minimo:
                errores[campo] = f'Debe ser un número mayor o igual a {minimo}.'
            else:
                cfg[campo] = int(v)
        ubic = [x.strip() for x in (request.form.get('ubicaciones') or '').split('\n') if x.strip()]
        if not ubic:
            errores['ubicaciones'] = 'Registra al menos una ubicación.'
        cfg['ubicaciones'] = ubic
        criterios = []
        for c in e.cfg('criterios'):
            criterios.append({'id': c['id'], 'nombre': (request.form.get(f'nombre_{c["id"]}') or c['nombre']).strip(),
                              'peso': a_float(request.form.get(f'peso_{c["id"]}'), 0) or 0})
        if not reglas.validar_pesos(criterios):
            errores['criterios'] = 'Los pesos de los criterios deben sumar 100 %.'
        cfg['criterios'] = criterios
        if not errores:
            cambio_pesos = criterios != e.cfg('criterios')
            e.configuracion = cfg
            if cambio_pesos:
                for a in Activo.query.filter_by(empresa_id=e.id).all():
                    antes = float(a.criticidad or 0)
                    r = svc_activos.recalcular_criticidad(a, e)
                    auditoria.cambio(a.id, current_user.id, 'Criticidad (nuevos pesos)', f'{antes:.2f}', f"{r['puntaje']:.2f}")
            auditoria.registrar(e.id, current_user.id, 'Cambió la configuración', '')
            db.session.commit()
            flash('Configuración guardada.' + (' Se recalculó la criticidad de los activos.' if cambio_pesos else ''), 'exito')
            return redirect(url_for('gestion.configuracion'))
    return render_template('gestion/configuracion.html', e=e, errores=errores)


@bp.route('/actividad')
@solo_propietario
def actividad():
    q = Auditoria.query.filter_by(empresa_id=current_user.empresa_id)
    if request.args.get('usuario_id'):
        q = q.filter(Auditoria.usuario_id == int(request.args['usuario_id']))
    registros = q.order_by(Auditoria.fecha.desc()).limit(300).all()
    decididas = (Propuesta.query.filter(Propuesta.empresa_id == current_user.empresa_id, Propuesta.estado != 'pendiente')
                 .order_by(Propuesta.decidida_en.desc()).limit(50).all())
    usuarios = Usuario.query.filter_by(empresa_id=current_user.empresa_id).order_by(Usuario.nombre).all()
    return render_template('gestion/actividad.html', registros=registros, decididas=decididas, usuarios=usuarios,
                           args=request.args)


@bp.route('/propuestas')
@login_required
def propuestas():
    return render_template('gestion/propuestas.html', propuestas=svc_prop.pendientes(current_user),
                           url_resultado=svc_prop.url_resultado)


@bp.route('/ayuda')
@login_required
def ayuda():
    return render_template('gestion/ayuda.html')


_ = ahora
