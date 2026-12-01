"""Aplicación web con agentes de IA para controlar el ciclo de vida de activos críticos.

Arquitectura monolítica modular (Flask + Jinja2), un Blueprint por módulo (RNF-12).
"""
import logging
import os

import click
from dotenv import load_dotenv
from flask import Flask, redirect, render_template, request, session, url_for
from flask_login import current_user
from sqlalchemy import text

load_dotenv()  # antes de leer la configuración

from .config import Config  # noqa: E402
from .extensions import csrf, db, login_manager  # noqa: E402

BLUEPRINTS = [
    ('auth', 'bp'), ('inicio', 'bp'), ('activos', 'bp'), ('fallas', 'bp'), ('lecturas', 'bp'), ('conteo', 'bp'),
    ('mantenimiento', 'bp'), ('recursos', 'bp'), ('alertas', 'bp'), ('asistente', 'bp'), ('panel', 'bp'),
    ('gestion', 'bp'), ('api', 'bp'),
]

RUTAS_SIN_PRIVACIDAD = {'auth.login', 'auth.logout', 'auth.privacidad', 'auth.registro', 'static', 'auth.aviso',
                        'api.service_worker', 'api.salud', 'auth.raiz'}


def create_app(config_class=Config):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config_class)
    os.makedirs(app.instance_path, exist_ok=True)
    if app.config['ALMACENAMIENTO'] == 'local':
        os.makedirs(app.config['ALMACENAMIENTO_LOCAL'], exist_ok=True)
    logging.basicConfig(level=logging.INFO)

    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)

    from .models import Usuario

    @login_manager.user_loader
    def cargar_usuario(uid):
        u = db.session.get(Usuario, int(uid))
        return u if u and u.activo else None

    import importlib
    for modulo, attr in BLUEPRINTS:
        app.register_blueprint(getattr(importlib.import_module(f'.routes.{modulo}', __name__), attr))

    from .services.formato import registrar_filtros
    registrar_filtros(app)

    @app.before_request
    def sesion_y_privacidad():
        session.permanent = True  # RNF-08: expira tras 30 min sin actividad
        if current_user.is_authenticated and not current_user.acepto_privacidad_en \
                and request.endpoint not in RUTAS_SIN_PRIVACIDAD:
            return redirect(url_for('auth.privacidad', next=request.path))

    @app.context_processor
    def contexto():
        datos = {'nombre_app': 'Control de activos'}
        if current_user.is_authenticated:
            from .services import alertas, propuestas
            datos['alertas_no_leidas'] = len(alertas.no_leidas(current_user))
            datos['propuestas_pendientes'] = len(propuestas.pendientes(current_user)) if current_user.es_propietario else 0
            datos['empresa_actual'] = current_user.empresa
        return datos

    @app.after_request
    def cabeceras(resp):
        resp.headers.setdefault('X-Content-Type-Options', 'nosniff')
        resp.headers.setdefault('X-Frame-Options', 'SAMEORIGIN')
        resp.headers.setdefault('Referrer-Policy', 'same-origin')
        if app.config.get('SESSION_COOKIE_SECURE'):
            resp.headers.setdefault('Strict-Transport-Security', 'max-age=31536000')
        return resp

    @app.errorhandler(403)
    def prohibido(e):
        return render_template('errores/error.html', codigo=403, mensaje='No tienes permiso para ver esta página.'), 403

    @app.errorhandler(404)
    def no_encontrado(e):
        return render_template('errores/error.html', codigo=404, mensaje='No encontramos lo que buscas.'), 404

    @app.errorhandler(413)
    def muy_grande(e):
        return render_template('errores/error.html', codigo=413, mensaje='El archivo es demasiado grande.'), 413

    from flask_wtf.csrf import CSRFError

    @app.errorhandler(CSRFError)
    def csrf_error(e):
        return render_template('errores/error.html', codigo=400,
                               mensaje='La sesión del formulario expiró. Vuelve a cargar la página e inténtalo otra vez.'), 400

    registrar_comandos(app)
    iniciar_tareas(app)
    return app


def preparar_bd():
    """Crea la extensión pgvector (si corresponde) y las tablas."""
    from flask import current_app
    if db.engine.dialect.name == 'postgresql' and current_app.config.get('USAR_PGVECTOR'):
        with db.engine.begin() as con:
            con.execute(text('CREATE EXTENSION IF NOT EXISTS vector'))
    from . import models  # noqa: F401
    db.create_all()
    if db.engine.dialect.name == 'postgresql' and current_app.config.get('USAR_PGVECTOR'):
        with db.engine.begin() as con:
            con.execute(text('CREATE INDEX IF NOT EXISTS ix_fragmento_embedding ON fragmento_documento '
                             'USING hnsw (embedding vector_cosine_ops)'))


def registrar_comandos(app):
    @app.cli.command('init-db')
    def init_db():
        """Crea las tablas en la base de datos (Neon o SQLite)."""
        preparar_bd()
        click.echo('Tablas creadas.')

    @app.cli.command('demo')
    def demo():
        """Carga datos de ejemplo ficticios (usuarios con contraseña demo123)."""
        from .services import demo as svc_demo
        preparar_bd()
        click.echo('Datos de ejemplo cargados.' if svc_demo.cargar() else 'Los datos de ejemplo ya existían.')

    @app.cli.command('tareas')
    def tareas():
        """Genera alertas, escalamientos y propuestas del agente de mantenimiento (para un cron)."""
        from .services import alertas
        alertas.refrescar_todas()
        click.echo('Tareas ejecutadas.')

    @app.cli.command('crear-empresa')
    @click.option('--ruc', prompt=True)
    @click.option('--razon-social', prompt=True)
    @click.option('--usuario', prompt=True)
    @click.option('--nombre', prompt=True)
    @click.password_option()
    def crear_empresa(ruc, razon_social, usuario, nombre, password):
        """Crea una empresa con su propietario."""
        from .models import Empresa, Usuario
        preparar_bd()
        e = Empresa(ruc=ruc, razon_social=razon_social, configuracion=dict(Empresa.CONFIG_DEFECTO))
        db.session.add(e)
        db.session.flush()
        u = Usuario(empresa_id=e.id, nombre=nombre, usuario=usuario, rol='propietario')
        u.set_password(password)
        db.session.add(u)
        db.session.commit()
        click.echo(f'Empresa {razon_social} creada con el propietario {usuario}.')


def iniciar_tareas(app):
    if not app.config.get('TAREAS_PROGRAMADAS') or app.config.get('TESTING'):
        return
    from apscheduler.schedulers.background import BackgroundScheduler

    def trabajo():
        with app.app_context():
            from .services import alertas
            try:
                alertas.refrescar_todas()
            except Exception:
                app.logger.exception('Fallo en la tarea programada')
                db.session.rollback()

    sched = BackgroundScheduler(daemon=True, timezone=app.config['ZONA_HORARIA'])
    sched.add_job(trabajo, 'interval', minutes=app.config['TAREAS_CADA_MINUTOS'], id='alertas', replace_existing=True)
    sched.start()
    app.extensions['scheduler'] = sched
