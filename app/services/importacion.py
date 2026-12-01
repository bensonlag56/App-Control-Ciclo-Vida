"""Importación de activos desde Excel (RF-006): plantilla, vista previa y validación."""
from io import BytesIO

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from ..models import ESTADOS_ACTIVO, UNIDADES_USO, Activo
from . import activos as svc_activos
from .formato import a_float, parse_fecha

COLUMNAS = [
    ('codigo', 'Código (opcional)'), ('nombre', 'Nombre *'), ('categoria', 'Categoría *'), ('estado', 'Estado *'),
    ('marca', 'Marca'), ('modelo', 'Modelo'), ('numero_serie', 'Número de serie'), ('ubicacion', 'Ubicación'),
    ('fecha_compra', 'Fecha de compra (dd/mm/aaaa)'), ('costo_compra', 'Costo de compra (S/)'),
    ('proveedor', 'Proveedor'), ('vida_util_total', 'Vida útil total'), ('unidad_uso', 'Unidad de uso'),
]


def plantilla():
    wb = Workbook()
    ws = wb.active
    ws.title = 'Activos'
    ws.append([t for _, t in COLUMNAS])
    for c in ws[1]:
        c.font = Font(bold=True, color='FFFFFF')
        c.fill = PatternFill('solid', fgColor='0F4C5C')
    ws.append(['', 'Lavadora 3', 'Lavadora industrial', 'operativo', 'Marca', 'Modelo', 'S-001', 'Local principal',
               '15/03/2024', 18500, 'Proveedor SAC', 36, 'meses'])
    for i, _ in enumerate(COLUMNAS, start=1):
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = 22
    dv = DataValidation(type='list', formula1='"' + ','.join(ESTADOS_ACTIVO) + '"', allow_blank=False)
    ws.add_data_validation(dv)
    dv.add('D2:D500')
    du = DataValidation(type='list', formula1='"' + ','.join(UNIDADES_USO) + '"', allow_blank=True)
    ws.add_data_validation(du)
    du.add('M2:M500')
    ayuda = wb.create_sheet('Instrucciones')
    for linea in ['Llena una fila por activo desde la fila 2 de la hoja Activos.',
                  'Los campos con * son obligatorios.',
                  'Estados válidos: ' + ', '.join(ESTADOS_ACTIVO) + '.',
                  'Unidades de uso: ' + ', '.join(UNIDADES_USO) + ' (la vida útil total va en esa unidad).',
                  'Si dejas el código vacío, el sistema lo genera.']:
        ayuda.append([linea])
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def leer(datos, empresa_id):
    """Devuelve (validas, errores). validas: lista de dicts; errores: lista de {'fila', 'nombre', 'motivos'}."""
    wb = load_workbook(BytesIO(datos), data_only=True, read_only=True)
    ws = wb['Activos'] if 'Activos' in wb.sheetnames else wb.worksheets[0]
    existentes = {c for (c,) in Activo.query.with_entities(Activo.codigo).filter_by(empresa_id=empresa_id)}
    vistos = set()
    validas, errores = [], []
    for n, fila in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        if not fila or all(v in (None, '') for v in fila):
            continue
        d = {campo: (fila[i] if i < len(fila) else None) for i, (campo, _) in enumerate(COLUMNAS)}
        for k, v in d.items():
            if isinstance(v, str):
                d[k] = v.strip()
        motivos = []
        if not d['nombre']:
            motivos.append('falta el nombre')
        if not d['categoria']:
            motivos.append('falta la categoría')
        estado = str(d['estado'] or '').strip().lower().replace(' ', '_').replace('ó', 'o')
        estado = {'en_reparacion': 'en_reparacion', 'dado_de_baja': 'baja'}.get(estado, estado)
        if estado not in ESTADOS_ACTIVO:
            motivos.append(f"estado «{d['estado'] or ''}» no reconocido")
        d['estado'] = estado
        unidad = str(d['unidad_uso'] or 'meses').strip().lower()
        if unidad not in UNIDADES_USO:
            motivos.append(f'unidad «{unidad}» no reconocida')
        d['unidad_uso'] = unidad
        codigo = str(d['codigo'] or '').strip().upper()
        if codigo:
            if codigo in existentes:
                motivos.append(f'el código {codigo} ya existe')
            elif codigo in vistos:
                motivos.append(f'el código {codigo} está repetido en el archivo')
            vistos.add(codigo)
        d['codigo'] = codigo
        if d['fecha_compra'] not in (None, ''):
            f = parse_fecha(d['fecha_compra'])
            if f is None:
                motivos.append('fecha de compra no válida')
            d['fecha_compra'] = f.isoformat() if f else None
        for campo in ('costo_compra', 'vida_util_total'):
            if d[campo] not in (None, ''):
                v = a_float(d[campo])
                if v is None or v < 0:
                    motivos.append(f'{campo.replace("_", " ")} no es un número válido')
                d[campo] = v
        if motivos:
            errores.append({'fila': n, 'nombre': d['nombre'] or '(sin nombre)', 'motivos': motivos})
        else:
            validas.append({k: (v if v not in ('',) else None) for k, v in d.items()})
    return validas, errores


def importar(validas, usuario):
    creados = []
    for d in validas:
        datos = {k: v for k, v in d.items() if v is not None}
        datos.setdefault('estado', 'operativo')
        creados.append(svc_activos.guardar(datos, usuario))
    return creados
