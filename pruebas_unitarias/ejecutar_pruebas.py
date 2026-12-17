"""Ejecuta las pruebas unitarias por módulo y exporta los resultados.

Uso, desde la carpeta principal del proyecto:

    python pruebas_unitarias/ejecutar_pruebas.py                  todos los módulos
    python pruebas_unitarias/ejecutar_pruebas.py --modulo ACT     un módulo (se puede repetir)
    python pruebas_unitarias/ejecutar_pruebas.py --lista          muestra los módulos

Resultados, en pruebas_unitarias/resultados/<fecha_hora>/:
    resultados_pruebas.csv   una fila por caso: esperado, obtenido y estado
    resumen_modulos.csv      totales por módulo
    resultados_pruebas.xlsx  los dos cuadros anteriores en un solo libro de Excel

No usa la base de datos del archivo .env ni internet. Termina con código 1 si algún caso no pasa.
"""
import argparse
import contextlib
import csv
import io
import logging
import platform
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

CARPETA = Path(__file__).resolve().parent
sys.path.insert(0, str(CARPETA.parent))

try:
    import pytest
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    from pruebas_unitarias.soporte import MODULOS
except ModuleNotFoundError as e:
    sys.exit(f'Falta el paquete «{e.name}». Activa el entorno virtual y ejecuta: pip install -r requirements.txt')

COLUMNAS = [('codigo', 'Código', 10), ('modulo', 'Módulo', 24), ('requisito', 'Requisito', 11), ('componente', 'Componente probado', 30),
            ('tipo', 'Tipo de prueba', 16), ('descripcion', 'Caso de prueba', 42), ('entrada', 'Datos de entrada', 42),
            ('esperado', 'Resultado esperado', 46), ('obtenido', 'Resultado obtenido', 46), ('estado', 'Estado', 11),
            ('observacion', 'Observación', 50), ('duracion_ms', 'Duración (ms)', 10), ('ejecutado', 'Fecha y hora', 18),
            ('archivo', 'Archivo de prueba', 28)]
RESUMEN = ['Módulo', 'Casos', 'Aprobados', 'Fallidos', 'Errores', '% aprobado', 'Duración (s)']


class Recolector:
    """Complemento de pytest: guarda una fila por caso con los valores de esa ejecución."""

    def __init__(self):
        self.filas, self.problemas = [], []
        self.salida = sys.stdout  # la salida propia de pytest se oculta

    def pytest_collectreport(self, report):
        if report.failed:
            self.problemas.append(f'{report.nodeid}: {report.longreprtext.strip().splitlines()[-1]}')

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_makereport(self, item, call):
        informe = (yield).get_result()
        if informe.when != 'call' and not informe.failed:
            return
        if informe.when == 'teardown':
            self.problemas.append(f'{item.nodeid}: fallo al limpiar el caso')
            return
        ficha = dict(item.function.ficha)
        si_falla = ficha.pop('si_falla')
        cp = getattr(item, 'comprobador', None)
        estado, obtenido = 'Aprobado', '; '.join(cp.obtenido) if cp else ''
        observacion = ''
        if informe.failed:
            comparacion = call.excinfo.errisinstance(AssertionError) and cp and cp.diferencias
            estado = 'Falló' if comparacion else 'Error'
            if comparacion:
                observacion = si_falla or 'Diferencia: ' + ' | '.join(cp.diferencias)
            else:
                observacion = f'La prueba se interrumpió: {call.excinfo.typename}: {call.excinfo.value}'
        usa_web = 'cliente' in item.fixturenames or 'test_client' in item.function.__wrapped__.__code__.co_names
        self.filas.append({**ficha, 'tipo': 'Ruta HTTP' if usa_web else 'Función',
                           'esperado': '; '.join(cp.esperado) if cp else '', 'obtenido': obtenido, 'estado': estado,
                           'observacion': observacion, 'duracion_ms': round(informe.duration * 1000, 1),
                           'ejecutado': datetime.now().strftime('%d/%m/%Y %H:%M:%S'), 'archivo': item.path.name})
        marca = {'Aprobado': 'OK   ', 'Falló': 'FALLÓ', 'Error': 'ERROR'}[estado]
        print(f'  {marca}  {ficha["codigo"]}  {ficha["descripcion"]}', file=self.salida)


def resumir(filas):
    cuadro = []
    for modulo in MODULOS.values():
        propias = [f for f in filas if f['modulo'] == modulo]
        if propias:
            cuadro.append(_fila_resumen(modulo, propias))
    return cuadro + [_fila_resumen('TOTAL', filas)]


def _fila_resumen(nombre, filas):
    n = Counter(f['estado'] for f in filas)
    return [nombre, len(filas), n['Aprobado'], n['Falló'], n['Error'], round(n['Aprobado'] / len(filas) * 100, 2),
            round(sum(f['duracion_ms'] for f in filas) / 1000, 2)]


