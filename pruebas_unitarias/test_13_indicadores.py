"""Módulo: indicadores TD, TE y TC, panel y reportes (app/services/indicadores.py, app/services/reportes.py)."""
from datetime import date, datetime, timedelta
from io import BytesIO

from openpyxl import load_workbook
from pypdf import PdfReader

from app.extensions import db
from app.models import ConteoFisico, Falla, ahora
from app.services import indicadores, mantenimiento, reportes
from app.test.conftest import crear_activo, entrar

from .soporte import caso

ENE, MAR = date(2026, 1, 1), date(2026, 3, 31)


def _falla(a, u, det, horas, **kw):
    f = Falla(activo_id=a.id, reportado_por=u.id, inicio_estimado=det - timedelta(hours=horas), detectada_en=det,
              sintomas='x', prioridad='media', estado='cerrada', **kw)
    db.session.add(f)
    db.session.flush()
    return f


def _preventiva(a, u, prog, atraso=None):
    ot = mantenimiento.crear_orden(a, 'preventiva', prog, u)
    if atraso is not None:
        ot.estado, ot.fecha_cierre = 'cerrada', datetime.combine(prog + timedelta(days=atraso), datetime.min.time())
    db.session.flush()


def _conteo(empresa, cuando, contados, registrados):
    db.session.add(ConteoFisico(empresa_id=empresa[0].id, usuario_id=empresa[2].id, ubicacion='Local principal', cerrado_en=cuando,
                                contados=contados, registrados=registrados, ira=contados / registrados * 100))
    db.session.flush()


def _datos(empresa):
    """Enero: TD de 2 y 6 h. Marzo: TD de 1 h. TC: 2 de 4 a tiempo. Conteos: 80 y 100 %."""
    a = crear_activo(empresa[1])
    for cuando, horas in ((datetime(2026, 1, 10, 12), 2), (datetime(2026, 1, 20, 12), 6), (datetime(2026, 3, 5, 12), 1)):
        _falla(a, empresa[2], cuando, horas)
    for prog, atraso in ((date(2026, 1, 5), 0), (date(2026, 1, 15), 2), (date(2026, 2, 3), 5), (date(2026, 3, 9), None)):
        _preventiva(a, empresa[1], prog, atraso)
    _conteo(empresa, datetime(2026, 1, 31, 18), 8, 10)
    _conteo(empresa, datetime(2026, 2, 28, 18), 10, 10)
    return a


@caso('IND-01', 'RF-032', 'indicadores.rango', 'Calcula el rango de fechas del periodo', 'Periodos «mes» y personalizado')
def test_ind_01(cp, app):
    hoy = ahora().date()
    cp.igual('mes', indicadores.rango('mes'), (hoy.replace(day=1), hoy))
    cp.igual('personalizado', indicadores.rango('personalizado', ENE, MAR), (ENE, MAR))


@caso('IND-02', 'TD', 'indicadores.mttd_por_mes', 'Calcula el MTTD del periodo y de cada mes', 'TD de 2 y 6 h en enero y de 1 h en marzo')
def test_ind_02(cp, empresa):
    _datos(empresa)
    cp.igual('MTTD del trimestre (h)', indicadores.mttd_horas(indicadores.fallas_periodo(empresa[0].id, ENE, MAR)), 3.0)
    cp.igual('por mes', [m['valor'] for m in indicadores.mttd_por_mes(empresa[0].id, ENE, MAR)], [4.0, None, 1.0])


@caso('IND-03', 'TE', 'indicadores.ira_periodo', 'Calcula el IRA del último conteo y el promedio', 'Conteos de 8/10 y 10/10')
def test_ind_03(cp, empresa):
    _datos(empresa)
    r = indicadores.ira_periodo(empresa[0].id, ENE, MAR)
    cp.igual('último (%)', r['ultimo'].ira, 100)
    cp.igual('promedio (%)', r['promedio'], 90)


@caso('IND-04', 'TC', 'indicadores.tc', 'Calcula el cumplimiento con la tolerancia de la empresa', 'Cuatro preventivas: atrasos de 0, 2 y 5 días y una sin ejecutar; tolerancia de 2 y de 0')
def test_ind_04(cp, empresa):
    _datos(empresa)
    cp.igual('TC con tolerancia 2 (%)', indicadores.tc(empresa[0], ENE, MAR)['tc'], 50)
    empresa[0].configuracion = {**empresa[0].configuracion, 'tolerancia_cumplimiento_dias': 0}
    cp.igual('TC con tolerancia 0 (%)', indicadores.tc(empresa[0], ENE, MAR)['tc'], 25)


