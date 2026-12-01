"""Panel de indicadores (RF-032) y reportes PDF/Excel (RF-033)."""
from io import BytesIO

from flask import Blueprint, abort, render_template, request, send_file
from flask_login import current_user

from ..extensions import db
from ..models import Activo
from ..services import auditoria, indicadores, reportes
from ..services.formato import parse_fecha
from ..services.seguridad import activos_q, solo_propietario

bp = Blueprint('panel', __name__)


def _filtros():
    periodo = request.args.get('periodo', '6m')
    desde, hasta = indicadores.rango(periodo, parse_fecha(request.args.get('desde')), parse_fecha(request.args.get('hasta')))
    activo_id = request.args.get('activo_id', type=int)
    if activo_id and not activos_q().filter(Activo.id == activo_id).first():
        abort(404)
    return periodo, desde, hasta, activo_id


@bp.route('/panel')
@solo_propietario
def panel():
    periodo, desde, hasta, activo_id = _filtros()
    datos = indicadores.panel(current_user.empresa, desde, hasta, activo_id)
    return render_template('panel/panel.html', d=datos, periodo=periodo, activo_id=activo_id,
                           activos=activos_q().order_by(Activo.codigo).all())


@bp.route('/reportes')
@solo_propietario
def reportes_inicio():
    periodo, desde, hasta, activo_id = _filtros()
    return render_template('panel/reportes.html', periodo=periodo, desde=desde, hasta=hasta, activo_id=activo_id,
                           activos=activos_q().order_by(Activo.codigo).all())


XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


@bp.route('/reportes/<nombre>.<formato>')
@solo_propietario
def descargar(nombre, formato):
    if formato not in ('pdf', 'xlsx') or nombre not in ('panel', 'gastos', 'fichas'):
        abort(404)
    _, desde, hasta, activo_id = _filtros()
    e = current_user.empresa
    if nombre == 'panel':
        datos = indicadores.panel(e, desde, hasta, activo_id)
        contenido = reportes.panel_pdf(e, datos) if formato == 'pdf' else reportes.panel_excel(e, datos)
    elif nombre == 'gastos':
        contenido = reportes.gastos_pdf(e) if formato == 'pdf' else reportes.gastos_excel(e)
    else:
        contenido = (reportes.fichas_pdf(e, desde, hasta, activo_id) if formato == 'pdf'
                     else reportes.fichas_excel(e, desde, hasta, activo_id))
    auditoria.registrar(e.id, current_user.id, 'Exportó un reporte', f'{nombre}.{formato} ({desde} a {hasta})')
    db.session.commit()
    return send_file(BytesIO(contenido), download_name=f'{nombre}_{desde}_{hasta}.{formato}',
                     mimetype='application/pdf' if formato == 'pdf' else XLSX, as_attachment=formato == 'xlsx')
