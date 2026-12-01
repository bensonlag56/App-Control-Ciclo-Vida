"""Registro de activos (RF-004), criticidad (RF-010), historial (RF-008) y estado del activo."""
import re
import secrets
from datetime import timedelta

from ..extensions import db
from ..models import (ESTADOS_ACTIVO, UNIDADES_USO, Activo, Alerta, Empresa, Falla, Lectura, OrdenTrabajo,
                      ahora)
from . import auditoria, reglas
from .formato import a_float, parse_fecha

CAMPOS_EDITABLES = [
    ('nombre', 'Nombre'), ('categoria', 'Categoría'), ('marca', 'Marca'), ('modelo', 'Modelo'),
    ('numero_serie', 'Número de serie'), ('fecha_compra', 'Fecha de compra'), ('costo_compra', 'Costo de compra'),
    ('proveedor', 'Proveedor'), ('ubicacion', 'Ubicación'), ('estado', 'Estado'),
    ('vida_util_total', 'Vida útil total'), ('unidad_uso', 'Unidad de uso'),
    ('costo_hora_parada', 'Costo por hora detenido'), ('responsable_id', 'Responsable'), ('notas', 'Notas'),
]


class ErrorValidacion(ValueError):
    def __init__(self, errores):
        super().__init__('; '.join(errores.values()) if isinstance(errores, dict) else str(errores))
        self.errores = errores if isinstance(errores, dict) else {'general': str(errores)}


def generar_codigo(empresa_id, categoria):
    letras = re.sub(r'[^A-Z]', '', reglas.normalizar(categoria).upper())[:3] or 'ACT'
    existentes = {c for (c,) in db.session.query(Activo.codigo).filter(Activo.empresa_id == empresa_id)}
    n = 1
    while f'{letras}-{n:02d}' in existentes:
        n += 1
    return f'{letras}-{n:02d}'


def generar_codigo_qr():
    return 'A' + secrets.token_hex(8).upper()


def validar(datos, empresa_id, activo=None):
    errores = {}
    nombre = (datos.get('nombre') or '').strip()
    categoria = (datos.get('categoria') or '').strip()
    estado = (datos.get('estado') or '').strip()
    if not nombre:
        errores['nombre'] = 'El nombre es obligatorio.'
    if not categoria:
        errores['categoria'] = 'La categoría es obligatoria.'
    if estado not in ESTADOS_ACTIVO:
        errores['estado'] = 'Elige un estado válido.'
    unidad = (datos.get('unidad_uso') or 'meses').strip()
    if unidad not in UNIDADES_USO:
        errores['unidad_uso'] = 'Elige horas, ciclos, km o meses.'
    codigo = (datos.get('codigo') or '').strip().upper()
    if codigo:
        q = Activo.query.filter(Activo.empresa_id == empresa_id, Activo.codigo == codigo)
        if activo is not None:
            q = q.filter(Activo.id != activo.id)
        if q.first():
            errores['codigo'] = f'Ya existe un activo con el código {codigo}.'
    for campo in ('costo_compra', 'vida_util_total', 'costo_hora_parada'):
        valor = datos.get(campo)
        if valor not in (None, '') and (a_float(valor) is None or a_float(valor) < 0):
            errores[campo] = 'Ingresa un número mayor o igual a cero.'
    if datos.get('fecha_compra') not in (None, '') and parse_fecha(datos.get('fecha_compra')) is None:
        errores['fecha_compra'] = 'Fecha no válida.'
    if errores:
        raise ErrorValidacion(errores)


def _valor(campo, valor):
    if campo in ('costo_compra', 'vida_util_total', 'costo_hora_parada'):
        return a_float(valor)
    if campo == 'fecha_compra':
        return parse_fecha(valor)
    if campo == 'responsable_id':
        return int(valor) if valor not in (None, '') else None
    if isinstance(valor, str):
        valor = valor.strip()
        return valor or None
    return valor


