"""Pruebas unitarias de las reglas de negocio con casos resueltos a mano (RNF-13)."""
from datetime import date, datetime

import pytest

from app.services import reglas

CRITERIOS = [{'id': 'imp', 'nombre': 'Impacto', 'peso': 40}, {'id': 'seg', 'nombre': 'Seguridad', 'peso': 20},
             {'id': 'cos', 'nombre': 'Costo', 'peso': 20}, {'id': 'rep', 'nombre': 'Reemplazo', 'peso': 20}]


# ---------------------------------------------------------------- Criticidad (RF-010)
def test_criticidad_promedio_ponderado():
    # (5·40 + 3·20 + 4·20 + 4·20) / 100 = 4.2 → alta
    r = reglas.criticidad({'imp': 5, 'seg': 3, 'cos': 4, 'rep': 4}, CRITERIOS)
    assert r['puntaje'] == 4.2
    assert r['nivel'] == 'alta'
    assert sum(d['aporte'] for d in r['detalle']) == pytest.approx(4.2)


@pytest.mark.parametrize('puntaje,nivel', [(3.8, 'alta'), (3.79, 'media'), (2.6, 'media'), (2.59, 'baja'), (None, 'baja')])
def test_umbrales_de_criticidad(puntaje, nivel):
    assert reglas.nivel_criticidad(puntaje) == nivel


def test_criticidad_limita_puntajes_entre_1_y_5():
    r = reglas.criticidad({'imp': 9, 'seg': 0}, CRITERIOS)
    puntajes = {d['id']: d['puntaje'] for d in r['detalle']}
    assert puntajes == {'imp': 5, 'seg': 1, 'cos': 1, 'rep': 1}


def test_pesos_deben_sumar_100():
    assert reglas.validar_pesos(CRITERIOS)
    assert not reglas.validar_pesos(CRITERIOS[:3])


# ---------------------------------------------------------------- Prioridad (RF-015)
@pytest.mark.parametrize('crit,sintoma,detenido,esperado', [
    ('alta', 'hace ruido', True, 'alta'),          # 2 + 2 = 4
    ('alta', 'hace ruido', False, 'media'),        # 2
    ('media', 'sale humo', True, 'alta'),          # 1 + 2 + 1 = 4
    ('media', 'gotea un poco', False, 'baja'),     # 1
    ('baja', 'olor a quemado', False, 'baja'),     # 0 + 1 = 1
    ('baja', 'no enciende', True, 'media'),        # 0 + 2 + 1 = 3
])
def test_prioridad_de_falla(crit, sintoma, detenido, esperado):
    nivel, motivo = reglas.prioridad_falla(crit, sintoma, detenido)
    assert nivel == esperado
    assert motivo.endswith('.')


def test_prioridad_explica_el_motivo():
    _, motivo = reglas.prioridad_falla('alta', 'Sale HUMO del motor', True)
    assert 'criticidad alta' in motivo and 'detenido' in motivo and 'humo' in motivo


# ---------------------------------------------------------------- TD y MTTD (RF-016)
def test_tiempo_de_deteccion_en_horas():
    assert reglas.tiempo_deteccion_horas(datetime(2026, 11, 2, 9, 0), datetime(2026, 11, 2, 12, 30)) == 3.5


def test_tiempo_de_deteccion_nunca_negativo():
    assert reglas.tiempo_deteccion_horas(datetime(2026, 11, 2, 12), datetime(2026, 11, 2, 9)) == 0


def test_mttd_resuelto_a_mano():
    # Fallas de 2 h, 4 h y 9 h → MTTD = 15 / 3 = 5 h
    pares = [(datetime(2026, 11, 1, 8), datetime(2026, 11, 1, 10)),
             (datetime(2026, 11, 2, 8), datetime(2026, 11, 2, 12)),
             (datetime(2026, 11, 3, 8), datetime(2026, 11, 3, 17))]
    assert reglas.mttd(pares) == 5


def test_mttd_sin_fallas_es_none():
    assert reglas.mttd([]) is None


# ---------------------------------------------------------------- IRA (TE, RF-012)
def test_ira_resuelto_a_mano():
    assert reglas.ira(4, 5) == 80.0
    assert reglas.ira(5, 5) == 100.0
    assert reglas.ira(0, 0) is None


# ---------------------------------------------------------------- TC: cumplimiento del preventivo
def _ot(tipo, estado, prog, cierre=None):
    return {'tipo': tipo, 'estado': estado, 'fecha_programada': prog, 'fecha_cierre': cierre}


