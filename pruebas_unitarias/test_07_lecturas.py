"""Módulo: lecturas de uso (app/services/lecturas.py)."""
from app.models import Alerta, Lectura
from app.services import lecturas
from app.test.conftest import crear_activo, hace

from .soporte import caso, errores_de


@caso('LEC-01', 'RF-018', 'lecturas.registrar', 'Guarda la lectura en la unidad del activo', 'Activo por ciclos: 1 250; vehículo por km: 48 000')
def test_lec_01(cp, empresa):
    a, _ = lecturas.registrar(crear_activo(empresa[1]), empresa[2], {'uso': '1250', 'consumo_energia': '60'})
    b, _ = lecturas.registrar(crear_activo(empresa[1], nombre='Camión', unidad_uso='km'), empresa[2], {'uso': '48000'})
    cp.igual('ciclos', a.ciclos, 1250)
    cp.igual('consumo', a.consumo_energia, 60)
    cp.igual('kilometraje', b.kilometraje, 48000)


@caso('LEC-02', 'RF-018', 'lecturas.registrar', 'Rechaza una lectura vacía o negativa', 'Sin datos; uso -5')
def test_lec_02(cp, empresa):
    a = crear_activo(empresa[1])
    cp.contiene('vacía', errores_de(lecturas.registrar, a, empresa[2], {}).get('uso', ''), 'al menos un valor')
    cp.contiene('negativa', errores_de(lecturas.registrar, a, empresa[2], {'uso': '-5'}).get('uso', ''), 'no pueden ser negativos')
    cp.igual('lecturas guardadas', Lectura.query.count(), 0)


@caso('LEC-03', 'RF-018', 'lecturas.registrar', 'Pide confirmar un valor menor que el anterior', '1 000 ciclos y luego 900, sin confirmar y confirmado')
def test_lec_03(cp, empresa):
    a = crear_activo(empresa[1])
    lecturas.registrar(a, empresa[2], {'uso': 1000}, fecha=hace(days=1))
    cp.igual('sin confirmar, aviso', list(errores_de(lecturas.registrar, a, empresa[2], {'uso': 900})), ['confirmar'])
    cp.igual('confirmado, errores', list(errores_de(lecturas.registrar, a, empresa[2], {'uso': 900}, confirmar_menor=True)), [])
    cp.igual('lecturas guardadas', Lectura.query.count(), 2)


@caso('LEC-04', 'RF-034', 'lecturas.registrar', 'No duplica una lectura enviada dos veces', 'Dos envíos con el identificador «lec-1»')
def test_lec_04(cp, empresa):
    a = crear_activo(empresa[1])
    for _ in range(2):
        lecturas.registrar(a, empresa[2], {'uso': 500}, client_uuid='lec-1')
    cp.igual('lecturas', Lectura.query.count(), 1)


@caso('LEC-05', 'RF-017', 'lecturas.registrar', 'Genera una alerta si el uso sale de lo habitual', 'Ocho días con 40 ciclos diarios y uno con 200')
def test_lec_05(cp, empresa):
    a = crear_activo(empresa[1])
    for i in range(8):
        lecturas.registrar(a, empresa[2], {'uso': 1000 + 40 * i}, fecha=hace(days=9 - i))
    cp.igual('alertas con uso habitual', Alerta.query.filter_by(tipo='posible_falla').count(), 0)
    lecturas.registrar(a, empresa[2], {'uso': 1280 + 200}, fecha=hace(days=1))
    cp.igual('alertas con uso anormal', Alerta.query.filter_by(tipo='posible_falla').count(), 1)


@caso('LEC-06', 'RF-017', 'lecturas.registrar', 'Genera una alerta si el operario anota un síntoma', 'Observación «Vibración fuerte al centrifugar»')
def test_lec_06(cp, empresa):
    _, motivos = lecturas.registrar(crear_activo(empresa[1]), empresa[2], {'uso': 100, 'observacion': 'Vibración fuerte al centrifugar'})
    cp.igual('motivos', motivos, ['el operario anotó: «Vibración fuerte al centrifugar»'])
    cp.igual('alertas', Alerta.query.filter_by(tipo='posible_falla').count(), 1)


@caso('LEC-07', 'RF-017', 'reglas.detectar_anomalia', 'No genera alerta si la observación niega el síntoma',
      'Observación «Todo normal, sin ruidos ni vibraciones»',
      si_falla='La regla busca las palabras «ruido» y «vibra» sin considerar la negación. Crea una alerta falsa y marca el activo en riesgo.')
def test_lec_07(cp, empresa):
    lecturas.registrar(crear_activo(empresa[1]), empresa[2], {'uso': 100, 'observacion': 'Todo normal, sin ruidos ni vibraciones'})
    cp.igual('alertas de posible falla', Alerta.query.filter_by(tipo='posible_falla').count(), 0)


@caso('LEC-08', 'RF-018', 'lecturas.pendientes_hoy', 'Lista los equipos sin lectura del día',
      'Tres activos por uso (uno con lectura de hoy y otro de ayer) y uno por meses')
def test_lec_08(cp, empresa):
    a, b, _ = (crear_activo(empresa[1], nombre=f'Secadora {i}') for i in (1, 2, 3))
    crear_activo(empresa[1], nombre='Balanza', unidad_uso='meses')
    lecturas.registrar(a, empresa[2], {'uso': 10})
    lecturas.registrar(b, empresa[2], {'uso': 10}, fecha=hace(days=1))
    todos, pendientes = lecturas.pendientes_hoy(empresa[0].id)
    cp.igual('con lectura diaria', len(todos), 3)
    cp.igual('pendientes', [x.nombre for x in pendientes], ['Secadora 2', 'Secadora 3'])
