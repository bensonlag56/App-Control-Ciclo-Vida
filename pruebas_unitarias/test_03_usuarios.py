"""Módulo: usuarios, roles, configuración y actividad (app/routes/gestion.py, app/services/seguridad.py)."""
from app.extensions import db
from app.models import Auditoria, Usuario
from app.test.conftest import crear_activo, entrar

from .soporte import caso

CONFIG = {'anticipacion_dias': 15, 'escalamiento_horas': 6, 'umbral_uso_pct': 85, 'tolerancia_cumplimiento_dias': 1,
          'ubicaciones': 'Local principal\nAlmacén', 'peso_imp': 40, 'peso_seg': 20, 'peso_cos': 20, 'peso_rep': 20}


@caso('USU-01', 'RF-002', 'gestion.usuario_form', 'El propietario crea un operario', 'Pedro Ruiz, usuario pedro.ruiz, rol operario')
def test_usu_01(cp, cliente, empresa):
    entrar(cliente, 'propietario')
    r = cliente.post('/usuarios/nuevo', data={'nombre': 'Pedro Ruiz', 'usuario': 'pedro.ruiz', 'rol': 'operario', 'contrasena': 'clave5678'})
    u = Usuario.query.filter_by(usuario='pedro.ruiz').first()
    cp.igual('código HTTP', r.status_code, 302)
    cp.igual('rol', u and u.rol, 'operario')
    cp.igual('misma empresa', bool(u and u.empresa_id == empresa[0].id), True)


@caso('USU-02', 'RF-002', 'gestion.usuario_form', 'Rechaza un usuario con datos inválidos',
      'Sin nombre, usuario «ab», rol «jefe», contraseña «123»')
def test_usu_02(cp, cliente, empresa):
    entrar(cliente, 'propietario')
    html = cliente.post('/usuarios/nuevo', data={'nombre': '', 'usuario': 'ab', 'rol': 'jefe', 'contrasena': '123'}).get_data(as_text=True)
    for n, m in (('nombre', 'El nombre es obligatorio.'), ('usuario', 'Usa de 4 a 50 letras'), ('rol', 'Elige un rol.'),
                 ('contraseña', 'al menos 8 caracteres')):
        cp.contiene(n, html, m)
    cp.igual('usuarios en total', Usuario.query.count(), 2)


@caso('USU-03', 'RF-002', 'gestion.usuario_form', 'No permite repetir un nombre de usuario', 'Usuario «operario», ya existente')
def test_usu_03(cp, cliente, empresa):
    entrar(cliente, 'propietario')
    r = cliente.post('/usuarios/nuevo', data={'nombre': 'Otro', 'usuario': 'OPERARIO', 'rol': 'operario', 'contrasena': 'clave5678'})
    cp.contiene('respuesta', r.get_data(as_text=True), 'Ese usuario ya existe.')


@caso('USU-04', 'RF-002', 'gestion.usuario_estado', 'Desactiva y reactiva a un operario', 'Dos cambios de estado seguidos')
def test_usu_04(cp, cliente, empresa):
    op = empresa[2]
    entrar(cliente, 'propietario')
    for nombre, esperado in (('activo tras el primer cambio', False), ('activo tras el segundo', True)):
        cliente.post(f'/usuarios/{op.id}/estado')
        db.session.refresh(op)
        cp.igual(nombre, op.activo, esperado)


@caso('USU-05', 'RF-002', 'gestion', 'El propietario no puede desactivarse ni quitarse el rol',
      'Desactivar la cuenta propia; cambiar el rol propio a operario')
def test_usu_05(cp, cliente, empresa):
    p = empresa[1]
    entrar(cliente, 'propietario')
    cliente.post(f'/usuarios/{p.id}/estado')
    cliente.post(f'/usuarios/{p.id}/editar', data={'nombre': p.nombre, 'usuario': p.usuario, 'rol': 'operario'})
    db.session.refresh(p)
    cp.igual('sigue activo', p.activo, True)
    cp.igual('rol', p.rol, 'propietario')


