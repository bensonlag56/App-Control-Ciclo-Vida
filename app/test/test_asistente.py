"""Asistente (RF-028), falla conversada (RF-014), registro conversado (RF-007), diagnóstico con RAG (RF-029),
aprobaciones (RF-030), tablas (RF-036), tolerancia a fallos de la IA (RNF-06) y privacidad ante el LLM (RNF-09)."""
import json
from io import BytesIO

from app.extensions import db
from app.models import Activo, Documento, Falla, FragmentoDocumento, Propuesta
from app.services import privacidad
from app.services.ia import intenciones, orquestador, rag

from .conftest import LLMFalso, crear_activo, entrar


def _chat(cliente, mensaje):
    r = cliente.post('/asistente/mensaje', json={'mensaje': mensaje})
    assert r.status_code == 200 and r.mimetype == 'application/x-ndjson'
    eventos = [json.loads(x) for x in r.get_data(as_text=True).splitlines() if x.strip()]
    assert eventos[-1]['t'] == 'fin'
    texto = ''.join(e['v'] for e in eventos if e['t'] == 'texto')
    html = ''.join(e['v'] for e in eventos if e['t'] == 'html')
    return texto, html, eventos


def _manual(activo, usuario, texto):
    d = Documento(activo_id=activo.id, tipo='manual', url_archivo='x', subido_por=usuario.id, nombre='Manual SD-30.txt',
                  content_type='text/plain')
    db.session.add(d)
    db.session.flush()
    rag.indexar(d, texto.encode())
    db.session.commit()
    return d


MANUAL = ('--- página 9 ---\nLimpieza del filtro de pelusa. Limpie el filtro de pelusa al final de cada jornada.\n'
          '--- página 18 ---\nRuidos y vibraciones. Ruido metálico: revise los rodamientos del tambor y la correa.\n'
          '--- página 22 ---\nEl equipo no enciende. Verifique la alimentación eléctrica y el fusible.')


# ---------------------------------------------------------------- Orquestador
def test_reconocimiento_de_intenciones(app, empresa):
    _, prop, _ = empresa
    acts = [crear_activo(prop), crear_activo(prop, nombre='Lavadora 1', categoria='Lavadora industrial')]
    casos = {'¿Cómo está la secadora 1?': 'estado', 'La secadora 1 hace un ruido metálico desde las 9': 'falla',
             '¿Cuándo le toca mantenimiento a la lavadora 1?': 'mantenimiento', 'Tabla de gastos por activo': 'tabla',
             '¿Qué dice el manual sobre el filtro?': 'manual', 'Quiero registrar un equipo nuevo': 'registro',
             '¿Cuál es el cumplimiento del preventivo?': 'tc', '¿Quién ganó el partido?': 'fuera',
             '¿Cuánta vida útil le queda a la lavadora 1?': 'vida_util', '¿Qué equipo tiene más riesgo de fallar?': 'riesgo'}
    for texto, esperado in casos.items():
        assert intenciones.analizar(texto, acts).intencion == esperado, texto
    assert intenciones.analizar('La secadora 1 hace ruido', acts).activo.nombre == 'Secadora 1'
    assert intenciones.analizar('la secadora dos', acts + [crear_activo(prop, nombre='Secadora 2')]).activo.nombre == 'Secadora 2'


def test_respuesta_por_partes_sin_ia(cliente, empresa):
    _, prop, _ = empresa
    crear_activo(prop)
    entrar(cliente, 'operario')
    texto, _, eventos = _chat(cliente, '¿Cómo está la secadora 1?')
    assert 'Secadora 1' in texto and 'operativo' in texto
    assert sum(1 for e in eventos if e['t'] == 'texto') > 1  # llega en varias partes (RNF-03)


def test_fuera_de_ambito(cliente, empresa):
    entrar(cliente, 'operario')
    texto, _, _ = _chat(cliente, '¿Quién ganó el partido de fútbol?')
    assert 'fuera de lo que puedo responder' in texto


