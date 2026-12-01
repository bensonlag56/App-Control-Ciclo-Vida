"""Activos: lista y ficha (RF-009), registro (RF-004), documentos (RF-005), importación (RF-006),
historial (RF-008), criticidad (RF-010), QR (RF-011), vida útil (RF-023), costos (RF-024, RF-026)."""
from io import BytesIO

from flask import (Blueprint, Response, abort, current_app, flash, redirect, render_template, request, send_file,
                   url_for)
from flask_login import current_user, login_required
from itsdangerous import BadSignature, URLSafeSerializer

from ..extensions import db
from ..models import (ESTADOS_ACTIVO, TIPOS_DOCUMENTO, UNIDADES_USO, Activo, Alerta, Documento, Falla,
                      HistorialCambio, Lectura, OrdenTrabajo, Vencimiento)
from ..services import activos as svc
from ..services import almacenamiento, auditoria, costos, importacion, mantenimiento, qr
from ..services import reglas
from ..services.activos import ErrorValidacion
from ..services.formato import a_float
from ..services.ia import rag
from ..services.seguridad import activos_q, obtener_activo, obtener_documento, solo_propietario

bp = Blueprint('activos', __name__, url_prefix='/activos')


@bp.route('/')
@login_required
def lista():
    q = activos_q()
    texto = (request.args.get('q') or '').strip()
    if texto:
        like = f'%{texto}%'
        q = q.filter(db.or_(Activo.nombre.ilike(like), Activo.codigo.ilike(like), Activo.marca.ilike(like)))
    for campo in ('categoria', 'estado', 'ubicacion'):
        v = request.args.get(campo)
        if v:
            q = q.filter(getattr(Activo, campo) == v)
    activos = q.order_by(Activo.codigo).all()
    nivel = request.args.get('criticidad')
    if nivel:
        activos = [a for a in activos if svc.nivel(a) == nivel]
    filas = [{'a': a, 'nivel': svc.nivel(a), 'proximo': svc.proximo_mantenimiento(a)} for a in activos]
    base = activos_q()
    categorias = sorted({c for (c,) in base.with_entities(Activo.categoria).distinct()})
    ubicaciones = sorted({u for (u,) in base.with_entities(Activo.ubicacion).distinct() if u})
    if request.headers.get('HX-Request') or request.args.get('parcial'):
        return render_template('activos/_tabla.html', filas=filas)
    return render_template('activos/lista.html', filas=filas, categorias=categorias, ubicaciones=ubicaciones,
                           estados=ESTADOS_ACTIVO, args=request.args)


def _datos_formulario(empresa):
    datos = {k: request.form.get(k) for k in ('codigo', 'nombre', 'categoria', 'marca', 'modelo', 'numero_serie',
                                              'fecha_compra', 'costo_compra', 'proveedor', 'ubicacion', 'estado',
                                              'vida_util_total', 'unidad_uso', 'costo_hora_parada', 'responsable_id', 'notas')}
    datos['criterios'] = {c['id']: request.form.get(f'criterio_{c["id"]}') or 1 for c in empresa.cfg('criterios')}
    return datos


def _guardar_fotos(activo, archivos):
    actuales = [d for d in activo.documentos if d.tipo == 'foto' and not d.falla_id and not d.orden_id]
    guardadas = 0
    for f in archivos:
        if not f or not f.filename:
            continue
        if len(actuales) + guardadas >= 3:
            flash('Cada activo admite hasta 3 fotografías.', 'info')
            break
        datos, ctype = almacenamiento.reducir_imagen(f.read())
        if ctype is None:
            flash(f'{f.filename} no es una imagen válida.', 'error')
            continue
        clave = almacenamiento.clave_para(activo.empresa_id, f.filename.rsplit('.', 1)[0] + '.jpg')
        almacenamiento.guardar(clave, datos, ctype)
        db.session.add(Documento(activo_id=activo.id, tipo='foto', url_archivo=clave, subido_por=current_user.id,
                                 nombre=f.filename, tamano=len(datos), content_type=ctype,
                                 principal=not actuales and guardadas == 0))
        auditoria.cambio(activo.id, current_user.id, 'Fotografía', '', f'agregada: {f.filename}')
        guardadas += 1


