"""Módulo: privacidad, formatos, archivos y auditoría (app/services)."""
from datetime import date, datetime
from io import BytesIO

from PIL import Image

from app.models import HistorialCambio
from app.services import almacenamiento, auditoria, formato, privacidad
from app.test.conftest import crear_activo

from .soporte import caso


@caso('PRI-01', 'RNF-09', 'privacidad.limpiar', 'Oculta datos personales y montos antes de enviar a la IA',
      'Monto, DNI, RUC, teléfono, correo y nombre de una persona')
def test_pri_01(cp):
    for nombre, t, esperado in (('monto', 'pagó S/ 1,250.50', 'pagó [monto]'), ('DNI', 'DNI 45678912', 'DNI [DNI]'),
                                ('RUC', 'RUC 20123456789', 'RUC [RUC]'), ('teléfono', 'cel. 987 654 321', 'cel. [teléfono]'),
                                ('correo', 'a ana@correo.pe', 'a [correo]'), ('persona', 'avisó Luis Rojas', 'avisó [persona]')):
        cp.igual(nombre, privacidad.limpiar(t, ['Luis Rojas']), esperado)


@caso('PRI-02', 'RNF-09', 'privacidad.limpiar', 'Conserva los datos técnicos de la consulta', '«La SEC-01 lleva 4500 ciclos y vibra desde las 14:30»')
def test_pri_02(cp):
    t = 'La SEC-01 lleva 4500 ciclos y vibra desde las 14:30'
    cp.igual('texto', privacidad.limpiar(t, ['Luis Rojas']), t)


@caso('PRI-03', 'RNF-09', 'privacidad.limpiar_contexto', 'Quita los campos de montos y contacto', 'Registro con costo, teléfono, estado y nota')
def test_pri_03(cp):
    r = privacidad.limpiar_contexto({'estado': 'operativo', 'costo_compra': 100, 'telefono': '987654321', 'notas': ['S/ 50 de envío']})
    cp.igual('resultado', r, {'estado': 'operativo', 'notas': ['[monto] de envío']})


@caso('PRI-04', 'RNF-12', 'formato', 'Muestra montos, fechas y horas en formato peruano', '1250.5; 05/03/2026 09:07; 1.5 h; valor vacío')
def test_pri_04(cp):
    cp.igual('soles', formato.soles(1250.5), 'S/ 1,250.50')
    cp.igual('fecha y hora', formato.fecha_hora(datetime(2026, 3, 5, 9, 7)), '05/03/2026 09:07')
    cp.igual('horas', formato.horas(1.5), '1 h 30 min')
    cp.igual('sin valor', formato.soles(None), '—')


@caso('PRI-05', 'RF-004', 'formato.parse_fecha', 'Lee fechas en los formatos admitidos', '2026-03-05, 05/03/2026 y 30/02/2026')
def test_pri_05(cp):
    cp.igual('2026-03-05', formato.parse_fecha('2026-03-05'), date(2026, 3, 5))
    cp.igual('05/03/2026', formato.parse_fecha('05/03/2026'), date(2026, 3, 5))
    cp.igual('30/02/2026', formato.parse_fecha('30/02/2026'), None)


@caso('PRI-06', 'RF-005', 'almacenamiento', 'Guarda, lee y elimina archivos con nombre seguro', 'Archivo «../../etc/mi manual.pdf»')
def test_pri_06(cp, app):
    clave = almacenamiento.clave_para(1, '../../etc/mi manual.pdf')
    cp.igual('carpeta de la empresa', clave.split('/')[0], 'empresa-1')
    cp.igual('nombre seguro', clave.endswith('-mi_manual.pdf') and '..' not in clave, True)
    almacenamiento.guardar(clave, b'contenido')
    cp.igual('contenido leído', almacenamiento.leer(clave).decode(), 'contenido')
    almacenamiento.eliminar(clave)
    try:
        almacenamiento.leer(clave)
        existe = True
    except FileNotFoundError:
        existe = False
    cp.igual('existe después de eliminar', existe, False)


@caso('PRI-07', 'RF-005', 'almacenamiento.reducir_imagen', 'Reduce las fotos grandes y detecta archivos que no son imagen', 'Foto de 3000 × 2000; archivo de texto')
def test_pri_07(cp):
    out = BytesIO()
    Image.new('RGB', (3000, 2000), (20, 80, 90)).save(out, 'JPEG')
    datos, tipo = almacenamiento.reducir_imagen(out.getvalue())
    cp.igual('tamaño', Image.open(BytesIO(datos)).size, (1280, 853))
    cp.igual('tipo', tipo, 'image/jpeg')
    cp.igual('archivo de texto', almacenamiento.reducir_imagen(b'hola')[1], None)


@caso('PRI-08', 'RF-008', 'auditoria.cambio', 'Registra un cambio solo si el valor es distinto', '«A» → «A» y «A» → «B»')
def test_pri_08(cp, empresa):
    a = crear_activo(empresa[1])
    antes = HistorialCambio.query.count()
    auditoria.cambio(a.id, empresa[1].id, 'Marca', 'A', 'A')
    cp.igual('con el mismo valor', HistorialCambio.query.count() - antes, 0)
    auditoria.cambio(a.id, empresa[1].id, 'Marca', 'A', 'B')
    cp.igual('con otro valor', HistorialCambio.query.count() - antes, 1)
