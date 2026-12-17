"""Apoyo para las pruebas unitarias: ficha de cada caso y registro de lo esperado y lo obtenido.

Cada prueba se declara con @caso(...) y compara valores con `cp`. Lo que se exporta como
«resultado obtenido» es el valor que devolvió el sistema en esa ejecución, no un texto fijo.
"""
import functools
from datetime import date, datetime
from decimal import Decimal

from app.services.activos import ErrorValidacion

MODULOS = {
    'REG': 'Reglas de negocio', 'AUT': 'Autenticación', 'USU': 'Usuarios y configuración', 'ACT': 'Activos',
    'IMP': 'Importación y códigos QR', 'FAL': 'Fallas', 'LEC': 'Lecturas de uso', 'CON': 'Conteo físico',
    'MAN': 'Mantenimiento', 'REC': 'Técnicos, repuestos y vencimientos', 'ALE': 'Alertas', 'COS': 'Costos',
    'IND': 'Indicadores y reportes', 'ASI': 'Asistente de IA', 'PRI': 'Privacidad, formatos y archivos',
    'API': 'API y sincronización',
}


def caso(codigo, requisito, componente, descripcion, entrada, si_falla=''):
    """Ficha del caso. `si_falla` explica el defecto y solo se exporta cuando la prueba no pasa."""
    def decorador(func):
        @functools.wraps(func)
        def envoltura(*args, **kwargs):
            func(*args, **kwargs)
            kwargs['cp'].finalizar()
        envoltura.ficha = {'codigo': codigo, 'modulo': MODULOS[codigo.split('-')[0]], 'requisito': requisito,
                           'componente': componente, 'descripcion': descripcion, 'entrada': entrada,
                           'si_falla': si_falla}
        return envoltura
    return decorador


def texto(valor):
    if valor is None:
        return 'ninguno'
    if isinstance(valor, bool):
        return 'sí' if valor else 'no'
    if isinstance(valor, datetime):
        return valor.strftime('%d/%m/%Y %H:%M')
    if isinstance(valor, date):
        return valor.strftime('%d/%m/%Y')
    if isinstance(valor, (float, Decimal)):
        return f'{float(valor):.10g}'
    if isinstance(valor, (list, tuple, set)):
        return '[' + ', '.join(texto(v) for v in (sorted(valor) if isinstance(valor, set) else valor)) + ']'
    if isinstance(valor, dict):
        return '{' + ', '.join(f'{k}: {texto(v)}' for k, v in valor.items()) + '}'
    return str(valor)


def _iguales(a, b):
    if isinstance(a, (int, float, Decimal)) and isinstance(b, (int, float, Decimal)):
        return abs(float(a) - float(b)) < 0.005
    return a == b


class Comprobador:
    """Reúne las comparaciones de un caso y al final informa todas las que no coinciden."""

    def __init__(self):
        self.esperado, self.obtenido, self.diferencias = [], [], []

    def igual(self, nombre, obtenido, esperado):
        self._anotar(nombre, texto(obtenido), texto(esperado), _iguales(obtenido, esperado))

    def contiene(self, nombre, cadena, fragmento):
        cadena = str(cadena)
        esta = fragmento in cadena
        visto = f'contiene «{fragmento}»' if esta else ('«' + cadena[:150] + '»' if len(cadena) <= 400 else f'no contiene «{fragmento}»')
        self._anotar(nombre, visto, f'contiene «{fragmento}»', esta)

    def no_contiene(self, nombre, cadena, fragmento):
        esta = fragmento in str(cadena)
        self._anotar(nombre, f'{"" if esta else "no "}contiene «{fragmento}»', f'no contiene «{fragmento}»', not esta)

    def _anotar(self, nombre, obtenido, esperado, bien):
        self.esperado.append(f'{nombre}: {esperado}')
        self.obtenido.append(f'{nombre}: {obtenido}')
        if not bien:
            self.diferencias.append(f'{nombre}: se esperaba {esperado} y se obtuvo {obtenido}')

    def finalizar(self):
        assert self.esperado, 'La prueba no comparó ningún valor.'
        assert not self.diferencias, ' | '.join(self.diferencias)


def errores_de(func, *args, **kwargs):
    """Ejecuta la función y devuelve los errores de validación ({} si los datos se aceptaron)."""
    try:
        func(*args, **kwargs)
    except ErrorValidacion as e:
        return e.errores
    return {}
