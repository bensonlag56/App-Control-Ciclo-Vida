"""Acceso (RF-001), roles (RF-002, RNF-08), separación por empresa (RF-003), contraseñas (RNF-07) y privacidad (RNF-14)."""
from datetime import timedelta

from app.extensions import db
from app.models import Auditoria, Empresa, Usuario
from app.services import fallas

from .conftest import crear_activo, entrar, hace


def test_login_correcto_y_mensaje_generico(cliente, empresa):
    r = cliente.post('/login', data={'usuario': 'noexiste', 'contrasena': 'x'})
    r2 = cliente.post('/login', data={'usuario': 'propietario', 'contrasena': 'mala'})
    assert 'Usuario o contraseña incorrectos.' in r.get_data(as_text=True)
    assert 'Usuario o contraseña incorrectos.' in r2.get_data(as_text=True)
    entrar(cliente, 'propietario')
    assert cliente.get('/inicio').status_code == 200


def test_contrasena_guardada_con_hash(app, empresa):
    u = Usuario.query.filter_by(usuario='propietario').first()
    assert 'clave-segura' not in u.contrasena_hash
    assert u.contrasena_hash.startswith(('scrypt:', 'pbkdf2:'))


def test_sesion_expira_a_los_30_minutos(app):
    assert app.config['PERMANENT_SESSION_LIFETIME'] == timedelta(minutes=30)


def test_usuario_desactivado_no_entra(cliente, empresa):
    _, _, op = empresa
    op.activo = False
    db.session.commit()
    r = cliente.post('/login', data={'usuario': 'operario', 'contrasena': 'clave-segura'})
    assert r.status_code == 200 and 'incorrectos' in r.get_data(as_text=True)


def test_operario_no_ve_pantallas_del_propietario(cliente, empresa):
    _, prop, _ = empresa
    a = crear_activo(prop)
    entrar(cliente, 'operario')
    for url in ['/panel', '/reportes', '/usuarios', '/configuracion', '/actividad', '/activos/nuevo',
                f'/activos/{a.id}?tab=costos', f'/activos/{a.id}/editar', '/reportes/gastos.xlsx']:
        assert cliente.get(url).status_code == 403, url
    assert cliente.get(f'/activos/{a.id}').status_code == 200
    assert 'Costo de compra' not in cliente.get(f'/activos/{a.id}').get_data(as_text=True)


def test_cada_empresa_solo_ve_sus_datos(cliente, empresa, otra_empresa):
    _, prop_a, op_a = empresa
    _, prop_b, _ = otra_empresa
    a = crear_activo(prop_a, nombre='Lavadora secreta')
    f = fallas.reportar(a, op_a, hace(hours=2), 'gotea', False)
    db.session.commit()
    entrar(cliente, 'b.propietario')
    assert cliente.get(f'/activos/{a.id}').status_code == 404
    assert cliente.get(f'/fallas/{f.id}').status_code == 404
    assert 'Lavadora secreta' not in cliente.get('/activos/').get_data(as_text=True)
    r = cliente.post('/asistente/mensaje', json={'mensaje': '¿Cómo está la lavadora secreta?'})
    assert 'secreta' not in r.get_data(as_text=True).replace('¿Cómo está la lavadora secreta?', '')


def test_aviso_de_privacidad_obligatorio(cliente, empresa):
    _, _, op = empresa
    op.acepto_privacidad_en = None
    db.session.commit()
    entrar(cliente, 'operario')
    r = cliente.get('/inicio')
    assert r.status_code == 302 and '/privacidad' in r.headers['Location']
    cliente.post('/privacidad', data={'acepto': '1'})
    assert cliente.get('/inicio').status_code == 200


def test_registro_de_empresa(cliente, app):
    r = cliente.post('/registro', data={'ruc': '20555555555', 'razon_social': 'Mi Empresa', 'nombre': 'Ana', 'usuario': 'ana.duena',
                                        'contrasena': 'clave1234', 'confirmar': 'clave1234', 'acepto': '1'})
    assert r.status_code == 302
    e = Empresa.query.filter_by(ruc='20555555555').first()
    u = Usuario.query.filter_by(usuario='ana.duena').first()
    assert e and u.rol == 'propietario' and u.acepto_privacidad_en is not None
    r = cliente.post('/registro', data={'ruc': '123', 'razon_social': '', 'nombre': '', 'usuario': 'x', 'contrasena': '1', 'confirmar': '2'})
    assert 'El RUC debe tener 11 dígitos' in r.get_data(as_text=True)


def test_registro_acepta_ruc_simulado(cliente, app):
    """Se valida solo el formato: un RUC de prueba de 11 dígitos (aunque no empiece con 10 o 20) es válido."""
    r = cliente.post('/registro', data={'ruc': '12345678901', 'razon_social': 'Empresa de prueba', 'nombre': 'Ana',
                                        'usuario': 'ana.prueba', 'contrasena': 'clave1234', 'confirmar': 'clave1234',
                                        'acepto': '1'})
    assert r.status_code == 302
    assert Empresa.query.filter_by(ruc='12345678901').first() is not None
    cliente.post('/logout')
    r = cliente.post('/registro', data={'ruc': '1234567890A', 'razon_social': 'X', 'nombre': 'B', 'usuario': 'b.prueba',
                                        'contrasena': 'clave1234', 'confirmar': 'clave1234', 'acepto': '1'})
    assert 'solo números' in r.get_data(as_text=True)


def test_se_registra_la_actividad(cliente, empresa):
    entrar(cliente, 'propietario')
    assert Auditoria.query.filter_by(accion='Inició sesión').count() == 1


def test_csrf_activo_en_produccion():
    from app.config import Config
    assert getattr(Config, 'WTF_CSRF_ENABLED', True) is True


def test_propietario_no_puede_desactivarse(cliente, empresa):
    _, prop, _ = empresa
    entrar(cliente, 'propietario')
    cliente.post(f'/usuarios/{prop.id}/estado')
    db.session.refresh(prop)
    assert prop.activo


def test_propietario_crea_operario_y_este_entra_con_su_rol(cliente, app):
    """Flujo completo de una empresa nueva: el propietario crea al operario y este usa su propia pantalla."""
    cliente.post('/registro', data={'ruc': '12345678901', 'razon_social': 'Empresa Nueva', 'nombre': 'Ana Dueña',
                                    'usuario': 'ana.duena', 'contrasena': 'clave1234', 'confirmar': 'clave1234', 'acepto': '1'})
    assert 'Aún no tienes operarios' in cliente.get('/inicio').get_data(as_text=True)
    r = cliente.post('/usuarios/nuevo', data={'nombre': 'Pedro Ruiz', 'usuario': 'pedro.ruiz', 'rol': 'operario',
                                              'contrasena': 'clave5678'})
    assert r.status_code == 302
    assert 'Aún no tienes operarios' not in cliente.get('/inicio').get_data(as_text=True)
    cliente.post('/logout')
    op = cliente.application.test_client()
    entrar(op, 'pedro.ruiz', 'clave5678')
    assert '/privacidad' in op.get('/inicio').headers['Location']  # acepta el aviso al primer ingreso
    op.post('/privacidad', data={'acepto': '1'})
    inicio = op.get('/inicio').get_data(as_text=True)
    assert 'Registrar lectura' in inicio and 'Lecturas de hoy' in inicio and 'Mis órdenes de trabajo' in inicio
    assert 'Panel de indicadores' not in inicio and 'Usuarios' not in inicio  # menú del operario
    assert op.get('/panel').status_code == 403
    assert Usuario.query.filter_by(usuario='pedro.ruiz').one().rol == 'operario'