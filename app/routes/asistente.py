"""Asistente de IA en el chat (RF-028), aprobaciones (RF-030), dictado (RF-035) y tablas a pedido (RF-036)."""
import json
from io import BytesIO

from flask import (Blueprint, Response, abort, current_app, flash, redirect, render_template, request, send_file, session,
                   stream_with_context, url_for)
from flask_login import current_user, login_required

from ..extensions import db
from ..models import Propuesta
from ..services import propuestas as svc_prop
from ..services import reportes
from ..services.activos import ErrorValidacion
from ..services.ia import llm, orquestador
from ..services.ia.agentes import reportes as agente_reportes
from ..services.seguridad import obtener_propuesta

bp = Blueprint('asistente', __name__, url_prefix='/asistente')


@bp.route('/')
@login_required
def chat():
    return render_template('asistente/chat.html', sugerencias=agente_reportes.sugeridas(current_user),
                           propuestas=svc_prop.pendientes(current_user), ia_disponible=llm.disponible())


def render_bloque(b):
    if b['tipo'] == 'propuesta':
        p = db.session.get(Propuesta, b['id'])
        if not p or p.empresa_id != current_user.empresa_id:
            return ''
        return render_template('asistente/_propuesta.html', p=p, puede=svc_prop.puede_decidir(p, current_user))
    return render_template('asistente/_bloque.html', b=b)


@bp.route('/mensaje', methods=['POST'])
@login_required
def mensaje():
    datos = request.get_json(silent=True) or {}
    texto = (datos.get('mensaje') or request.form.get('mensaje') or '').strip()[:1000]
    estado = session.get('asistente') or {}
    try:
        respuesta, nuevo_estado = orquestador.enrutar(current_user, texto, estado)
        session['asistente'] = nuevo_estado
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise

    # Todo lo que usa la base de datos se resuelve antes de enviar por partes
    nombres = orquestador.nombres_empresa(current_user)
    html_bloques = ''.join(render_bloque(b) for b in respuesta.bloques)

    def generar():
        try:
            for ev in orquestador.eventos(respuesta, nombres, html_bloques):
                yield json.dumps(ev, ensure_ascii=False, default=str) + '\n'
        except Exception:
            current_app.logger.exception('Error al generar la respuesta del asistente')
            yield json.dumps({'t': 'aviso', 'v': 'El asistente no pudo completar la respuesta. '
                                                 'Puedes registrar fallas y lecturas desde los formularios.'}) + '\n'
            yield json.dumps({'t': 'fin'}) + '\n'

    return Response(stream_with_context(generar()), mimetype='application/x-ndjson',
                    headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})


@bp.route('/reiniciar', methods=['POST'])
@login_required
def reiniciar():
    session.pop('asistente', None)
    return redirect(url_for('asistente.chat'))


@bp.route('/propuestas/<int:pid>/<accion>', methods=['POST'])
@login_required
def decidir(pid, accion):
    p = obtener_propuesta(pid)
    if accion not in ('aprobar', 'rechazar'):
        abort(404)
    try:
        if accion == 'aprobar':
            svc_prop.aprobar(p, current_user)
            mensaje = 'Propuesta aprobada y aplicada.'
        else:
            svc_prop.rechazar(p, current_user, request.form.get('motivo'))
            mensaje = 'Propuesta rechazada; quedó registrada sin aplicar cambios.'
        db.session.commit()
    except ErrorValidacion as e:
        db.session.rollback()
        mensaje = str(e)
        if request.headers.get('X-Requested-With') != 'fetch':
            flash(mensaje, 'error')
            return redirect(request.referrer or url_for('inicio.inicio'))
    if request.headers.get('X-Requested-With') == 'fetch':
        return render_template('asistente/_propuesta.html', p=p, puede=False, mensaje=mensaje)
    flash(mensaje, 'exito')
    return redirect(request.referrer or url_for('inicio.inicio'))


@bp.route('/tabla/<clave>.xlsx')
@login_required
def exportar_tabla(clave):
    if clave not in ('gastos', 'fallas', 'lecturas', 'ordenes', 'activos'):
        abort(404)
    t = agente_reportes._tabla_datos(clave, current_user)
    if t is None:
        abort(403)
    datos = reportes.tabla_excel(t['titulo'], t['encabezados'], t['filas'])
    return send_file(BytesIO(datos), download_name=f'{clave}.xlsx', as_attachment=True,
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
