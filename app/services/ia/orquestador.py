"""Orquestador del asistente (RF-028).

1. Limita la consulta a la empresa del usuario (solo carga sus activos).
2. Reconoce la intención con reglas; si no la reconoce y hay IA, le pide al LLM que elija una.
3. Deriva al agente que corresponde: registro, diagnóstico, mantenimiento o revisión y reportes.
4. Devuelve la respuesta por partes (RNF-03). Si el LLM falla, responde con el texto determinista (RNF-06).
"""
import re

from ...extensions import db
from ...models import Activo, Usuario
from . import intenciones, llm
from .agentes import diagnostico, mantenimiento, registro, reportes, vida_util
from .base import Respuesta, sugerencias

SISTEMA_REDACCION = (
    'Eres el asistente de un sistema de control de activos para pequeñas empresas de Trujillo (Perú). '
    'Reescribe la respuesta que te paso en español sencillo y amable, en pocas líneas, para un trabajador sin '
    'formación técnica. No cambies cifras, fechas, códigos ni nombres de equipos, no agregues datos que no estén '
    'en la respuesta y conserva las negritas (**texto**).')

SISTEMA_CLASIFICACION = (
    'Clasifica la consulta de un usuario de un sistema de mantenimiento de equipos. Devuelve JSON '
    '{"intencion": X}, donde X es una de: ' + ', '.join(intenciones.INTENCIONES_LLM) +
    '. Usa "fuera" si la consulta no trata de equipos, fallas, mantenimientos, lecturas, manuales, costos o indicadores.')


def _activos(usuario):
    # RF-003: el asistente solo ve los activos de la empresa del usuario
    return Activo.query.filter(Activo.empresa_id == usuario.empresa_id, Activo.estado != 'baja').order_by(Activo.codigo).all()


def _preguntar_activo(analisis, usuario, candidatos=None):
    lista = candidatos or _activos(usuario)
    return Respuesta(texto='¿De qué equipo hablas?', agente='orquestador',
                     bloques=[sugerencias(*[f'{analisis.texto.strip()} ({a.nombre})' for a in lista[:8]])])


def _no_existe(analisis, usuario):
    return Respuesta(texto=f'No encontré ningún equipo de tipo «{analisis.categoria_sin_activo}» entre los activos de tu '
                           'empresa. Estos son tus equipos registrados:', agente='orquestador',
                     bloques=[sugerencias(*[f'¿Cómo está {a.nombre.lower()}?' for a in _activos(usuario)[:8]])])


