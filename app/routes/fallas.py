"""Fallas: reporte (RF-013), prioridad (RF-015), tiempo de detección (RF-016) y diagnóstico (RF-029)."""
from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import PRIORIDADES, Activo, Documento, Falla, ahora
from ..services import almacenamiento, fallas as svc, indicadores
from ..services.activos import ErrorValidacion
from ..services.formato import parse_fecha_hora
from ..services.ia.agentes import diagnostico
from ..services.seguridad import activos_q, obtener_activo, obtener_falla, solo_propietario

bp = Blueprint('fallas', __name__, url_prefix='/fallas')


@bp.route('/')
@login_required
def lista():
    e = current_user.empresa
    q = svc.de_empresa(e.id)
    estado = request.args.get('estado')
    if estado == 'abiertas':
        q = q.filter(Falla.estado.in_(['reportada', 'en_atencion']))
    elif estado:
        q = q.filter(Falla.estado == estado)
    if request.args.get('prioridad'):
        q = q.filter(Falla.prioridad == request.args['prioridad'])
    if request.args.get('activo_id'):
        q = q.filter(Falla.activo_id == int(request.args['activo_id']))
    fallas = q.order_by(Falla.detectada_en.desc()).limit(300).all()
    desde, hasta = indicadores.rango('mes')
    hist = svc.de_empresa(e.id).all()
    return render_template('fallas/lista.html', fallas=fallas, args=request.args,
                           activos=activos_q().order_by(Activo.codigo).all(),
                           kpi={'abiertas': svc.abiertas(e.id).count(),
                                'mttd_mes': indicadores.mttd_horas(indicadores.fallas_periodo(e.id, desde, hasta)),
                                'mttd_hist': indicadores.mttd_horas(hist)})


@bp.route('/nueva', methods=['GET', 'POST'])
@login_required
def nueva():
    errores = {}
    datos = {'activo_id': request.args.get('activo_id', type=int), 'inicio_estimado': ahora().strftime('%Y-%m-%dT%H:%M')}
    if request.method == 'POST':
        datos = request.form.to_dict()
        activo = None
        if datos.get('activo_id'):
            activo = activos_q().filter(Activo.id == int(datos['activo_id'])).first()
        try:
            f = svc.reportar(activo, current_user, parse_fecha_hora(datos.get('inicio_estimado')), datos.get('sintomas', ''),
                             bool(datos.get('equipo_detenido')), client_uuid=datos.get('client_uuid') or None)
            for archivo in request.files.getlist('evidencias'):
                if archivo and archivo.filename:
                    contenido = archivo.read()
                    ctype = archivo.mimetype or ''
                    if ctype.startswith('image/'):
                        contenido, c2 = almacenamiento.reducir_imagen(contenido)
                        ctype = c2 or ctype
                    if ctype not in almacenamiento.PERMITIDOS:
                        continue
                    clave = almacenamiento.clave_para(activo.empresa_id, archivo.filename)
                    almacenamiento.guardar(clave, contenido, ctype)
                    db.session.add(Documento(activo_id=activo.id, falla_id=f.id, tipo='video' if ctype.startswith('video') else 'foto',
                                             url_archivo=clave, subido_por=current_user.id, nombre=archivo.filename,
                                             tamano=len(contenido), content_type=ctype))
            db.session.commit()
            return redirect(url_for('fallas.detalle', fid=f.id, nueva=1))
        except ErrorValidacion as e:
            db.session.rollback()
            errores = e.errores
    activos = activos_q().filter(Activo.estado != 'baja').order_by(Activo.codigo).all()
    return render_template('fallas/nueva.html', activos=activos, datos=datos, errores=errores)


@bp.route('/<int:fid>')
@login_required
def detalle(fid):
    f = obtener_falla(fid)
    from ..models import OrdenTrabajo
    ot = OrdenTrabajo.query.filter_by(falla_id=f.id).first()
    return render_template('fallas/detalle.html', f=f, ot=ot, nueva=request.args.get('nueva'), prioridades=PRIORIDADES)


@bp.route('/<int:fid>/diagnostico')
@login_required
def diagnostico_parcial(fid):
    """Se carga aparte para que la pantalla no espere a la IA (RNF-02)."""
    f = obtener_falla(fid)
    diag = diagnostico.posibles_causas(f.activo, f.sintomas)
    return render_template('fallas/_diagnostico.html', diag=diag)


@bp.route('/<int:fid>/prioridad', methods=['POST'])
@solo_propietario
def prioridad(fid):
    f = obtener_falla(fid)
    try:
        svc.cambiar_prioridad(f, request.form.get('prioridad'), request.form.get('motivo'), current_user)
        db.session.commit()
        flash('Prioridad actualizada.', 'exito')
    except ErrorValidacion as e:
        flash(str(e), 'error')
    return redirect(url_for('fallas.detalle', fid=f.id))


_ = obtener_activo