@caso('USU-06', 'RNF-08', 'seguridad.rol_requerido', 'El operario no entra a las pantallas del propietario',
      'GET a /panel, /reportes, /usuarios, /configuracion, /actividad y /activos/nuevo')
def test_usu_06(cp, cliente, empresa):
    entrar(cliente, 'operario')
    for url in ('/panel', '/reportes', '/usuarios', '/configuracion', '/actividad', '/activos/nuevo'):
        cp.igual(url, cliente.get(url).status_code, 403)


@caso('USU-07', 'RF-003', 'seguridad.obtener_*', 'Una empresa no accede a los datos de otra',
      'Propietario de la empresa B abre el activo y el usuario de la empresa A')
def test_usu_07(cp, cliente, empresa, otra_empresa):
    a = crear_activo(empresa[1])
    entrar(cliente, 'b.propietario')
    cp.igual('activo ajeno (HTTP)', cliente.get(f'/activos/{a.id}').status_code, 404)
    cp.igual('usuario ajeno (HTTP)', cliente.get(f'/usuarios/{empresa[2].id}/editar').status_code, 404)


@caso('USU-08', 'RF-010', 'gestion.configuracion', 'Guarda la configuración de la empresa',
      'Anticipación 15 días, escalamiento 6 h, umbral 85 %, tolerancia 1 día, 2 ubicaciones')
def test_usu_08(cp, cliente, empresa):
    e = empresa[0]
    entrar(cliente, 'propietario')
    cliente.post('/configuracion', data=CONFIG)
    db.session.refresh(e)
    for campo, esperado in (('anticipacion_dias', 15), ('escalamiento_horas', 6), ('umbral_uso_pct', 85),
                            ('tolerancia_cumplimiento_dias', 1), ('ubicaciones', ['Local principal', 'Almacén'])):
        cp.igual(campo, e.cfg(campo), esperado)


@caso('USU-09', 'RF-010', 'gestion.configuracion', 'Rechaza pesos que no suman 100 % y conserva los anteriores',
      'Peso de impacto 70; los demás 20 (suma 130)')
def test_usu_09(cp, cliente, empresa):
    e = empresa[0]
    entrar(cliente, 'propietario')
    cp.contiene('respuesta', cliente.post('/configuracion', data={**CONFIG, 'peso_imp': 70}).get_data(as_text=True), 'deben sumar 100')
    db.session.refresh(e)
    cp.igual('peso de impacto guardado', e.cfg('criterios')[0]['peso'], 40)


@caso('USU-10', 'RF-010', 'gestion.configuracion', 'Recalcula la criticidad de los activos al cambiar los pesos',
      'Puntajes 5, 1, 1 y 1; pesos de 40/20/20/20 a 70/10/10/10')
def test_usu_10(cp, cliente, empresa):
    a = crear_activo(empresa[1], criterios={'imp': 5, 'seg': 1, 'cos': 1, 'rep': 1})
    cp.igual('criticidad inicial', a.criticidad, 2.6)
    entrar(cliente, 'propietario')
    cliente.post('/configuracion', data={**CONFIG, 'peso_imp': 70, 'peso_seg': 10, 'peso_cos': 10, 'peso_rep': 10})
    db.session.refresh(a)
    cp.igual('criticidad nueva', a.criticidad, 3.8)


@caso('USU-11', 'RNF-10', 'gestion.actividad', 'Registra la actividad y la muestra solo a su empresa',
      'La empresa A registra «Lavadora reservada»; A y B consultan su actividad')
def test_usu_11(cp, app, empresa, otra_empresa):
    crear_activo(empresa[1], nombre='Lavadora reservada')
    cp.igual('registros en auditoría', Auditoria.query.filter_by(empresa_id=empresa[0].id, accion='Registró un activo').count(), 1)
    cp.contiene('pantalla de A', entrar(app.test_client(), 'propietario').get('/actividad').get_data(as_text=True), 'Lavadora reservada')
    cp.no_contiene('pantalla de B', entrar(app.test_client(), 'b.propietario').get('/actividad').get_data(as_text=True), 'Lavadora reservada')
