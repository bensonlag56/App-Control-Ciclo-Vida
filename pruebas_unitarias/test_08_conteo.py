"""Módulo: conteo físico e IRA (app/services/conteo.py, app/routes/conteo.py)."""
from app.extensions import db
from app.models import Alerta, ConteoFisico
from app.services import conteo
from app.test.conftest import crear_activo, entrar

from .soporte import caso, errores_de


def _tres(empresa):
    return [crear_activo(empresa[1], nombre=n) for n in ('Secadora 1', 'Secadora 2', 'Lavadora 1')]


def _iniciar(empresa):
    return conteo.iniciar(empresa[0].id, empresa[2], 'Local principal')


@caso('CON-01', 'RF-012', 'conteo.iniciar', 'Incluye solo los activos vigentes de la ubicación', 'Tres activos en el local, uno dado de baja y uno en otro sitio')
def test_con_01(cp, empresa):
    _tres(empresa)
    crear_activo(empresa[1], nombre='Vieja', estado='baja')
    crear_activo(empresa[1], nombre='Balanza', ubicacion='Almacén')
    cp.igual('registrados', _iniciar(empresa).registrados, 3)


@caso('CON-02', 'RF-012', 'conteo.iniciar', 'Impide dos conteos a la vez o en una ubicación vacía', 'Segundo conteo; ubicación «Azotea»')
def test_con_02(cp, empresa):
    _tres(empresa)
    cp.contiene('ubicación vacía', errores_de(conteo.iniciar, empresa[0].id, empresa[2], 'Azotea').get('ubicacion', ''), 'No hay activos')
    _iniciar(empresa)
    cp.contiene('segundo conteo', errores_de(_iniciar, empresa).get('ubicacion', ''), 'Ya hay un conteo en curso')


@caso('CON-03', 'RF-012', 'conteo.marcar', 'Reconoce el código interno y la dirección del QR', 'Código en minúsculas y dirección del QR')
def test_con_03(cp, empresa):
    a, b, _ = _tres(empresa)
    c = _iniciar(empresa)
    cp.igual('por código', conteo.marcar(c, a.codigo.lower()).activo.nombre, 'Secadora 1')
    cp.igual('por QR', conteo.marcar(c, f'http://localhost:5000/qr/{b.codigo_qr}').activo.nombre, 'Secadora 2')
    cp.igual('contados', c.contados, 2)


@caso('CON-04', 'RF-012', 'conteo.marcar', 'Cuenta una sola vez un activo leído dos veces', 'El mismo código dos veces')
def test_con_04(cp, empresa):
    a = _tres(empresa)[0]
    c = _iniciar(empresa)
    conteo.marcar(c, a.codigo)
    conteo.marcar(c, a.codigo)
    cp.igual('contados', c.contados, 1)


@caso('CON-05', 'RF-012', 'conteo.marcar', 'Explica por qué no acepta un código', 'Vacío, inexistente y de otra ubicación')
def test_con_05(cp, empresa):
    _tres(empresa)
    otro = crear_activo(empresa[1], nombre='Balanza', ubicacion='Almacén')
    c = _iniciar(empresa)
    for nombre, codigo, mensaje in (('vacío', '', 'Escanea o escribe'), ('inexistente', 'XXX-99', 'no corresponde a ningún activo'),
                                    ('otra ubicación', otro.codigo, 'está registrado en «Almacén»')):
        cp.contiene(nombre, errores_de(conteo.marcar, c, codigo).get('codigo', ''), mensaje)


@caso('CON-06', 'RF-012', 'conteo.cerrar', 'Calcula el IRA al cerrar y avisa las diferencias', 'Dos de tres encontrados y un equipo sin registrar')
def test_con_06(cp, empresa):
    a, b, _ = _tres(empresa)
    c = _iniciar(empresa)
    conteo.marcar(c, a.codigo)
    conteo.marcar(c, b.codigo)
    conteo.agregar_no_registrado(c, 'Centrifugadora sin etiqueta')
    conteo.cerrar(c, empresa[2])
    db.session.flush()
    cp.igual('IRA (%)', c.ira, 66.67)
    detalle = Alerta.query.filter_by(tipo='inventario').one().detalle
    cp.contiene('alerta', detalle, 'Faltantes: Lavadora 1')
    cp.contiene('alerta', detalle, 'Centrifugadora sin etiqueta')


@caso('CON-07', 'RF-012', 'conteo.cerrar', 'No genera alerta cuando todo coincide', 'Tres de tres encontrados')
def test_con_07(cp, empresa):
    activos = _tres(empresa)
    c = _iniciar(empresa)
    for a in activos:
        conteo.marcar(c, a.codigo)
    conteo.cerrar(c, empresa[2])
    cp.igual('IRA (%)', c.ira, 100)
    cp.igual('alertas', Alerta.query.filter_by(tipo='inventario').count(), 0)


@caso('CON-08', 'RF-012', 'conteo.cancelar', 'Cancela un conteo en curso sin guardarlo', 'Conteo abierto con un activo marcado')
def test_con_08(cp, empresa):
    a = _tres(empresa)[0]
    c = _iniciar(empresa)
    conteo.marcar(c, a.codigo)
    conteo.cancelar(c, empresa[2])
    db.session.flush()
    cp.igual('conteos guardados', ConteoFisico.query.count(), 0)


@caso('CON-09', 'RF-012', 'conteo.marcar', 'No modifica un conteo ya cerrado', 'Conteo cerrado con 2 de 3; luego se marca el tercero',
      si_falla='Se acepta la marca después del cierre. El conteo queda con 3 contados y un IRA de 66.67 %, datos que se contradicen en la ficha de observación.')
def test_con_09(cp, empresa):
    a, b, d = _tres(empresa)
    c = _iniciar(empresa)
    conteo.marcar(c, a.codigo)
    conteo.marcar(c, b.codigo)
    conteo.cerrar(c, empresa[2])
    errores_de(conteo.marcar, c, d.codigo)
    cp.igual('contados', c.contados, 2)
    cp.igual('IRA (%)', c.ira, 66.67)


@caso('CON-10', 'RF-012', 'conteo.cancelar', 'Conserva un conteo cerrado aunque se pida cancelarlo', 'El operario envía la cancelación de un conteo cerrado',
      si_falla='El conteo cerrado se borra con su IRA. Se pierde un registro del indicador TE y lo puede hacer un operario.')
def test_con_10(cp, cliente, empresa):
    _tres(empresa)
    c = _iniciar(empresa)
    conteo.cerrar(c, empresa[2])
    db.session.commit()
    entrar(cliente, 'operario').post(f'/conteo/{c.id}/cancelar')
    cp.igual('conteos guardados', ConteoFisico.query.count(), 1)
