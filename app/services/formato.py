"""Formatos para mostrar cifras y fechas en español (Perú)."""
from datetime import date, datetime
from decimal import Decimal

MESES = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'set', 'oct', 'nov', 'dic']
MESES_LARGOS = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto',
                'setiembre', 'octubre', 'noviembre', 'diciembre']

ETIQUETAS = {
    'operativo': 'Operativo', 'en_reparacion': 'En reparación', 'inactivo': 'Inactivo', 'baja': 'Dado de baja',
    'reportada': 'Reportada', 'en_atencion': 'En atención', 'resuelta': 'Resuelta', 'cerrada': 'Cerrada',
    'pendiente': 'Pendiente', 'en_proceso': 'En proceso', 'cancelada': 'Cancelada',
    'aprobada': 'Aprobada', 'rechazada': 'Rechazada',
    'preventiva': 'Preventiva', 'correctiva': 'Correctiva',
    'alta': 'Alta', 'media': 'Media', 'baja_p': 'Baja',
    'propietario': 'Propietario', 'operario': 'Operario',
    'garantia': 'Garantía', 'licencia': 'Licencia', 'certificacion': 'Certificación',
    'inspeccion': 'Inspección', 'calibracion': 'Calibración',
    'foto': 'Fotografía', 'video': 'Video', 'manual': 'Manual', 'ficha': 'Ficha técnica', 'factura': 'Factura',
    'contrato': 'Contrato', 'posible_falla': 'Posible falla', 'falla': 'Falla', 'mantenimiento': 'Mantenimiento',
    'vencimiento': 'Vencimiento', 'stock': 'Stock bajo', 'inventario': 'Inventario',
    'formulario': 'Formulario', 'asistente': 'Asistente', 'alerta': 'Alerta',
    'reparacion': 'Reparación', 'repuestos': 'Repuestos', 'compra': 'Compra', 'repuesto': 'Repuesto', 'insumo': 'Insumo',
    'interno': 'Interno', 'externo': 'Externo',
    'fecha': 'Por fecha', 'uso': 'Por uso', 'entrada': 'Entrada', 'salida': 'Salida',
}


def etiqueta(valor, contexto=None):
    if valor is None:
        return ''
    if valor == 'baja' and contexto == 'prioridad':
        return 'Baja'
    return ETIQUETAS.get(valor, str(valor).replace('_', ' ').capitalize())


def numero(valor, decimales=0):
    if valor is None or valor == '':
        return '—'
    v = float(valor)
    texto = f'{v:,.{decimales}f}'
    return texto.replace(',', ' ')  # separador de miles fino; punto decimal como en Perú


def soles(valor):
    if valor is None:
        return '—'
    return 'S/ ' + f'{float(valor):,.2f}'


def fecha(valor):
    if not valor:
        return '—'
    if isinstance(valor, str):
        return valor
    return f'{valor.day:02d}/{valor.month:02d}/{valor.year}'


def fecha_hora(valor):
    if not valor:
        return '—'
    return f'{fecha(valor)} {valor.hour:02d}:{valor.minute:02d}'


def horas(h):
    if h is None:
        return '—'
    total = int(round(float(h) * 60))
    hh, mm = divmod(total, 60)
    if hh and mm:
        return f'{hh} h {mm} min'
    if hh:
        return f'{hh} h'
    return f'{mm} min'


def mes_etiqueta(anio, mes):
    return f'{MESES[mes - 1]} {str(anio)[2:]}'


def a_float(valor, defecto=None):
    if valor is None or valor == '':
        return defecto
    if isinstance(valor, (int, float, Decimal)):
        return float(valor)
    try:
        return float(str(valor).replace(',', '.').strip())
    except ValueError:
        return defecto


def parse_fecha(texto):
    if not texto:
        return None
    if isinstance(texto, (date, datetime)):
        return texto if isinstance(texto, date) and not isinstance(texto, datetime) else texto.date()
    texto = str(texto).strip()
    for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y'):
        try:
            return datetime.strptime(texto, fmt).date()
        except ValueError:
            pass
    return None


def parse_fecha_hora(texto):
    if not texto:
        return None
    if isinstance(texto, datetime):
        return texto
    texto = str(texto).strip()
    for fmt in ('%Y-%m-%dT%H:%M', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%d %H:%M', '%d/%m/%Y %H:%M'):
        try:
            return datetime.strptime(texto, fmt)
        except ValueError:
            pass
    return None


def registrar_filtros(app):
    app.jinja_env.filters.update({
        'etiqueta': etiqueta, 'numero': numero, 'soles': soles, 'fecha': fecha,
        'fecha_hora': fecha_hora, 'horas': horas,
    })
