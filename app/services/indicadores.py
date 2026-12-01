"""Indicadores de la investigación y panel (RF-032).

TD  → MTTD = Σ(HD − HI) / N                      (fallas detectadas en el periodo)
TE  → IRA (%) = contados / registrados × 100       (conteos físicos cerrados en el periodo)
TC  → preventivos ejecutados a tiempo / programados × 100 (órdenes preventivas del periodo)
Los cálculos están en services/reglas.py y no usan el modelo de lenguaje (RNF-13).
"""
from datetime import date, datetime, timedelta

from ..models import Activo, Falla, OrdenTrabajo, ahora
from . import activos as svc_activos
from . import conteo as svc_conteo
from . import reglas
from .formato import mes_etiqueta


def rango(periodo, desde=None, hasta=None):
    hoy = ahora().date()
    if periodo == 'personalizado' and desde and hasta:
        return desde, hasta
    meses = {'mes': 1, '3m': 3, '6m': 6, '12m': 12}.get(periodo, 6)
    total = hoy.year * 12 + (hoy.month - 1) - (meses - 1)
    return date(total // 12, total % 12 + 1, 1), hoy


def _dt(d, fin=False):
    return datetime.combine(d, datetime.max.time() if fin else datetime.min.time())


def fallas_periodo(empresa_id, desde, hasta, activo_id=None):
    q = Falla.query.join(Activo).filter(Activo.empresa_id == empresa_id, Falla.detectada_en >= _dt(desde),
                                        Falla.detectada_en <= _dt(hasta, True))
    if activo_id:
        q = q.filter(Falla.activo_id == activo_id)
    return q.order_by(Falla.detectada_en.asc()).all()


def mttd_horas(fallas):
    return reglas.mttd([(f.inicio_estimado, f.detectada_en) for f in fallas])


def mttd_por_mes(empresa_id, desde, hasta, activo_id=None):
    fallas = fallas_periodo(empresa_id, desde, hasta, activo_id)
    serie = []
    y, m = desde.year, desde.month
    while (y, m) <= (hasta.year, hasta.month):
        del_mes = [f for f in fallas if f.detectada_en.year == y and f.detectada_en.month == m]
        valor = mttd_horas(del_mes)
        serie.append({'etiqueta': mes_etiqueta(y, m), 'valor': round(valor, 2) if valor is not None else None,
                      'n': len(del_mes)})
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return serie


def ordenes_preventivas(empresa_id, desde, hasta, activo_id=None):
    q = OrdenTrabajo.query.join(Activo).filter(Activo.empresa_id == empresa_id, OrdenTrabajo.tipo == 'preventiva',
                                               OrdenTrabajo.fecha_programada >= desde,
                                               OrdenTrabajo.fecha_programada <= hasta)
    if activo_id:
        q = q.filter(OrdenTrabajo.activo_id == activo_id)
    return q.order_by(OrdenTrabajo.fecha_programada.asc()).all()


def tc(empresa, desde, hasta, activo_id=None):
    """Tasa de cumplimiento; solo cuenta preventivos cuya fecha programada ya llegó."""
    hasta_efectivo = min(hasta, ahora().date())
    ots = ordenes_preventivas(empresa.id, desde, hasta_efectivo, activo_id)
    r = reglas.tasa_cumplimiento(ots, desde, hasta_efectivo, int(empresa.cfg('tolerancia_cumplimiento_dias')))
    r['ordenes'] = ots
    return r


def tc_por_mes(empresa, desde, hasta, activo_id=None):
    serie = []
    y, m = desde.year, desde.month
    while (y, m) <= (hasta.year, hasta.month):
        ini = date(y, m, 1)
        fin = (date(y + (m == 12), (m % 12) + 1, 1) - timedelta(days=1))
        r = tc(empresa, max(ini, desde), min(fin, hasta), activo_id)
        serie.append({'etiqueta': mes_etiqueta(y, m), 'valor': r['tc'], 'n': r['programadas']})
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return serie


def ira_periodo(empresa_id, desde, hasta):
    conteos = svc_conteo.cerrados(empresa_id, _dt(desde), _dt(hasta, True)).all()
    serie = [{'etiqueta': c.cerrado_en.strftime('%d/%m/%y'), 'valor': float(c.ira) if c.ira is not None else None,
              'ubicacion': c.ubicacion} for c in conteos]
    ultimo = conteos[-1] if conteos else None
    promedio = (sum(float(c.ira) for c in conteos if c.ira is not None) / len(conteos)) if conteos else None
    return {'conteos': conteos, 'serie': serie, 'ultimo': ultimo, 'promedio': promedio}


def perdidas(fallas):
    """Pérdidas estimadas = horas con el equipo detenido × costo por hora del activo."""
    total = 0.0
    for f in fallas:
        if not f.equipo_detenido:
            continue
        fin = f.parada_fin or ahora()
        horas_paradas = max(0.0, (fin - f.inicio_estimado).total_seconds() / 3600)
        total += horas_paradas * float(f.activo.costo_hora_parada or 0)
    return total


def panel(empresa, desde, hasta, activo_id=None):
    fallas = fallas_periodo(empresa.id, desde, hasta, activo_id)
    activos = Activo.query.filter(Activo.empresa_id == empresa.id, Activo.estado != 'baja')
    if activo_id:
        activos = activos.filter(Activo.id == activo_id)
    activos = activos.order_by(Activo.codigo).all()
    riesgo = [(a, svc_activos.motivos_riesgo(a)) for a in activos]
    riesgo = [(a, m) for a, m in riesgo if m]
    por_activo = {}
    for f in fallas:
        por_activo[f.activo.nombre] = por_activo.get(f.activo.nombre, 0) + 1
    return {
        'desde': desde, 'hasta': hasta,
        'mttd': mttd_horas(fallas), 'n_fallas': len(fallas), 'fallas': fallas,
        'mttd_mes': mttd_por_mes(empresa.id, desde, hasta, activo_id),
        'ira': ira_periodo(empresa.id, desde, hasta),
        'tc': tc(empresa, desde, hasta, activo_id),
        'tc_mes': tc_por_mes(empresa, desde, hasta, activo_id),
        'riesgo': riesgo,
        'perdidas': perdidas(fallas),
        'fallas_por_activo': sorted(por_activo.items(), key=lambda x: -x[1]),
    }
