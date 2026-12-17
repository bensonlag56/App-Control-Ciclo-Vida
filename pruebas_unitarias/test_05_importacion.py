"""Módulo: importación desde Excel y códigos QR (app/services/importacion.py, app/services/qr.py)."""
from io import BytesIO

from openpyxl import Workbook, load_workbook
from PIL import Image
from pypdf import PdfReader

from app.models import Activo
from app.services import importacion, qr
from app.test.conftest import crear_activo, entrar

from .soporte import caso


def _excel(*filas):
    """Archivo con el mismo formato de la plantilla. Cada fila es un dict con las columnas que interesan."""
    wb = Workbook()
    wb.active.title = 'Activos'
    wb.active.append([t for _, t in importacion.COLUMNAS])
    for f in filas:
        f = {'nombre': 'Lavadora 1', 'categoria': 'Lavadora', 'estado': 'operativo', **f}
        wb.active.append([f.get(c) for c, _ in importacion.COLUMNAS])
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


@caso('IMP-01', 'RF-006', 'importacion.plantilla', 'Genera la plantilla con sus columnas e instrucciones', 'Descarga de la plantilla')
def test_imp_01(cp, app):
    wb = load_workbook(BytesIO(importacion.plantilla()))
    cp.igual('hojas', wb.sheetnames, ['Activos', 'Instrucciones'])
    cp.igual('número de columnas', wb['Activos'].max_column, 13)
    cp.igual('columnas obligatorias', [c.value for c in wb['Activos'][1] if c.value.endswith('*')], ['Nombre *', 'Categoría *', 'Estado *'])


@caso('IMP-02', 'RF-006', 'importacion.leer', 'Acepta filas válidas y reconoce estados escritos con tilde',
      'Estados «En reparación» y «Dado de baja»; fecha 01/02/2024')
def test_imp_02(cp, empresa):
    validas, errores = importacion.leer(_excel({'estado': 'En reparación', 'fecha_compra': '01/02/2024'}, {'estado': 'Dado de baja'}), empresa[0].id)
    cp.igual('estados', [v['estado'] for v in validas], ['en_reparacion', 'baja'])
    cp.igual('fecha', validas[0]['fecha_compra'], '2024-02-01')
    cp.igual('filas con error', len(errores), 0)


@caso('IMP-03', 'RF-006', 'importacion.leer', 'Explica el motivo de cada fila rechazada',
      'Filas sin nombre, con estado «volando», costo «caro» y unidad «litros»')
def test_imp_03(cp, empresa):
    validas, errores = importacion.leer(_excel({'nombre': None}, {'estado': 'volando'}, {'costo_compra': 'caro'}, {'unidad_uso': 'litros'}), empresa[0].id)
    cp.igual('filas válidas', len(validas), 0)
    cp.igual('filas rechazadas', [e['fila'] for e in errores], [2, 3, 4, 5])
    cp.igual('motivos', [e['motivos'][0] for e in errores], ['falta el nombre', 'estado «volando» no reconocido',
                                                             'costo compra no es un número válido', 'unidad «litros» no reconocida'])


@caso('IMP-04', 'RF-006', 'importacion.leer', 'Detecta códigos repetidos en el archivo y en el sistema',
      'LAV-01 ya registrado; LAV-02 dos veces en el archivo')
def test_imp_04(cp, empresa):
    crear_activo(empresa[1], codigo='LAV-01')
    validas, errores = importacion.leer(_excel({'codigo': 'LAV-01'}, {'codigo': 'LAV-02'}, {'codigo': 'lav-02'}), empresa[0].id)
    cp.igual('códigos válidos', [v['codigo'] for v in validas], ['LAV-02'])
    cp.igual('motivos', [e['motivos'][0] for e in errores], ['el código LAV-01 ya existe', 'el código LAV-02 está repetido en el archivo'])


@caso('IMP-05', 'RF-006', 'importacion.importar', 'Crea los activos a partir de las filas válidas', 'Dos filas válidas sin código')
def test_imp_05(cp, empresa):
    validas, _ = importacion.leer(_excel({}, {'nombre': 'Lavadora 2', 'costo_compra': 18500}), empresa[0].id)
    importacion.importar(validas, empresa[1])
    cp.igual('códigos creados', [a.codigo for a in Activo.query.order_by(Activo.id)], ['LAV-01', 'LAV-02'])


@caso('IMP-06', 'RF-006', 'importacion.leer / formato.a_float', 'Lee un monto escrito como texto con separador de miles',
      'Costo de compra «18,500» en una celda de texto',
      si_falla='La coma se toma como decimal y S/ 18 500 se guarda como S/ 18.50, sin aviso. Altera los costos y la recomendación de reemplazo.')
def test_imp_06(cp, empresa):
    validas, errores = importacion.leer(_excel({'costo_compra': '18,500'}), empresa[0].id)
    cp.igual('costo leído', validas[0]['costo_compra'] if validas else errores[0]['motivos'], 18500)


@caso('IMP-07', 'RF-006', 'importacion.importar', 'Importa un activo cuyo nombre es un número', 'Nombre 305 en una celda numérica',
      si_falla='La vista previa marca la fila como válida, pero al confirmar se produce un error interno y no se importa nada.')
def test_imp_07(cp, empresa):
    validas, _ = importacion.leer(_excel({'nombre': 305}), empresa[0].id)
    cp.igual('filas válidas', len(validas), 1)
    try:
        resultado = importacion.importar(validas, empresa[1])[0].nombre
    except Exception as e:
        resultado = f'{type(e).__name__}: {e}'
    cp.igual('nombre guardado', resultado, '305')


@caso('IMP-08', 'RF-011', 'qr.url_activo / qr.png', 'Genera un código QR distinto para cada activo', 'Dos activos')
def test_imp_08(cp, empresa):
    a, b = crear_activo(empresa[1]), crear_activo(empresa[1], nombre='Secadora 2')
    cp.igual('dirección', qr.url_activo(a), f'http://localhost:5000/qr/{a.codigo_qr}')
    cp.igual('códigos distintos', a.codigo_qr != b.codigo_qr, True)
    cp.igual('formato de imagen', Image.open(BytesIO(qr.png(qr.url_activo(a)))).format, 'PNG')


@caso('IMP-09', 'RF-011', 'qr.hoja_pdf', 'Distribuye las etiquetas en hojas A4 de 21', '22 activos')
def test_imp_09(cp, empresa):
    pdf = PdfReader(BytesIO(qr.hoja_pdf([crear_activo(empresa[1], nombre=f'Equipo {i}') for i in range(22)], 'Empresa')))
    cp.igual('páginas', len(pdf.pages), 2)
    cp.contiene('segunda página', pdf.pages[1].extract_text(), 'SEC-22')


@caso('IMP-10', 'RF-011', 'api.qr', 'El QR abre la ficha solo a usuarios de la empresa', 'Mismo QR leído por un usuario de A y otro de B')
def test_imp_10(cp, app, empresa, otra_empresa):
    a = crear_activo(empresa[1])
    cp.igual('usuario de A', entrar(app.test_client(), 'operario').get(f'/qr/{a.codigo_qr}').headers.get('Location'), f'/activos/{a.id}')
    cp.igual('usuario de B (HTTP)', entrar(app.test_client(), 'b.operario').get(f'/qr/{a.codigo_qr}').status_code, 404)
