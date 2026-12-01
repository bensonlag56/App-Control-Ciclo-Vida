"""Técnicos y proveedores (RF-022), repuestos e insumos (RF-027) y vencimientos (RF-025)."""
from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import (TIPOS_VENCIMIENTO, Activo, MovimientoRepuesto, OrdenTrabajo, Repuesto, Tecnico, Vencimiento, ahora)
from ..services import alertas, auditoria, costos
from ..services.formato import a_float, parse_fecha
from ..services.seguridad import (activos_q, obtener_activo, obtener_repuesto, obtener_tecnico, obtener_vencimiento,
                                  solo_propietario)

bp = Blueprint('recursos', __name__)


# ---------------------------------------------------------------- Técnicos
@bp.route('/tecnicos')
@login_required
def tecnicos():
    lista = Tecnico.query.filter_by(empresa_id=current_user.empresa_id).order_by(Tecnico.nombre).all()
    conteo = {}
    for t in lista:
        ots = OrdenTrabajo.query.filter_by(tecnico_id=t.id).all()
        conteo[t.id] = {'abiertas': sum(1 for o in ots if o.estado in ('pendiente', 'en_proceso')),
                        'cerradas': sum(1 for o in ots if o.estado == 'cerrada'),
                        'activos': sorted({o.activo.nombre for o in ots})}
    return render_template('recursos/tecnicos.html', tecnicos=lista, conteo=conteo)


@bp.route('/tecnicos/nuevo', methods=['GET', 'POST'])
@bp.route('/tecnicos/<int:tid>/editar', methods=['GET', 'POST'])
@solo_propietario
def tecnico_form(tid=None):
    t = obtener_tecnico(tid) if tid else None
    errores = {}
    if request.method == 'POST':
        nombre = (request.form.get('nombre') or '').strip()
        if not nombre:
            errores['nombre'] = 'El nombre es obligatorio.'
        else:
            if not t:
                t = Tecnico(empresa_id=current_user.empresa_id)
                db.session.add(t)
            t.nombre = nombre
            t.especialidad = request.form.get('especialidad', '').strip() or None
            t.telefono = request.form.get('telefono', '').strip() or None
            t.proveedor = request.form.get('proveedor', '').strip() or None
            t.tipo = 'interno' if request.form.get('tipo') == 'interno' else 'externo'
            auditoria.registrar(current_user.empresa_id, current_user.id, 'Guardó un técnico', nombre)
            db.session.commit()
            flash('Técnico guardado.', 'exito')
            return redirect(url_for('recursos.tecnicos'))
    return render_template('recursos/tecnico_form.html', t=t, errores=errores)


# ---------------------------------------------------------------- Repuestos
@bp.route('/repuestos')
@login_required
def repuestos():
    lista = Repuesto.query.filter_by(empresa_id=current_user.empresa_id).order_by(Repuesto.nombre).all()
    return render_template('recursos/repuestos.html', repuestos=lista,
                           bajos=[r for r in lista if float(r.stock) < float(r.stock_minimo)],
                           movimientos=costos.repuestos_movimientos(current_user.empresa_id))


@bp.route('/repuestos/nuevo', methods=['GET', 'POST'])
@bp.route('/repuestos/<int:rid>/editar', methods=['GET', 'POST'])
@solo_propietario
def repuesto_form(rid=None):
    r = obtener_repuesto(rid) if rid else None
    errores = {}
    if request.method == 'POST':
        nombre = (request.form.get('nombre') or '').strip()
        minimo = a_float(request.form.get('stock_minimo'), 0)
        if not nombre:
            errores['nombre'] = 'El nombre es obligatorio.'
        if minimo is None or minimo < 0:
            errores['stock_minimo'] = 'Ingresa un número válido.'
        if not errores:
            nuevo = r is None
            if nuevo:
                r = Repuesto(empresa_id=current_user.empresa_id, stock=0)
                db.session.add(r)
            r.nombre = nombre
            r.codigo = request.form.get('codigo', '').strip() or None
            r.tipo = 'insumo' if request.form.get('tipo') == 'insumo' else 'repuesto'
            r.unidad = request.form.get('unidad', '').strip() or 'unid.'
            r.stock_minimo = minimo
            r.costo_unitario = a_float(request.form.get('costo_unitario'), 0) or 0
            db.session.flush()
            inicial = a_float(request.form.get('stock_inicial'), 0) if nuevo else 0
            if inicial and inicial > 0:
                r.stock = inicial
                db.session.add(MovimientoRepuesto(repuesto_id=r.id, tipo='entrada', cantidad=inicial, fecha=ahora(),
                                                  usuario_id=current_user.id, costo_unitario=r.costo_unitario))
            db.session.commit()
            flash('Repuesto guardado.', 'exito')
            return redirect(url_for('recursos.repuestos'))
    return render_template('recursos/repuesto_form.html', r=r, errores=errores)


