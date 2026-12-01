"""Registro diario de lecturas de uso (RF-018), también desde el QR, y alerta de posible falla (RF-017)."""
from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import Activo
from ..services import activos as svc_activos
from ..services import lecturas as svc
from ..services.activos import ErrorValidacion
from ..services.seguridad import activos_q, obtener_activo

bp = Blueprint('lecturas', __name__, url_prefix='/lecturas')


@bp.route('/', methods=['GET'])
@login_required
def identificar():
    activos = activos_q().filter(Activo.estado != 'baja').order_by(Activo.codigo).all()
    return render_template('lecturas/identificar.html', activos=activos)


@bp.route('/<int:aid>', methods=['GET', 'POST'])
@login_required
def registrar(aid):
    a = obtener_activo(aid)
    errores, datos, confirmar = {}, {}, False
    if request.method == 'POST':
        datos = request.form.to_dict()
        obs = [o for o in request.form.getlist('obs') if o]
        if datos.get('observacion'):
            obs.append(datos['observacion'])
        datos['observacion'] = '; '.join(obs)
        try:
            lec, motivos = svc.registrar(a, current_user, datos, confirmar_menor=bool(datos.get('confirmar_menor')),
                                         client_uuid=datos.get('client_uuid') or None)
            db.session.commit()
            if motivos:
                flash('Lectura guardada. Se generó una alerta de posible falla: ' + '; '.join(motivos) + '.', 'aviso')
            else:
                flash(f'Lectura de {a.nombre} guardada.', 'exito')
            if datos.get('siguiente'):
                return redirect(url_for('lecturas.identificar'))
            return redirect(url_for('inicio.inicio'))
        except ErrorValidacion as e:
            db.session.rollback()
            errores = e.errores
            confirmar = 'confirmar' in errores
    lecturas = svc_activos.lecturas_de(a)
    ultima = lecturas[-1] if lecturas else None
    return render_template('lecturas/registrar.html', a=a, datos=datos, errores=errores, confirmar=confirmar,
                           ultima=ultima, uso_actual=svc_activos.uso_actual(a, lecturas))
