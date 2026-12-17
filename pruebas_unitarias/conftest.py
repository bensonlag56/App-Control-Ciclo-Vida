"""Fixtures de las pruebas unitarias: base SQLite en memoria, nueva y vacía para cada caso."""
import pytest
from flask import g
from flask.testing import FlaskClient

from app.test.conftest import app, cliente, empresa, llm_falso, otra_empresa  # noqa: F401

from .soporte import Comprobador


class ClienteAislado(FlaskClient):
    """La fixture `app` mantiene un contexto abierto y Flask-Login guarda ahí al usuario.
    Se limpia antes de cada petición para que dos clientes con sesiones distintas no se mezclen."""

    def open(self, *args, **kwargs):
        g.pop('_login_user', None)
        return super().open(*args, **kwargs)


@pytest.fixture(autouse=True)
def sesiones_aisladas(request):
    if 'app' in request.fixturenames:
        request.getfixturevalue('app').test_client_class = ClienteAislado


@pytest.fixture
def cp(request):
    request.node.comprobador = Comprobador()
    return request.node.comprobador
