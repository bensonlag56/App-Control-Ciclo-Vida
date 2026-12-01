"""Fallas (RF-013, RF-015, RF-016), lecturas (RF-017, RF-018), conteo físico (RF-012),
mantenimiento (RF-019 a RF-021), repuestos (RF-027) y registro sin conexión (RF-034)."""
from datetime import timedelta

import pytest

from app.extensions import db
from app.models import (Alerta, Falla, Lectura, MovimientoRepuesto, OrdenTrabajo, ProgramaMantenimiento, Propuesta,
                        Repuesto, ahora)
from app.services import alertas, conteo, fallas, lecturas, mantenimiento, propuestas
from app.services.activos import ErrorValidacion

from .conftest import crear_activo, entrar, hace


def test_reportar_falla_crea_orden_alerta_y_prioridad(app, empresa):
    _, prop, op = empresa
    a = crear_activo(prop)  # criticidad alta
    f = fallas.reportar(a, op, hace(hours=3), 'Ruido metálico y se detuvo', True)
    db.session.commit()
    assert f.prioridad == 'alta' and 'detenido' in f.prioridad_motivo
    assert round(f.tiempo_deteccion_h) == 3
    ot = OrdenTrabajo.query.filter_by(falla_id=f.id).one()
    assert ot.tipo == 'correctiva' and ot.estado == 'pendiente'
    assert a.estado == 'en_reparacion'
    alerta = Alerta.query.filter_by(tipo='falla', ref_id=f.id).one()
    assert op.id in alerta.leida_por and prop.id not in alerta.leida_por  # llega a todos menos a quien reportó


def test_inicio_posterior_a_deteccion_rechazado(app, empresa):
    _, prop, op = empresa
    a = crear_activo(prop)
    with pytest.raises(ErrorValidacion) as e:
        fallas.reportar(a, op, ahora() + timedelta(hours=1), 'gotea', False)
    assert 'posterior' in e.value.errores['inicio_estimado']


def test_formulario_de_falla(cliente, empresa):
    _, prop, _ = empresa
    a = crear_activo(prop)
    entrar(cliente, 'operario')
    inicio = hace(hours=1).strftime('%Y-%m-%dT%H:%M')
    r = cliente.post('/fallas/nueva', data={'activo_id': a.id, 'inicio_estimado': inicio, 'sintomas': 'Gotea agua'})
    assert r.status_code == 302 and Falla.query.count() == 1
    assert cliente.get(r.headers['Location']).status_code == 200


def test_cambio_manual_de_prioridad_exige_motivo(app, empresa):
    _, prop, op = empresa
    f = fallas.reportar(crear_activo(prop), op, hace(hours=1), 'gotea', False)
    with pytest.raises(ErrorValidacion):
        fallas.cambiar_prioridad(f, 'baja', '', prop)
    fallas.cambiar_prioridad(f, 'baja', 'no afecta la producción', prop)
    assert f.prioridad == 'baja' and 'Cambio manual' in f.prioridad_motivo


def test_sincronizacion_sin_conexion_no_duplica(cliente, empresa):
    _, prop, _ = empresa
    a = crear_activo(prop)
    entrar(cliente, 'operario')
    item = {'tipo': 'falla', 'client_uuid': 'abc-123', 'activo_id': a.id, 'sintomas': 'No enciende',
            'inicio_estimado': hace(hours=2).strftime('%Y-%m-%dT%H:%M'), 'detectada_en': hace(hours=1).strftime('%Y-%m-%dT%H:%M')}
    lectura = {'tipo': 'lectura', 'client_uuid': 'lec-1', 'activo_id': a.id, 'uso': 500}
    for _ in range(2):
        r = cliente.post('/api/sincronizar', json={'pendientes': [item, lectura]})
        assert all(x['ok'] for x in r.get_json()['resultados'])
    assert Falla.query.count() == 1 and Lectura.query.count() == 1
    f = Falla.query.one()
    assert round(f.tiempo_deteccion_h) == 1  # se respeta la hora en que se detectó sin conexión


def test_lectura_menor_pide_confirmacion(app, empresa):
    _, prop, op = empresa
    a = crear_activo(prop)
    lecturas.registrar(a, op, {'uso': 1000})
    with pytest.raises(ErrorValidacion) as e:
        lecturas.registrar(a, op, {'uso': 900})
    assert 'confirmar' in e.value.errores
    lecturas.registrar(a, op, {'uso': 900}, confirmar_menor=True)
    assert Lectura.query.count() == 2


def test_lectura_anormal_genera_alerta_de_posible_falla(app, empresa):
    _, prop, op = empresa
    a = crear_activo(prop)
    for i in range(8):
        lecturas.registrar(a, op, {'uso': 1000 + 40 * i, 'consumo_energia': 60}, fecha=hace(days=10 - i))
    assert Alerta.query.filter_by(tipo='posible_falla').count() == 0
    _, motivos = lecturas.registrar(a, op, {'uso': 1000 + 40 * 7 + 120, 'consumo_energia': 400}, fecha=hace(days=1))
    assert motivos and Alerta.query.filter_by(tipo='posible_falla').count() == 1


