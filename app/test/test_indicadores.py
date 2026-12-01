"""Indicadores con datos controlados (RF-016, RF-012, TC, RF-032) y reportes (RF-033)."""
from datetime import datetime, timedelta
from io import BytesIO

import pytest
from openpyxl import load_workbook

from app.extensions import db
from app.models import Falla, OrdenTrabajo, ahora
from app.services import conteo, indicadores, mantenimiento, reportes

from .conftest import crear_activo, entrar


def _falla(a, usuario, det, horas):
    f = Falla(activo_id=a.id, reportado_por=usuario.id, inicio_estimado=det - timedelta(hours=horas), detectada_en=det,
              sintomas='x', prioridad='media', estado='cerrada')
    db.session.add(f)
    return f


def _preventiva(a, usuario, prog, cierre_dias=None):
    ot = mantenimiento.crear_orden(a, 'preventiva', prog, usuario)
    if cierre_dias is not None:
        ot.estado = 'cerrada'
        ot.fecha_cierre = datetime.combine(prog + timedelta(days=cierre_dias), datetime.min.time()).replace(hour=10)
    return ot


def test_panel_con_datos_resueltos_a_mano(app, empresa):
    e, prop, op = empresa
    a = crear_activo(prop)
    hoy = ahora().date()
    inicio_mes = hoy.replace(day=1)
    base = datetime.combine(inicio_mes, datetime.min.time()) + timedelta(hours=12)
    _falla(a, op, base, 2)
    _falla(a, op, base + timedelta(hours=1), 6)
    _falla(a, op, base - timedelta(days=40), 50)  # fuera del mes
    _preventiva(a, prop, inicio_mes, 0)    # a tiempo
    _preventiva(a, prop, inicio_mes, 5)    # tarde (tolerancia 2)
    _preventiva(a, prop, hoy + timedelta(days=10))  # futura: no cuenta aún
    db.session.commit()
    d = indicadores.panel(e, inicio_mes, hoy)
    assert d['n_fallas'] == 2 and d['mttd'] == pytest.approx(4.0)  # (2 + 6) / 2
    assert d['tc']['programadas'] == 2 and d['tc']['a_tiempo'] == 1 and d['tc']['tc'] == 50.0


def test_ira_del_periodo(app, empresa):
    e, prop, op = empresa
    a1, a2 = crear_activo(prop), crear_activo(prop, nombre='Secadora 2')
    c = conteo.iniciar(e.id, op, 'Local principal')
    conteo.marcar(c, a1.codigo)
    conteo.cerrar(c, op)
    db.session.commit()
    r = indicadores.ira_periodo(e.id, ahora().date() - timedelta(days=1), ahora().date())
    assert float(r['ultimo'].ira) == 50.0 and r['serie'][0]['valor'] == 50.0
    _ = a2


def test_reportes_pdf_y_excel(cliente, empresa):
    e, prop, op = empresa
    a = crear_activo(prop)
    _falla(a, op, ahora() - timedelta(hours=1), 3)
    _preventiva(a, prop, ahora().date() - timedelta(days=2), 0)
    db.session.commit()
    entrar(cliente, 'propietario')
    for nombre in ('panel', 'gastos', 'fichas'):
        pdf = cliente.get(f'/reportes/{nombre}.pdf?periodo=mes')
        assert pdf.status_code == 200 and pdf.data[:4] == b'%PDF'
        x = cliente.get(f'/reportes/{nombre}.xlsx?periodo=mes')
        assert x.status_code == 200 and x.data[:2] == b'PK'
    wb = load_workbook(BytesIO(cliente.get('/reportes/fichas.xlsx?periodo=mes').data))
    assert wb.sheetnames[:3] == ['TD - MTTD', 'TE - IRA', 'TC - Cumplimiento']
    assert [c.value for c in wb['TD - MTTD'][1]][:5] == ['Ítem', 'Fecha', 'Hora de detección (HD)',
                                                          'Hora de inicio del incidente (HI)', 'Tiempo de detección (h)']
    assert wb['TD - MTTD'].cell(row=2, column=5).value == 3.0


def test_ficha_tc_por_semana(app, empresa):
    e, prop, _ = empresa
    a = crear_activo(prop)
    lunes = ahora().date() - timedelta(days=ahora().date().weekday() + 7)
    _preventiva(a, prop, lunes, 0)
    _preventiva(a, prop, lunes + timedelta(days=1), 4)
    db.session.commit()
    enc, filas, tc, detalle = reportes.ficha_tc(e, lunes, lunes + timedelta(days=6))
    assert filas[0][2:] == (1, 2, 50.0) and len(detalle) == 2
    _ = OrdenTrabajo