# ---------------------------------------------------------------- Falla conversada (RF-014)
def test_falla_por_el_asistente_se_confirma(cliente, empresa):
    _, prop, op = empresa
    a = crear_activo(prop)
    _manual(a, prop, MANUAL)
    entrar(cliente, 'operario')
    texto, html, _ = _chat(cliente, 'La secadora 1 hace un ruido metálico desde las 9')
    assert 'Preparé el reporte' in texto and 'rodamientos' in texto and 'p. 18' in texto
    assert Falla.query.count() == 0  # no se guarda sin confirmar
    p = Propuesta.query.filter_by(tipo='reportar_falla').one()
    assert 'Confirmar y enviar' in html
    r = cliente.post(f'/asistente/propuestas/{p.id}/aprobar', headers={'X-Requested-With': 'fetch'})
    assert r.status_code == 200
    f = Falla.query.one()
    assert f.origen == 'asistente' and f.inicio_estimado.hour == 9 and f.activo_id == a.id


# ---------------------------------------------------------------- Registro conversado (RF-007)
def test_registro_conversado(cliente, empresa):
    entrar(cliente, 'propietario')
    _chat(cliente, 'Quiero registrar una lavadora nueva')
    texto, _, _ = _chat(cliente, 'Lavadora 3 marca Lavanor')
    assert 'estado' in texto.lower()
    _chat(cliente, 'operativo')
    texto, html, _ = _chat(cliente, 'Local principal')
    assert 'ficha borrador' in texto and Activo.query.count() == 0
    p = Propuesta.query.filter_by(tipo='crear_activo').one()
    cliente.post(f'/asistente/propuestas/{p.id}/aprobar')
    a = Activo.query.one()
    assert (a.nombre, a.categoria, a.marca, a.estado, a.unidad_uso) == ('Lavadora 3', 'Lavadora industrial', 'Lavanor', 'operativo', 'ciclos')


def test_operario_no_registra_activos_por_chat(cliente, empresa):
    entrar(cliente, 'operario')
    texto, _, _ = _chat(cliente, 'Quiero registrar un equipo nuevo')
    assert 'lo hace el propietario' in texto


# ---------------------------------------------------------------- Tablas a pedido (RF-036)
def test_tabla_y_exportacion(cliente, empresa):
    _, prop, _ = empresa
    crear_activo(prop)
    entrar(cliente, 'propietario')
    texto, html, _ = _chat(cliente, 'Tabla de gastos por activo')
    assert 'Exportar a Excel' in html and 'Secadora 1' in html
    r = cliente.get('/asistente/tabla/gastos.xlsx')
    assert r.status_code == 200 and r.data[:2] == b'PK'
    cliente.get('/logout')
    entrar(cliente.application.test_client(), 'operario')


def test_operario_no_ve_tablas_con_montos(cliente, empresa):
    entrar(cliente, 'operario')
    texto, _, _ = _chat(cliente, 'Tabla de gastos por activo')
    assert 'solo la ve el propietario' in texto
    assert cliente.get('/asistente/tabla/gastos.xlsx').status_code == 403


# ---------------------------------------------------------------- RAG
def test_fragmentacion_por_paginas():
    paginas = rag.extraer_texto(MANUAL.encode(), 'text/plain', 'm.txt')
    assert [p for p, _ in paginas] == [9, 18, 22]
    partes = rag.fragmentar([(1, 'palabra ' * 400)], tamano=900, solape=150)
    assert len(partes) >= 3 and all(len(t) <= 900 for _, t in partes)


def test_busqueda_por_palabras_sin_ia(app, empresa):
    _, prop, _ = empresa
    a = crear_activo(prop)
    _manual(a, prop, MANUAL)
    r = rag.buscar(a.empresa_id, '¿cada cuánto limpio el filtro de pelusa?', a.id)
    assert r[0]['metodo'] == 'palabras' and 'pelusa' in r[0]['fragmento'].texto


