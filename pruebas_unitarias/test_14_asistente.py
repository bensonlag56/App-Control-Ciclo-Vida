"""Módulo: asistente de IA (app/services/ia, app/services/propuestas.py). Gemini se reemplaza por un modelo falso."""
from app.extensions import db
from app.models import Activo, Documento, Falla, OrdenTrabajo, Propuesta, ahora
from app.services import propuestas
from app.services.ia import intenciones, llm, orquestador, rag
from app.services.ia.agentes import diagnostico, reportes
from app.services.ia.base import Respuesta
from app.test.conftest import LLMFalso, crear_activo

from .soporte import caso, errores_de

MANUAL = ('--- página 9 ---\nLimpie el filtro de pelusa al final de cada jornada.\n'
          '--- página 18 ---\nRuido metálico: revise los rodamientos del tambor y la correa.')


def _manual(a, u):
    d = Documento(activo_id=a.id, tipo='manual', url_archivo='x', subido_por=u.id, nombre='Manual SD-30.txt', content_type='text/plain')
    db.session.add(d)
    db.session.flush()
    r = rag.indexar(d, MANUAL.encode())
    db.session.flush()
    return r


def _respuesta(r):
    return ''.join(e['v'] for e in orquestador.eventos(r) if e['t'] == 'texto')


@caso('ASI-01', 'RF-028', 'intenciones.analizar', 'Reconoce la intención de la consulta', 'Seis consultas frecuentes')
def test_asi_01(cp, empresa):
    acts = [crear_activo(empresa[1])]
    for t, i in (('¿Cómo está la secadora 1?', 'estado'), ('La secadora 1 hace un ruido metálico', 'falla'),
                 ('¿Cuándo le toca mantenimiento?', 'mantenimiento'), ('Tabla de gastos por activo', 'tabla'),
                 ('¿Qué dice el manual sobre el filtro?', 'manual'), ('¿Quién ganó el partido?', 'fuera')):
        cp.igual(t, intenciones.analizar(t, acts).intencion, i)


@caso('ASI-02', 'RF-028', 'intenciones.buscar_activo', 'Identifica el activo por nombre, código o número en letras', '«secadora dos», «SEC-01» y «la secadora» con dos registradas')
def test_asi_02(cp, empresa):
    acts = [crear_activo(empresa[1]), crear_activo(empresa[1], nombre='Secadora 2')]
    cp.igual('secadora dos', intenciones.buscar_activo('la secadora dos', acts)[0].nombre, 'Secadora 2')
    cp.igual('SEC-01', intenciones.buscar_activo('estado de SEC-01', acts)[0].nombre, 'Secadora 1')
    cp.igual('la secadora, candidatos', len(intenciones.buscar_activo('la secadora', acts)[1]), 2)


@caso('ASI-03', 'RF-014', 'intenciones.buscar_activo', 'No confunde un equipo con otro de número parecido', '«La secadora 10 hace ruido» con solo la Secadora 1 registrada',
      si_falla='«Secadora 1» coincide con el inicio de «secadora 10». El asistente prepara el reporte de falla para el equipo equivocado.')
def test_asi_03(cp, empresa):
    a, _, _ = intenciones.buscar_activo('La secadora 10 hace ruido', [crear_activo(empresa[1])])
    cp.igual('activo elegido', a and a.nombre, None)


@caso('ASI-04', 'RF-028', 'intenciones.categoria_de', 'No interpreta «motor» como un vehículo', '«El motor hace ruido»',
      si_falla='La clave «moto» coincide con el inicio de «motor». El asistente responde que no encontró ningún vehículo.')
def test_asi_04(cp, app):
    r = intenciones.categoria_de('El motor hace ruido')
    cp.igual('categoría', r and r['categoria'], None)