def test_conteo_fisico_calcula_ira(app, empresa):
    e, prop, op = empresa
    a1, a2, a3 = crear_activo(prop), crear_activo(prop, nombre='Secadora 2'), crear_activo(prop, nombre='Lavadora 1')
    crear_activo(prop, nombre='Plancha', ubicacion='Almacén')
    c = conteo.iniciar(e.id, op, 'Local principal')
    assert c.registrados == 3
    conteo.marcar(c, a1.codigo)
    conteo.marcar(c, f'https://ejemplo/qr/{a2.codigo_qr}')
    with pytest.raises(ErrorValidacion):
        conteo.marcar(c, 'NO-EXISTE')
    conteo.agregar_no_registrado(c, 'Centrifugadora sin etiqueta')
    r = conteo.cerrar(c, op)
    db.session.commit()
    assert r['ira'] == pytest.approx(66.67) and float(c.ira) == pytest.approx(66.67)
    assert Alerta.query.filter_by(tipo='inventario').count() == 1
    _ = a3


def _plan_vencido(a):
    p = ProgramaMantenimiento(activo_id=a.id, descripcion='Preventivo general', disparador='fecha', frecuencia_dias=90,
                              proxima_fecha=ahora().date() + timedelta(days=3), anticipacion_dias=7)
    db.session.add(p)
    db.session.commit()
    return p


def test_agente_de_mantenimiento_propone_y_se_aprueba(app, empresa):
    e, prop, op = empresa
    a = crear_activo(prop)
    p = _plan_vencido(a)
    alertas.refrescar(e)
    alertas.refrescar(e)  # no duplica
    db.session.commit()
    props = Propuesta.query.filter_by(tipo='crear_orden').all()
    assert len(props) == 1 and Alerta.query.filter_by(tipo='mantenimiento').count() == 1
    assert OrdenTrabajo.query.count() == 0  # nada se crea sin aprobación (RF-030)
    with pytest.raises(ErrorValidacion):
        propuestas.aprobar(props[0], op)  # el operario no aprueba
    propuestas.aprobar(props[0], prop)
    db.session.commit()
    ot = OrdenTrabajo.query.one()
    assert ot.tipo == 'preventiva' and ot.programa_id == p.id


def test_propuesta_rechazada_no_cambia_datos(app, empresa):
    e, prop, _ = empresa
    _plan_vencido(crear_activo(prop))
    alertas.refrescar(e)
    p = Propuesta.query.one()
    propuestas.rechazar(p, prop, 'ya se hizo')
    db.session.commit()
    assert p.estado == 'rechazada' and OrdenTrabajo.query.count() == 0


def test_cierre_de_mantenimiento(app, empresa):
    e, prop, op = empresa
    a = crear_activo(prop)
    p = _plan_vencido(a)
    f = fallas.reportar(a, op, hace(hours=5), 'no enciende', True)
    ot_corr = OrdenTrabajo.query.filter_by(falla_id=f.id).one()
    r = Repuesto(empresa_id=e.id, nombre='Correa', stock=2, stock_minimo=2, costo_unitario=120)
    db.session.add(r)
    db.session.commit()
    with pytest.raises(ErrorValidacion):
        mantenimiento.cerrar(ot_corr, op, 'Cambio de correa', repuestos=[(r, 5)])
    mantenimiento.cerrar(ot_corr, op, 'Cambio de correa', costo_mano_obra=150, repuestos=[(r, 1)])
    db.session.commit()
    assert float(r.stock) == 1 and MovimientoRepuesto.query.filter_by(tipo='salida').count() == 1
    assert f.estado == 'cerrada' and a.estado == 'operativo'
    assert Alerta.query.filter_by(tipo='stock').count() == 1  # quedó bajo el mínimo
    ot_prev = mantenimiento.crear_orden(a, 'preventiva', p.proxima_fecha, prop, programa=p)
    mantenimiento.cerrar(ot_prev, prop, 'Limpieza general')
    assert p.proxima_fecha == ahora().date() + timedelta(days=90)


def test_operario_solo_cierra_sus_ordenes(cliente, empresa):
    _, prop, op = empresa
    a = crear_activo(prop)
    ot = mantenimiento.crear_orden(a, 'preventiva', ahora().date(), prop)
    db.session.commit()
    entrar(cliente, 'operario')
    assert cliente.post(f'/mantenimiento/ordenes/{ot.id}/cerrar', data={'trabajo_realizado': 'x'}).status_code == 403
    ot.usuario_asignado = op.id
    db.session.commit()
    assert cliente.post(f'/mantenimiento/ordenes/{ot.id}/cerrar', data={'trabajo_realizado': 'Listo'}).status_code == 302
    db.session.refresh(ot)
    assert ot.estado == 'cerrada' and float(ot.costo_mano_obra or 0) == 0  # el operario no registra montos


def test_escalamiento_de_alertas_altas(app, empresa):
    e, prop, op = empresa
    f = fallas.reportar(crear_activo(prop), op, hace(hours=1), 'humo', True)
    al = Alerta.query.filter_by(ref_id=f.id).one()
    al.creada_en = hace(hours=5)
    alertas.escalar(e)
    assert al.escalada and al.leida_por == []
