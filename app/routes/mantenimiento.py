"""Mantenimiento: planes preventivos y calendario (RF-019), órdenes (RF-020) y cierre (RF-021)."""
from datetime import date

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import Activo, Documento, OrdenTrabajo, Repuesto, Tecnico, Usuario, ahora
from ..services import almacenamiento, mantenimiento as svc
from ..services.activos import ErrorValidacion
from ..services.formato import MESES_LARGOS, a_float, parse_fecha
from ..services.seguridad import activos_q, obtener_activo, obtener_orden, obtener_programa, solo_propietario

bp = Blueprint('mantenimiento', __name__, url_prefix='/mantenimiento')


@bp.route('/')
@login_required
def ordenes():
    q = svc.ordenes_de_empresa(current_user.empresa_id)
    if not current_user.es_propietario:
        q = q.filter(OrdenTrabajo.usuario_asignado == current_user.id)
    estado = request.args.get('estado', 'abiertas')
    if estado == 'abiertas':
        q = q.filter(OrdenTrabajo.estado.in_(['pendiente', 'en_proceso']))
    elif estado:
        q = q.filter(OrdenTrabajo.estado == estado)
    if request.args.get('tipo'):
        q = q.filter(OrdenTrabajo.tipo == request.args['tipo'])
    lista = q.order_by(OrdenTrabajo.fecha_programada.asc()).limit(300).all()
    return render_template('mantenimiento/ordenes.html', ordenes=lista, args=request.args, estado=estado)


@bp.route('/calendario')
@login_required
def calendario():
    hoy = ahora().date()
    anio = request.args.get('anio', hoy.year, type=int)
    mes = request.args.get('mes', hoy.month, type=int)
    if not 1 <= mes <= 12:
        abort(404)
    semanas, eventos = svc.calendario(current_user.empresa_id, anio, mes)
    prev = (anio - 1, 12) if mes == 1 else (anio, mes - 1)
    sig = (anio + 1, 1) if mes == 12 else (anio, mes + 1)
    return render_template('mantenimiento/calendario.html', semanas=semanas, eventos=eventos, anio=anio, mes=mes,
                           nombre_mes=MESES_LARGOS[mes - 1], prev=prev, sig=sig, hoy=hoy)


@bp.route('/planes')
@login_required
def planes():
    return render_template('mantenimiento/planes.html', planes=svc.programas_con_estado(current_user.empresa_id))


@bp.route('/planes/nuevo', methods=['GET', 'POST'])
@bp.route('/planes/<int:pid>/editar', methods=['GET', 'POST'])
@solo_propietario
def plan_form(pid=None):
    programa = obtener_programa(pid) if pid else None
    errores, datos = {}, {}
    if request.method == 'POST':
        datos = request.form.to_dict()
        activo = obtener_activo(int(datos['activo_id'])) if datos.get('activo_id') else None
        try:
            if not activo:
                raise ErrorValidacion({'activo_id': 'Elige el activo.'})
            svc.guardar_programa(activo, datos, current_user, programa)
            db.session.commit()
            flash('Plan preventivo guardado.', 'exito')
            return redirect(url_for('mantenimiento.planes'))
        except ErrorValidacion as e:
            db.session.rollback()
            errores = e.errores
    elif programa:
        datos = {'activo_id': programa.activo_id, 'descripcion': programa.descripcion, 'disparador': programa.disparador,
                 'frecuencia_dias': programa.frecuencia_dias, 'umbral_uso': programa.umbral_uso,
                 'proxima_fecha': programa.proxima_fecha.isoformat() if programa.proxima_fecha else '',
                 'anticipacion_dias': programa.anticipacion_dias, 'uso_referencia': programa.uso_referencia}
    else:
        datos = {'activo_id': request.args.get('activo_id', type=int), 'disparador': 'fecha', 'anticipacion_dias': 7}
    activos = activos_q().filter(Activo.estado != 'baja').order_by(Activo.codigo).all()
    return render_template('mantenimiento/plan_form.html', programa=programa, datos=datos, errores=errores, activos=activos)


@bp.route('/planes/<int:pid>/desactivar', methods=['POST'])
@solo_propietario
def plan_desactivar(pid):
    p = obtener_programa(pid)
    p.vigente = False
    from ..services import auditoria
    auditoria.cambio(p.activo_id, current_user.id, 'Plan preventivo', p.descripcion, 'desactivado')
    db.session.commit()
    flash('Plan desactivado.', 'info')
    return redirect(url_for('mantenimiento.planes'))


@bp.route('/ordenes/nueva', methods=['GET', 'POST'])
@solo_propietario
def orden_nueva():
    errores, datos = {}, {'tipo': 'preventiva', 'fecha_programada': ahora().date().isoformat(),
                          'activo_id': request.args.get('activo_id', type=int)}
    if request.method == 'POST':
        datos = request.form.to_dict()
        try:
            activo = obtener_activo(int(datos['activo_id'])) if datos.get('activo_id') else None
            if not activo:
                raise ErrorValidacion({'activo_id': 'Elige el activo.'})
            ot = svc.crear_orden(activo, datos.get('tipo'), parse_fecha(datos.get('fecha_programada')), current_user,
                                 descripcion=datos.get('descripcion', ''), tecnico_id=_tecnico(datos.get('tecnico_id')),
                                 usuario_asignado=_usuario(datos.get('usuario_asignado')))
            db.session.commit()
            flash(f'Orden {ot.codigo} creada.', 'exito')
            return redirect(url_for('mantenimiento.orden', oid=ot.id))
        except ErrorValidacion as e:
            db.session.rollback()
            errores = e.errores
    return render_template('mantenimiento/orden_form.html', datos=datos, errores=errores, **_opciones())


