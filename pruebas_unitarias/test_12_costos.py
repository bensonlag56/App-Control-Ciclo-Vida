"""Módulo: costos y recomendación de reemplazo (app/services/costos.py)."""
from app.extensions import db
from app.models import Repuesto
from app.services import costos, mantenimiento
from app.test.conftest import crear_activo, hace

from .soporte import caso


def _con_gastos(empresa):
    """Compra 15 000; preventiva 200; correctiva 300 con dos repuestos de 120; correctiva antigua de 900."""
    a = crear_activo(empresa[1])
    r = Repuesto(empresa_id=empresa[0].id, nombre='Correa', stock=10, stock_minimo=0, costo_unitario=120)
    db.session.add(r)
    db.session.flush()
    for tipo, dias, monto, rep in (('preventiva', 30, 200, None), ('correctiva', 60, 300, [(r, 2)]), ('correctiva', 500, 900, None)):
        ot = mantenimiento.crear_orden(a, tipo, hace(days=dias).date(), empresa[1])
        mantenimiento.cerrar(ot, empresa[1], 'x', hace(days=dias), monto, rep)
    db.session.flush()
    return a


@caso('COS-01', 'RF-024', 'costos.totales', 'Suma los gastos del activo por tipo', 'Compra 15 000, preventiva 200, correctivas 300 y 900, repuestos 2 × 120')
def test_cos_01(cp, empresa):
    t = costos.totales(_con_gastos(empresa))
    for k, v in (('compra', 15000), ('mantenimiento', 200), ('reparacion', 1200), ('repuestos', 240), ('total', 16640)):
        cp.igual(k, t[k], v)


@caso('COS-02', 'RF-024', 'costos.detalle', 'No incluye órdenes abiertas', 'Activo con una orden pendiente')
def test_cos_02(cp, empresa):
    a = crear_activo(empresa[1])
    mantenimiento.crear_orden(a, 'preventiva', hace().date(), empresa[1]).costo_mano_obra = 500
    db.session.flush()
    cp.igual('tipos de gasto', [f['tipo'] for f in costos.detalle(a)], ['compra'])


@caso('COS-03', 'RF-026', 'costos.gastado_12_meses', 'Suma solo los últimos 12 meses y excluye la compra', 'Mismos gastos; una correctiva de hace 500 días')
def test_cos_03(cp, empresa):
    cp.igual('gastado (S/)', costos.gastado_12_meses(_con_gastos(empresa)), 740)


@caso('COS-04', 'RF-026', 'costos.recomendacion', 'Compara reparar con reemplazar e incluye la migración', 'Reparación 1 000; equipo 4 000 más 500 de migración; luego equipo 2 900')
def test_cos_04(cp, empresa):
    a = _con_gastos(empresa)
    r = costos.recomendacion(a, 1000, 4000, 500)
    cp.igual('costo de seguir', r['costo_seguir'], 1740)
    cp.igual('porcentaje', r['ratio_pct'], 38.7)
    cp.igual('recomendación', r['recomendacion'], 'reparar')
    cp.igual('con equipo de 2 900', costos.recomendacion(a, 1000, 2900, 500)['recomendacion'], 'reemplazar')


@caso('COS-05', 'RF-003', 'costos.tabla_empresa', 'Lista los gastos solo de la empresa indicada', 'Un activo en A y otro en B')
def test_cos_05(cp, empresa, otra_empresa):
    crear_activo(empresa[1], nombre='De A')
    crear_activo(otra_empresa[1], nombre='De B')
    cp.igual('activos de A', [f['nombre'] for f in costos.tabla_empresa(empresa[0].id)], ['De A'])
