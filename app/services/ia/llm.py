"""Cliente del modelo de lenguaje (API de Gemini) con respaldo determinista (RNF-06).

Todo texto que sale hacia Gemini pasa antes por privacidad.limpiar (RNF-09).
El modelo y la dimensión de los embeddings se configuran con variables de entorno (RNF-12).
"""
import json
import logging
import math

from flask import current_app

from .. import privacidad

log = logging.getLogger(__name__)


class ErrorIA(RuntimeError):
    """La IA no respondió (sin clave, cuota agotada, sin internet o error del proveedor)."""


class ClienteGemini:
    def __init__(self, api_key, modelo, modelo_embeddings, dimension, timeout_s=30):
        self.api_key = api_key
        self.modelo = modelo
        self.modelo_embeddings = modelo_embeddings
        self.dimension = dimension
        self.timeout_s = timeout_s
        self._cliente = None
        self.enviados = []  # últimas peticiones (sin datos sensibles), útil para revisar RNF-09

    @property
    def disponible(self):
        return bool(self.api_key)

    def _c(self):
        if not self.api_key:
            raise ErrorIA('No hay clave de Gemini configurada.')
        if self._cliente is None:
            try:
                from google import genai
                from google.genai import types
                self._cliente = genai.Client(api_key=self.api_key,
                                             http_options=types.HttpOptions(timeout=self.timeout_s * 1000))
            except Exception as e:  # paquete ausente o clave mal formada
                raise ErrorIA(f'No se pudo iniciar el cliente de Gemini: {e}') from e
        return self._cliente

    def _registrar(self, texto):
        self.enviados = (self.enviados + [texto])[-20:]

    def generar(self, prompt, sistema='', json_salida=False, temperatura=0.2):
        from google.genai import types
        self._registrar(prompt)
        try:
            cfg = types.GenerateContentConfig(system_instruction=sistema or None, temperature=temperatura,
                                              response_mime_type='application/json' if json_salida else None)
            r = self._c().models.generate_content(model=self.modelo, contents=prompt, config=cfg)
            texto = r.text or ''
        except ErrorIA:
            raise
        except Exception as e:
            log.warning('Gemini falló: %s', e)
            raise ErrorIA(str(e)) from e
        if json_salida:
            try:
                return json.loads(texto)
            except ValueError as e:
                raise ErrorIA('La respuesta del modelo no es JSON válido.') from e
        return texto

    def generar_stream(self, prompt, sistema='', temperatura=0.3):
        from google.genai import types
        self._registrar(prompt)
        try:
            cfg = types.GenerateContentConfig(system_instruction=sistema or None, temperature=temperatura)
            for parte in self._c().models.generate_content_stream(model=self.modelo, contents=prompt, config=cfg):
                if parte.text:
                    yield parte.text
        except ErrorIA:
            raise
        except Exception as e:
            log.warning('Gemini (stream) falló: %s', e)
            raise ErrorIA(str(e)) from e

    def embeddings(self, textos, tipo='documento', titulo=None):
        """Vectores normalizados. gemini-embedding-2 usa prefijos de tarea; gemini-embedding-001 usa task_type."""
        from google.genai import types
        if not textos:
            return []
        if 'embedding-001' in self.modelo_embeddings:
            entradas = list(textos)
            cfg = types.EmbedContentConfig(output_dimensionality=self.dimension,
                                           task_type='RETRIEVAL_QUERY' if tipo == 'consulta' else 'RETRIEVAL_DOCUMENT')
        else:
            if tipo == 'consulta':
                entradas = [f'task: search result | query: {t}' for t in textos]
            else:
                entradas = [f'title: {titulo or "none"} | text: {t}' for t in textos]
            cfg = types.EmbedContentConfig(output_dimensionality=self.dimension)
        vectores = []
        try:
            for i in range(0, len(entradas), 50):
                r = self._c().models.embed_content(model=self.modelo_embeddings, contents=entradas[i:i + 50], config=cfg)
                vectores.extend(normalizar(e.values) for e in r.embeddings)
        except ErrorIA:
            raise
        except Exception as e:
            log.warning('Embeddings de Gemini fallaron: %s', e)
            raise ErrorIA(str(e)) from e
        return vectores


def normalizar(v):
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def coseno(a, b):
    if not a or not b or len(a) != len(b):
        return 0.0
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(x * x for x in b)) or 1.0
    return sum(x * y for x, y in zip(a, b)) / (na * nb)


def cliente():
    """Cliente único por aplicación; en las pruebas se reemplaza por uno falso."""
    ext = current_app.extensions
    if 'llm' not in ext:
        c = current_app.config
        ext['llm'] = ClienteGemini(c['GEMINI_API_KEY'], c['GEMINI_MODELO'], c['GEMINI_MODELO_EMBEDDINGS'],
                                   c['EMBEDDINGS_DIMENSION'], c['GEMINI_TIMEOUT_S'])
    return ext['llm']


def disponible():
    return cliente().disponible


def generar(prompt, sistema='', nombres=(), json_salida=False):
    return cliente().generar(privacidad.limpiar(prompt, nombres), sistema, json_salida)


def generar_stream(prompt, sistema='', nombres=()):
    return cliente().generar_stream(privacidad.limpiar(prompt, nombres), sistema)


def embeddings(textos, tipo='documento', titulo=None):
    return cliente().embeddings([privacidad.limpiar(t) for t in textos], tipo, titulo)