def _opciones():
    eid = current_user.empresa_id
    return {'activos': activos_q().filter(Activo.estado != 'baja').order_by(Activo.codigo).all(),
            'tecnicos': Tecnico.query.filter_by(empresa_id=eid).order_by(Tecnico.nombre).all(),
            'usuarios': Usuario.query.filter_by(empresa_id=eid, activo=True).order_by(Usuario.nombre).all()}


def _tecnico(valor):
    if not valor:
        return None
    t = db.session.get(Tecnico, int(valor))
    return t.id if t and t.empresa_id == current_user.empresa_id else None


def _usuario(valor):
    if not valor:
        return None
    u = db.session.get(Usuario, int(valor))
    return u.id if u and u.empresa_id == current_user.empresa_id else None


@bp.route('/ordenes/<int:oid>')
@login_required
def orden(oid):
    ot = obtener_orden(oid)
    if not svc.puede_operar(ot, current_user) and not current_user.es_propietario:
        abort(403)
    from ..models import HistorialCambio
    seguimiento = (HistorialCambio.query.filter(HistorialCambio.activo_id == ot.activo_id,
                                                db.or_(HistorialCambio.campo.like(f'%{ot.codigo}%'),
                                                       HistorialCambio.valor_nuevo.like(f'%{ot.codigo}%')))
                   .order_by(HistorialCambio.fecha.asc()).all())
    evidencias = Documento.query.filter_by(orden_id=ot.id).all()
    repuestos = Repuesto.query.filter_by(empresa_id=current_user.empresa_id).order_by(Repuesto.nombre).all()
    return render_template('mantenimiento/orden.html', ot=ot, seguimiento=seguimiento, evidencias=evidencias,
                           repuestos=repuestos, puede=svc.puede_operar(ot, current_user),
                           hoy_iso=ahora().date().isoformat(), **_opciones())


@bp.route('/ordenes/<int:oid>/asignar', methods=['POST'])
@solo_propietario
def asignar(oid):
    ot = obtener_orden(oid)
    svc.asignar(ot, _tecnico(request.form.get('tecnico_id')), _usuario(request.form.get('usuario_asignado')), current_user)
    db.session.commit()
    flash('Asignación actualizada.', 'exito')
    return redirect(url_for('mantenimiento.orden', oid=ot.id))


@bp.route('/ordenes/<int:oid>/iniciar', methods=['POST'])
@login_required
def iniciar(oid):
    ot = obtener_orden(oid)
    if not svc.puede_operar(ot, current_user):
        abort(403)
    try:
        svc.iniciar(ot, current_user)
        db.session.commit()
    except ErrorValidacion as e:
        flash(str(e), 'error')
    return redirect(url_for('mantenimiento.orden', oid=ot.id))


@bp.route('/ordenes/<int:oid>/cancelar', methods=['POST'])
@solo_propietario
def cancelar(oid):
    ot = obtener_orden(oid)
    try:
        svc.cancelar(ot, current_user, request.form.get('motivo', ''))
        db.session.commit()
        flash('Orden cancelada.', 'info')
    except ErrorValidacion as e:
        flash(str(e), 'error')
    return redirect(url_for('mantenimiento.orden', oid=ot.id))


@bp.route('/ordenes/<int:oid>/cerrar', methods=['POST'])
@login_required
def cerrar(oid):
    ot = obtener_orden(oid)
    if not svc.puede_operar(ot, current_user):
        abort(403)
    usados = []
    for rid, cant in zip(request.form.getlist('repuesto_id'), request.form.getlist('cantidad')):
        if rid and a_float(cant):
            r = svc.repuesto_de_empresa(current_user.empresa_id, int(rid))
            if r:
                usados.append((r, a_float(cant)))
    fecha = parse_fecha(request.form.get('fecha_cierre'))
    if fecha and fecha > ahora().date():
        flash('La fecha de cierre no puede ser futura.', 'error')
        return redirect(url_for('mantenimiento.orden', oid=ot.id))
    costo = request.form.get('costo_mano_obra') if current_user.es_propietario else 0
    try:
        svc.cerrar(ot, current_user, request.form.get('trabajo_realizado'), fecha if fecha != ahora().date() else None,
                   costo, usados)
        for archivo in request.files.getlist('evidencias'):
            if archivo and archivo.filename:
                contenido, ctype = almacenamiento.reducir_imagen(archivo.read())
                ctype = ctype or archivo.mimetype
                if ctype not in almacenamiento.PERMITIDOS:
                    continue
                clave = almacenamiento.clave_para(current_user.empresa_id, archivo.filename)
                almacenamiento.guardar(clave, contenido, ctype)
                db.session.add(Documento(activo_id=ot.activo_id, orden_id=ot.id, tipo='foto', url_archivo=clave,
                                         subido_por=current_user.id, nombre=archivo.filename, tamano=len(contenido),
                                         content_type=ctype))
        db.session.commit()
        flash(f'{ot.codigo} cerrada. El activo quedó operativo y se actualizaron el plan y los indicadores.', 'exito')
    except ErrorValidacion as e:
        db.session.rollback()
        flash(str(e), 'error')
    return redirect(url_for('mantenimiento.orden', oid=ot.id))


_ = date