@caso('ASI-05', 'RF-029', 'rag.extraer_texto / fragmentar', 'Divide el manual conservando el número de página', 'Manual de 2 páginas; texto de 3 200 caracteres')
def test_asi_05(cp, app):
    cp.igual('páginas', [p for p, _ in rag.extraer_texto(MANUAL.encode(), 'text/plain')], [9, 18])
    partes = rag.fragmentar([(1, 'palabra ' * 400)], 900, 150)
    cp.igual('ningún fragmento supera 900', all(len(t) <= 900 for _, t in partes), True)


@caso('ASI-06', 'RNF-06', 'rag.buscar', 'Busca en el manual por palabras cuando no hay IA', '«¿cada cuánto limpio el filtro de pelusa?»')
def test_asi_06(cp, empresa):
    a = crear_activo(empresa[1])
    cp.igual('fragmentos indexados, con embeddings', _manual(a, empresa[1]), (2, False))
    r = rag.buscar(empresa[0].id, '¿cada cuánto limpio el filtro de pelusa?', a.id)
    cp.igual('método', r[0]['metodo'], 'palabras')
    cp.igual('página', r[0]['fragmento'].pagina, 9)


@caso('ASI-07', 'RF-029', 'rag.buscar', 'Busca por significado con IA y no mezcla empresas', '«ruido metálico en el tambor» desde A y desde B (modelo falso)')
def test_asi_07(cp, empresa, otra_empresa, llm_falso):
    a = crear_activo(empresa[1])
    _manual(a, empresa[1])
    r = rag.buscar(empresa[0].id, 'ruido metálico en el tambor', a.id)
    cp.igual('método', r[0]['metodo'], 'vector')
    cp.igual('página', r[0]['fragmento'].pagina, 18)
    cp.igual('resultados para B', len(rag.buscar(otra_empresa[0].id, 'ruido metálico en el tambor')), 0)


@caso('ASI-08', 'RF-029', 'diagnostico.posibles_causas', 'Recomienda un técnico si no hay manual', 'Activo sin manual, síntoma «vibra»')
def test_asi_08(cp, empresa):
    d = diagnostico.posibles_causas(crear_activo(empresa[1]), 'vibra')
    cp.igual('confianza', d['confianza'], 'baja')
    cp.contiene('texto', d['texto'], 'consultar a un técnico')


@caso('ASI-09', 'RF-030', 'diagnostico.borrador_falla', 'Prepara el reporte sin guardarlo hasta la confirmación', '«La secadora 1 no enciende desde hace 2 horas»')
def test_asi_09(cp, empresa):
    op = empresa[2]
    an = intenciones.analizar('La secadora 1 no enciende desde hace 2 horas', [crear_activo(empresa[1])])
    diagnostico.borrador_falla(an, op)
    cp.igual('fallas antes de confirmar', Falla.query.count(), 0)
    propuestas.aprobar(Propuesta.query.one(), op)
    f = Falla.query.one()
    cp.igual('fallas después', Falla.query.count(), 1)
    cp.igual('origen', f.origen, 'asistente')
    cp.igual('equipo detenido', f.equipo_detenido, True)
    cp.igual('tiempo de detección (h)', round(f.tiempo_deteccion_h), 2)


@caso('ASI-10', 'RF-007', 'orquestador.enrutar', 'Registra un equipo conversando y pide confirmación', 'Lavadora nueva; «Lavadora 3 marca Lavanor»; «operativo»; «Local principal»')
def test_asi_10(cp, empresa):
    p, estado = empresa[1], {}
    for m in ('Quiero registrar una lavadora nueva', 'Lavadora 3 marca Lavanor', 'operativo', 'Local principal'):
        _, estado = orquestador.enrutar(p, m, estado)
    cp.igual('activos antes de confirmar', Activo.query.count(), 0)
    propuestas.aprobar(Propuesta.query.one(), p)
    a = Activo.query.one()
    cp.igual('ficha', [a.nombre, a.marca, a.estado, a.ubicacion], ['Lavadora 3', 'Lavanor', 'operativo', 'Local principal'])


