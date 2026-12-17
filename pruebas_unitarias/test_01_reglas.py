"""Módulo: reglas de negocio (app/services/reglas.py)."""
from datetime import date, datetime, timedelta

from app.services import reglas

from .soporte import caso

CRITERIOS = [{'id': 'imp', 'nombre': 'Impacto', 'peso': 40}, {'id': 'seg', 'nombre': 'Seguridad', 'peso': 20},
             {'id': 'cos', 'nombre': 'Costo', 'peso': 20}, {'id': 'rep', 'nombre': 'Reemplazo', 'peso': 20}]
REF = datetime(2026, 11, 30, 14, 20)


@caso('REG-01', 'RF-010', 'reglas.criticidad', 'Calcula la criticidad como promedio ponderado',
      'Puntajes 4, 2, 3 y 5; pesos 40, 20, 20 y 20 %')
def test_reg_01(cp):
    r = reglas.criticidad({'imp': 4, 'seg': 2, 'cos': 3, 'rep': 5}, CRITERIOS)
    cp.igual('puntaje', r['puntaje'], 3.6)  # (160 + 40 + 60 + 100) / 100
    cp.igual('nivel', r['nivel'], 'media')


@caso('REG-02', 'RF-010', 'reglas.nivel_criticidad', 'Respeta los límites entre niveles de criticidad',
      'Puntajes 3.80, 3.79, 2.60 y 2.59')
def test_reg_02(cp):
    for p, n in ((3.80, 'alta'), (3.79, 'media'), (2.60, 'media'), (2.59, 'baja')):
        cp.igual(f'{p:.2f}', reglas.nivel_criticidad(p), n)


@caso('REG-03', 'RF-010', 'reglas.criticidad', 'Limita los puntajes al rango de 1 a 5',
      'Puntajes 9 y -2; los otros dos sin dato')
def test_reg_03(cp):
    r = reglas.criticidad({'imp': 9, 'seg': -2}, CRITERIOS)
    cp.igual('puntajes usados', [d['puntaje'] for d in r['detalle']], [5, 1, 1, 1])


@caso('REG-04', 'RF-010', 'reglas.validar_pesos', 'Exige que los pesos de los criterios sumen 100 %',
      'Pesos que suman 100 y pesos que suman 80')
def test_reg_04(cp):
    cp.igual('suman 100', reglas.validar_pesos(CRITERIOS), True)
    cp.igual('suman 80', reglas.validar_pesos(CRITERIOS[:3]), False)


@caso('REG-05', 'RF-015', 'reglas.prioridad_falla', 'Asigna la prioridad según criticidad, parada y síntoma',
      'Alta + detenido; media + detenido + humo; alta sin parada; media sin parada')
def test_reg_05(cp):
    cp.igual('alta y detenido', reglas.prioridad_falla('alta', 'hace ruido', True)[0], 'alta')
    cp.igual('media, detenido y humo', reglas.prioridad_falla('media', 'sale humo', True)[0], 'alta')
    cp.igual('alta sin parada', reglas.prioridad_falla('alta', 'hace ruido', False)[0], 'media')
    cp.igual('media sin parada', reglas.prioridad_falla('media', 'gotea', False)[0], 'baja')


@caso('REG-06', 'RF-015', 'reglas.prioridad_falla', 'No trata como grave una palabra que solo contiene un síntoma',
      'Criticidad media, sin parada, síntoma «El agua sale de otro color»',
      si_falla='La regla busca «olor» dentro de cualquier palabra y lo encuentra en «color». Sube la prioridad sin motivo.')
def test_reg_06(cp):
    nivel, motivo = reglas.prioridad_falla('media', 'El agua sale de otro color', False)
    cp.igual('prioridad', nivel, 'baja')
    cp.igual('motivo', motivo, 'Activo de criticidad media.')


@caso('REG-07', 'RF-016', 'reglas.tiempo_deteccion_horas', 'Calcula el tiempo de detección en horas, nunca negativo',
      'Inicio 09:00 y detección 12:30; luego las horas invertidas')
def test_reg_07(cp):
    a, b = datetime(2026, 11, 2, 9), datetime(2026, 11, 2, 12, 30)
    cp.igual('TD (h)', reglas.tiempo_deteccion_horas(a, b), 3.5)
    cp.igual('TD invertido (h)', reglas.tiempo_deteccion_horas(b, a), 0.0)


@caso('REG-08', 'RF-016', 'reglas.mttd', 'Calcula el MTTD como promedio de los tiempos de detección',
      'Tres fallas con TD de 1.5, 2.5 y 5 h; luego ninguna falla')
def test_reg_08(cp):
    pares = [(REF, REF + timedelta(hours=h)) for h in (1.5, 2.5, 5)]
    cp.igual('MTTD (h)', reglas.mttd(pares), 3.0)
    cp.igual('MTTD sin fallas', reglas.mttd([]), None)


@caso('REG-09', 'RF-012', 'reglas.ira', 'Calcula la exactitud del registro (IRA)',
      '18 contados de 20 registrados; luego 0 registrados')
