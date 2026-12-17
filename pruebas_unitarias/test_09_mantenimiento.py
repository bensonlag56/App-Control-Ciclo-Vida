"""Módulo: planes preventivos y órdenes de trabajo (app/services/mantenimiento.py)."""
from datetime import date, timedelta

from app.extensions import db
from app.models import MovimientoRepuesto, OrdenTrabajo, Repuesto, ahora
from app.services import fallas, lecturas, mantenimiento
from app.test.conftest import crear_activo, entrar, hace

from .soporte import caso, errores_de

PLAN = {'descripcion': 'Preventivo general', 'disparador': 'fecha', 'frecuencia_dias': '90'}


def _hoy():
    return ahora().date()


def _orden(empresa, a=None, **kw):
    return mantenimiento.crear_orden(a or crear_activo(empresa[1]), 'preventiva', _hoy(), empresa[1], **kw)


def _repuesto(empresa, stock=5, minimo=2):
    r = Repuesto(empresa_id=empresa[0].id, nombre='Correa', stock=stock, stock_minimo=minimo, costo_unitario=120)
    db.session.add(r)
    db.session.flush()
    return r


@caso('MAN-01', 'RF-019', 'mantenimiento.guardar_programa', 'Crea un plan por fecha y calcula la próxima', 'Cada 90 días, sin fecha inicial')
def test_man_01(cp, empresa):
    p = mantenimiento.guardar_programa(crear_activo(empresa[1]), PLAN, empresa[1])
    cp.igual('próxima fecha', p.proxima_fecha, _hoy() + timedelta(days=90))
    cp.igual('anticipación por defecto', p.anticipacion_dias, 7)


@caso('MAN-02', 'RF-019', 'mantenimiento.guardar_programa', 'Rechaza planes incompletos', 'Plan vacío; por fecha sin frecuencia; por uso en un activo medido en meses')
def test_man_02(cp, empresa):
    a = crear_activo(empresa[1], unidad_uso='meses')
    f = mantenimiento.guardar_programa
    cp.igual('vacío', set(errores_de(f, a, {}, empresa[1])), {'descripcion', 'disparador'})
    cp.igual('sin frecuencia', set(errores_de(f, a, {**PLAN, 'frecuencia_dias': ''}, empresa[1])), {'frecuencia_dias'})
    cp.igual('por uso en meses', set(errores_de(f, a, {**PLAN, 'disparador': 'uso', 'umbral_uso': 100}, empresa[1])), {'disparador'})


@caso('MAN-03', 'RF-019', 'mantenimiento.estado_programa', 'Calcula el avance de un plan por uso', 'Umbral de 500 ciclos desde 1 000; lectura actual 1 450')
def test_man_03(cp, empresa):
    a = crear_activo(empresa[1])
    lecturas.registrar(a, empresa[2], {'uso': 1000}, fecha=hace(days=10))
    p = mantenimiento.guardar_programa(a, {'descripcion': 'Engrase', 'disparador': 'uso', 'umbral_uso': 500}, empresa[1])
    lecturas.registrar(a, empresa[2], {'uso': 1450})
    db.session.flush()
    est = mantenimiento.estado_programa(p)
    cp.igual('avance (%)', est['pct'], 90)
    cp.igual('ciclos restantes', est['restante'], 50)


@caso('MAN-04', 'RF-020', 'mantenimiento.crear_orden', 'Numera las órdenes por empresa', 'Dos órdenes en A y una en B')
def test_man_04(cp, empresa, otra_empresa):
    a = crear_activo(empresa[1])
    cp.igual('empresa A', [_orden(empresa, a).codigo, _orden(empresa, a).codigo], ['OT-001', 'OT-002'])
    cp.igual('empresa B', _orden(otra_empresa).codigo, 'OT-001')


@caso('MAN-05', 'RF-020', 'mantenimiento.crear_orden', 'Exige tipo válido y fecha programada', 'Tipo «urgente»; fecha vacía')
def test_man_05(cp, empresa):
    a = crear_activo(empresa[1])
    cp.igual('tipo', list(errores_de(mantenimiento.crear_orden, a, 'urgente', _hoy(), empresa[1])), ['tipo'])
    cp.igual('fecha', list(errores_de(mantenimiento.crear_orden, a, 'preventiva', None, empresa[1])), ['fecha_programada'])


@caso('MAN-06', 'RF-020', 'mantenimiento.iniciar', 'Inicia la orden y pone la falla en atención', 'Orden correctiva pendiente; luego se inicia otra vez')
def test_man_06(cp, empresa):
    f = fallas.reportar(crear_activo(empresa[1]), empresa[2], hace(hours=2), 'no gira', True)
    ot = OrdenTrabajo.query.filter_by(falla_id=f.id).one()
    mantenimiento.iniciar(ot, empresa[1])
    cp.igual('estado de la orden', ot.estado, 'en_proceso')
    cp.igual('estado de la falla', f.estado, 'en_atencion')
    cp.igual('segundo inicio, campos con error', list(errores_de(mantenimiento.iniciar, ot, empresa[1])), ['estado'])


@caso('MAN-07', 'RF-021', 'mantenimiento.cerrar', 'Al cerrar la correctiva cierra la falla y deja operativo el activo', 'Falla con equipo detenido')
def test_man_07(cp, empresa):
    a = crear_activo(empresa[1])
    f = fallas.reportar(a, empresa[2], hace(hours=2), 'no gira', True)
    ot = OrdenTrabajo.query.filter_by(falla_id=f.id).one()
    mantenimiento.cerrar(ot, empresa[1], 'Cambio de correa', costo_mano_obra=150)
    cp.igual('orden', ot.estado, 'cerrada')
    cp.igual('falla', f.estado, 'cerrada')
    cp.igual('activo', a.estado, 'operativo')
    cp.igual('fin de la parada registrado', f.parada_fin == ot.fecha_cierre, True)