def recalcular_criticidad(activo, empresa=None):
    empresa = empresa or db.session.get(Empresa, activo.empresa_id)
    r = reglas.criticidad(activo.criterios or {}, empresa.cfg('criterios'))
    activo.criticidad = r['puntaje']
    return r


def nivel(activo):
    return reglas.nivel_criticidad(activo.criticidad)


def guardar(datos, usuario, activo=None):
    """Crea o actualiza un activo y registra cada cambio en su historial."""
    empresa = db.session.get(Empresa, usuario.empresa_id)
    validar(datos, empresa.id, activo)
    nuevo = activo is None
    if nuevo:
        activo = Activo(empresa_id=empresa.id, criterios={}, codigo_qr=generar_codigo_qr(), creado_en=ahora())
        codigo = (datos.get('codigo') or '').strip().upper() or generar_codigo(empresa.id, datos['categoria'])
        activo.codigo = codigo
    elif (datos.get('codigo') or '').strip():
        nuevo_codigo = datos['codigo'].strip().upper()
        if nuevo_codigo != activo.codigo:
            auditoria.cambio(activo.id, usuario.id, 'Código', activo.codigo, nuevo_codigo)
            activo.codigo = nuevo_codigo
    for campo, etiqueta in CAMPOS_EDITABLES:
        if campo not in datos:
            continue
        valor = _valor(campo, datos.get(campo))
        if campo == 'unidad_uso' and not valor:
            valor = 'meses'
        anterior = getattr(activo, campo)
        if not nuevo and _comparable(anterior) != _comparable(valor):
            auditoria.cambio(activo.id, usuario.id, etiqueta, _comparable(anterior), _comparable(valor))
        setattr(activo, campo, valor)
    criterios = datos.get('criterios')
    if criterios is not None:
        limpios = {k: min(5, max(1, int(v))) for k, v in criterios.items() if str(v).strip()}
        if not nuevo:
            for k, v in limpios.items():
                if (activo.criterios or {}).get(k) != v:
                    auditoria.cambio(activo.id, usuario.id, f'Criterio {k}', (activo.criterios or {}).get(k), v)
        activo.criterios = {**(activo.criterios or {}), **limpios}
    anterior_crit = float(activo.criticidad) if activo.criticidad is not None else None
    r = recalcular_criticidad(activo, empresa)
    if nuevo:
        db.session.add(activo)
        db.session.flush()
        auditoria.cambio(activo.id, usuario.id, 'Registro', '', f'Activo registrado ({activo.codigo})')
        auditoria.registrar(empresa.id, usuario.id, 'Registró un activo', f'{activo.codigo} · {activo.nombre}')
    else:
        if anterior_crit is not None and round(anterior_crit, 2) != r['puntaje']:
            auditoria.cambio(activo.id, usuario.id, 'Criticidad', f'{anterior_crit:.2f}', f"{r['puntaje']:.2f}")
        auditoria.registrar(empresa.id, usuario.id, 'Editó un activo', f'{activo.codigo} · {activo.nombre}')
    return activo


def _comparable(v):
    if v is None:
        return None
    if hasattr(v, 'quantize'):
        v = float(v)
    if isinstance(v, float):
        return f'{v:g}'
    return str(v)


def cambiar_estado(activo, estado, usuario, motivo=''):
    if estado not in ESTADOS_ACTIVO:
        raise ErrorValidacion({'estado': 'Estado no válido.'})
    if estado == activo.estado:
        return
    auditoria.cambio(activo.id, usuario.id, 'Estado', activo.estado, estado + (f' ({motivo})' if motivo else ''))
    activo.estado = estado
    auditoria.registrar(activo.empresa_id, usuario.id, 'Cambió el estado de un activo', f'{activo.codigo}: {estado}')


# ---------------------------------------------------------------- Uso y estado
def lecturas_de(activo):
    return Lectura.query.filter_by(activo_id=activo.id).order_by(Lectura.fecha.asc()).all()


