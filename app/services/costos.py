"""Costos por activo (RF-024) y recomendación de reparar o reemplazar (RF-026).

Los costos salen de lo ya registrado: compra del activo, mano de obra de las órdenes
(preventivas = mantenimiento, correctivas = reparación) y repuestos usados en ellas.
"""
from datetime import timedelta

from ..extensions import db
from ..models import Activo, MovimientoRepuesto, OrdenTrabajo, ahora
from . import activos as svc_activos
from . import reglas


def detalle(activo, desde=None):
    """Lista de gastos {'fecha', 'tipo', 'detalle', 'monto'} del activo."""
    filas = []
    if activo.costo_compra and (desde is None or (activo.fecha_compra and activo.fecha_compra >= desde.date())):
        filas.append({'fecha': activo.fecha_compra, 'tipo': 'compra', 'detalle': 'Compra del equipo',
                      'monto': float(activo.costo_compra)})
    ots = OrdenTrabajo.query.filter(OrdenTrabajo.activo_id == activo.id, OrdenTrabajo.estado == 'cerrada')
    if desde is not None:
        ots = ots.filter(OrdenTrabajo.fecha_cierre >= desde)
    for ot in ots.all():
        if ot.costo_mano_obra and float(ot.costo_mano_obra) > 0:
            filas.append({'fecha': ot.fecha_cierre.date(), 'tipo': 'mantenimiento' if ot.tipo == 'preventiva' else 'reparacion',
                          'detalle': f'{ot.codigo}: {ot.descripcion or ot.tipo}', 'monto': float(ot.costo_mano_obra)})
        for m in ot.movimientos:
            if m.tipo == 'salida':
                filas.append({'fecha': m.fecha.date(), 'tipo': 'repuestos',
                              'detalle': f'{ot.codigo}: {float(m.cantidad):g} {m.repuesto.unidad} de {m.repuesto.nombre}',
                              'monto': float(m.cantidad) * float(m.costo_unitario or 0)})
    filas.sort(key=lambda f: (f['fecha'] is None, f['fecha']), reverse=True)
    return filas


def totales(activo, desde=None):
    t = {'compra': 0.0, 'mantenimiento': 0.0, 'reparacion': 0.0, 'repuestos': 0.0}
    for f in detalle(activo, desde):
        t[f['tipo']] += f['monto']
    t['total'] = sum(t.values())
    return t


def gastado_12_meses(activo):
    t = totales(activo, ahora() - timedelta(days=365))
    return t['mantenimiento'] + t['reparacion'] + t['repuestos']


def recomendacion(activo, reparacion, reemplazo, migracion):
    r = svc_activos.vida_util(activo)
    rul_max = r['max'] if r and not r.get('falta_ritmo') else None
    gastado = gastado_12_meses(activo)
    res = reglas.reparar_o_reemplazar(reparacion, reemplazo, migracion, gastado, rul_max)
    res['gastado_12m'] = gastado
    res['rul_max'] = rul_max
    res['explicacion'] = (
        f"Reparar ahora (S/ {float(reparacion):,.2f}) más lo gastado en los últimos 12 meses (S/ {gastado:,.2f}) "
        f"suma S/ {res['costo_seguir']:,.2f}, el {res['ratio_pct']:.1f} % de reemplazar "
        f"(equipo S/ {float(reemplazo):,.2f} + migración S/ {float(migracion):,.2f}). "
        "Regla: si supera el 50 % o la vida útil restante es de 3 meses o menos, conviene reemplazar. "
        "La decisión final es del propietario (RN01).")
    return res


def tabla_empresa(empresa_id, desde=None):
    filas = []
    for a in Activo.query.filter_by(empresa_id=empresa_id).order_by(Activo.codigo).all():
        t = totales(a, desde)
        filas.append({'codigo': a.codigo, 'nombre': a.nombre, **t})
    return filas


def repuestos_movimientos(empresa_id, limite=50):
    from ..models import Repuesto
    return (MovimientoRepuesto.query.join(Repuesto).filter(Repuesto.empresa_id == empresa_id)
            .order_by(MovimientoRepuesto.fecha.desc()).limit(limite).all())


_ = db  # mantiene la importación para consultas futuras
