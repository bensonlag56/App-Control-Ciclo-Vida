"""Configuración común de las pruebas.

Por defecto usan SQLite en memoria. Para probar contra PostgreSQL con pgvector (como en Neon):
    TEST_DATABASE_URL=postgresql+psycopg://usuario:clave@localhost/pruebas pytest
"""
import hashlib
import math
import re
from datetime import timedelta

import pytest

from app import create_app, preparar_bd
from app.config import ConfigPruebas
from app.extensions import db
from app.models import Activo, Empresa, Usuario, ahora
from app.services.ia import llm


class LLMFalso:
    """Reemplaza a Gemini en las pruebas: no sale a internet y registra lo que se le envía."""

    def __init__(self, respuesta='Respuesta del modelo.', falla=False, json_respuesta=None):
        self.respuesta = respuesta
        self.falla = falla
        self.json_respuesta = json_respuesta
        self.enviados = []
        self.disponible = True
        self.dimension = 768

    def generar(self, prompt, sistema='', json_salida=False, temperatura=0.2):
        self.enviados.append(prompt)
        if self.falla:
            raise llm.ErrorIA('cuota agotada')
        if json_salida:
            return self.json_respuesta if self.json_respuesta is not None else {}
        return self.respuesta(prompt) if callable(self.respuesta) else self.respuesta

    def generar_stream(self, prompt, sistema='', temperatura=0.3):
        self.enviados.append(prompt)
        if self.falla:
            raise llm.ErrorIA('cuota agotada')
        for parte in ('Según el manual (p. 9), ', 'limpie el filtro de pelusa.'):
            yield parte

    def embeddings(self, textos, tipo='documento', titulo=None):
        if self.falla:
            raise llm.ErrorIA('cuota agotada')
        return [vector_falso(t, self.dimension) for t in textos]


def vector_falso(texto, dim=768):
    """Bolsa de palabras con hash: textos con palabras en común quedan cerca (suficiente para probar el RAG)."""
    v = [0.0] * dim
    for palabra in re.findall(r'[a-záéíóúñ]+', texto.lower()):
        if len(palabra) > 3:
            v[int(hashlib.md5(palabra.encode()).hexdigest(), 16) % dim] += 1.0
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


@pytest.fixture
def app(tmp_path):
    class Cfg(ConfigPruebas):
        ALMACENAMIENTO_LOCAL = str(tmp_path / 'archivos')
    aplicacion = create_app(Cfg)
    with aplicacion.app_context():
        if db.engine.dialect.name == 'postgresql':
            db.drop_all()
        preparar_bd()
        yield aplicacion
        db.session.remove()
        if db.engine.dialect.name == 'postgresql':
            db.drop_all()


@pytest.fixture
def cliente(app):
    return app.test_client()


def crear_empresa(ruc='20111111111', nombre='Lavandería Prueba', prefijo=''):
    e = Empresa(ruc=ruc, razon_social=nombre, configuracion=dict(Empresa.CONFIG_DEFECTO))
    db.session.add(e)
    db.session.flush()
    prop = Usuario(empresa_id=e.id, nombre='Rosa Díaz', usuario=f'{prefijo}propietario', rol='propietario', acepto_privacidad_en=ahora())
    op = Usuario(empresa_id=e.id, nombre='Luis Rojas', usuario=f'{prefijo}operario', rol='operario', acepto_privacidad_en=ahora())
    prop.set_password('clave-segura')
    op.set_password('clave-segura')
    db.session.add_all([prop, op])
    db.session.commit()
    return e, prop, op


def crear_activo(usuario, **kw):
    from app.services import activos
    datos = {'nombre': 'Secadora 1', 'categoria': 'Secadora industrial', 'estado': 'operativo', 'unidad_uso': 'ciclos',
             'vida_util_total': 10000, 'ubicacion': 'Local principal', 'costo_compra': 15000,
             'criterios': {'imp': 5, 'seg': 4, 'cos': 4, 'rep': 3}}
    datos.update(kw)
    a = activos.guardar(datos, usuario)
    db.session.commit()
    return a


@pytest.fixture
def empresa(app):
    return crear_empresa()


@pytest.fixture
def otra_empresa(app):
    return crear_empresa('20222222222', 'Distribuidora Prueba', 'b.')


def entrar(cliente, usuario, clave='clave-segura'):
    r = cliente.post('/login', data={'usuario': usuario, 'contrasena': clave})
    assert r.status_code == 302
    return cliente


@pytest.fixture
def llm_falso(app):
    falso = LLMFalso()
    app.extensions['llm'] = falso
    return falso


def hace(**kw):
    return ahora() - timedelta(**kw)


_ = Activo
