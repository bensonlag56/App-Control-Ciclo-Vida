"""Módulo: registro y ficha de activos (app/services/activos.py, app/routes/activos.py)."""
from app.extensions import db
from app.models import Activo, Alerta, Falla, HistorialCambio, Lectura, ahora
from app.services import activos
from app.test.conftest import crear_activo, entrar, hace

from .soporte import caso, errores_de

BASE = {'nombre': 'Lavadora 1', 'categoria': 'Lavadora industrial', 'estado': 'operativo'}


def _lectura(a, u, dias, ciclos):
    db.session.add(Lectura(activo_id=a.id, usuario_id=u.id, fecha=hace(days=dias), ciclos=ciclos))
    db.session.flush()


@caso('ACT-01', 'RF-004', 'activos.guardar', 'Registra un activo con sus datos', 'Lavadora 1, costo 18 500, compra 15/03/2024')
def test_act_01(cp, empresa):
    a = activos.guardar({**BASE, 'costo_compra': '18500', 'fecha_compra': '2024-03-15'}, empresa[1])
    cp.igual('código', a.codigo, 'LAV-01')
    cp.igual('costo', a.costo_compra, 18500)
    cp.igual('fecha de compra', a.fecha_compra.isoformat(), '2024-03-15')
    cp.igual('unidad de uso por defecto', a.unidad_uso, 'meses')


@caso('ACT-02', 'RF-004', 'activos.validar', 'Exige nombre, categoría y un estado válido', 'Nombre y categoría vacíos, estado «roto»')
def test_act_02(cp, empresa):
    e = errores_de(activos.guardar, {'nombre': ' ', 'categoria': '', 'estado': 'roto'}, empresa[1])
    cp.igual('campos con error', set(e), {'nombre', 'categoria', 'estado'})
    cp.igual('activos guardados', Activo.query.count(), 0)


@caso('ACT-03', 'RF-004', 'activos.validar', 'Rechaza montos negativos, texto en campos numéricos y fechas inexistentes',
      'Costo -100, vida útil «mucho», unidad «litros», fecha 31/02/2025')
def test_act_03(cp, empresa):
    e = errores_de(activos.guardar, {**BASE, 'costo_compra': '-100', 'vida_util_total': 'mucho', 'unidad_uso': 'litros',
                                     'fecha_compra': '31/02/2025'}, empresa[1])
    cp.igual('campos con error', set(e), {'costo_compra', 'vida_util_total', 'unidad_uso', 'fecha_compra'})


@caso('ACT-04', 'RF-004', 'activos.generar_codigo', 'Genera códigos correlativos por categoría', 'Dos secadoras y una balanza')
def test_act_04(cp, empresa):
    codigos = [crear_activo(empresa[1], nombre=n, categoria=c).codigo
               for n, c in (('Secadora 1', 'Secadora'), ('Secadora 2', 'Secadora'), ('Balanza 1', 'Balanza'))]
    cp.igual('códigos', codigos, ['SEC-01', 'SEC-02', 'BAL-01'])


@caso('ACT-05', 'RF-004', 'activos.validar', 'El código es único dentro de la empresa, no entre empresas',
      'Código LAV-01 repetido en la misma empresa y usado en otra')
def test_act_05(cp, empresa, otra_empresa):
    crear_activo(empresa[1], codigo='LAV-01')
    cp.igual('misma empresa, campos con error', list(errores_de(activos.guardar, {**BASE, 'codigo': 'lav-01'}, empresa[1])), ['codigo'])
    cp.igual('otra empresa, campos con error', list(errores_de(activos.guardar, {**BASE, 'codigo': 'LAV-01'}, otra_empresa[1])), [])


@caso('ACT-06', 'RF-008', 'activos.guardar', 'Guarda en el historial cada campo modificado', 'Cambia ubicación y costo de una secadora')
def test_act_06(cp, empresa):
    a = crear_activo(empresa[1])
    HistorialCambio.query.delete()
    activos.guardar({**BASE, 'nombre': 'Secadora 1', 'categoria': 'Secadora industrial', 'ubicacion': 'Almacén', 'costo_compra': 16000}, empresa[1], a)
    db.session.flush()
    h = {x.campo: f'{x.valor_anterior} → {x.valor_nuevo}' for x in HistorialCambio.query.all()}
    cp.igual('cambios registrados', len(h), 2)
    cp.igual('ubicación', h.get('Ubicación'), 'Local principal → Almacén')
    cp.igual('costo', h.get('Costo de compra'), '15000 → 16000')


@caso('ACT-07', 'RF-008', 'activos.guardar', 'No registra cambios si los datos son iguales', 'Guardar dos veces los mismos datos')
def test_act_07(cp, empresa):
    a = activos.guardar(dict(BASE), empresa[1])
    antes = HistorialCambio.query.count()
    activos.guardar(dict(BASE), empresa[1], a)
    cp.igual('cambios nuevos', HistorialCambio.query.count() - antes, 0)


