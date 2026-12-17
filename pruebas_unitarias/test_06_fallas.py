"""Módulo: reporte de fallas (app/services/fallas.py)."""
from datetime import timedelta

from app.extensions import db
from app.models import Alerta, Falla, OrdenTrabajo, ahora
from app.services import alertas, fallas
from app.test.conftest import crear_activo, hace

from .soporte import caso, errores_de


@caso('FAL-01', 'RF-013', 'fallas.reportar', 'Registra la falla con su tiempo de detección', 'Inicio hace 3 h, «Ruido metálico», equipo detenido')
def test_fal_01(cp, empresa):
    f = fallas.reportar(crear_activo(empresa[1]), empresa[2], hace(hours=3), 'Ruido metálico', True)
    cp.igual('estado', f.estado, 'reportada')
    cp.igual('tiempo de detección (h)', round(f.tiempo_deteccion_h, 1), 3.0)
    cp.igual('prioridad', f.prioridad, 'alta')


@caso('FAL-02', 'RF-020', 'fallas.reportar', 'Crea la orden correctiva de la falla', 'Falla «Gotea agua»')
def test_fal_02(cp, empresa):
    f = fallas.reportar(crear_activo(empresa[1]), empresa[2], hace(hours=1), 'Gotea agua', False)
    ot = OrdenTrabajo.query.filter_by(falla_id=f.id).first()
    cp.igual('tipo', ot and ot.tipo, 'correctiva')
    cp.igual('estado', ot and ot.estado, 'pendiente')
    cp.igual('descripción', ot and ot.descripcion, 'Atender falla: Gotea agua')


@caso('FAL-03', 'RF-013', 'fallas.reportar', 'Cambia el estado del activo solo si el equipo se detuvo', 'Una falla con parada y otra sin parada')
def test_fal_03(cp, empresa):
    a, b = crear_activo(empresa[1]), crear_activo(empresa[1], nombre='Secadora 2')
    fallas.reportar(a, empresa[2], hace(hours=1), 'No gira', True)
    fallas.reportar(b, empresa[2], hace(hours=1), 'Gotea', False)
    cp.igual('con parada', a.estado, 'en_reparacion')
    cp.igual('sin parada', b.estado, 'operativo')


@caso('FAL-04', 'RF-013', 'fallas.validar', 'Exige equipo, síntomas y hora de inicio', 'Los tres campos vacíos')
def test_fal_04(cp, empresa):
    cp.igual('campos con error', set(errores_de(fallas.reportar, None, empresa[2], None, ' ', False)), {'activo_id', 'sintomas', 'inicio_estimado'})


@caso('FAL-05', 'RF-016', 'fallas.validar', 'Rechaza un inicio posterior a la detección', 'Inicio dentro de 1 hora')
def test_fal_05(cp, empresa):
    e = errores_de(fallas.reportar, crear_activo(empresa[1]), empresa[2], ahora() + timedelta(hours=1), 'gotea', False)
    cp.contiene('mensaje', e.get('inicio_estimado', ''), 'no puede ser posterior')
    cp.igual('fallas guardadas', Falla.query.count(), 0)


@caso('FAL-06', 'RF-034', 'fallas.reportar', 'No duplica una falla enviada dos veces', 'Dos envíos con el identificador «abc-123»')
def test_fal_06(cp, empresa):
    a = crear_activo(empresa[1])
    ids = [fallas.reportar(a, empresa[2], hace(hours=1), 'gotea', False, client_uuid='abc-123').id for _ in range(2)]
    cp.igual('mismo registro', ids[0] == ids[1], True)
    cp.igual('fallas', Falla.query.count(), 1)
    cp.igual('órdenes', OrdenTrabajo.query.count(), 1)


@caso('FAL-07', 'RF-031', 'fallas.reportar', 'Avisa a los demás usuarios y no a quien reportó', 'Reporte del operario')
def test_fal_07(cp, empresa):
    _, p, op = empresa
    fallas.reportar(crear_activo(p), op, hace(hours=1), 'gotea', False)
    db.session.flush()
    cp.igual('sin leer del propietario', len(alertas.no_leidas(p)), 1)
    cp.igual('sin leer del operario', len(alertas.no_leidas(op)), 0)


@caso('FAL-08', 'RF-017', 'fallas.reportar', 'Atiende la alerta de posible falla al confirmarse', 'Activo con una alerta de posible falla abierta')
def test_fal_08(cp, empresa):
    e, p, op = empresa
    a = crear_activo(p)
    alerta = alertas.crear(e.id, 'posible_falla', 'Posible falla', activo_id=a.id)
    db.session.flush()
    fallas.reportar(a, op, hace(hours=1), 'gotea', False)
    db.session.flush()
    cp.igual('alerta atendida', Alerta.query.filter_by(id=alerta.id).one().atendida, True)


@caso('FAL-09', 'RF-015', 'fallas.cambiar_prioridad', 'Exige un motivo para cambiar la prioridad', 'Cambio a baja sin motivo y luego con motivo')
def test_fal_09(cp, empresa):
    f = fallas.reportar(crear_activo(empresa[1]), empresa[2], hace(hours=1), 'gotea', False)
    cp.igual('sin motivo, campos con error', list(errores_de(fallas.cambiar_prioridad, f, 'baja', ' ', empresa[1])), ['motivo'])
    fallas.cambiar_prioridad(f, 'baja', 'no afecta la producción', empresa[1])
    cp.igual('prioridad', f.prioridad, 'baja')
    cp.igual('motivo guardado', f.prioridad_motivo, 'Cambio manual: no afecta la producción')


@caso('FAL-10', 'RF-003', 'fallas.abiertas', 'Cuenta las fallas abiertas de una sola empresa', 'Dos fallas en A (una cerrada) y una en B')
def test_fal_10(cp, empresa, otra_empresa):
    a = crear_activo(empresa[1])
    fallas.reportar(a, empresa[2], hace(hours=1), 'gotea', False)
    fallas.reportar(a, empresa[2], hace(hours=2), 'vibra', False).estado = 'cerrada'
    fallas.reportar(crear_activo(otra_empresa[1]), otra_empresa[2], hace(hours=1), 'gotea', False)
    db.session.flush()
    cp.igual('abiertas en A', fallas.abiertas(empresa[0].id).count(), 1)
    cp.igual('abiertas en B', fallas.abiertas(otra_empresa[0].id).count(), 1)
