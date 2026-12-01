"""Estructura común de las respuestas de los agentes."""
from dataclasses import dataclass, field


@dataclass
class Respuesta:
    texto: str = ''                  # respuesta determinista (markdown simple: **negrita**, listas con "- ")
    bloques: list = field(default_factory=list)  # bloques visuales: propuesta, tabla, sugerencias, enlace
    fuente: str = ''                 # de dónde salen los datos
    agente: str = ''
    redactar: bool = False           # el LLM puede reescribir el texto en lenguaje sencillo
    contexto: dict = None            # hechos que el LLM puede usar al redactar (ya sin datos sensibles)
    stream: object = None            # generador de texto ya producido por el LLM (p. ej. RAG de manuales)
    estado: dict = None              # estado de conversación a guardar (registro asistido)


def sugerencias(*preguntas):
    return {'tipo': 'sugerencias', 'items': [p for p in preguntas if p]}


def enlace(texto, url):
    return {'tipo': 'enlace', 'texto': texto, 'url': url}


def tabla(titulo, encabezados, filas, exportable=True, clave=None):
    return {'tipo': 'tabla', 'titulo': titulo, 'encabezados': encabezados, 'filas': filas,
            'exportable': exportable, 'clave': clave}


def propuesta(p):
    return {'tipo': 'propuesta', 'id': p.id}