@caso('IND-05', 'TC', 'indicadores.tc', 'No cuenta los preventivos que aún no llegan a su fecha', 'Uno de ayer cerrado a tiempo y uno dentro de 10 días')
def test_ind_05(cp, empresa):
    a, hoy = crear_activo(empresa[1]), ahora().date()
    _preventiva(a, empresa[1], hoy - timedelta(days=1), 0)
    _preventiva(a, empresa[1], hoy + timedelta(days=10))
    r = indicadores.tc(empresa[0], hoy - timedelta(days=5), hoy + timedelta(days=30))
    cp.igual('programadas', r['programadas'], 1)
    cp.igual('TC (%)', r['tc'], 100)


@caso('IND-06', 'RF-032', 'indicadores.perdidas', 'Estima las pérdidas solo de los equipos detenidos', 'Parada de 5 h a S/ 80 por hora y una falla sin parada')
def test_ind_06(cp, empresa):
    a, d = crear_activo(empresa[1], costo_hora_parada=80), datetime(2026, 1, 10, 12)
    fs = [_falla(a, empresa[2], d, 2, equipo_detenido=True, parada_fin=d + timedelta(hours=3)), _falla(a, empresa[2], d, 2)]
    cp.igual('pérdidas (S/)', indicadores.perdidas(fs), 400)


@caso('IND-07', 'RF-003', 'indicadores.panel', 'El panel no mezcla datos de otra empresa', 'Datos en A; panel de A y de B')
def test_ind_07(cp, empresa, otra_empresa):
    _datos(empresa)
    cp.igual('fallas de A', indicadores.panel(empresa[0], ENE, MAR)['n_fallas'], 3)
    b = indicadores.panel(otra_empresa[0], ENE, MAR)
    cp.igual('fallas de B', b['n_fallas'], 0)
    cp.igual('TC de B', b['tc']['tc'], None)


@caso('IND-08', 'RF-033', 'reportes.fichas_excel', 'Exporta las fichas de observación a Excel', 'Trimestre con datos conocidos')
def test_ind_08(cp, empresa):
    _datos(empresa)
    wb = load_workbook(BytesIO(reportes.fichas_excel(empresa[0], ENE, MAR)))
    cp.igual('hojas', wb.sheetnames, ['TD - MTTD', 'TE - IRA', 'TC - Cumplimiento', 'TC - Órdenes'])
    for hoja, esperado in (('TD - MTTD', 3), ('TE - IRA', 90), ('TC - Cumplimiento', 50)):
        cp.igual(f'total de {hoja}', list(wb[hoja].values)[-1][4], esperado)


@caso('IND-09', 'RF-033', 'reportes.fichas_pdf', 'Exporta las fichas de observación a PDF', 'Trimestre con datos conocidos')
def test_ind_09(cp, empresa):
    _datos(empresa)
    texto = ' '.join(p.extract_text() for p in PdfReader(BytesIO(reportes.fichas_pdf(empresa[0], ENE, MAR))).pages)
    for t in ('MTTD del periodo: 3 h', 'IRA promedio: 90.00 %', 'TC del periodo: 50.00 %'):
        cp.contiene('PDF', texto, t)


@caso('IND-10', 'RF-033', 'panel.descargar', 'Descarga los reportes solo para el propietario', 'Panel, gastos y fichas en PDF y Excel; luego el operario')
def test_ind_10(cp, app, empresa):
    crear_activo(empresa[1])
    p, op = entrar(app.test_client(), 'propietario'), entrar(app.test_client(), 'operario')
    for n in ('panel', 'gastos', 'fichas'):
        cp.igual(f'{n}.pdf', p.get(f'/reportes/{n}.pdf').data[:4].decode(), '%PDF')
        cp.igual(f'{n}.xlsx', p.get(f'/reportes/{n}.xlsx').data[:2].decode(), 'PK')
    cp.igual('operario (HTTP)', op.get('/reportes/panel.pdf').status_code, 403)