def _form(activo=None):
    e = current_user.empresa
    errores = {}
    datos = {}
    if request.method == 'POST':
        datos = _datos_formulario(e)
        try:
            a = svc.guardar(datos, current_user, activo)
            db.session.flush()
            _guardar_fotos(a, request.files.getlist('fotos'))
            db.session.commit()
            flash('Activo guardado.' if activo else f'Activo {a.codigo} registrado.', 'exito')
            return redirect(url_for('activos.ficha', aid=a.id))
        except ErrorValidacion as err:
            db.session.rollback()
            errores = err.errores
            flash('Revisa los campos marcados.', 'error')
    elif activo:
        datos = {c: getattr(activo, c) for c, _ in svc.CAMPOS_EDITABLES}
        datos['codigo'] = activo.codigo
        datos['criterios'] = activo.criterios or {}
    from ..models import Usuario
    usuarios = Usuario.query.filter_by(empresa_id=e.id, activo=True).order_by(Usuario.nombre).all()
    return render_template('activos/form.html', activo=activo, datos=datos, errores=errores, estados=ESTADOS_ACTIVO,
                           unidades=UNIDADES_USO, criterios=e.cfg('criterios'), ubicaciones=e.cfg('ubicaciones'),
                           usuarios=usuarios)


@bp.route('/nuevo', methods=['GET', 'POST'])
@solo_propietario
def nuevo():
    return _form()


@bp.route('/<int:aid>/editar', methods=['GET', 'POST'])
@solo_propietario
def editar(aid):
    return _form(obtener_activo(aid))


@bp.route('/<int:aid>')
@login_required
def ficha(aid):
    a = obtener_activo(aid)
    tab = request.args.get('tab', 'resumen')
    if tab not in ('resumen', 'documentos', 'lecturas', 'fallas', 'mantenimiento', 'costos', 'historial'):
        tab = 'resumen'
    if tab == 'costos' and not current_user.es_propietario:
        abort(403)
    e = current_user.empresa
    ctx = {'a': a, 'tab': tab, 'nivel': svc.nivel(a), 'crit': reglas.criticidad(a.criterios or {}, e.cfg('criterios')),
           'vida': svc.vida_util(a), 'programas': [(p, mantenimiento.estado_programa(p)) for p in mantenimiento.programas_de(a)],
           'vencimientos': Vencimiento.query.filter_by(activo_id=a.id).order_by(Vencimiento.fecha_vencimiento).all(),
           'qr_url': qr.url_activo(a), 'estados': ESTADOS_ACTIVO, 'riesgo': svc.motivos_riesgo(a),
           'fotos': [d for d in a.documentos if d.tipo == 'foto' and not d.falla_id and not d.orden_id]}
    if tab == 'documentos':
        ctx['documentos'] = [d for d in a.documentos if not (d.tipo == 'foto' and not d.falla_id and not d.orden_id)]
        ctx['tipos'] = TIPOS_DOCUMENTO
    elif tab == 'lecturas':
        lecturas = Lectura.query.filter_by(activo_id=a.id).order_by(Lectura.fecha.desc()).limit(200).all()
        anomalas = {al.ref_id for al in Alerta.query.filter_by(activo_id=a.id, tipo='posible_falla', ref_tipo='lectura')}
        ctx.update(lecturas=lecturas, anomalas=anomalas,
                   serie=[{'f': x.fecha.strftime('%d/%m'), 'v': x.valor_uso(a.unidad_uso),
                           'c': float(x.consumo_energia) if x.consumo_energia is not None else None} for x in reversed(lecturas[:60])])
    elif tab == 'fallas':
        ctx['fallas'] = Falla.query.filter_by(activo_id=a.id).order_by(Falla.detectada_en.desc()).all()
    elif tab == 'mantenimiento':
        ctx['ordenes'] = OrdenTrabajo.query.filter_by(activo_id=a.id).order_by(OrdenTrabajo.fecha_programada.desc()).all()
    elif tab == 'costos':
        ctx['costos'] = costos.detalle(a)
        ctx['totales'] = costos.totales(a)
        ctx['gastado12'] = costos.gastado_12_meses(a)
        rep = request.args.get('reparacion')
        if rep is not None:
            try:
                ctx['recomendacion'] = costos.recomendacion(a, a_float(rep, 0), a_float(request.args.get('reemplazo'), 0),
                                                            a_float(request.args.get('migracion'), 0))
            except ZeroDivisionError:
                ctx['recomendacion'] = None
    elif tab == 'historial':
        ctx['historial'] = HistorialCambio.query.filter_by(activo_id=a.id).order_by(HistorialCambio.fecha.desc()).all()
    return render_template('activos/ficha.html', **ctx)


