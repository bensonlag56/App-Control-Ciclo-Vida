"""Módulo: técnicos, repuestos y vencimientos (app/routes/recursos.py)."""
from datetime import timedelta

from app.extensions import db
from app.models import MovimientoRepuesto, Repuesto, Tecnico, Vencimiento, ahora
from app.services import alertas
from app.test.conftest import crear_activo, entrar

from .soporte import caso


def _repuesto(empresa, **kw):
    r = Repuesto(**{'empresa_id': empresa[0].id, 'nombre': 'Correa', 'stock': 1, 'stock_minimo': 3, 'costo_unitario': 10, **kw})
    db.session.add(r)
    db.session.commit()
    return r


def _vencimiento(empresa, dias=10):
    v = Vencimiento(activo_id=crear_activo(empresa[1]).id, tipo='garantia', descripcion='Garantía', fecha_vencimiento=ahora().date() + timedelta(days=dias))
    db.session.add(v)
    db.session.commit()
    return v


@caso('REC-01', 'RF-022', 'recursos.tecnico_form', 'Registra un técnico y exige su nombre', 'Técnico «Juan Pérez» interno; técnico sin nombre')
def test_rec_01(cp, cliente, empresa):
    entrar(cliente, 'propietario')
    cliente.post('/tecnicos/nuevo', data={'nombre': 'Juan Pérez', 'especialidad': 'Frío', 'tipo': 'interno'})
    r = cliente.post('/tecnicos/nuevo', data={'nombre': ' '})
    cp.contiene('sin nombre', r.get_data(as_text=True), 'El nombre es obligatorio.')
    cp.igual('técnicos', [f'{t.nombre} ({t.tipo})' for t in Tecnico.query.all()], ['Juan Pérez (interno)'])


@caso('REC-02', 'RF-027', 'recursos.repuesto_form', 'Registra un repuesto con su stock inicial', 'Correa, stock 4, mínimo 2, S/ 120')
def test_rec_02(cp, cliente, empresa):
    entrar(cliente, 'propietario')
    cliente.post('/repuestos/nuevo', data={'nombre': 'Correa', 'stock_inicial': '4', 'stock_minimo': '2', 'costo_unitario': '120'})
    r = Repuesto.query.first()
    cp.igual('stock', r and r.stock, 4)
    cp.igual('entradas registradas', MovimientoRepuesto.query.filter_by(tipo='entrada').count(), 1)


@caso('REC-03', 'RF-027', 'recursos.repuesto_form', 'Rechaza un repuesto sin nombre o con mínimo negativo', 'Nombre vacío y mínimo -1')
def test_rec_03(cp, cliente, empresa):
    entrar(cliente, 'propietario')
    html = cliente.post('/repuestos/nuevo', data={'nombre': '', 'stock_minimo': '-1'}).get_data(as_text=True)
    cp.contiene('nombre', html, 'El nombre es obligatorio.')
    cp.contiene('mínimo', html, 'Ingresa un número válido.')
    cp.igual('repuestos', Repuesto.query.count(), 0)


@caso('REC-04', 'RF-027', 'recursos.repuesto_ingreso', 'Suma el ingreso y atiende la alerta de stock', 'Stock 1, mínimo 3, ingreso de 5 con alerta abierta')
def test_rec_04(cp, cliente, empresa):
    r = _repuesto(empresa)
    al = alertas.crear(empresa[0].id, 'stock', 'Stock bajo', ref_tipo='repuesto', ref_id=r.id)
    db.session.commit()
    entrar(cliente, 'propietario').post(f'/repuestos/{r.id}/ingreso', data={'cantidad': '5'})
    db.session.refresh(r)
    db.session.refresh(al)
    cp.igual('stock', r.stock, 6)
    cp.igual('alerta atendida', al.atendida, True)


@caso('REC-05', 'RF-027', 'recursos.repuesto_ingreso', 'Rechaza un ingreso de cero o negativo', 'Cantidades 0 y -3')
def test_rec_05(cp, cliente, empresa):
    r = _repuesto(empresa)
    entrar(cliente, 'propietario')
    for c in ('0', '-3'):
        cliente.post(f'/repuestos/{r.id}/ingreso', data={'cantidad': c})
    db.session.refresh(r)
    cp.igual('stock', r.stock, 1)
    cp.igual('movimientos', MovimientoRepuesto.query.count(), 0)


@caso('REC-06', 'RF-025', 'recursos.vencimiento_form', 'Exige activo, fecha y descripción', 'Formulario vacío')
def test_rec_06(cp, cliente, empresa):
    entrar(cliente, 'propietario')
    html = cliente.post('/vencimientos/nuevo', data={}).get_data(as_text=True)
    for n, m in (('activo', 'Elige el activo.'), ('fecha', 'Indica la fecha de vencimiento.'),
                 ('descripción', 'Describe el vencimiento.')):
        cp.contiene(n, html, m)
    cp.igual('vencimientos', Vencimiento.query.count(), 0)


@caso('REC-07', 'RF-025', 'recursos.vencimiento_resultado', 'Renueva el vencimiento solo con una fecha posterior', 'Fecha anterior y luego un año después')
def test_rec_07(cp, cliente, empresa):
    v = _vencimiento(empresa)
    original, nueva = v.fecha_vencimiento, v.fecha_vencimiento + timedelta(days=365)
    entrar(cliente, 'propietario')
    cliente.post(f'/vencimientos/{v.id}/resultado', data={'nueva_fecha': (original - timedelta(days=1)).isoformat()})
    db.session.refresh(v)
    cp.igual('con fecha anterior', v.fecha_vencimiento, original)
    cliente.post(f'/vencimientos/{v.id}/resultado', data={'nueva_fecha': nueva.isoformat(), 'resultado': 'Aprobado'})
    db.session.refresh(v)
    cp.igual('con fecha posterior', v.fecha_vencimiento, nueva)
    cp.igual('resultado', v.ultimo_resultado, 'Aprobado')


@caso('REC-08', 'RNF-08', 'recursos', 'El operario consulta, pero no modifica los recursos', 'GET y POST del operario a repuestos, técnicos y vencimientos')
def test_rec_08(cp, cliente, empresa):
    entrar(cliente, 'operario')
    for url in ('/repuestos', '/tecnicos', '/vencimientos'):
        cp.igual(f'ver {url}', cliente.get(url).status_code, 200)
        cp.igual(f'crear en {url}', cliente.post(f'{url}/nuevo', data={'nombre': 'x'}).status_code, 403)
