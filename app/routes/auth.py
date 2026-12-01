"""Inicio de sesión (RF-001), registro de empresa y aviso de privacidad (RNF-14)."""
import re

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_user, logout_user

from ..extensions import db
from ..models import Empresa, Usuario, ahora
from ..services import auditoria

bp = Blueprint('auth', __name__)


def _destino_seguro(url):
    return url if url and url.startswith('/') and not url.startswith('//') else None


@bp.route('/')
def raiz():
    if current_user.is_authenticated:
        return redirect(url_for('inicio.inicio'))
    return render_template('auth/bienvenida.html')


@bp.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('inicio.inicio'))
    error = None
    if request.method == 'POST':
        nombre = (request.form.get('usuario') or '').strip().lower()
        clave = request.form.get('contrasena') or ''
        u = Usuario.query.filter(db.func.lower(Usuario.usuario) == nombre).first()
        if u and u.activo and u.check_password(clave):
            session.clear()
            login_user(u)
            session.permanent = True
            auditoria.registrar(u.empresa_id, u.id, 'Inició sesión', request.headers.get('User-Agent', '')[:120])
            db.session.commit()
            return redirect(_destino_seguro(request.args.get('next')) or url_for('inicio.inicio'))
        # Mensaje genérico: no revela si el usuario existe (RF-001)
        error = 'Usuario o contraseña incorrectos.'
    return render_template('auth/login.html', error=error)


@bp.route('/logout', methods=['POST'])
@login_required
def logout():
    auditoria.registrar(current_user.empresa_id, current_user.id, 'Cerró sesión')
    db.session.commit()
    logout_user()
    session.clear()
    flash('Cerraste sesión.', 'info')
    return redirect(url_for('auth.login'))


@bp.route('/registro', methods=['GET', 'POST'])
def registro():
    """Alta de una empresa nueva con su propietario (acepta el aviso de privacidad al registrarse)."""
    errores, datos = {}, {}
    if request.method == 'POST':
        datos = {k: (request.form.get(k) or '').strip() for k in ('ruc', 'razon_social', 'rubro', 'nombre', 'usuario', 'contrasena', 'confirmar')}
        datos['ruc'] = re.sub(r'[\s.-]', '', datos['ruc'])  # admite «20 123 456 789» o «20-123456789»
        # Solo se exige el formato (11 dígitos); no se valida contra SUNAT, así que se aceptan RUC simulados
        if not re.fullmatch(r'\d{11}', datos['ruc']):
            errores['ruc'] = 'El RUC debe tener 11 dígitos (solo números).'
        elif Empresa.query.filter_by(ruc=datos['ruc']).first():
            errores['ruc'] = 'Ya existe una empresa con ese RUC.'
        if not datos['razon_social']:
            errores['razon_social'] = 'Ingresa la razón social.'
        if not datos['nombre']:
            errores['nombre'] = 'Ingresa tu nombre.'
        if not re.fullmatch(r'[a-zA-Z0-9._-]{4,50}', datos['usuario']):
            errores['usuario'] = 'Usa de 4 a 50 letras, números, punto o guion.'
        elif Usuario.query.filter(db.func.lower(Usuario.usuario) == datos['usuario'].lower()).first():
            errores['usuario'] = 'Ese usuario ya existe.'
        if len(datos['contrasena']) < 8:
            errores['contrasena'] = 'La contraseña debe tener al menos 8 caracteres.'
        elif datos['contrasena'] != datos['confirmar']:
            errores['confirmar'] = 'Las contraseñas no coinciden.'
        if not request.form.get('acepto'):
            errores['acepto'] = 'Debes aceptar el aviso de privacidad.'
        if not errores:
            e = Empresa(ruc=datos['ruc'], razon_social=datos['razon_social'], rubro=datos['rubro'] or None,
                        configuracion=dict(Empresa.CONFIG_DEFECTO))
            db.session.add(e)
            db.session.flush()
            u = Usuario(empresa_id=e.id, nombre=datos['nombre'], usuario=datos['usuario'].lower(), rol='propietario',
                        acepto_privacidad_en=ahora())
            u.set_password(datos['contrasena'])
            db.session.add(u)
            db.session.flush()
            auditoria.registrar(e.id, u.id, 'Registró la empresa', e.razon_social)
            db.session.commit()
            login_user(u)
            flash('Empresa registrada. Siguientes pasos: registra tus activos y crea las cuentas de tus operarios en Usuarios.', 'exito')
            return redirect(url_for('inicio.inicio'))
    return render_template('auth/registro.html', errores=errores, datos=datos)


@bp.route('/aviso-de-privacidad')
def aviso():
    return render_template('auth/aviso.html')


@bp.route('/privacidad', methods=['GET', 'POST'])
@login_required
def privacidad():
    if request.method == 'POST':
        if request.form.get('acepto'):
            current_user.acepto_privacidad_en = ahora()
            auditoria.registrar(current_user.empresa_id, current_user.id, 'Aceptó el aviso de privacidad')
            db.session.commit()
            return redirect(_destino_seguro(request.args.get('next')) or url_for('inicio.inicio'))
        flash('Para usar el sistema debes aceptar el aviso de privacidad.', 'error')
    return render_template('auth/privacidad.html')