def guardar_csv(ruta, encabezados, filas):
    with open(ruta, 'w', newline='', encoding='utf-8-sig') as f:  # con BOM para que Excel lea las tildes
        csv.writer(f).writerows([encabezados, *filas])


def _hoja(ws, encabezados, filas, anchos):
    ws.append(encabezados)
    for fila in filas:
        ws.append(fila)
    for celda in ws[1]:
        celda.font, celda.fill = Font(bold=True, color='FFFFFF'), PatternFill('solid', fgColor='0F4C5C')
    for fila in ws.iter_rows():
        for celda in fila:
            if isinstance(celda.value, str) and celda.value.startswith('='):
                celda.data_type = 's'
            celda.alignment = Alignment(wrap_text=True, vertical='top')
            if celda.value in ('Falló', 'Error'):
                celda.fill = PatternFill('solid', fgColor='F8D7DA')
    for columna, ancho in zip(ws.columns, anchos):
        ws.column_dimensions[columna[0].column_letter].width = ancho
    ws.freeze_panes = 'A2'


def guardar_excel(ruta, detalle, resumen, entorno):
    wb = Workbook()
    wb.active.title = 'Resumen'
    _hoja(wb.active, RESUMEN, resumen, [38, 9, 12, 10, 10, 13, 14])
    for celda in wb.active[wb.active.max_row]:
        celda.font = Font(bold=True)
    ws = wb.create_sheet('Detalle')
    _hoja(ws, [t for _, t, _ in COLUMNAS], detalle, [a for _, _, a in COLUMNAS])
    ws.auto_filter.ref = ws.dimensions
    _hoja(wb.create_sheet('Entorno'), ['Dato', 'Valor'], entorno, [26, 70])
    wb.save(ruta)


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    ap = argparse.ArgumentParser(description='Pruebas unitarias por módulo, con resultados en CSV y Excel.')
    ap.add_argument('--modulo', action='append', type=str.upper, choices=list(MODULOS), help='código del módulo (se puede repetir)')
    ap.add_argument('--lista', action='store_true', help='muestra los módulos y termina')
    args = ap.parse_args()
    if args.lista:
        print('\n'.join(f'{c}  {n}' for c, n in MODULOS.items()))
        return 0

    archivos = sorted(CARPETA.glob('test_*.py'))
    if args.modulo:
        posiciones = [list(MODULOS).index(m) + 1 for m in args.modulo]
        archivos = [a for a in archivos if int(a.name.split('_')[1]) in posiciones]
    recolector, inicio = Recolector(), datetime.now()
    print('Ejecutando las pruebas unitarias...\n')
    logging.disable(logging.CRITICAL)
    with contextlib.redirect_stdout(io.StringIO()) as salida_pytest:
        codigo = pytest.main([*map(str, archivos), '--capture=no', '-p', 'no:cacheprovider', '--rootdir', str(CARPETA.parent)],
                             plugins=[recolector])
    if recolector.problemas or not recolector.filas or codigo not in (0, 1):
        print('\nNo se exportaron resultados porque la ejecución quedó incompleta:', *(recolector.problemas or [salida_pytest.getvalue()]), sep='\n  ')
        return 2

    filas = recolector.filas
    detalle, resumen = [[f[c] for c, _, _ in COLUMNAS] for f in filas], resumir(filas)
    entorno = [['Fecha de inicio', inicio.strftime('%d/%m/%Y %H:%M:%S')], ['Sistema operativo', platform.platform()],
               ['Python', platform.python_version()], ['pytest', pytest.__version__],
               ['Base de datos', 'SQLite en memoria, nueva en cada caso'],
               ['Modelo de IA', 'Reemplazado por un modelo falso; no se llama a Gemini'],
               ['Función', 'Se llama directamente a la función con una base de datos de prueba'],
               ['Ruta HTTP', 'Se prueba por medio de una petición web simulada']]
    destino = CARPETA / 'resultados' / inicio.strftime('%Y-%m-%d_%H%M%S')
    destino.mkdir(parents=True)
    guardar_csv(destino / 'resultados_pruebas.csv', [t for _, t, _ in COLUMNAS], detalle)
    guardar_csv(destino / 'resumen_modulos.csv', RESUMEN, resumen)
    guardar_excel(destino / 'resultados_pruebas.xlsx', detalle, resumen, entorno)

    print(f'\n{"Módulo":<36}{"Casos":>7}{"Aprob.":>8}{"Fallas":>8}{"Errores":>9}{"%":>9}')
    for m in resumen:
        print(f'{m[0]:<36}{m[1]:>7}{m[2]:>8}{m[3]:>8}{m[4]:>9}{m[5]:>9.2f}')
    print(f'\nResultados guardados en: {destino}')
    return int(resumen[-1][1] != resumen[-1][2])


if __name__ == '__main__':
    sys.exit(main())
