"""Registro de activos (RF-004), documentos (RF-005), importación (RF-006), historial (RF-008),
criticidad (RF-010) y QR (RF-011)."""
from io import BytesIO

import pytest
from openpyxl import load_workbook
from PIL import Image

from app.extensions import db
from app.models import Activo, Documento, HistorialCambio
from app.services import activos, importacion
from app.services.activos import ErrorValidacion

from .conftest import crear_activo, entrar


def test_campos_obligatorios(app, empresa):
    _, prop, _ = empresa
    with pytest.raises(ErrorValidacion) as e:
        activos.guardar({'nombre': '', 'categoria': '', 'estado': 'roto'}, prop)
    assert set(e.value.errores) >= {'nombre', 'categoria', 'estado'}


def test_codigo_automatico_y_qr_unico(app, empresa):
    _, prop, _ = empresa
    a1 = crear_activo(prop)
    a2 = crear_activo(prop, nombre='Secadora 2')
    assert a1.codigo == 'SEC-01' and a2.codigo == 'SEC-02'
    assert a1.codigo_qr != a2.codigo_qr


def test_codigo_repetido_rechazado(app, empresa):
    _, prop, _ = empresa
    crear_activo(prop, codigo='LAV-01')
    with pytest.raises(ErrorValidacion):
        crear_activo(prop, codigo='lav-01')


def test_criticidad_calculada_al_guardar(app, empresa):
    _, prop, _ = empresa
    a = crear_activo(prop, criterios={'imp': 5, 'seg': 3, 'cos': 4, 'rep': 4})
    assert float(a.criticidad) == 4.2 and activos.nivel(a) == 'alta'


def test_historial_registra_cada_cambio(app, empresa):
    _, prop, _ = empresa
    a = crear_activo(prop)
    activos.guardar({'nombre': 'Secadora 1', 'categoria': 'Secadora industrial', 'estado': 'en_reparacion',
                     'ubicacion': 'Almacén'}, prop, a)
    db.session.commit()
    campos = {h.campo: (h.valor_anterior, h.valor_nuevo) for h in HistorialCambio.query.filter_by(activo_id=a.id)}
    assert campos['Estado'] == ('operativo', 'en_reparacion')
    assert campos['Ubicación'] == ('Local principal', 'Almacén')


def test_cambiar_pesos_recalcula_criticidad(cliente, empresa):
    e, prop, _ = empresa
    a = crear_activo(prop, criterios={'imp': 5, 'seg': 1, 'cos': 1, 'rep': 1})  # 2.6 con 40/20/20/20
    assert float(a.criticidad) == 2.6
    entrar(cliente, 'propietario')
    datos = {'anticipacion_dias': 30, 'escalamiento_horas': 4, 'umbral_uso_pct': 90, 'tolerancia_cumplimiento_dias': 2,
             'ubicaciones': 'Local principal', 'peso_imp': 70, 'peso_seg': 10, 'peso_cos': 10, 'peso_rep': 10}
    datos.update({f'nombre_{c}': c for c in ('imp', 'seg', 'cos', 'rep')})
    assert cliente.post('/configuracion', data=datos).status_code == 302
    db.session.refresh(a)
    assert float(a.criticidad) == 3.8  # 5·0.7 + 1·0.3
    datos['peso_imp'] = 50  # suma 80
    assert 'deben sumar 100' in cliente.post('/configuracion', data=datos).get_data(as_text=True)


def _imagen():
    out = BytesIO()
    Image.new('RGB', (1600, 1200), (20, 80, 90)).save(out, 'JPEG')
    out.seek(0)
    return out


def test_registro_con_fotos_desde_formulario(cliente, empresa):
    entrar(cliente, 'propietario')
    data = {'nombre': 'Lavadora 3', 'categoria': 'Lavadora industrial', 'estado': 'operativo', 'unidad_uso': 'ciclos',
            'fotos': [(_imagen(), 'foto1.jpg'), (_imagen(), 'foto2.jpg')]}
    r = cliente.post('/activos/nuevo', data=data, content_type='multipart/form-data')
    assert r.status_code == 302
    a = Activo.query.filter_by(nombre='Lavadora 3').first()
    fotos = Documento.query.filter_by(activo_id=a.id, tipo='foto').all()
    assert len(fotos) == 2 and a.foto_principal is not None
    assert max(Image.open(BytesIO(cliente.get(f'/activos/foto/{fotos[0].id}').data)).size) <= 1280


def test_documento_manual_queda_para_el_asistente(cliente, empresa):
    _, prop, _ = empresa
    a = crear_activo(prop)
    entrar(cliente, 'propietario')
    texto = '--- página 3 ---\nLimpie el filtro de pelusa cada día.\n--- página 4 ---\nRevise la correa.'.encode()
    r = cliente.post(f'/activos/{a.id}/documentos', data={'tipo': 'manual', 'para_asistente': '1',
                                                         'archivo': (BytesIO(texto), 'manual.txt', 'text/plain')},
                     content_type='multipart/form-data')
    assert r.status_code == 302
    d = Documento.query.filter_by(activo_id=a.id, tipo='manual').first()
    assert d.para_asistente and len(d.fragmentos) == 2


def test_importacion_desde_excel(app, empresa):
    _, prop, _ = empresa
    crear_activo(prop, codigo='SEC-09')
    wb = load_workbook(BytesIO(importacion.plantilla()))
    ws = wb['Activos']
    ws.append(['', 'Balanza 1', 'Balanza', 'operativo', '', '', '', 'Almacén', '01/02/2024', 3900, '', 96, 'meses'])
    ws.append(['SEC-09', 'Duplicada', 'Secadora', 'operativo'])
    ws.append(['', '', 'Vehículo', 'volando'])
    out = BytesIO()
    wb.save(out)
    validas, errores = importacion.leer(out.getvalue(), prop.empresa_id)
    assert [v['nombre'] for v in validas] == ['Lavadora 3', 'Balanza 1']  # la fila de ejemplo de la plantilla es válida
    motivos = ' '.join(m for e in errores for m in e['motivos'])
    assert 'ya existe' in motivos and 'falta el nombre' in motivos and 'no reconocido' in motivos
    creados = importacion.importar(validas, prop)
    db.session.commit()
    assert len(creados) == 2 and creados[1].fecha_compra.isoformat() == '2024-02-01'


def test_qr_abre_la_ficha(cliente, empresa):
    _, prop, _ = empresa
    a = crear_activo(prop)
    r = cliente.get(f'/qr/{a.codigo_qr}')
    assert r.status_code == 302 and '/login' in r.headers['Location']
    entrar(cliente, 'operario')
    r = cliente.get(f'/qr/{a.codigo_qr}')
    assert r.headers['Location'].endswith(f'/activos/{a.id}')
    assert cliente.get('/activos/etiquetas').status_code == 403


def test_ficha_sin_formula_de_vida_util(cliente, empresa):
    """La vida útil ya no es indicador: la ficha solo muestra un dato aproximado, sin fórmula ni pestaña propia."""
    _, prop, _ = empresa
    a = crear_activo(prop, unidad_uso='meses', vida_util_total=60, fecha_compra='2025-11-30')
    entrar(cliente, 'propietario')
    html = cliente.get(f'/activos/{a.id}').get_data(as_text=True)
    assert 'Uso restante estimado' in html
    for texto in ('E[y', 'E[Z]', 'Confianza', 'tab=vida', 'precisión'):
        assert texto not in html, texto
    assert 'Datos técnicos' in cliente.get(f'/activos/{a.id}?tab=vida').get_data(as_text=True)  # vuelve al resumen