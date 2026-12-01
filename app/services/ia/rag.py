"""RAG de manuales y fichas técnicas.

Solo los documentos (texto no estructurado) pasan por recuperación semántica. Los datos de
activos, fallas, lecturas y órdenes se consultan con SQL por los agentes deterministas, para que
las cifras sean exactas y verificables (RNF-13).

Flujo: extraer texto (PDF o TXT) → fragmentar con solape → embeddings de Gemini → pgvector en Neon.
Búsqueda: similitud coseno con pgvector; si la IA no está disponible, búsqueda por palabras (RNF-06).
"""
import math
import re
from collections import Counter
from io import BytesIO

from flask import current_app

from ...extensions import db
from ...models import Activo, Documento, FragmentoDocumento
from .. import reglas
from . import llm

PALABRAS_VACIAS = set('''a al algo como con contra cual cuando de del desde donde el ella ellas ellos en entre era es esa
ese eso esta este esto estos fue ha hay la las le les lo los mas me mi mis muy no nos o os para pero por que qué se ser
si sin sobre su sus te tiene tu un una uno unos y ya debo hacer hago puedo tengo esta estan equipo maquina'''.split())


def extraer_texto(datos, content_type='', nombre=''):
    """Devuelve [(pagina, texto)]. Admite PDF con texto y archivos de texto plano."""
    nombre = (nombre or '').lower()
    if 'pdf' in (content_type or '') or nombre.endswith('.pdf'):
        from pypdf import PdfReader
        lector = PdfReader(BytesIO(datos))
        return [(i + 1, (p.extract_text() or '').strip()) for i, p in enumerate(lector.pages)]
    if (content_type or '').startswith('text/') or nombre.endswith(('.txt', '.md')):
        texto = datos.decode('utf-8', errors='replace')
        # Separadores «--- página N ---» conservan el número real de página; si no hay, se usa \f o una sola página
        partes = re.split(r'(?:^|\n)\s*-{3,}\s*p[aá]gina\s*(\d+)\s*-{3,}\s*\n', texto, flags=re.I)
        if len(partes) > 1:
            paginas = [(1, partes[0].strip())] if partes[0].strip() else []
            paginas += [(int(n), t.strip()) for n, t in zip(partes[1::2], partes[2::2])]
            return paginas
        return [(i + 1, p.strip()) for i, p in enumerate(texto.split('\f'))]
    return []


