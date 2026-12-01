"""Pantallas de inicio por rol."""
from flask import Blueprint, render_template
from flask_login import current_user, login_required

from ..extensions import db
from ..models import Activo, Falla, OrdenTrabajo, Usuario
from ..services import activos as svc_activos
from ..services import alertas, fallas, indicadores, lecturas, mantenimiento, propuestas

bp = Blueprint('inicio', __name__)


@bp.route('/inicio')
@login_required
def inicio():
    e = current_user.empresa
    alertas.refrescar(e)  # no depende de que la tarea programada haya corrido
    db.session.commit()
    if current_user.es_propietario:
        desde, hasta = indicadores.rango('mes')
        fallas_mes = indicadores.fallas_periodo(e.id, desde, hasta)
        activos = Activo.query.filter(Activo.empresa_id == e.id, Activo.estado != 'baja').order_by(Activo.codigo).all()
        filas = []
        for a in activos:
            filas.append({'a': a, 'nivel': svc_activos.nivel(a),
                          'proximo': svc_activos.proximo_mantenimiento(a),
                          'fallas': fallas.abiertas(e.id).filter(Falla.activo_id == a.id).count()})
        por_vencer = sum(1 for p, est in mantenimiento.programas_con_estado(e.id)
                         if est.get('dias') is not None and est['dias'] <= int(e.cfg('anticipacion_dias')))
        return render_template('inicio/propietario.html',
                               kpi={'fallas_abiertas': fallas.abiertas(e.id).count(), 'por_vencer': por_vencer,
                                    'criticos': sum(1 for f in filas if f['nivel'] == 'alta'),
                                    'alertas': len(alertas.no_leidas(current_user)),
                                    'mttd': indicadores.mttd_horas(fallas_mes), 'n_fallas_mes': len(fallas_mes),
                                    'tc': indicadores.tc(e, desde, hasta)},
                               alertas_lista=alertas.filtrar(e.id, 'abiertas').limit(6).all(),
                               propuestas=propuestas.pendientes(current_user)[:5], filas=filas,
                               sin_operarios=not Usuario.query.filter_by(empresa_id=e.id, rol='operario', activo=True).count())
    todos, pendientes = lecturas.pendientes_hoy(e.id)
    ordenes = (OrdenTrabajo.query.filter(OrdenTrabajo.usuario_asignado == current_user.id,
                                         OrdenTrabajo.estado.in_(['pendiente', 'en_proceso']))
               .order_by(OrdenTrabajo.fecha_programada).all())
    return render_template('inicio/operario.html', total_lecturas=len(todos), pendientes=pendientes, ordenes=ordenes,
                           mis_propuestas=propuestas.pendientes(current_user))