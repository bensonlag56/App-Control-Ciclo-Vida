"""Módulo: inicio de sesión, registro de empresa y aviso de privacidad (app/routes/auth.py)."""
from app.extensions import db
from app.models import Auditoria, Empresa, Usuario
from app.test.conftest import entrar

from .soporte import caso

REGISTRO = {'ruc': '20555555555', 'razon_social': 'Mi Empresa', 'nombre': 'Ana', 'usuario': 'ana.duena',
            'contrasena': 'clave1234', 'confirmar': 'clave1234', 'acepto': '1'}


def _login(cliente, usuario='propietario', clave='clave-segura', destino=''):
    return cliente.post('/login' + destino, data={'usuario': usuario, 'contrasena': clave})


@caso('AUT-01', 'RF-001', 'auth.login', 'Permite entrar con credenciales correctas',
      'Usuario «propietario» con su contraseña')
def test_aut_01(cp, cliente, empresa):
    r = _login(cliente)
    cp.igual('código HTTP', r.status_code, 302)
    cp.igual('destino', r.headers['Location'], '/inicio')
    cp.igual('actividad registrada', Auditoria.query.filter_by(accion='Inició sesión').count(), 1)


@caso('AUT-02', 'RF-001', 'auth.login', 'Muestra el mismo mensaje si falla el usuario o la contraseña',
      'Usuario inexistente; usuario correcto con contraseña errada')
def test_aut_02(cp, cliente, empresa):
    for nombre, r in (('usuario inexistente', _login(cliente, 'noexiste', 'x')), ('contraseña errada', _login(cliente, clave='mala'))):
        cp.contiene(nombre, r.get_data(as_text=True), 'Usuario o contraseña incorrectos.')


@caso('AUT-03', 'RF-002', 'auth.login', 'Impide el ingreso de una cuenta desactivada', 'Operario con cuenta desactivada')
def test_aut_03(cp, cliente, empresa):
    empresa[2].activo = False
    db.session.commit()
    cp.contiene('respuesta', _login(cliente, 'operario').get_data(as_text=True), 'Usuario o contraseña incorrectos.')


@caso('AUT-04', 'RF-001', 'auth._destino_seguro', 'No redirige a otro sitio después del ingreso',
      'next=//sitio-externo.com y next=https://sitio-externo.com')
def test_aut_04(cp, app, empresa):
    for url in ('//sitio-externo.com', 'https://sitio-externo.com'):
        cp.igual(url, _login(app.test_client(), destino='?next=' + url).headers['Location'], '/inicio')


@caso('AUT-05', 'RF-001', 'auth.login', 'Después del ingreso vuelve a la página solicitada', 'Abrir /fallas/ sin sesión y luego ingresar')
def test_aut_05(cp, cliente, empresa):
    pedido = cliente.get('/fallas/').headers['Location']
    cp.igual('pide ingresar', pedido, '/login?next=%2Ffallas%2F')
    cp.igual('destino', _login(cliente, destino=pedido.removeprefix('/login')).headers['Location'], '/fallas/')


@caso('AUT-06', 'RNF-07', 'Usuario.set_password', 'Guarda la contraseña cifrada con hash',
      'Contraseña «clave-segura»')
def test_aut_06(cp, empresa):
    u = empresa[1]
    cp.igual('algoritmo', u.contrasena_hash.split(':')[0], 'scrypt')
    cp.no_contiene('hash guardado', u.contrasena_hash, 'clave-segura')
    cp.igual('valida la correcta', u.check_password('clave-segura'), True)
    cp.igual('valida otra', u.check_password('otra'), False)


@caso('AUT-07', 'RF-001', 'auth.registro', 'Registra una empresa con su propietario',
      'RUC 20555555555, datos completos y aviso aceptado')
def test_aut_07(cp, cliente, app):
    r = cliente.post('/registro', data=REGISTRO)
    u = Usuario.query.filter_by(usuario='ana.duena').first()
    cp.igual('código HTTP', r.status_code, 302)
    cp.igual('empresas creadas', Empresa.query.count(), 1)
    cp.igual('rol', u and u.rol, 'propietario')


@caso('AUT-08', 'RF-001', 'auth.registro', 'Rechaza un registro con datos inválidos',
      'RUC 123, sin razón social, usuario «x», contraseña de 3 caracteres, sin aceptar el aviso')
def test_aut_08(cp, cliente, app):
    html = cliente.post('/registro', data={'ruc': '123', 'nombre': 'Ana', 'usuario': 'x', 'contrasena': '123',
                                           'confirmar': '123'}).get_data(as_text=True)
    for nombre, mensaje in (('RUC', 'El RUC debe tener 11 dígitos'), ('razón social', 'Ingresa la razón social.'),
                            ('usuario', 'Usa de 4 a 50 letras'), ('contraseña', 'al menos 8 caracteres'),
                            ('aviso', 'Debes aceptar el aviso de privacidad.')):
        cp.contiene(nombre, html, mensaje)
    cp.igual('empresas creadas', Empresa.query.count(), 0)


@caso('AUT-09', 'RF-001', 'auth.registro', 'No permite repetir el RUC aunque se escriba con guion',
      'RUC 20-111111111, ya registrado como 20111111111')
def test_aut_09(cp, cliente, empresa):
    r = cliente.post('/registro', data={**REGISTRO, 'ruc': '20-111111111'})
    cp.contiene('respuesta', r.get_data(as_text=True), 'Ya existe una empresa con ese RUC.')


@caso('AUT-10', 'RNF-14', 'auth.privacidad', 'Pide aceptar el aviso de privacidad antes de usar el sistema',
      'Operario que aún no lo acepta')
def test_aut_10(cp, cliente, empresa):
    empresa[2].acepto_privacidad_en = None
    db.session.commit()
    entrar(cliente, 'operario')
    cp.contiene('antes de aceptar', cliente.get('/inicio').headers.get('Location', ''), '/privacidad')
    cliente.post('/privacidad', data={'acepto': '1'})
    cp.igual('HTTP después de aceptar', cliente.get('/inicio').status_code, 200)


@caso('AUT-11', 'RF-001', 'auth.logout', 'Cierra la sesión y protege las pantallas', 'Cerrar sesión y abrir /inicio')
def test_aut_11(cp, cliente, empresa):
    entrar(cliente, 'propietario')
    cliente.post('/logout')
    cp.contiene('destino de /inicio', cliente.get('/inicio').headers.get('Location', ''), '/login')
