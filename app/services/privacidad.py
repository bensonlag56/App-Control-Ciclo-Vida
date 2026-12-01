"""Omisión de datos sensibles antes de enviar texto al modelo de lenguaje (RNF-09).

Se quitan montos, DNI, RUC, teléfonos, correos y nombres de personas de la empresa,
salvo que la consulta los necesite. Los cálculos de costos se hacen en Python y el
modelo solo recibe el resultado ya redactado o nada.
"""
import re

PATRONES = [
    (re.compile(r'S/\.?\s?\d+(?:[.,\s]\d{3})*(?:[.,]\d{1,2})?', re.I), '[monto]'),
    (re.compile(r'\b\d[\d.,]*\s*(?:soles|nuevos soles|d[oó]lares|usd|pen)\b', re.I), '[monto]'),
    (re.compile(r'[\w.+-]+@[\w-]+\.[\w.]+'), '[correo]'),
    (re.compile(r'\b(?:\+?51\s?)?9\d{2}[\s-]?\d{3}[\s-]?\d{3}\b'), '[teléfono]'),
    (re.compile(r'\b(?:10|15|17|20)\d{9}\b'), '[RUC]'),
    (re.compile(r'\b\d{8}\b'), '[DNI]'),
]


def limpiar(texto, nombres=()):
    """Devuelve el texto sin datos sensibles. `nombres`: nombres de personas a ocultar."""
    if not texto:
        return texto
    salida = str(texto)
    for patron, reemplazo in PATRONES:
        salida = patron.sub(reemplazo, salida)
    for nombre in sorted({n for n in nombres if n and len(n) > 2}, key=len, reverse=True):
        salida = re.sub(re.escape(nombre), '[persona]', salida, flags=re.I)
        for parte in nombre.split():
            if len(parte) > 3:
                salida = re.sub(r'\b' + re.escape(parte) + r'\b', '[persona]', salida, flags=re.I)
    return salida


def limpiar_contexto(datos, nombres=()):
    """Aplica `limpiar` a cadenas dentro de listas y diccionarios; quita claves con montos."""
    claves_monto = {'monto', 'costo', 'costo_compra', 'costo_mano_obra', 'costo_unitario', 'total', 'perdidas',
                    'telefono', 'dni', 'ruc', 'contrasena_hash', 'usuario'}
    if isinstance(datos, dict):
        return {k: limpiar_contexto(v, nombres) for k, v in datos.items() if k not in claves_monto}
    if isinstance(datos, (list, tuple)):
        return [limpiar_contexto(v, nombres) for v in datos]
    if isinstance(datos, str):
        return limpiar(datos, nombres)
    return datos
