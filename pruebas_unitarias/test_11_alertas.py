"""Módulo: centro de alertas (app/services/alertas.py)."""
from datetime import timedelta

from app.extensions import db
from app.models import Alerta, OrdenTrabajo, ProgramaMantenimiento, Propuesta, Repuesto, Vencimiento, ahora
from app.services import alertas
from app.test.conftest import crear_activo, hace

from .soporte import caso


def _crear(empresa, **kw):
    a = alertas.crear(**{'empresa_id': empresa[0].id, 'tipo': 'stock', 'titulo': 'Stock bajo', **kw})
    db.session.flush()
    return a


@caso('ALE-01', 'RF-031', 'alertas.crear', 'No repite una alerta abierta con la misma clave', 'Dos alertas con clave «k1»; otra después de atender la primera')
def test_ale_01(cp, empresa):
    a = _crear(empresa, clave='k1')
    _crear(empresa, clave='k1')
    cp.igual('alertas', Alerta.query.count(), 1)
    alertas.atender(a, empresa[1])
    _crear(empresa, clave='k1')
    cp.igual('alertas tras atender la primera', Alerta.query.count(), 2)


@caso('ALE-02', 'RF-031', 'alertas.marcar_leida', 'Controla la lectura por cada usuario', 'El propietario la marca dos veces como leída')
def test_ale_02(cp, empresa):
    _, p, op = empresa
    a = _crear(empresa)
    alertas.marcar_leida(a, p)
    alertas.marcar_leida(a, p)
    db.session.flush()
    cp.igual('lectores registrados', len(a.leida_por), 1)
    cp.igual('sin leer del propietario', len(alertas.no_leidas(p)), 0)
    cp.igual('sin leer del operario', len(alertas.no_leidas(op)), 1)


@caso('ALE-03', 'RF-031', 'alertas.atender', 'Registra quién atendió la alerta', 'Atención por el operario')
def test_ale_03(cp, empresa):
    a = _crear(empresa)
    alertas.atender(a, empresa[2])
    cp.igual('atendida', a.atendida, True)
    cp.igual('atendida por el operario', a.atendida_por == empresa[2].id, True)
    cp.igual('con fecha', a.atendida_en is not None, True)


@caso('ALE-04', 'RF-019', 'alertas.refrescar', 'Avisa el mantenimiento próximo y propone la orden sin crearla', 'Plan que vence en 3 días; dos revisiones seguidas')
def test_ale_04(cp, empresa):
    e, p, _ = empresa
    db.session.add(ProgramaMantenimiento(activo_id=crear_activo(p).id, descripcion='Preventivo', disparador='fecha', frecuencia_dias=90,
                                         proxima_fecha=ahora().date() + timedelta(days=3)))
    db.session.flush()
    alertas.refrescar(e)
    alertas.refrescar(e)
    cp.igual('alertas', Alerta.query.filter_by(tipo='mantenimiento').count(), 1)
    cp.igual('propuestas', Propuesta.query.filter_by(tipo='crear_orden').count(), 1)
    cp.igual('órdenes creadas', OrdenTrabajo.query.count(), 0)


@caso('ALE-05', 'RF-025', 'alertas.refrescar', 'Avisa los vencimientos según su cercanía', 'Vence en 10 días, venció hace 2 y vence en 200; anticipación de 30 días')
def test_ale_05(cp, empresa):
    a = crear_activo(empresa[1])
    for d in (10, -2, 200):
        db.session.add(Vencimiento(activo_id=a.id, tipo='garantia', descripcion=f'D{d}', fecha_vencimiento=ahora().date() + timedelta(days=d)))
    db.session.flush()
    alertas.refrescar(empresa[0])
    r = {x.detalle.split(':')[0]: x.prioridad for x in Alerta.query.filter_by(tipo='vencimiento')}
    cp.igual('en 10 días', r.get('D10'), 'media')
    cp.igual('vencido', r.get('D-2'), 'alta')
    cp.igual('en 200 días', r.get('D200'), None)


@caso('ALE-06', 'RF-027', 'alertas.refrescar', 'Avisa el stock bajo y retira el aviso al reponerlo', 'Stock 1 con mínimo 3; luego stock 5')
def test_ale_06(cp, empresa):
    r = Repuesto(empresa_id=empresa[0].id, nombre='Correa', stock=1, stock_minimo=3)
    db.session.add(r)
    db.session.flush()
    alertas.refrescar(empresa[0])
    cp.igual('abiertas con stock 1', Alerta.query.filter_by(tipo='stock', atendida=False).count(), 1)
    r.stock = 5
    alertas.refrescar(empresa[0])
    db.session.flush()
    cp.igual('abiertas con stock 5', Alerta.query.filter_by(tipo='stock', atendida=False).count(), 0)


@caso('ALE-07', 'RN12', 'alertas.escalar', 'Escala solo las alertas altas sin atender que superan el plazo', 'Alta de hace 5 h, alta de hace 1 h y media de hace 5 h; plazo de 4 h')
def test_ale_07(cp, empresa):
    casos = {n: _crear(empresa, clave=n, prioridad=p) for n, p in (('alta 5 h', 'alta'), ('alta 1 h', 'alta'), ('media 5 h', 'media'))}
    for n, a in casos.items():
        a.creada_en = hace(hours=5 if '5' in n else 1)
        alertas.marcar_leida(a, empresa[1])
    db.session.flush()
    alertas.escalar(empresa[0])
    for n, esperado in (('alta 5 h', True), ('alta 1 h', False), ('media 5 h', False)):
        cp.igual(n, casos[n].escalada, esperado)
    cp.igual('la escalada vuelve a no leída', casos['alta 5 h'].leida_por, [])


@caso('ALE-08', 'RF-031', 'alertas.filtrar', 'Filtra por estado y por empresa', 'Dos abiertas y una atendida en A; una abierta en B')
def test_ale_08(cp, empresa, otra_empresa):
    for k in ('a', 'b', 'c'):
        ultima = _crear(empresa, clave=k)
    alertas.atender(ultima, empresa[1])
    _crear(otra_empresa, clave='z')
    cp.igual('abiertas de A', alertas.filtrar(empresa[0].id, 'abiertas').count(), 2)
    cp.igual('atendidas de A', alertas.filtrar(empresa[0].id, 'atendidas').count(), 1)
    cp.igual('abiertas de B', alertas.filtrar(otra_empresa[0].id, 'abiertas').count(), 1)