def test_busqueda_semantica_con_embeddings(app, empresa, llm_falso):
    _, prop, _ = empresa
    a = crear_activo(prop)
    _manual(a, prop, MANUAL)
    assert all(f.embedding is not None for f in FragmentoDocumento.query.all())
    r = rag.buscar(a.empresa_id, 'ruido metálico en el tambor', a.id)
    assert r[0]['metodo'] == 'vector' and 'rodamientos' in r[0]['fragmento'].texto


def test_rag_no_mezcla_empresas(app, empresa, otra_empresa):
    _, prop, _ = empresa
    _, prop_b, _ = otra_empresa
    a = crear_activo(prop)
    _manual(a, prop, MANUAL)
    assert rag.buscar(prop_b.empresa_id, 'filtro de pelusa') == []


def test_manual_con_ia_responde_por_partes_y_cita(cliente, empresa, llm_falso):
    _, prop, _ = empresa
    a = crear_activo(prop)
    _manual(a, prop, MANUAL)
    entrar(cliente, 'operario')
    texto, _, eventos = _chat(cliente, '¿Qué dice el manual sobre el filtro de pelusa?')
    assert texto == 'Según el manual (p. 9), limpie el filtro de pelusa.'
    assert any(e['t'] == 'fuente' and 'Manual SD-30, p. 9' in e['v'] for e in eventos)


# ---------------------------------------------------------------- RNF-06 y RNF-09
def test_si_la_ia_falla_el_asistente_responde_igual(cliente, empresa, app):
    _, prop, _ = empresa
    a = crear_activo(prop)
    _manual(a, prop, MANUAL)
    app.extensions['llm'] = LLMFalso(falla=True)
    entrar(cliente, 'operario')
    texto, _, _ = _chat(cliente, '¿Qué dice el manual sobre el filtro de pelusa?')
    assert 'pelusa' in texto
    texto, _, _ = _chat(cliente, '¿Cómo está la secadora 1?')
    assert 'Secadora 1' in texto


def test_el_llm_no_puede_cambiar_cifras(cliente, empresa, app):
    _, prop, _ = empresa
    crear_activo(prop)
    app.extensions['llm'] = LLMFalso(respuesta='La secadora está bien y le quedan 99 años.')
    entrar(cliente, 'operario')
    texto, _, _ = _chat(cliente, '¿Cómo está la secadora 1?')
    assert '99 años' not in texto and 'Secadora 1' in texto


def test_no_se_envian_datos_sensibles_al_llm(cliente, empresa, app):
    _, prop, _ = empresa
    crear_activo(prop)
    falso = LLMFalso(json_respuesta={'intencion': 'estado'})
    app.extensions['llm'] = falso
    entrar(cliente, 'propietario')
    _chat(cliente, 'Rosa Díaz pagó S/ 1,250.50 y su teléfono es 987654321, DNI 45678912, correo rosa@correo.pe; ¿y ahora?')
    enviado = ' '.join(falso.enviados)
    for dato in ('1,250.50', '987654321', '45678912', 'rosa@correo.pe', 'Rosa', 'Díaz'):
        assert dato not in enviado, dato


def test_limpieza_de_datos_sensibles():
    t = privacidad.limpiar('Luis Rojas gastó S/ 380 y 1200 soles; RUC 20123456789, cel. 912 345 678', ['Luis Rojas'])
    assert t == '[persona] gastó [monto] y [monto]; RUC [RUC], cel. [teléfono]'


def test_documento_nuevo_sin_ia_queda_para_busqueda_por_palabras(cliente, empresa):
    _, prop, _ = empresa
    a = crear_activo(prop)
    entrar(cliente, 'propietario')
    cliente.post(f'/activos/{a.id}/documentos', data={'tipo': 'manual', 'para_asistente': '1',
                                                     'archivo': (BytesIO(MANUAL.encode()), 'manual.txt', 'text/plain')},
                 content_type='multipart/form-data')
    assert FragmentoDocumento.query.filter(FragmentoDocumento.embedding.is_(None)).count() == 3
    _ = orquestador
