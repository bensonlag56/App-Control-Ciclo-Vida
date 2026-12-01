"""Configuración por variables de entorno (RNF-12).

Nada sensible se escribe en el código: la base de datos de Neon, la clave de Gemini,
el modelo de lenguaje y el almacenamiento de objetos se cambian en el archivo .env
o en las variables del servidor (Render).
"""
import os
from datetime import timedelta

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


def _bool(nombre, defecto=False):
    valor = os.environ.get(nombre)
    if valor is None:
        return defecto
    return valor.strip().lower() in ('1', 'true', 'si', 'sí', 'yes', 'on')


def _db_url():
    url = os.environ.get('DATABASE_URL', '').strip()
    if not url:
        return 'sqlite:///' + os.path.join(BASE_DIR, 'instance', 'local.db')
    # Neon entrega "postgresql://..."; SQLAlchemy usa el controlador psycopg 3.
    if url.startswith('postgres://'):
        url = 'postgresql://' + url[len('postgres://'):]
    if url.startswith('postgresql://'):
        url = 'postgresql+psycopg://' + url[len('postgresql://'):]
    return url


class Config:
    SECRET_KEY = os.environ.get('SECRET_KEY', 'cambiar-esta-clave-en-produccion')
    SQLALCHEMY_DATABASE_URI = _db_url()
    SQLALCHEMY_ENGINE_OPTIONS = {'pool_pre_ping': True, 'pool_recycle': 280}
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # RNF-08: sesión de 30 minutos de inactividad y protección CSRF
    PERMANENT_SESSION_LIFETIME = timedelta(minutes=int(os.environ.get('SESION_MINUTOS', '30')))
    SESSION_REFRESH_EACH_REQUEST = True
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = 'Lax'
    SESSION_COOKIE_SECURE = _bool('COOKIE_SEGURA', False)  # True en Render (HTTPS)
    WTF_CSRF_TIME_LIMIT = None  # el token vive lo que dura la sesión
    REMEMBER_COOKIE_DURATION = timedelta(minutes=30)

    MAX_CONTENT_LENGTH = int(os.environ.get('MAX_SUBIDA_MB', '25')) * 1024 * 1024
    BASE_URL = os.environ.get('BASE_URL', 'http://localhost:5000').rstrip('/')
    ZONA_HORARIA = os.environ.get('ZONA_HORARIA', 'America/Lima')

    # Modelo de lenguaje (Gemini). Sin clave, el sistema funciona con los agentes deterministas (RNF-06).
    GEMINI_API_KEY = os.environ.get('GEMINI_API_KEY', '')
    GEMINI_MODELO = os.environ.get('GEMINI_MODELO', 'gemini-3.6-flash')
    GEMINI_MODELO_EMBEDDINGS = os.environ.get('GEMINI_MODELO_EMBEDDINGS', 'gemini-embedding-2')
    EMBEDDINGS_DIMENSION = int(os.environ.get('EMBEDDINGS_DIMENSION', '768'))
    GEMINI_TIMEOUT_S = int(os.environ.get('GEMINI_TIMEOUT_S', '30'))

    # RAG: pgvector en Neon. En SQLite se guarda el vector como JSON y se compara en Python.
    USAR_PGVECTOR = _bool('USAR_PGVECTOR', SQLALCHEMY_DATABASE_URI.startswith('postgresql'))
    RAG_TAMANO_FRAGMENTO = int(os.environ.get('RAG_TAMANO_FRAGMENTO', '900'))
    RAG_SOLAPE = int(os.environ.get('RAG_SOLAPE', '150'))
    RAG_RESULTADOS = int(os.environ.get('RAG_RESULTADOS', '4'))

    # Almacenamiento de documentos: "local" (carpeta instance/archivos) o "s3" (Neon Object Storage u otro S3)
    ALMACENAMIENTO = os.environ.get('ALMACENAMIENTO', 'local')
    ALMACENAMIENTO_LOCAL = os.environ.get('ALMACENAMIENTO_LOCAL', os.path.join(BASE_DIR, 'instance', 'archivos'))
    S3_BUCKET = os.environ.get('S3_BUCKET', '')
    AWS_ENDPOINT_URL_S3 = os.environ.get('AWS_ENDPOINT_URL_S3', '')
    AWS_REGION = os.environ.get('AWS_REGION', '')

    # Tareas programadas (alertas diarias, escalamiento y propuestas del agente de mantenimiento)
    TAREAS_PROGRAMADAS = _bool('TAREAS_PROGRAMADAS', False)
    TAREAS_CADA_MINUTOS = int(os.environ.get('TAREAS_CADA_MINUTOS', '60'))

    CARGAR_DATOS_DEMO = _bool('CARGAR_DATOS_DEMO', False)


class ConfigPruebas(Config):
    TESTING = True
    SECRET_KEY = 'pruebas'
    SQLALCHEMY_DATABASE_URI = os.environ.get('TEST_DATABASE_URL', 'sqlite://')
    SQLALCHEMY_ENGINE_OPTIONS = {}
    USAR_PGVECTOR = os.environ.get('TEST_DATABASE_URL', '').startswith('postgresql')
    WTF_CSRF_ENABLED = False
    GEMINI_API_KEY = ''
    ALMACENAMIENTO = 'local'
    TAREAS_PROGRAMADAS = False
    SERVER_NAME = 'localhost'
