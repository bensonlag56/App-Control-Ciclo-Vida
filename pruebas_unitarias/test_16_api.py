"""Módulo: API de sincronización y disponibilidad (app/routes/api.py)."""
from app.models import Falla, Lectura
from app.test.conftest import crear_activo, entrar, hace

from .soporte import caso


def _enviar(cliente, *pendientes):
    return cliente.post('/api/sincronizar', json={'pendientes': list(pendientes)}).get_json()['resultados']


def _item(a, **kw):
    return {'tipo': 'lectura', 'client_uuid': 'u1', 'activo_id': a.id, 'uso': 500, **kw}


@caso('API-01', 'RF-034', 'api.sincronizar', 'Recibe fallas y lecturas guardadas sin conexión', 'Una falla detectada hace 1 h (inicio hace 2 h) y una lectura')
def test_api_01(cp, cliente, empresa):
    a = crear_activo(empresa[1])
    entrar(cliente, 'operario')
    f = '%Y-%m-%dT%H:%M'
    r = _enviar(cliente, _item(a), {'tipo': 'falla', 'client_uuid': 'u2', 'activo_id': a.id, 'sintomas': 'No enciende',
                                    'inicio_estimado': hace(hours=2).strftime(f), 'detectada_en': hace(hours=1).strftime(f)})
    cp.igual('aceptados', [x['ok'] for x in r], [True, True])
    cp.igual('lecturas', Lectura.query.count(), 1)
    cp.igual('tiempo de detección (h)', round(Falla.query.one().tiempo_deteccion_h), 1)


@caso('API-02', 'RF-034', 'api.sincronizar', 'No duplica registros al reenviar', 'La misma lectura enviada tres veces')
def test_api_02(cp, cliente, empresa):
    a = crear_activo(empresa[1])
    entrar(cliente, 'operario')
    for _ in range(3):
        _enviar(cliente, _item(a))
    cp.igual('lecturas', Lectura.query.count(), 1)


@caso('API-03', 'RF-034', 'api.sincronizar', 'Un registro inválido no impide guardar los demás', 'Tipo desconocido, sin identificador y una lectura válida')
def test_api_03(cp, cliente, empresa):
    a = crear_activo(empresa[1])
    entrar(cliente, 'operario')
    r = _enviar(cliente, _item(a, tipo='otro', client_uuid='x'), _item(a, client_uuid=''), _item(a))
    cp.igual('aceptados', [x['ok'] for x in r], [False, False, True])
    cp.igual('lecturas', Lectura.query.count(), 1)


@caso('API-04', 'RF-003', 'api.sincronizar / activos', 'No permite usar activos de otra empresa', 'El operario de B envía una lectura para un activo de A')
def test_api_04(cp, cliente, empresa, otra_empresa):
    a = crear_activo(empresa[1])
    entrar(cliente, 'b.operario')
    cp.igual('aceptado', _enviar(cliente, _item(a))[0]['ok'], False)
    cp.igual('activos visibles para B', len(cliente.get('/api/activos').get_json()), 0)


@caso('API-05', 'RNF-08', 'api', 'Exige iniciar sesión', 'GET a /api/activos y POST a /api/sincronizar sin sesión')
def test_api_05(cp, cliente, empresa):
    cp.igual('/api/activos (HTTP)', cliente.get('/api/activos').status_code, 302)
    cp.igual('/api/sincronizar (HTTP)', cliente.post('/api/sincronizar', json={}).status_code, 302)


@caso('API-06', 'RNF-04', 'api.salud', 'Informa que el sistema está disponible', 'GET a /salud sin sesión')
def test_api_06(cp, cliente, app):
    r = cliente.get('/salud')
    cp.igual('código HTTP', r.status_code, 200)
    cp.igual('estado', r.get_json()['estado'], 'ok')
