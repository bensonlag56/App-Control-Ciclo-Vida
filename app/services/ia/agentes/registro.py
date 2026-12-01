"""Agente de registro: ficha borrador del activo conversando (RF-007)."""
import re

from ....models import ESTADOS_ACTIVO, Activo
from ... import propuestas as svc_prop
from ...formato import etiqueta
from ... import reglas
from .. import intenciones, llm
from ..base import Respuesta, propuesta, sugerencias

AGENTE = 'registro'
OBLIGATORIOS = ['categoria', 'nombre', 'estado']
PREGUNTAS = {
    'categoria': '¿Qué tipo de equipo es? (por ejemplo: lavadora industrial, vehículo, balanza)',
    'nombre': '¿Con qué nombre lo identificas? (por ejemplo: Lavadora 3)',
    'estado': '¿En qué estado está?',
    'marca': '¿Cuál es la marca? (escribe «no sé» para omitirla)',
    'ubicacion': '¿Dónde está ubicado?',
}
OPCIONALES = ['marca', 'ubicacion']
SISTEMA = ('Extrae datos de un equipo descrito por el usuario. Devuelve JSON con las claves nombre, categoria, marca, '
           'modelo, numero_serie, ubicacion, estado (operativo|en_reparacion|inactivo) y unidad_uso (horas|ciclos|km|meses). '
           'Usa null si el dato no aparece. No inventes valores.')


def _extraer_reglas(texto):
    d = {}
    cat = intenciones.categoria_de(texto)
    if cat:
        d['categoria'] = cat['categoria']
        d['unidad_uso'] = cat['unidad_uso']
        m = re.search(r'\b(' + re.escape(reglas.normalizar(cat['nombre_base']).split()[0]) + r')\s*(n[°º]?\s*)?(\d+)', reglas.normalizar(texto))
        if m:
            d['nombre'] = f"{cat['nombre_base'].split()[0]} {m.group(3)}"
    m = re.search(r'marca\s+([A-Za-z0-9ÁÉÍÓÚáéíóúñÑ\-]+)', texto)
    if m:
        d['marca'] = m.group(1)
    m = re.search(r'modelo\s+([A-Za-z0-9\-]+)', texto)
    if m:
        d['modelo'] = m.group(1)
    n = reglas.normalizar(texto)
    if 'reparacion' in n:
        d['estado'] = 'en_reparacion'
    elif 'inactivo' in n or 'no se usa' in n:
        d['estado'] = 'inactivo'
    elif 'operativo' in n or 'funciona' in n:
        d['estado'] = 'operativo'
    return {k: v for k, v in d.items() if v}


def _extraer(texto):
    d = _extraer_reglas(texto)
    if llm.disponible():
        try:
            r = llm.generar(f'Texto del usuario: {texto}', SISTEMA, json_salida=True)
            if isinstance(r, dict):
                for k, v in r.items():
                    if v and k not in d and k in ('nombre', 'categoria', 'marca', 'modelo', 'numero_serie', 'ubicacion',
                                                  'estado', 'unidad_uso'):
                        d[k] = str(v).strip()
        except llm.ErrorIA:
            pass
    if d.get('estado') not in ESTADOS_ACTIVO:
        d.pop('estado', None)
    return d


def _siguiente(d, omitidos):
    for campo in OBLIGATORIOS + OPCIONALES:
        if not d.get(campo) and campo not in omitidos:
            return campo
    return None


def _pregunta(campo, usuario):
    bloques = []
    if campo == 'estado':
        bloques.append(sugerencias('Operativo', 'En reparación', 'Inactivo'))
    if campo == 'ubicacion':
        from ....models import Empresa
        from ....extensions import db
        e = db.session.get(Empresa, usuario.empresa_id)
        bloques.append(sugerencias(*e.cfg('ubicaciones')[:4]))
    return PREGUNTAS[campo], bloques


def iniciar(analisis, usuario):
    if not usuario.es_propietario:
        return Respuesta(texto='El registro de equipos lo hace el propietario. Puedes pedirle que lo registre o reportar una falla.',
                         agente=AGENTE)
    d = _extraer(analisis.texto)
    return _avanzar(d, [], usuario)


