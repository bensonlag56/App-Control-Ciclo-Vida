"""Conteo físico con QR y cálculo del IRA (RF-012, indicador TE)."""
from ..extensions import db
from ..models import Activo, ConteoDetalle, ConteoFisico, ahora
from . import alertas, auditoria, reglas
from .activos import ErrorValidacion


def abierto(empresa_id):
    return ConteoFisico.query.filter_by(empresa_id=empresa_id, cerrado_en=None).order_by(ConteoFisico.id.desc()).first()


def iniciar(empresa_id, usuario, ubicacion):
    if abierto(empresa_id):
        raise ErrorValidacion({'ubicacion': 'Ya hay un conteo en curso; ciérralo o cancélalo primero.'})
    activos = Activo.query.filter(Activo.empresa_id == empresa_id, Activo.ubicacion == ubicacion,
                                  Activo.estado != 'baja').order_by(Activo.codigo).all()
    if not activos:
        raise ErrorValidacion({'ubicacion': 'No hay activos registrados en esa ubicación.'})
    c = ConteoFisico(empresa_id=empresa_id, usuario_id=usuario.id, ubicacion=ubicacion, iniciado_en=ahora(),
                     registrados=len(activos), contados=0, no_registrados=[])
    db.session.add(c)
    db.session.flush()
    for a in activos:
        db.session.add(ConteoDetalle(conteo_id=c.id, activo_id=a.id))
    auditoria.registrar(empresa_id, usuario.id, 'Inició un conteo físico', f'{ubicacion}: {len(activos)} activos registrados')
    return c


def marcar(conteo, texto):
    """Marca como encontrado el activo cuyo código interno o código QR coincide. Devuelve el detalle."""
    texto = (texto or '').strip()
    if '/qr/' in texto:
        texto = texto.rsplit('/qr/', 1)[1]
    if not texto:
        raise ErrorValidacion({'codigo': 'Escanea o escribe un código.'})
    for d in conteo.detalles:
        if d.activo.codigo.upper() == texto.upper() or d.activo.codigo_qr.upper() == texto.upper():
            if not d.encontrado_en:
                d.encontrado_en = ahora()
            conteo.contados = sum(1 for x in conteo.detalles if x.encontrado_en)
            return d
    otro = Activo.query.filter(Activo.empresa_id == conteo.empresa_id,
                               db.or_(db.func.upper(Activo.codigo) == texto.upper(),
                                      db.func.upper(Activo.codigo_qr) == texto.upper())).first()
    if otro:
        raise ErrorValidacion({'codigo': f'{otro.nombre} está registrado en «{otro.ubicacion or "sin ubicación"}», no en esta ubicación.'})
    raise ErrorValidacion({'codigo': 'El código no corresponde a ningún activo registrado. Si el equipo existe, anótalo como no registrado.'})


def agregar_no_registrado(conteo, descripcion):
    descripcion = (descripcion or '').strip()
    if not descripcion:
        raise ErrorValidacion({'descripcion': 'Describe el equipo encontrado.'})
    conteo.no_registrados = list(conteo.no_registrados or []) + [descripcion[:120]]


def resumen(conteo):
    encontrados = sum(1 for d in conteo.detalles if d.encontrado_en)
    return {'encontrados': encontrados, 'registrados': conteo.registrados,
            'faltan': conteo.registrados - encontrados, 'ira': reglas.ira(encontrados, conteo.registrados)}


def cerrar(conteo, usuario):
    if conteo.cerrado_en:
        raise ErrorValidacion({'estado': 'El conteo ya está cerrado.'})
    r = resumen(conteo)
    conteo.contados = r['encontrados']
    conteo.ira = r['ira']
    conteo.cerrado_en = ahora()
    faltantes = [d.activo.nombre for d in conteo.detalles if not d.encontrado_en]
    if faltantes or conteo.no_registrados:
        alertas.crear(conteo.empresa_id, 'inventario', f'Diferencias en el conteo · {conteo.ubicacion}',
                      f"IRA {r['ira']:.1f} %. Faltantes: {', '.join(faltantes) or 'ninguno'}. "
                      f"No registrados: {', '.join(conteo.no_registrados or []) or 'ninguno'}.",
                      'media', clave=f'conteo:{conteo.id}', ref_tipo='conteo', ref_id=conteo.id)
    auditoria.registrar(conteo.empresa_id, usuario.id, 'Cerró un conteo físico',
                        f"{conteo.ubicacion}: IRA {r['ira']:.1f} % ({r['encontrados']} de {r['registrados']})")
    return r


def cancelar(conteo, usuario):
    auditoria.registrar(conteo.empresa_id, usuario.id, 'Canceló un conteo físico', conteo.ubicacion)
    db.session.delete(conteo)


def cerrados(empresa_id, desde=None, hasta=None):
    q = ConteoFisico.query.filter(ConteoFisico.empresa_id == empresa_id, ConteoFisico.cerrado_en.isnot(None))
    if desde:
        q = q.filter(ConteoFisico.cerrado_en >= desde)
    if hasta:
        q = q.filter(ConteoFisico.cerrado_en <= hasta)
    return q.order_by(ConteoFisico.cerrado_en.asc())