@caso('ASI-11', 'RF-030', 'propuestas.aprobar', 'Solo el propietario aprueba una orden y solo una vez', 'Propuesta de orden: operario, propietario y segunda aprobación')
def test_asi_11(cp, empresa):
    e, p, op = empresa
    pr = propuestas.crear(e.id, 'mantenimiento', 'crear_orden', 'Preventivo', '', {'activo_id': crear_activo(p).id, 'fecha_programada': ahora().date().isoformat()})
    cp.igual('operario', list(errores_de(propuestas.aprobar, pr, op)), ['permiso'])
    propuestas.aprobar(pr, p)
    cp.igual('segunda aprobación', list(errores_de(propuestas.aprobar, pr, p)), ['permiso'])
    cp.igual('órdenes creadas', OrdenTrabajo.query.count(), 1)


@caso('ASI-12', 'RF-030', 'propuestas.rechazar', 'Una propuesta rechazada no cambia los datos', 'Rechazo con motivo «ya se hizo»')
def test_asi_12(cp, empresa):
    e, p, _ = empresa
    pr = propuestas.crear(e.id, 'mantenimiento', 'crear_orden', 'Preventivo', '', {'activo_id': crear_activo(p).id, 'fecha_programada': '2026-12-01'})
    propuestas.rechazar(pr, p, 'ya se hizo')
    cp.igual('estado', pr.estado, 'rechazada')
    cp.igual('motivo', pr.motivo, 'ya se hizo')
    cp.igual('órdenes creadas', OrdenTrabajo.query.count(), 0)


@caso('ASI-13', 'RNF-08', 'agentes.reportes', 'El operario no obtiene montos por el asistente', '«Tabla de gastos» y «¿Cuánto he gastado?»')
def test_asi_13(cp, empresa):
    crear_activo(empresa[1])
    cp.contiene('tabla', orquestador.enrutar(empresa[2], 'Tabla de gastos', {})[0].texto, 'solo la ve el propietario')
    cp.contiene('gasto', orquestador.enrutar(empresa[2], '¿Cuánto he gastado?', {})[0].texto, 'solo la ve el propietario')
    cp.igual('tipo de tabla', reportes.tipo_tabla('tabla de gastos'), 'gastos')


@caso('ASI-14', 'RNF-06', 'orquestador.eventos', 'Responde aunque la IA falle', 'Modelo falso que devuelve «cuota agotada»')
def test_asi_14(cp, app):
    app.extensions['llm'] = LLMFalso(falla=True)
    cp.igual('respuesta', _respuesta(Respuesta(texto='La secadora está operativa.', redactar=True)), 'La secadora está operativa.')
    cp.igual('IA marcada como disponible', llm.disponible(), True)


@caso('ASI-15', 'RNF-13', 'orquestador.eventos', 'Descarta la redacción de la IA si cambia una cifra', 'Original «MTTD de 4 h»; la IA responde «MTTD de 9 h»')
def test_asi_15(cp, app):
    app.extensions['llm'] = LLMFalso(respuesta='El MTTD es de 9 h.')
    cp.igual('respuesta', _respuesta(Respuesta(texto='MTTD de 4 h.', redactar=True)), 'MTTD de 4 h.')


@caso('ASI-16', 'RNF-13', 'orquestador.eventos', 'Descarta la redacción de la IA si agrega una cifra', 'Original «MTTD de 4 h»; la IA agrega «y bajará a 1 h»',
      si_falla='Solo se revisa que las cifras originales sigan presentes, no que aparezcan otras. Una cifra inventada por el modelo llega al usuario.')
def test_asi_16(cp, app):
    app.extensions['llm'] = LLMFalso(respuesta='El MTTD es de 4 h y bajará a 1 h.')
    cp.igual('respuesta', _respuesta(Respuesta(texto='MTTD de 4 h.', redactar=True)), 'MTTD de 4 h.')