def fragmentar(paginas, tamano=900, solape=150):
    """Corta por párrafos sin pasar de `tamano` caracteres, con `solape` entre fragmentos."""
    fragmentos = []
    for pagina, texto in paginas:
        texto = re.sub(r'[ \t]+', ' ', texto or '').strip()
        if not texto:
            continue
        parrafos = [p.strip() for p in re.split(r'\n\s*\n|\n(?=\d+[.)] )', texto) if p.strip()]
        actual = ''
        for p in parrafos:
            while len(p) > tamano:
                corte = p.rfind(' ', tamano // 2, tamano)
                if corte <= 0:
                    corte = tamano
                if actual:
                    fragmentos.append((pagina, actual))
                    actual = ''
                fragmentos.append((pagina, p[:corte].strip()))
                inicio = corte - solape if corte - solape > tamano // 4 else corte
                p = p[inicio:].strip()
            if len(actual) + len(p) + 1 > tamano and actual:
                fragmentos.append((pagina, actual))
                actual = actual[-solape:].lstrip() + ' ' + p if solape else p
            else:
                actual = (actual + '\n' + p).strip()
        if actual:
            fragmentos.append((pagina, actual))
    return fragmentos


def indexar(documento, datos):
    """Crea los fragmentos del documento. Devuelve (cantidad, con_embeddings)."""
    cfg = current_app.config
    FragmentoDocumento.query.filter_by(documento_id=documento.id).delete()
    paginas = extraer_texto(datos, documento.content_type, documento.nombre)
    partes = fragmentar(paginas, cfg['RAG_TAMANO_FRAGMENTO'], cfg['RAG_SOLAPE'])
    vectores = [None] * len(partes)
    con_emb = False
    if partes and llm.disponible():
        try:
            vectores = llm.embeddings([t for _, t in partes], 'documento', documento.nombre)
            con_emb = True
        except llm.ErrorIA:
            vectores = [None] * len(partes)
    activo = documento.activo
    for i, ((pagina, texto), vec) in enumerate(zip(partes, vectores)):
        db.session.add(FragmentoDocumento(documento_id=documento.id, empresa_id=activo.empresa_id,
                                          activo_id=activo.id, pagina=pagina, orden=i, texto=texto, embedding=vec))
    documento.para_asistente = bool(partes)
    return len(partes), con_emb


def completar_embeddings(empresa_id, limite=200):
    """Calcula los embeddings que faltan (por ejemplo, si Gemini no respondió al subir el manual)."""
    pendientes = FragmentoDocumento.query.filter_by(empresa_id=empresa_id, embedding=None).limit(limite).all()
    if not pendientes or not llm.disponible():
        return 0
    vectores = llm.embeddings([f.texto for f in pendientes], 'documento')
    for f, v in zip(pendientes, vectores):
        f.embedding = v
    return len(pendientes)


def _tokens(texto):
    return [t for t in re.findall(r'[a-z0-9ñ]+', reglas.normalizar(texto)) if len(t) > 2 and t not in PALABRAS_VACIAS]


def _por_palabras(consulta, fragmentos, k):
    """BM25 simplificado sobre los fragmentos del activo o la empresa."""
    q = _tokens(consulta)
    if not q or not fragmentos:
        return []
    docs = [Counter(_tokens(f.texto)) for f in fragmentos]
    n = len(docs)
    promedio = sum(sum(d.values()) for d in docs) / n or 1
    resultados = []
    for f, d in zip(fragmentos, docs):
        largo = sum(d.values()) or 1
        score, cubiertos = 0.0, 0
        for t in set(q):
            df = sum(1 for x in docs if t in x)
            tf = d.get(t, 0)
            if not tf:
                continue
            cubiertos += 1
            idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
            score += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * largo / promedio))
        if score > 0:
            resultados.append((f, score, cubiertos / len(set(q))))
    resultados.sort(key=lambda x: -x[1])
    return [{'fragmento': f, 'score': round(cob, 3), 'metodo': 'palabras'} for f, _, cob in resultados[:k]]


def buscar(empresa_id, consulta, activo_id=None, k=None):
    """Devuelve [{'fragmento', 'score' (0-1), 'metodo'}], siempre dentro de la empresa (RF-003)."""
    k = k or current_app.config['RAG_RESULTADOS']
    base = FragmentoDocumento.query.filter(FragmentoDocumento.empresa_id == empresa_id)
    if activo_id:
        base = base.filter(FragmentoDocumento.activo_id == activo_id)
    if llm.disponible():
        try:
            vq = llm.embeddings([consulta], 'consulta')[0]
            con_vec = base.filter(FragmentoDocumento.embedding.isnot(None))
            if current_app.config.get('USAR_PGVECTOR') and db.engine.dialect.name == 'postgresql':
                from pgvector.sqlalchemy import Vector as PgVector
                distancia = FragmentoDocumento.embedding.op('<=>', return_type=db.Float)(
                    db.cast(vq, PgVector(current_app.config['EMBEDDINGS_DIMENSION'])))
                filas = con_vec.add_columns(distancia.label('d')).order_by('d').limit(k).all()
                resultados = [{'fragmento': f, 'score': round(1 - float(d), 3), 'metodo': 'vector'} for f, d in filas]
            else:
                todos = con_vec.all()
                puntuados = sorted(((f, llm.coseno(vq, f.embedding)) for f in todos), key=lambda x: -x[1])[:k]
                resultados = [{'fragmento': f, 'score': round(s, 3), 'metodo': 'vector'} for f, s in puntuados]
            if resultados:
                return resultados
        except llm.ErrorIA:
            pass
    return _por_palabras(consulta, base.all(), k)


def confianza(resultados):
    """alta, media o baja según la similitud del mejor fragmento."""
    if not resultados:
        return 'baja'
    s = resultados[0]['score']
    if resultados[0]['metodo'] == 'vector':
        return 'alta' if s >= 0.75 else 'media' if s >= 0.6 else 'baja'
    return 'alta' if s >= 0.75 else 'media' if s >= 0.5 else 'baja'


def manuales_de(activo_id):
    return Documento.query.filter_by(activo_id=activo_id, para_asistente=True).all()


def activos_con_manual(empresa_id):
    return (Activo.query.join(Documento).filter(Activo.empresa_id == empresa_id, Documento.para_asistente.is_(True))
            .distinct().all())