def enrutar(usuario, mensaje, estado):
    """Devuelve (Respuesta, nuevo_estado)."""
    estado = dict(estado or {})
    if (estado.get('registro') or {}).get('tipo') == 'registro':
        r = registro.continuar(mensaje, estado['registro'], usuario)
        estado['registro'] = r.estado or {}
        return r, estado

    activos = _activos(usuario)
    previo = next((a for a in activos if a.id == estado.get('activo_id')), None)
    an = intenciones.analizar(mensaje, activos, previo)
    if an.intencion == 'desconocida' and llm.disponible():
        try:
            r = llm.generar(f'Consulta: {mensaje}', SISTEMA_CLASIFICACION, _nombres(usuario), json_salida=True)
            if isinstance(r, dict) and r.get('intencion') in intenciones.INTENCIONES_LLM:
                an.intencion = r['intencion']
        except llm.ErrorIA:
            pass
    if an.activo:
        estado['activo_id'] = an.activo.id

    i = an.intencion
    necesita_activo = {'falla', 'estado'}
    if i == 'vacio':
        r = Respuesta(texto='Escribe tu pregunta sobre tus equipos.', agente='orquestador')
    elif i == 'fuera':
        r = Respuesta(texto='Esa pregunta está fuera de lo que puedo responder. Solo trabajo con la información de los '
                            'activos de tu empresa: equipos, fallas, mantenimientos, lecturas, vida útil, costos y manuales.',
                      agente='orquestador')
    elif i == 'saludo':
        r = reportes.ayuda(usuario)
    elif an.categoria_sin_activo and not an.activo and i in necesita_activo | {'mantenimiento', 'vida_util', 'manual'}:
        r = _no_existe(an, usuario)
    elif i == 'registro':
        r = registro.iniciar(an, usuario)
        estado['registro'] = r.estado or {}
    elif i == 'tabla':
        r = reportes.tabla_pedida(an, usuario)
    elif i == 'manual':
        r = diagnostico.responder_manual(an, usuario)
    elif i == 'riesgo':
        r = reportes.riesgo(an, usuario)
    elif i == 'falla':
        r = diagnostico.borrador_falla(an, usuario) if an.activo else _preguntar_activo(an, usuario, an.candidatos)
    elif i == 'vencimientos':
        r = reportes.vencimientos(an, usuario)
    elif i == 'vida_util':
        r = vida_util.responder(an, usuario)
    elif i == 'reparar':
        r = reportes.reparar(an, usuario)
    elif i == 'mantenimiento':
        r = mantenimiento.responder(an, usuario)
    elif i == 'costos':
        r = reportes.costos(an, usuario)
    elif i in ('mttd', 'ira', 'tc'):
        r = reportes.indicador(i, usuario)
    elif i == 'resumen':
        r = reportes.resumen(an, usuario)
    elif i == 'estado':
        r = reportes.estado(an, usuario) if an.activo else _preguntar_activo(an, usuario, an.candidatos)
    else:
        r = Respuesta(texto='No encontré eso en la información de tus activos. Puedo ayudarte con el estado de un equipo, '
                            'su mantenimiento, sus fallas o lo que dicen sus manuales.',
                      bloques=[sugerencias(*reportes.sugeridas(usuario))], agente='orquestador')
    return r, estado


def nombres_empresa(usuario):
    return _nombres(usuario)


def _nombres(usuario):
    return [u.nombre for u in Usuario.query.filter_by(empresa_id=usuario.empresa_id).all()]


def _numeros(texto):
    return set(re.findall(r'\d+(?:[.,]\d+)?', texto or ''))


def _trozos(texto, tam=24):
    palabras = re.split(r'(\s+)', texto)
    buf = ''
    for p in palabras:
        buf += p
        if len(buf) >= tam:
            yield buf
            buf = ''
    if buf:
        yield buf


def eventos(respuesta, nombres=(), html_bloques=None):
    """Genera los eventos que el navegador muestra mientras llegan: texto, bloques y fuente.
    No consulta la base de datos: se ejecuta mientras la respuesta se envía por partes."""
    emitido = False
    if respuesta.stream is not None:
        try:
            for parte in respuesta.stream:
                emitido = True
                yield {'t': 'texto', 'v': parte}
        except llm.ErrorIA:
            if emitido:
                yield {'t': 'texto', 'v': '\n\n(La IA dejó de responder; esto es lo que encontré en el manual.)\n\n'}
            for parte in _trozos(respuesta.texto):
                yield {'t': 'texto', 'v': parte}
            yield {'t': 'aviso', 'v': 'La IA no respondió; se muestra la respuesta sin redactar.'}
    else:
        texto = respuesta.texto
        if respuesta.redactar and llm.disponible():
            try:
                redactado = llm.generar(f'Respuesta a reescribir:\n{texto}', SISTEMA_REDACCION, nombres)
                # Si el modelo cambió alguna cifra, se usa el texto original (RNF-13)
                if redactado and _numeros(texto) <= _numeros(redactado):
                    texto = redactado.strip()
            except llm.ErrorIA:
                pass
        for parte in _trozos(texto):
            yield {'t': 'texto', 'v': parte}
    if html_bloques:
        yield {'t': 'html', 'v': html_bloques}
    elif respuesta.bloques:
        yield {'t': 'bloques', 'v': respuesta.bloques}
    if respuesta.fuente:
        yield {'t': 'fuente', 'v': respuesta.fuente}
    yield {'t': 'fin', 'agente': respuesta.agente}


_ = db