@caso('ACT-08', 'RF-008', 'activos.cambiar_estado', 'Cambia el estado y rechaza los no definidos', '«inactivo» y «perdido»')
def test_act_08(cp, empresa):
    a = crear_activo(empresa[1])
    activos.cambiar_estado(a, 'inactivo', empresa[1], 'sin uso')
    cp.igual('estado', a.estado, 'inactivo')
    cp.igual('error con «perdido»', errores_de(activos.cambiar_estado, a, 'perdido', empresa[1]).get('estado'), 'Estado no válido.')


@caso('ACT-09', 'RF-018', 'activos.uso_actual / ritmo_mensual', 'Calcula el uso acumulado y el ritmo mensual',
      'Lecturas de 1 000 y 1 100 ciclos con 10 días de diferencia')
def test_act_09(cp, empresa):
    a = crear_activo(empresa[1])
    _lectura(a, empresa[2], 10, 1000)
    _lectura(a, empresa[2], 0, 1100)
    cp.igual('uso actual', activos.uso_actual(a), 1100)
    cp.igual('ritmo mensual', activos.ritmo_mensual(a), 304)  # 100 / 10 días × 30.4


@caso('ACT-10', 'RF-023', 'activos.vida_util', 'Estima la vida útil solo si hay datos suficientes',
      'Activo sin vida útil registrada; activo por ciclos sin lecturas')
def test_act_10(cp, empresa):
    cp.igual('sin vida útil', activos.vida_util(crear_activo(empresa[1], vida_util_total='')), None)
    cp.igual('sin lecturas, falta ritmo', activos.vida_util(crear_activo(empresa[1]))['falta_ritmo'], True)


@caso('ACT-11', 'RF-032', 'activos.motivos_riesgo', 'Señala los motivos de riesgo de un activo', 'Activo sin novedades; luego con falla abierta y alerta de lectura')
def test_act_11(cp, empresa):
    e, p, op = empresa
    a = crear_activo(p)
    cp.igual('sin novedades', activos.motivos_riesgo(a), [])
    db.session.add(Falla(activo_id=a.id, reportado_por=op.id, inicio_estimado=hace(hours=2), detectada_en=ahora(), sintomas='x', prioridad='media'))
    db.session.add(Alerta(empresa_id=e.id, activo_id=a.id, tipo='posible_falla', titulo='x', clave='x'))
    db.session.flush()
    cp.igual('con novedades', activos.motivos_riesgo(a), ['falla abierta', 'lecturas fuera de lo normal'])


@caso('ACT-12', 'RF-009', 'activos.lista', 'Filtra la lista por texto y por estado', 'Buscar «lava»; filtrar inactivos')
def test_act_12(cp, cliente, empresa):
    crear_activo(empresa[1], nombre='Lavadora 1')
    crear_activo(empresa[1], nombre='Balanza 1', estado='inactivo')
    entrar(cliente, 'operario')
    for filtro, si, no in (('q=lava', 'Lavadora 1', 'Balanza 1'), ('estado=inactivo', 'Balanza 1', 'Lavadora 1')):
        html = cliente.get(f'/activos/?parcial=1&{filtro}').get_data(as_text=True)
        cp.contiene(filtro, html, si)
        cp.no_contiene(filtro, html, no)


@caso('ACT-13', 'RF-009', 'activos.ficha', 'El operario ve la ficha, pero no la pestaña de costos', 'Ficha y ficha?tab=costos')
def test_act_13(cp, cliente, empresa):
    a = crear_activo(empresa[1])
    entrar(cliente, 'operario')
    cp.igual('ficha (HTTP)', cliente.get(f'/activos/{a.id}').status_code, 200)
    cp.igual('costos (HTTP)', cliente.get(f'/activos/{a.id}?tab=costos').status_code, 403)


@caso('ACT-14', 'RF-003', 'activos.guardar', 'No acepta como responsable a un usuario de otra empresa',
      'responsable_id de un operario de la empresa B',
      si_falla='No se valida la empresa del responsable. Con una petición modificada, la ficha muestra el nombre de un usuario de otra empresa.')
def test_act_14(cp, cliente, empresa, otra_empresa):
    ajeno = otra_empresa[2]
    ajeno.nombre = 'Usuario Ajeno'
    db.session.commit()
    entrar(cliente, 'propietario')
    cliente.post('/activos/nuevo', data={**BASE, 'responsable_id': ajeno.id})
    a = Activo.query.first()
    cp.igual('responsable guardado', a.responsable.nombre if a and a.responsable else None, None)