@caso('MAN-08', 'RF-021', 'mantenimiento.cerrar', 'Reprograma el plan desde la fecha de cierre', 'Plan de 90 días y cierre hoy')
def test_man_08(cp, empresa):
    a = crear_activo(empresa[1])
    p = mantenimiento.guardar_programa(a, {**PLAN, 'proxima_fecha': (_hoy() - timedelta(days=5)).isoformat()}, empresa[1])
    db.session.flush()
    mantenimiento.cerrar(_orden(empresa, a, programa=p), empresa[1], 'Limpieza general')
    cp.igual('próxima fecha', p.proxima_fecha, _hoy() + timedelta(days=90))


@caso('MAN-09', 'RF-021', 'mantenimiento.cerrar', 'Exige describir el trabajo e impide cerrar dos veces', 'Trabajo vacío; segundo cierre')
def test_man_09(cp, empresa):
    ot = _orden(empresa)
    cp.igual('sin trabajo', list(errores_de(mantenimiento.cerrar, ot, empresa[1], ' ')), ['trabajo_realizado'])
    mantenimiento.cerrar(ot, empresa[1], 'Listo')
    cp.igual('segundo cierre', list(errores_de(mantenimiento.cerrar, ot, empresa[1], 'Otra vez')), ['estado'])
    cp.igual('cancelar una cerrada', list(errores_de(mantenimiento.cancelar, ot, empresa[1])), ['estado'])


@caso('MAN-10', 'RF-027', 'mantenimiento.cerrar', 'Descuenta los repuestos usados y controla el stock', 'Stock 5: pedir 6 y luego usar 2')
def test_man_10(cp, empresa):
    r, ot = _repuesto(empresa), _orden(empresa)
    cp.contiene('pedir 6', errores_de(mantenimiento.cerrar, ot, empresa[1], 'x', repuestos=[(r, 6)]).get('repuestos', ''), 'No hay stock suficiente')
    mantenimiento.cerrar(ot, empresa[1], 'Cambio', repuestos=[(r, 2)])
    db.session.flush()
    cp.igual('stock', r.stock, 3)
    cp.igual('salidas registradas', MovimientoRepuesto.query.filter_by(tipo='salida').count(), 1)


@caso('MAN-11', 'RF-027', 'mantenimiento.cerrar', 'No deja stock negativo si el repuesto se elige dos veces', 'Stock 5: el mismo repuesto en dos filas de 3',
      si_falla='El stock se compara fila por fila y no por la suma. Se descuentan 6 de 5 y el stock queda en -1.')
def test_man_11(cp, empresa):
    r, ot = _repuesto(empresa), _orden(empresa)
    cp.igual('campos con error', list(errores_de(mantenimiento.cerrar, ot, empresa[1], 'Cambio', repuestos=[(r, 3), (r, 3)])), ['repuestos'])
    cp.igual('stock', r.stock, 5)


@caso('MAN-12', 'RNF-08', 'mantenimiento.cerrar (ruta)', 'El operario cierra solo las órdenes que tiene asignadas', 'Orden sin asignar y luego asignada')
def test_man_12(cp, cliente, empresa):
    ot = _orden(empresa)
    db.session.commit()
    entrar(cliente, 'operario')
    cp.igual('sin asignar (HTTP)', cliente.post(f'/mantenimiento/ordenes/{ot.id}/cerrar', data={'trabajo_realizado': 'x'}).status_code, 403)
    ot.usuario_asignado = empresa[2].id
    db.session.commit()
    cliente.post(f'/mantenimiento/ordenes/{ot.id}/cerrar', data={'trabajo_realizado': 'Listo', 'costo_mano_obra': '500'})
    db.session.refresh(ot)
    cp.igual('estado', ot.estado, 'cerrada')
    cp.igual('monto enviado por el operario', ot.costo_mano_obra, 0)


@caso('MAN-13', 'RF-021', 'mantenimiento.cerrar (ruta)', 'Rechaza una fecha de cierre futura', 'Fecha de cierre de mañana')
def test_man_13(cp, cliente, empresa):
    ot = _orden(empresa)
    db.session.commit()
    entrar(cliente, 'propietario')
    cliente.post(f'/mantenimiento/ordenes/{ot.id}/cerrar', data={'trabajo_realizado': 'x', 'fecha_cierre': (_hoy() + timedelta(days=1)).isoformat()})
    db.session.refresh(ot)
    cp.igual('estado', ot.estado, 'pendiente')


@caso('MAN-14', 'RF-019', 'mantenimiento.calendario', 'Muestra órdenes y planes del mes sin las canceladas',
      'Febrero de 2028: una orden, una cancelada y un plan')
def test_man_14(cp, empresa):
    a = crear_activo(empresa[1])
    mantenimiento.crear_orden(a, 'preventiva', date(2028, 2, 10), empresa[1])
    mantenimiento.cancelar(mantenimiento.crear_orden(a, 'preventiva', date(2028, 2, 11), empresa[1]), empresa[1])
    mantenimiento.guardar_programa(a, {**PLAN, 'proxima_fecha': '2028-02-29'}, empresa[1])
    db.session.flush()
    _, eventos = mantenimiento.calendario(empresa[0].id, 2028, 2)
    cp.igual('días con eventos', sorted(eventos), [date(2028, 2, 10), date(2028, 2, 29)])
    cp.igual('tipo del 29', eventos[date(2028, 2, 29)][0]['tipo'], 'plan')