def uso_actual(activo, lecturas=None):
    lecturas = lecturas if lecturas is not None else lecturas_de(activo)
    for lec in reversed(lecturas):
        v = lec.valor_uso(activo.unidad_uso)
        if v is not None:
            return v
    return None


def ritmo_mensual(activo, lecturas=None):
    """Uso promedio por mes según la primera y la última lectura con valor."""
    lecturas = lecturas if lecturas is not None else lecturas_de(activo)
    con_valor = [(lec.fecha, lec.valor_uso(activo.unidad_uso)) for lec in lecturas
                 if lec.valor_uso(activo.unidad_uso) is not None]
    if len(con_valor) < 2:
        return None
    (f0, v0), (f1, v1) = con_valor[0], con_valor[-1]
    dias = (f1 - f0).total_seconds() / 86400
    if dias < 1 or v1 <= v0:
        return None
    return (v1 - v0) / dias * 30.4


def edad_meses(activo, hoy=None):
    hoy = hoy or ahora().date()
    inicio = activo.fecha_compra or activo.creado_en.date()
    return max(0.0, (hoy - inicio).days / 30.4)


def vida_util(activo):
    """RF-023: estimación aproximada de los meses de uso que le quedan al equipo (función de apoyo, no indicador)."""
    lecturas = lecturas_de(activo)
    hace6 = ahora() - timedelta(days=182)
    fallas6 = Falla.query.filter(Falla.activo_id == activo.id, Falla.detectada_en >= hace6).count()
    anomalias = Alerta.query.filter_by(activo_id=activo.id, tipo='posible_falla', atendida=False).count()
    mants = OrdenTrabajo.query.filter_by(activo_id=activo.id, estado='cerrada').count()
    r = reglas.vida_util_restante(
        activo.vida_util_total, activo.unidad_uso, edad_meses(activo), uso_actual(activo, lecturas),
        ritmo_mensual(activo, lecturas), fallas6, anomalias, len(lecturas), mants)
    if r is None:
        return None
    unidad = activo.unidad_uso
    r['datos'] = [
        f"Vida útil total esperada E[Z]: {float(activo.vida_util_total):g} {unidad}",
        (f"Tiempo en uso t: {r['t']:.1f} meses desde {activo.fecha_compra or activo.creado_en.date()}" if unidad == 'meses'
         else f"Uso acumulado t: {r['t']:g} {unidad}"),
        f'{len(lecturas)} lecturas de uso registradas',
        f'{mants} mantenimientos cerrados',
        f'{fallas6} fallas en los últimos 6 meses',
    ]
    return r


def motivos_riesgo(activo):
    motivos = []
    r = vida_util(activo)
    if r and not r.get('falta_ritmo') and r['max'] <= 6:
        motivos.append('cerca del fin de su vida útil')
    if Falla.query.filter(Falla.activo_id == activo.id, Falla.estado.in_(['reportada', 'en_atencion'])).count():
        motivos.append('falla abierta')
    if Alerta.query.filter_by(activo_id=activo.id, tipo='posible_falla', atendida=False).count():
        motivos.append('lecturas fuera de lo normal')
    return motivos


def proximo_mantenimiento(activo):
    from . import mantenimiento
    fechas = []
    for p in mantenimiento.programas_de(activo):
        est = mantenimiento.estado_programa(p)
        if est.get('fecha'):
            fechas.append(est['fecha'])
    ot = (OrdenTrabajo.query.filter(OrdenTrabajo.activo_id == activo.id, OrdenTrabajo.tipo == 'preventiva',
                                    OrdenTrabajo.estado.in_(['pendiente', 'en_proceso']))
          .order_by(OrdenTrabajo.fecha_programada).first())
    if ot:
        fechas.append(ot.fecha_programada)
    return min(fechas) if fechas else None