@bp.route('/repuestos/<int:rid>/ingreso', methods=['POST'])
@solo_propietario
def repuesto_ingreso(rid):
    r = obtener_repuesto(rid)
    cant = a_float(request.form.get('cantidad'))
    if not cant or cant <= 0:
        flash('Ingresa una cantidad mayor que cero.', 'error')
        return redirect(url_for('recursos.repuestos'))
    costo = a_float(request.form.get('costo_unitario'))
    if costo is not None and costo >= 0:
        r.costo_unitario = costo
    r.stock = float(r.stock) + cant
    db.session.add(MovimientoRepuesto(repuesto_id=r.id, tipo='entrada', cantidad=cant, fecha=ahora(),
                                      usuario_id=current_user.id, costo_unitario=r.costo_unitario))
    if float(r.stock) >= float(r.stock_minimo):
        alertas.atender_por_ref(r.empresa_id, 'repuesto', r.id, current_user.id, tipos=['stock'])
    auditoria.registrar(r.empresa_id, current_user.id, 'Registró ingreso de repuesto', f'{cant:g} {r.unidad} de {r.nombre}')
    db.session.commit()
    flash(f'Ingreso registrado: {cant:g} {r.unidad} de {r.nombre}.', 'exito')
    return redirect(url_for('recursos.repuestos'))


# ---------------------------------------------------------------- Vencimientos
@bp.route('/vencimientos')
@login_required
def vencimientos():
    lista = (Vencimiento.query.join(Activo).filter(Activo.empresa_id == current_user.empresa_id)
             .order_by(Vencimiento.fecha_vencimiento).all())
    return render_template('recursos/vencimientos.html', vencimientos=lista, hoy=ahora().date(),
                           anticipacion=int(current_user.empresa.cfg('anticipacion_dias')))


@bp.route('/vencimientos/nuevo', methods=['GET', 'POST'])
@bp.route('/vencimientos/<int:vid>/editar', methods=['GET', 'POST'])
@solo_propietario
def vencimiento_form(vid=None):
    v = obtener_vencimiento(vid) if vid else None
    errores = {}
    if request.method == 'POST':
        activo = obtener_activo(int(request.form['activo_id'])) if request.form.get('activo_id') else None
        tipo = request.form.get('tipo')
        fecha = parse_fecha(request.form.get('fecha_vencimiento'))
        desc = (request.form.get('descripcion') or '').strip()
        if not activo:
            errores['activo_id'] = 'Elige el activo.'
        if tipo not in TIPOS_VENCIMIENTO:
            errores['tipo'] = 'Elige el tipo.'
        if not fecha:
            errores['fecha_vencimiento'] = 'Indica la fecha de vencimiento.'
        if not desc:
            errores['descripcion'] = 'Describe el vencimiento.'
        if not errores:
            if not v:
                v = Vencimiento(activo_id=activo.id)
                db.session.add(v)
            v.activo_id, v.tipo, v.fecha_vencimiento, v.descripcion = activo.id, tipo, fecha, desc
            ant = a_float(request.form.get('anticipacion_dias'))
            v.anticipacion_dias = int(ant) if ant else None
            auditoria.cambio(activo.id, current_user.id, 'Vencimiento', '', f'{tipo}: {desc} ({fecha:%d/%m/%Y})')
            db.session.commit()
            flash('Vencimiento guardado.', 'exito')
            return redirect(url_for('recursos.vencimientos'))
    activos = activos_q().order_by(Activo.codigo).all()
    return render_template('recursos/vencimiento_form.html', v=v, errores=errores, activos=activos, tipos=TIPOS_VENCIMIENTO,
                           activo_id=request.args.get('activo_id', type=int))


@bp.route('/vencimientos/<int:vid>/resultado', methods=['POST'])
@solo_propietario
def vencimiento_resultado(vid):
    v = obtener_vencimiento(vid)
    nueva = parse_fecha(request.form.get('nueva_fecha'))
    if not nueva or nueva <= v.fecha_vencimiento:
        flash('Indica una nueva fecha de vencimiento posterior a la actual.', 'error')
        return redirect(url_for('recursos.vencimientos'))
    resultado = (request.form.get('resultado') or '').strip()
    auditoria.cambio(v.activo_id, current_user.id, f'Vencimiento {v.tipo}', f'{v.fecha_vencimiento:%d/%m/%Y}',
                     f"{nueva:%d/%m/%Y}" + (f' · resultado: {resultado}' if resultado else ''))
    v.ultimo_resultado = resultado or v.ultimo_resultado
    v.observacion = (request.form.get('observacion') or '').strip() or v.observacion
    alertas.atender_por_ref(current_user.empresa_id, 'vencimiento', v.id, current_user.id)
    v.fecha_vencimiento = nueva
    db.session.commit()
    flash('Vencimiento actualizado.', 'exito')
    return redirect(url_for('recursos.vencimientos'))