@bp.route('/<int:aid>/decision', methods=['POST'])
@solo_propietario
def registrar_decision(aid):
    a = obtener_activo(aid)
    decision = request.form.get('decision')
    if decision not in ('reparar', 'reemplazar', 'baja'):
        abort(400)
    auditoria.cambio(a.id, current_user.id, 'Decisión reparar/reemplazar', '', f"{decision} ({request.form.get('nota', '').strip()})")
    auditoria.registrar(a.empresa_id, current_user.id, 'Registró una decisión', f'{a.codigo}: {decision}')
    if decision == 'baja':
        svc.cambiar_estado(a, 'baja', current_user, 'decisión del propietario')
    db.session.commit()
    flash('Decisión registrada en el historial del activo.', 'exito')
    return redirect(url_for('activos.ficha', aid=a.id, tab='costos'))


@bp.route('/<int:aid>/estado', methods=['POST'])
@solo_propietario
def cambiar_estado(aid):
    a = obtener_activo(aid)
    try:
        svc.cambiar_estado(a, request.form.get('estado'), current_user, request.form.get('motivo', '').strip())
        db.session.commit()
        flash('Estado actualizado.', 'exito')
    except ErrorValidacion as e:
        flash(str(e), 'error')
    return redirect(url_for('activos.ficha', aid=a.id))


# ---------------------------------------------------------------- Documentos y fotos
@bp.route('/<int:aid>/documentos', methods=['POST'])
@solo_propietario
def subir_documento(aid):
    a = obtener_activo(aid)
    tipo = request.form.get('tipo')
    archivo = request.files.get('archivo')
    if tipo not in TIPOS_DOCUMENTO or not archivo or not archivo.filename:
        flash('Elige el tipo y el archivo.', 'error')
        return redirect(url_for('activos.ficha', aid=a.id, tab='documentos'))
    if tipo == 'foto':
        _guardar_fotos(a, [archivo])
        db.session.commit()
        return redirect(url_for('activos.ficha', aid=a.id, tab='documentos'))
    datos = archivo.read()
    ctype = archivo.mimetype or 'application/octet-stream'
    if ctype not in almacenamiento.PERMITIDOS:
        flash('Tipo de archivo no permitido. Usa PDF, imágenes, video, TXT, Word o Excel.', 'error')
        return redirect(url_for('activos.ficha', aid=a.id, tab='documentos'))
    clave = almacenamiento.clave_para(a.empresa_id, archivo.filename)
    almacenamiento.guardar(clave, datos, ctype)
    d = Documento(activo_id=a.id, tipo=tipo, url_archivo=clave, subido_por=current_user.id, nombre=archivo.filename,
                  tamano=len(datos), content_type=ctype)
    db.session.add(d)
    db.session.flush()
    if tipo in ('manual', 'ficha') and request.form.get('para_asistente'):
        try:
            n, con_emb = rag.indexar(d, datos)
            if n:
                flash(f'Documento cargado. El asistente podrá consultarlo ({n} fragmentos'
                      + ('' if con_emb else '; búsqueda por palabras hasta que la IA esté disponible') + ').', 'exito')
            else:
                flash('Documento cargado, pero no se pudo leer su texto (¿es un PDF escaneado?).', 'info')
        except Exception:
            current_app.logger.exception('No se pudo indexar el documento')
            flash('Documento cargado, pero no se pudo preparar para el asistente.', 'info')
    else:
        flash('Documento cargado.', 'exito')
    auditoria.cambio(a.id, current_user.id, 'Documento', '', f'{tipo}: {archivo.filename}')
    db.session.commit()
    return redirect(url_for('activos.ficha', aid=a.id, tab='documentos'))


@bp.route('/documentos/<int:did>')
@login_required
def ver_documento(did):
    d = obtener_documento(did)
    datos = almacenamiento.leer(d.url_archivo)
    descargar = request.args.get('descargar') == '1'
    return send_file(BytesIO(datos), mimetype=d.content_type or 'application/octet-stream',
                     as_attachment=descargar, download_name=d.nombre or 'archivo')


@bp.route('/documentos/<int:did>/eliminar', methods=['POST'])
@solo_propietario
def eliminar_documento(did):
    d = obtener_documento(did)
    aid = d.activo_id
    almacenamiento.eliminar(d.url_archivo)
    auditoria.cambio(aid, current_user.id, 'Documento', f'{d.tipo}: {d.nombre}', 'eliminado')
    db.session.delete(d)
    db.session.commit()
    flash('Documento eliminado.', 'exito')
    return redirect(request.referrer or url_for('activos.ficha', aid=aid, tab='documentos'))


