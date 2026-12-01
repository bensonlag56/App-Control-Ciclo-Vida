"""Agente de diagnóstico: posibles causas con los manuales (RF-029, RAG) y reporte de falla conversado (RF-014)."""
import os
import re

from ....models import Usuario, ahora
from ... import activos as svc_activos
from ... import propuestas as svc_prop
from ... import reglas
from .. import llm, rag
from ..base import Respuesta, enlace, propuesta

AGENTE = 'diagnostico'

SISTEMA = ('Eres el agente de diagnóstico de un sistema de mantenimiento para pequeñas empresas de Trujillo (Perú). '
           'Respondes en español sencillo, en pocas líneas, solo con la información de los fragmentos del manual que se '
           'te entregan. Cita la página entre paréntesis, por ejemplo (p. 12). Si los fragmentos no responden la '
           'pregunta, dilo y recomienda consultar a un técnico. No inventes datos, piezas ni valores.')

DETENIDO_SI = re.compile(r'se (detuvo|paro|apago)|no (enciende|arranca|prende|funciona|enfria|carga)|esta parad|detenid|no se puede usar')
DETENIDO_NO = re.compile(r'sigue (funcionando|trabajando|operando)|todavia funciona|aun funciona|pero funciona')


def _citas(resultados):
    vistas, citas = set(), []
    for r in resultados:
        f = r['fragmento']
        nombre = os.path.splitext(f.documento.nombre)[0]
        clave = (nombre, f.pagina)
        if clave not in vistas:
            vistas.add(clave)
            citas.append(f'{nombre}, p. {f.pagina}' if f.pagina else nombre)
    return citas


def _nombres_empresa(empresa_id):
    return [u.nombre for u in Usuario.query.filter_by(empresa_id=empresa_id).all()]


def posibles_causas(activo, sintomas):
    """Devuelve {'texto', 'citas', 'confianza', 'tecnico'}; nunca falla aunque la IA no responda."""
    resultados = rag.buscar(activo.empresa_id, sintomas, activo.id)
    conf = rag.confianza(resultados)
    citas = _citas(resultados)
    if not resultados:
        return {'texto': f'No hay un manual de {activo.nombre} cargado para sugerir causas. Te recomiendo consultar a un técnico.',
                'citas': [], 'confianza': 'baja', 'tecnico': True}
    texto = None
    if llm.disponible():
        contexto = '\n\n'.join(f'[p. {r["fragmento"].pagina}] {r["fragmento"].texto}' for r in resultados)
        prompt = (f'Equipo: {activo.nombre} ({activo.categoria}).\nSíntoma reportado: {sintomas}\n\n'
                  f'Fragmentos del manual:\n{contexto}\n\n'
                  'Escribe: 1) posibles causas (máximo 3) y 2) pasos de revisión seguros que el operario puede hacer, '
                  'con la página citada.')
        try:
            texto = llm.generar(prompt, SISTEMA, _nombres_empresa(activo.empresa_id))
        except llm.ErrorIA:
            texto = None
    if not texto:
        mejor = resultados[0]['fragmento']
        texto = f'Según el manual (p. {mejor.pagina}): ' + mejor.texto[:600].strip()
    tecnico = conf == 'baja'
    if tecnico:
        texto += '\n\nLa coincidencia con el manual es baja: te recomiendo consultar a un técnico.'
    return {'texto': texto, 'citas': citas, 'confianza': conf, 'tecnico': tecnico}


def responder_manual(analisis, usuario):
    a = analisis.activo
    consulta = analisis.texto
    resultados = rag.buscar(usuario.empresa_id, consulta, a.id if a else None)
    if not resultados:
        donde = f'de {a.nombre}' if a else 'de tus equipos'
        return Respuesta(texto=f'No encontré información sobre eso en los manuales {donde}. '
                               + ('Puedes cargar el manual en la ficha del equipo (pestaña Documentos).'
                                  if usuario.es_propietario else 'Pídele al propietario que cargue el manual.'),
                         agente=AGENTE)
    citas = _citas(resultados)
    fuente = 'Manuales: ' + '; '.join(citas)
    conf = rag.confianza(resultados)
    if llm.disponible():
        contexto = '\n\n'.join(f'[{r["fragmento"].documento.nombre}, p. {r["fragmento"].pagina}] {r["fragmento"].texto}'
                               for r in resultados)
        prompt = f'Pregunta del usuario: {consulta}\n\nFragmentos de los manuales:\n{contexto}\n\nResponde la pregunta.'
        try:
            gen = llm.generar_stream(prompt, SISTEMA, _nombres_empresa(usuario.empresa_id))
            return Respuesta(stream=gen, agente=AGENTE, fuente=fuente + f' · confianza {conf}',
                             texto=_respaldo(resultados))
        except llm.ErrorIA:
            pass
    return Respuesta(texto=_respaldo(resultados), agente=AGENTE, fuente=fuente + f' · confianza {conf}')


def _respaldo(resultados):
    partes = []
    for r in resultados[:2]:
        f = r['fragmento']
        partes.append(f'**{os.path.splitext(f.documento.nombre)[0]}, p. {f.pagina}:** {f.texto[:500].strip()}')
    return 'Esto dice el manual:\n\n' + '\n\n'.join(partes)


def borrador_falla(analisis, usuario):
    """Arma el reporte propuesto; nada se guarda hasta que el usuario lo confirma (RF-014, RF-030)."""
    a = analisis.activo
    texto = analisis.texto
    n = analisis.normal
    detectada = ahora()
    inicio = reglas.extraer_hora(texto, detectada) or detectada
    detenido = bool(DETENIDO_SI.search(n)) and not DETENIDO_NO.search(n)
    nivel, motivo = reglas.prioridad_falla(svc_activos.nivel(a), texto, detenido)
    p = svc_prop.crear(usuario.empresa_id, AGENTE, 'reportar_falla', f'Reporte de falla · {a.nombre}',
                       f"Inicio estimado: {inicio:%d/%m/%Y %H:%M}. Equipo detenido: {'sí' if detenido else 'no'}. "
                       f'Prioridad que se asignará: {nivel} ({motivo})',
                       {'activo_id': a.id, 'inicio_estimado': inicio.strftime('%Y-%m-%dT%H:%M'),
                        'detectada_en': detectada.strftime('%Y-%m-%dT%H:%M'), 'sintomas': texto.strip(),
                        'equipo_detenido': detenido}, solicitada_por=usuario.id)
    diag = posibles_causas(a, texto)
    td = reglas.tiempo_deteccion_horas(inicio, detectada)
    resumen = (f'Entendí que **{a.nombre}** presenta: «{texto.strip()}». Preparé el reporte; revísalo y confírmalo '
               f'para enviarlo (tiempo de detección estimado: {td:.1f} h).')
    if inicio == detectada:
        resumen += ' No indicaste desde qué hora ocurre; si lo sabes, corrígelo en el formulario.'
    resumen += '\n\n**Posibles causas y pasos de revisión** (confianza ' + diag['confianza'] + '):\n' + diag['texto']
    return Respuesta(texto=resumen, bloques=[propuesta(p), enlace('Corregir en el formulario', f'/fallas/nueva?activo_id={a.id}')],
                     agente=AGENTE, fuente=('Manual: ' + '; '.join(diag['citas'])) if diag['citas'] else 'Sin manual cargado.')