def continuar(texto, estado, usuario):
    d = dict(estado.get('datos') or {})
    omitidos = list(estado.get('omitidos') or [])
    campo = estado.get('preguntando')
    n = reglas.normalizar(texto).strip()
    if n in ('cancelar', 'cancela', 'ya no', 'olvidalo', 'descartar'):
        return Respuesta(texto='Listo, descarté el registro. No se guardó nada.', agente=AGENTE, estado={})
    if campo:
        if n in ('no se', 'no lo se', 'omitir', 'ninguna', 'ninguno', '-') and campo in OPCIONALES:
            omitidos.append(campo)
        elif campo == 'estado':
            valor = 'en_reparacion' if 'repar' in n else 'inactivo' if 'inactiv' in n else 'operativo' if 'operativ' in n or 'funciona' in n else None
            if not valor:
                q, b = _pregunta('estado', usuario)
                return Respuesta(texto='No entendí el estado. ' + q, bloques=b, agente=AGENTE,
                                 estado={'tipo': 'registro', 'datos': d, 'omitidos': omitidos, 'preguntando': 'estado'})
            d['estado'] = valor
        elif campo == 'categoria':
            cat = intenciones.categoria_de(texto)
            d['categoria'] = cat['categoria'] if cat else texto.strip()[:50].capitalize()
            if cat and not d.get('unidad_uso'):
                d['unidad_uso'] = cat['unidad_uso']
        elif campo == 'nombre':
            # «Lavadora 3 marca Lavanor» → nombre «Lavadora 3» y la marca aparte
            d['nombre'] = (_extraer_reglas(texto).get('nombre')
                           or re.sub(r'\s+(marca|modelo|serie)\s+.*$', '', texto.strip(), flags=re.I))[:100]
        else:
            d[campo] = texto.strip()[:100]
    extra = _extraer_reglas(texto)
    for k, v in extra.items():
        d.setdefault(k, v)
    return _avanzar(d, omitidos, usuario)


def _avanzar(d, omitidos, usuario):
    campo = _siguiente(d, omitidos)
    if campo:
        q, bloques = _pregunta(campo, usuario)
        intro = 'Vamos a registrar el equipo. ' if not d else ''
        etiquetas = {'nombre': 'Nombre', 'categoria': 'Categoría', 'marca': 'Marca', 'ubicacion': 'Ubicación', 'estado': 'Estado'}
        ya = ' · '.join(f'{etiquetas[k]}: {etiqueta(d[k]) if k == "estado" else d[k]}' for k in etiquetas if d.get(k))
        texto = intro + (f'Tengo: {ya}.\n' if ya else '') + q
        return Respuesta(texto=texto, bloques=bloques, agente=AGENTE,
                         estado={'tipo': 'registro', 'datos': d, 'omitidos': omitidos, 'preguntando': campo})
    d.setdefault('unidad_uso', 'meses')
    existe = Activo.query.filter_by(empresa_id=usuario.empresa_id, nombre=d['nombre']).first()
    aviso = f'\nOjo: ya existe un activo llamado «{existe.nombre}» ({existe.codigo}).' if existe else ''
    nombres = {'nombre': 'Nombre', 'categoria': 'Categoría', 'marca': 'Marca', 'modelo': 'Modelo', 'numero_serie': 'Serie',
               'ubicacion': 'Ubicación', 'estado': 'Estado', 'unidad_uso': 'Unidad de uso'}
    detalle = ' · '.join(f'{nombres.get(k, k)}: {etiqueta(v) if k == "estado" else v}' for k, v in d.items())
    p = svc_prop.crear(usuario.empresa_id, AGENTE, 'crear_activo', f'Registrar {d["nombre"]}', detalle, d,
                       solicitada_por=usuario.id)
    return Respuesta(texto='Esta es la ficha borrador. Se guardará solo cuando confirmes el registro; luego podrás '
                           'agregar fotos, documentos y su etiqueta QR en la ficha.' + aviso,
                     bloques=[propuesta(p)], agente=AGENTE, estado={})