@bp.route('/documentos/<int:did>/principal', methods=['POST'])
@solo_propietario
def foto_principal(did):
    d = obtener_documento(did)
    for f in d.activo.documentos:
        if f.tipo == 'foto':
            f.principal = f.id == d.id
    auditoria.cambio(d.activo_id, current_user.id, 'Foto principal', '', d.nombre)
    db.session.commit()
    return redirect(request.referrer or url_for('activos.ficha', aid=d.activo_id))


# ---------------------------------------------------------------- Importación desde Excel
def _firmador():
    return URLSafeSerializer(current_app.config['SECRET_KEY'], salt='importacion')


@bp.route('/importar/plantilla')
@solo_propietario
def plantilla():
    return send_file(BytesIO(importacion.plantilla()), download_name='plantilla_activos.xlsx', as_attachment=True,
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


@bp.route('/importar', methods=['GET', 'POST'])
@solo_propietario
def importar():
    if request.method == 'POST' and request.form.get('confirmar'):
        try:
            validas = _firmador().loads(request.form.get('datos', ''))
        except BadSignature:
            abort(400)
        creados = importacion.importar(validas, current_user)
        auditoria.registrar(current_user.empresa_id, current_user.id, 'Importó activos desde Excel', f'{len(creados)} activos')
        db.session.commit()
        flash(f'Se importaron {len(creados)} activos.', 'exito')
        return redirect(url_for('activos.lista'))
    vista = None
    if request.method == 'POST':
        archivo = request.files.get('archivo')
        if not archivo or not archivo.filename.lower().endswith('.xlsx'):
            flash('Sube un archivo .xlsx (usa la plantilla).', 'error')
        else:
            try:
                validas, errores = importacion.leer(archivo.read(), current_user.empresa_id)
                vista = {'validas': validas, 'errores': errores, 'firmado': _firmador().dumps(validas)}
            except Exception:
                flash('No se pudo leer el archivo. Verifica que sea la plantilla en formato .xlsx.', 'error')
    return render_template('activos/importar.html', vista=vista)


# ---------------------------------------------------------------- Etiquetas QR
@bp.route('/etiquetas', methods=['GET', 'POST'])
@solo_propietario
def etiquetas():
    activos = activos_q().filter(Activo.estado != 'baja').order_by(Activo.codigo).all()
    if request.method == 'POST':
        ids = {int(x) for x in request.form.getlist('ids')}
        elegidos = [a for a in activos if a.id in ids]
        if not elegidos:
            flash('Elige al menos un activo.', 'error')
        else:
            pdf = qr.hoja_pdf(elegidos, current_user.empresa.razon_social)
            auditoria.registrar(current_user.empresa_id, current_user.id, 'Generó etiquetas QR', f'{len(elegidos)} etiquetas')
            db.session.commit()
            return send_file(BytesIO(pdf), download_name='etiquetas_qr.pdf', mimetype='application/pdf', as_attachment=False)
    return render_template('activos/etiquetas.html', activos=activos)


@bp.route('/<int:aid>/qr.png')
@login_required
def qr_png(aid):
    a = obtener_activo(aid)
    return Response(qr.png(qr.url_activo(a)), mimetype='image/png')


@bp.route('/foto/<int:did>')
@login_required
def foto(did):
    d = obtener_documento(did)
    return Response(almacenamiento.leer(d.url_archivo), mimetype=d.content_type or 'image/jpeg',
                    headers={'Cache-Control': 'private, max-age=86400'})


@bp.route('/buscar-codigo')
@login_required
def buscar_codigo():
    """Resuelve el texto de un QR o un código interno al activo de la empresa (para formularios)."""
    texto = (request.args.get('codigo') or '').strip()
    if '/qr/' in texto:
        texto = texto.rsplit('/qr/', 1)[1]
    a = activos_q().filter(db.or_(db.func.upper(Activo.codigo) == texto.upper(),
                                  db.func.upper(Activo.codigo_qr) == texto.upper())).first()
    if not a:
        return {'ok': False, 'mensaje': 'No se encontró un activo con ese código en tu empresa.'}, 404
    return {'ok': True, 'id': a.id, 'nombre': a.nombre, 'codigo': a.codigo, 'unidad': a.unidad_uso}


qr_bp = bp  # alias