def test_reg_09(cp):
    cp.igual('IRA (%)', reglas.ira(18, 20), 90.0)
    cp.igual('IRA sin registrados', reglas.ira(0, 0), None)


@caso('REG-10', 'TC', 'reglas.tasa_cumplimiento', 'Calcula la tasa de cumplimiento del preventivo',
      'Cinco preventivas de noviembre (una cancelada) y una correctiva; tolerancia de 2 días')
def test_reg_10(cp):
    def ot(tipo, estado, dia, cierre=None):
        return {'tipo': tipo, 'estado': estado, 'fecha_programada': date(2026, 11, dia),
                'fecha_cierre': datetime(2026, 11, cierre, 10) if cierre else None}
    ordenes = [ot('preventiva', 'cerrada', 3, 3), ot('preventiva', 'cerrada', 5, 7), ot('preventiva', 'cerrada', 8, 12),
               ot('preventiva', 'pendiente', 10), ot('preventiva', 'cancelada', 11), ot('correctiva', 'cerrada', 4, 4)]
    r = reglas.tasa_cumplimiento(ordenes, date(2026, 11, 1), date(2026, 11, 30), 2)
    cp.igual('programadas', r['programadas'], 4)
    cp.igual('a tiempo', r['a_tiempo'], 2)
    cp.igual('TC (%)', r['tc'], 50.0)


@caso('REG-11', 'RF-017', 'reglas.detectar_anomalia', 'Distingue una lectura normal de una fuera de lo habitual',
      'Ocho días con 40 ciclos diarios; luego un día con 41 y otro con 120')
def test_reg_11(cp):
    h = [{'fecha': REF + timedelta(days=i), 'uso': 1000 + 40 * i, 'consumo': None} for i in range(8)]
    def nueva(uso):
        return {'fecha': REF + timedelta(days=8), 'uso': 1280 + uso, 'observacion': ''}
    cp.igual('motivos con 41 ciclos', len(reglas.detectar_anomalia(h, nueva(41))), 0)
    cp.igual('motivos con 120 ciclos', len(reglas.detectar_anomalia(h, nueva(120))), 1)


@caso('REG-12', 'RF-023', 'reglas.vida_util_restante', 'Estima la vida útil restante por antigüedad y por uso',
      '36 meses con 24 usados; 10 000 ciclos con 7 000 usados a 1 000 por mes; horas sin ritmo de uso')
def test_reg_12(cp):
    cp.igual('meses por antigüedad', reglas.vida_util_restante(36, 'meses', 24, None, None, 0, 0, 0, 0)['base_meses'], 12.0)
    cp.igual('meses por uso', reglas.vida_util_restante(10000, 'ciclos', 30, 7000, 1000, 0, 0, 10, 3)['base_meses'], 3.0)
    cp.igual('falta ritmo', reglas.vida_util_restante(10000, 'horas', 5, 2000, None, 0, 0, 1, 0).get('falta_ritmo'), True)


@caso('REG-13', 'RF-026', 'reglas.reparar_o_reemplazar', 'Recomienda reparar o reemplazar según costo y vida restante',
      'Seguir S/ 3 000 de 11 000; seguir S/ 6 000 de 10 000; costo bajo con 2 meses de vida')
def test_reg_13(cp):
    cp.igual('27 % del reemplazo', reglas.reparar_o_reemplazar(1000, 10000, 1000, 2000)['recomendacion'], 'reparar')
    cp.igual('60 % del reemplazo', reglas.reparar_o_reemplazar(4000, 10000, 0, 2000)['recomendacion'], 'reemplazar')
    cp.igual('2 meses de vida', reglas.reparar_o_reemplazar(100, 10000, 0, 0, 2)['recomendacion'], 'reemplazar')


@caso('REG-14', 'RF-014', 'reglas.extraer_hora', 'Interpreta la hora de inicio escrita en lenguaje natural',
      'Referencia 30/11/2026 14:20: «desde las 9», «hace 2 horas», «desde las 3 de la tarde»')
def test_reg_14(cp):
    cp.igual('desde las 9', reglas.extraer_hora('desde las 9', REF), datetime(2026, 11, 30, 9))
    cp.igual('hace 2 horas', reglas.extraer_hora('hace 2 horas', REF), datetime(2026, 11, 30, 12, 20))
    cp.igual('desde las 3 de la tarde', reglas.extraer_hora('desde las 3 de la tarde', REF), datetime(2026, 11, 29, 15))


@caso('REG-15', 'RF-014', 'reglas.extraer_hora', 'Interpreta «las 12 de la noche» como medianoche',
      'Referencia 30/11/2026 14:20: «desde las 12 de la noche»',
      si_falla='La función devuelve las 12:00 del mediodía. El tiempo de detección queda 12 horas más corto y altera el MTTD.')
def test_reg_15(cp):
    cp.igual('hora de inicio', reglas.extraer_hora('desde las 12 de la noche', REF), datetime(2026, 11, 30, 0, 0))