def test_tasa_de_cumplimiento_resuelta_a_mano():
    ordenes = [
        _ot('preventiva', 'cerrada', date(2026, 11, 3), datetime(2026, 11, 3, 15)),   # a tiempo
        _ot('preventiva', 'cerrada', date(2026, 11, 5), datetime(2026, 11, 7, 10)),   # 2 días tarde: a tiempo con tolerancia 2
        _ot('preventiva', 'cerrada', date(2026, 11, 8), datetime(2026, 11, 12, 9)),   # 4 días tarde
        _ot('preventiva', 'pendiente', date(2026, 11, 10)),                           # no ejecutada
        _ot('preventiva', 'cancelada', date(2026, 11, 11)),                           # no cuenta
        _ot('correctiva', 'cerrada', date(2026, 11, 4), datetime(2026, 11, 4, 9)),    # no cuenta
        _ot('preventiva', 'cerrada', date(2026, 12, 1), datetime(2026, 12, 1, 9)),    # fuera del periodo
    ]
    r = reglas.tasa_cumplimiento(ordenes, date(2026, 11, 1), date(2026, 11, 30), tolerancia_dias=2)
    assert r == {'tc': 50.0, 'programadas': 4, 'a_tiempo': 2}
    r0 = reglas.tasa_cumplimiento(ordenes, date(2026, 11, 1), date(2026, 11, 30), tolerancia_dias=0)
    assert r0['a_tiempo'] == 1 and r0['tc'] == 25.0


def test_tasa_de_cumplimiento_sin_programadas():
    assert reglas.tasa_cumplimiento([], date(2026, 11, 1), date(2026, 11, 30))['tc'] is None


# ---------------------------------------------------------------- Lecturas fuera de lo normal (RF-017)
def _historial(n=8, por_dia=40, consumo=1.5):
    base = datetime(2026, 11, 1, 18)
    from datetime import timedelta
    return [{'fecha': base + timedelta(days=i), 'uso': 1000 + por_dia * i, 'consumo': por_dia * consumo} for i in range(n)]


def test_lectura_normal_no_genera_alerta():
    h = _historial()
    from datetime import timedelta
    nueva = {'fecha': h[-1]['fecha'] + timedelta(days=1), 'uso': h[-1]['uso'] + 41, 'consumo': 61, 'observacion': ''}
    assert reglas.detectar_anomalia(h, nueva) == []


def test_lectura_con_uso_y_consumo_anormal():
    h = _historial()
    from datetime import timedelta
    nueva = {'fecha': h[-1]['fecha'] + timedelta(days=1), 'uso': h[-1]['uso'] + 80, 'consumo': 300, 'observacion': ''}
    motivos = reglas.detectar_anomalia(h, nueva)
    assert any('uso diario' in m for m in motivos)
    assert any('consumo' in m for m in motivos)


def test_observacion_con_ruido_genera_alerta_sin_historial():
    motivos = reglas.detectar_anomalia([], {'fecha': datetime(2026, 11, 2), 'uso': None, 'observacion': 'Vibración fuerte'})
    assert motivos and 'Vibración' in motivos[0]


# ---------------------------------------------------------------- Vida útil (RF-023)
def test_vida_util_en_meses():
    # E[Z] = 36 meses, t = 24 → 12 meses; sin ajustes, confianza baja (±25 %) → 9 a 15
    r = reglas.vida_util_restante(36, 'meses', 24, None, None, 0, 0, 0, 0)
    assert r['base_meses'] == 12 and r['min'] == 9 and r['max'] == 15 and r['confianza'] == 'baja'


def test_vida_util_por_uso_con_ajustes():
    # E[Z] = 10 000 ciclos, t = 7 000, ritmo 1 000/mes → 3 meses; 1 falla (−6 %) → 2.82
    r = reglas.vida_util_restante(10000, 'ciclos', 30, 7000, 1000, 1, 0, 10, 3)
    assert r['base_meses'] == 3.0 and r['ajustada'] == 2.8 and r['confianza'] == 'alta'


def test_vida_util_sin_ritmo_de_uso():
    assert reglas.vida_util_restante(10000, 'horas', 5, 2000, None, 0, 0, 1, 0)['falta_ritmo']


# ---------------------------------------------------------------- Reparar o reemplazar (RF-026)
def test_reparar_si_no_supera_la_mitad():
    r = reglas.reparar_o_reemplazar(1000, 10000, 1000, 2000)
    assert r['ratio_pct'] == pytest.approx(27.3, abs=0.1) and r['recomendacion'] == 'reparar'


def test_reemplazar_si_supera_la_mitad_o_queda_poca_vida():
    assert reglas.reparar_o_reemplazar(4000, 10000, 0, 2000)['recomendacion'] == 'reemplazar'
    assert reglas.reparar_o_reemplazar(100, 10000, 0, 0, rul_max_meses=2)['recomendacion'] == 'reemplazar'


# ---------------------------------------------------------------- Horas en lenguaje natural (RF-014)
def test_extraer_hora():
    ref = datetime(2026, 11, 30, 14, 20)
    assert reglas.extraer_hora('hace ruido desde las 9', ref) == datetime(2026, 11, 30, 9, 0)
    assert reglas.extraer_hora('desde las 3 de la tarde', ref) == datetime(2026, 11, 30, 15, 0).replace(day=29)
    assert reglas.extraer_hora('hace 2 horas que gotea', ref) == datetime(2026, 11, 30, 12, 20)
    assert reglas.extraer_hora('no sé desde cuándo', ref) is None
