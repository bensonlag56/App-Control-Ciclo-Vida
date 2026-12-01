"""Reconocimiento de intenciones del orquestador (determinista; el LLM solo desempata)."""
import re
from dataclasses import dataclass, field

from ..reglas import normalizar

CATEGORIAS = [
    (['lavadora'], 'Lavadora industrial', 'Lavadora', 'ciclos'),
    (['secadora'], 'Secadora industrial', 'Secadora', 'ciclos'),
    (['plancha', 'calandra'], 'Calandra', 'Plancha industrial', 'horas'),
    (['camion', 'vehiculo', 'furgon', 'camioneta', 'moto', 'auto'], 'Vehículo', 'Vehículo', 'km'),
    (['camara', 'congeladora', 'refrigeradora', 'conservadora', 'frigorifico'], 'Equipo de frío', 'Cámara frigorífica', 'horas'),
    (['balanza'], 'Balanza', 'Balanza', 'meses'),
    (['transpaleta', 'montacargas', 'estoca'], 'Equipo de carga', 'Transpaleta', 'horas'),
    (['computadora', 'laptop', 'pc', 'servidor', 'impresora'], 'Equipo de cómputo', 'Computadora', 'meses'),
    (['compresor'], 'Compresor', 'Compresor', 'horas'),
    (['caldero', 'caldera', 'boiler'], 'Caldero', 'Caldero', 'horas'),
    (['centrifugadora', 'centrifuga'], 'Centrifugadora', 'Centrifugadora', 'ciclos'),
]

FUERA = ['clima', 'futbol', 'partido', 'receta', 'politica', 'presidente', 'chiste', 'pelicula', 'musica',
         'cancion', 'horoscopo', 'noticias', 'dolar hoy', 'bitcoin', 'novia', 'tarea de', 'poema']

SINTOMAS = re.compile(r'(no (enciende|arranca|prende|seca|calienta|enfria|centrifuga|desagua|funciona|carga|imprime)|'
                      r'\bfalla\b|fallo|malogr|averi|ruido|vibra|fuga|gotea|humo|huele|olor|se detuvo|se paro|parad|'
                      r'demora|tarda|humed|chispa|recalienta|se apaga|traba|atasc|golpe)')

PATRONES = [
    ('saludo', r'^(hola|buen(os|as)( dias| tardes| noches)?|hey|que tal)\b.{0,15}$|ayuda|que puedes|que sabes hacer'),
    ('registro', r'(registr|agreg|anad|dar de alta|nuev[oa]).*(activo|equipo|lavadora|secadora|plancha|camion|vehiculo|'
                 r'camara|balanza|transpaleta|compresor|caldero|maquina|centrifug|computadora|laptop)'),
    ('tabla', r'\btabla\b|listado|lista de|exporta|excel'),
    ('manual', r'manual|que dice|como (se )?(limpi|cambi|revis|calibr|ajust|lubric)|instrucci|procedimiento'),
    ('tc', r'cumplimiento|\btc\b'),
    ('mttd', r'mttd|tiempo (medio )?de deteccion'),
    ('ira', r'\bira\b|exactitud|conteo|inventario'),
    ('riesgo', r'riesgo|mas probable|peor estado|cual.*fallar|que equipo.*fall|prioriz'),
    ('vencimientos', r'vence|vencimiento|garantia|calibracion|inspeccion|licencia|certificacion|revision tecnica|soat'),
    ('vida_util', r'vida util|cuanto (le )?queda|cuanto (va a )?durar'),
    ('reparar', r'reparar o reemplazar|conviene (reparar|reemplazar|cambiar)|reemplaz'),
    ('mantenimiento', r'mantenimiento|le toca|toca revis|proxim[oa] (revision|servicio)|preventiv'),
    ('costos', r'costo|gasto|gastado|cuanto (he|hemos) pagado|dinero|soles'),
    ('resumen', r'alerta|pendiente|que tengo|que hay hoy|resumen|novedades'),
    ('estado', r'como esta|estado|como va|como anda|situacion|informacion de|datos de|ultima lectura'),
]


@dataclass
class Analisis:
    texto: str
    normal: str
    intencion: str
    activo: object = None
    candidatos: list = field(default_factory=list)
    categoria_sin_activo: str = None


def buscar_activo(texto, activos):
    """Devuelve (activo, candidatos, categoria_no_registrada)."""
    n = normalizar(texto).replace('-', ' ')
    n2 = re.sub(r'\b(uno|dos|tres|cuatro|cinco)\b',
                lambda m: {'uno': '1', 'dos': '2', 'tres': '3', 'cuatro': '4', 'cinco': '5'}[m.group(1)], n)
    for variante in (n, n2):
        hits = [a for a in activos if normalizar(a.nombre) in variante
                or normalizar(a.codigo).replace('-', ' ') in variante
                or normalizar(a.codigo).replace('-', '') in variante.replace(' ', '')]
        if hits:
            return sorted(hits, key=lambda a: -len(a.nombre))[0], [], None
    for claves, cat, nombre, _ in CATEGORIAS:
        if any(re.search(r'\b' + k, n) for k in claves):
            varios = [a for a in activos if any(k in normalizar(a.nombre + ' ' + a.categoria) for k in claves)]
            if len(varios) == 1:
                return varios[0], [], None
            if varios:
                return None, varios, None
            return None, [], nombre.lower()
    return None, [], None


def categoria_de(texto):
    n = normalizar(texto)
    for claves, cat, nombre, unidad in CATEGORIAS:
        if any(re.search(r'\b' + k, n) for k in claves):
            return {'categoria': cat, 'nombre_base': nombre, 'unidad_uso': unidad}
    return None


def analizar(texto, activos, activo_previo=None):
    n = normalizar(texto).strip()
    activo, candidatos, sin = buscar_activo(texto, activos)
    if activo is None and not candidatos and activo_previo is not None and re.search(r'\b(su|sus|le|lo|este|ese|esa|esta|eso|ahi)\b', n):
        activo = activo_previo
    if not n:
        intencion = 'vacio'
    elif any(f in n for f in FUERA):
        intencion = 'fuera'
    else:
        intencion = None
        for nombre, patron in PATRONES:
            if nombre == 'registro' and SINTOMAS.search(n):
                continue
            if re.search(patron, n):
                intencion = nombre
                break
        if intencion in (None, 'estado') and SINTOMAS.search(n) and not re.search(r'como esta|estado', n):
            intencion = 'falla'
        if intencion is None:
            intencion = 'estado' if activo else 'desconocida'
    return Analisis(texto=texto, normal=n, intencion=intencion, activo=activo, candidatos=candidatos,
                    categoria_sin_activo=sin)


INTENCIONES_LLM = ['estado', 'falla', 'manual', 'mantenimiento', 'vida_util', 'vencimientos', 'costos', 'riesgo',
                   'resumen', 'tabla', 'registro', 'mttd', 'ira', 'tc', 'fuera']