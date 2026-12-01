"""Modelo de datos.

Las 12 tablas de la tesis (Figura 6 y Tabla 5) se mantienen con sus columnas:
empresa, usuario, activo, documento, historial_cambio, falla, lectura,
programa_mantenimiento, orden_trabajo, tecnico, repuesto y movimiento_repuesto.

Para cubrir los requisitos funcionales se agregan 7 tablas de apoyo:
fragmento_documento (RAG de manuales), vencimiento (RF-025), conteo_fisico y
conteo_detalle (RF-012, IRA), alerta (RF-031), propuesta (RF-030) y auditoria (RNF-10).
El aislamiento por empresa (RF-003) usa empresa_id en empresa, usuario, activo, técnico,
repuesto y en las tablas de apoyo; las demás heredan la empresa por su clave foránea.
"""
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import current_app
from flask_login import UserMixin
from sqlalchemy import JSON, BigInteger, Integer
from sqlalchemy.types import TypeDecorator
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db

ID = BigInteger().with_variant(Integer, 'sqlite')

ESTADOS_ACTIVO = ['operativo', 'en_reparacion', 'inactivo', 'baja']
UNIDADES_USO = ['horas', 'ciclos', 'km', 'meses']
TIPOS_DOCUMENTO = ['foto', 'video', 'manual', 'ficha', 'factura', 'garantia', 'contrato']
PRIORIDADES = ['alta', 'media', 'baja']
ESTADOS_FALLA = ['reportada', 'en_atencion', 'resuelta', 'cerrada']
ESTADOS_OT = ['pendiente', 'en_proceso', 'cerrada', 'cancelada']
TIPOS_VENCIMIENTO = ['garantia', 'licencia', 'certificacion', 'inspeccion', 'calibracion']


def ahora():
    """Hora local de la empresa sin zona (America/Lima no tiene horario de verano)."""
    try:
        zona = current_app.config.get('ZONA_HORARIA', 'America/Lima')
    except RuntimeError:
        zona = 'America/Lima'
    return datetime.now(ZoneInfo(zona)).replace(tzinfo=None, microsecond=0)


class Vector(TypeDecorator):
    """Vector de embeddings: pgvector en PostgreSQL (Neon) y JSON en SQLite."""
    impl = JSON(none_as_null=True)
    cache_ok = True

    def __init__(self, dim=768):
        super().__init__()
        self.dim = dim

    def load_dialect_impl(self, dialect):
        if dialect.name == 'postgresql' and _usar_pgvector():
            from pgvector.sqlalchemy import Vector as PgVector
            return dialect.type_descriptor(PgVector(_dimension(self.dim)))
        return dialect.type_descriptor(JSON(none_as_null=True))

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return [float(x) for x in value]

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return [float(x) for x in value]


def _dimension(defecto):
    try:
        return int(current_app.config.get('EMBEDDINGS_DIMENSION', defecto))
    except RuntimeError:
        return defecto


def _usar_pgvector():
    try:
        return bool(current_app.config.get('USAR_PGVECTOR'))
    except RuntimeError:
        return False


# ---------------------------------------------------------------- Organización y acceso
class Empresa(db.Model):
    __tablename__ = 'empresa'
    id = db.Column(ID, primary_key=True)
    ruc = db.Column(db.String(11), unique=True, nullable=False)
    razon_social = db.Column(db.String(150), nullable=False)
    rubro = db.Column(db.String(100))
    creado_en = db.Column(db.DateTime, nullable=False, default=ahora)
    configuracion = db.Column(JSON, nullable=False, default=dict)

    CONFIG_DEFECTO = {
        'anticipacion_dias': 30,          # RN05: un mes en la lavandería, una semana en la distribuidora
        'escalamiento_horas': 4,          # RN12: si una alerta alta no se atiende, se avisa al propietario
        'umbral_uso_pct': 90,             # aviso cuando el uso llega a este % del umbral del plan
        'tolerancia_cumplimiento_dias': 2,  # TC: días de tolerancia para considerar un preventivo "a tiempo"
        'criterios': [
            {'id': 'imp', 'nombre': 'Impacto en la operación', 'peso': 40},
            {'id': 'seg', 'nombre': 'Riesgo para las personas', 'peso': 20},
            {'id': 'cos', 'nombre': 'Costo de reparación', 'peso': 20},
            {'id': 'rep', 'nombre': 'Dificultad de reemplazo', 'peso': 20},
        ],
        'ubicaciones': ['Local principal'],
    }

    def cfg(self, clave):
        valor = (self.configuracion or {}).get(clave)
        return self.CONFIG_DEFECTO.get(clave) if valor is None else valor


class Usuario(UserMixin, db.Model):
    __tablename__ = 'usuario'
    id = db.Column(ID, primary_key=True)
    empresa_id = db.Column(ID, db.ForeignKey('empresa.id'), nullable=False, index=True)
    nombre = db.Column(db.String(100), nullable=False)
    usuario = db.Column(db.String(50), unique=True, nullable=False)
    contrasena_hash = db.Column(db.String(255), nullable=False)
    rol = db.Column(db.String(20), nullable=False)  # propietario | operario
    activo = db.Column(db.Boolean, nullable=False, default=True)
    telefono = db.Column(db.String(20))
    acepto_privacidad_en = db.Column(db.DateTime)  # RNF-14
    creado_en = db.Column(db.DateTime, nullable=False, default=ahora)

    empresa = db.relationship('Empresa')

    def set_password(self, clave):
        # RNF-07: hash scrypt (valor por defecto de Werkzeug 3)
        self.contrasena_hash = generate_password_hash(clave)

    def check_password(self, clave):
        return check_password_hash(self.contrasena_hash, clave)

    @property
    def is_active(self):
        return bool(self.activo)

    @property
    def es_propietario(self):
        return self.rol == 'propietario'


# ---------------------------------------------------------------- Inventario de activos
class Activo(db.Model):
    __tablename__ = 'activo'
    __table_args__ = (db.UniqueConstraint('empresa_id', 'codigo', name='uq_activo_empresa_codigo'),)
    id = db.Column(ID, primary_key=True)
    empresa_id = db.Column(ID, db.ForeignKey('empresa.id'), nullable=False, index=True)
    responsable_id = db.Column(ID, db.ForeignKey('usuario.id'))
    codigo = db.Column(db.String(30), nullable=False)
    nombre = db.Column(db.String(100), nullable=False)
    categoria = db.Column(db.String(50), nullable=False)
    marca = db.Column(db.String(50))
    modelo = db.Column(db.String(50))
    numero_serie = db.Column(db.String(50))
    fecha_compra = db.Column(db.Date)
    costo_compra = db.Column(db.Numeric(12, 2))
    proveedor = db.Column(db.String(100))
    ubicacion = db.Column(db.String(100))
    estado = db.Column(db.String(20), nullable=False, default='operativo')
    vida_util_total = db.Column(db.Numeric(10, 2))   # E[Z] en la unidad de uso
    unidad_uso = db.Column(db.String(10), nullable=False, default='meses')
    criticidad = db.Column(db.Numeric(5, 2))
    codigo_qr = db.Column(db.String(100), unique=True, nullable=False)
    # Columnas de apoyo
    criterios = db.Column(JSON, nullable=False, default=dict)  # puntajes 1-5 por criterio (RF-010)
    costo_hora_parada = db.Column(db.Numeric(10, 2), default=0)  # pérdidas estimadas (RF-032)
    notas = db.Column(db.Text)
    creado_en = db.Column(db.DateTime, nullable=False, default=ahora)

    responsable = db.relationship('Usuario')
    documentos = db.relationship('Documento', back_populates='activo', cascade='all, delete-orphan',
                                 order_by='Documento.subido_en.desc()')

    @property
    def foto_principal(self):
        fotos = [d for d in self.documentos if d.tipo == 'foto' and not d.falla_id and not d.orden_id]
        principal = [d for d in fotos if d.principal]
        return (principal or fotos or [None])[0]


class Documento(db.Model):
    __tablename__ = 'documento'
    id = db.Column(ID, primary_key=True)
    activo_id = db.Column(ID, db.ForeignKey('activo.id', ondelete='CASCADE'), nullable=False, index=True)
    falla_id = db.Column(ID, db.ForeignKey('falla.id', ondelete='SET NULL'))
    orden_id = db.Column(ID, db.ForeignKey('orden_trabajo.id', ondelete='SET NULL'))
    tipo = db.Column(db.String(20), nullable=False)
    url_archivo = db.Column(db.String(500), nullable=False)
    subido_por = db.Column(ID, db.ForeignKey('usuario.id'), nullable=False)
    subido_en = db.Column(db.DateTime, nullable=False, default=ahora)
    # Columnas de apoyo
    nombre = db.Column(db.String(200), nullable=False, default='')
    tamano = db.Column(db.Integer, default=0)
    content_type = db.Column(db.String(100))
    principal = db.Column(db.Boolean, nullable=False, default=False)
    para_asistente = db.Column(db.Boolean, nullable=False, default=False)  # indexado para el RAG

    activo = db.relationship('Activo', back_populates='documentos')
    autor = db.relationship('Usuario')
    fragmentos = db.relationship('FragmentoDocumento', cascade='all, delete-orphan', back_populates='documento')


class FragmentoDocumento(db.Model):
    """Fragmentos de manuales y fichas técnicas con su embedding (RAG)."""
    __tablename__ = 'fragmento_documento'
    id = db.Column(ID, primary_key=True)
    documento_id = db.Column(ID, db.ForeignKey('documento.id', ondelete='CASCADE'), nullable=False, index=True)
    empresa_id = db.Column(ID, db.ForeignKey('empresa.id'), nullable=False, index=True)
    activo_id = db.Column(ID, db.ForeignKey('activo.id', ondelete='CASCADE'), nullable=False, index=True)
    pagina = db.Column(db.Integer)
    orden = db.Column(db.Integer, nullable=False, default=0)
    texto = db.Column(db.Text, nullable=False)
    embedding = db.Column(Vector(768))

    documento = db.relationship('Documento', back_populates='fragmentos')


class HistorialCambio(db.Model):
    __tablename__ = 'historial_cambio'
    id = db.Column(ID, primary_key=True)
    activo_id = db.Column(ID, db.ForeignKey('activo.id', ondelete='CASCADE'), nullable=False, index=True)
    usuario_id = db.Column(ID, db.ForeignKey('usuario.id'), nullable=False)
    campo = db.Column(db.String(50), nullable=False)
    valor_anterior = db.Column(db.Text)
    valor_nuevo = db.Column(db.Text)
    fecha = db.Column(db.DateTime, nullable=False, default=ahora)

    usuario = db.relationship('Usuario')


# ---------------------------------------------------------------- Fallas y monitoreo
class Falla(db.Model):
    __tablename__ = 'falla'
    id = db.Column(ID, primary_key=True)
    activo_id = db.Column(ID, db.ForeignKey('activo.id', ondelete='CASCADE'), nullable=False, index=True)
    reportado_por = db.Column(ID, db.ForeignKey('usuario.id'), nullable=False)
    inicio_estimado = db.Column(db.DateTime, nullable=False)   # HI
    detectada_en = db.Column(db.DateTime, nullable=False)      # HD
    sintomas = db.Column(db.Text, nullable=False)
    equipo_detenido = db.Column(db.Boolean, nullable=False, default=False)
    prioridad = db.Column(db.String(10), nullable=False)
    estado = db.Column(db.String(20), nullable=False, default='reportada')
    origen = db.Column(db.String(20), nullable=False, default='formulario')  # formulario | asistente | alerta
    parada_fin = db.Column(db.DateTime)
    # Columnas de apoyo
    prioridad_motivo = db.Column(db.String(255))
    client_uuid = db.Column(db.String(40), unique=True)  # RF-034: evita duplicados al sincronizar

    activo = db.relationship('Activo')
    reportero = db.relationship('Usuario')
    evidencias = db.relationship('Documento', primaryjoin='Documento.falla_id == Falla.id', viewonly=True)

    @property
    def tiempo_deteccion_h(self):
        return max(0.0, (self.detectada_en - self.inicio_estimado).total_seconds() / 3600)


class Lectura(db.Model):
    __tablename__ = 'lectura'
    id = db.Column(ID, primary_key=True)
    activo_id = db.Column(ID, db.ForeignKey('activo.id', ondelete='CASCADE'), nullable=False, index=True)
    usuario_id = db.Column(ID, db.ForeignKey('usuario.id'), nullable=False)
    fecha = db.Column(db.DateTime, nullable=False, default=ahora)
    horas = db.Column(db.Numeric(10, 2))
    ciclos = db.Column(db.Numeric(10, 2))
    kilometraje = db.Column(db.Numeric(12, 2))
    consumo_energia = db.Column(db.Numeric(10, 2))
    observacion = db.Column(db.Text)  # ruidos o vibraciones
    client_uuid = db.Column(db.String(40), unique=True)

    activo = db.relationship('Activo')
    usuario = db.relationship('Usuario')

    def valor_uso(self, unidad):
        campo = {'horas': 'horas', 'ciclos': 'ciclos', 'km': 'kilometraje'}.get(unidad)
        valor = getattr(self, campo) if campo else None
        return float(valor) if valor is not None else None


# ---------------------------------------------------------------- Mantenimiento
class ProgramaMantenimiento(db.Model):
    __tablename__ = 'programa_mantenimiento'
    id = db.Column(ID, primary_key=True)
    activo_id = db.Column(ID, db.ForeignKey('activo.id', ondelete='CASCADE'), nullable=False, index=True)
    descripcion = db.Column(db.String(200), nullable=False)
    disparador = db.Column(db.String(10), nullable=False)  # fecha | uso
    frecuencia_dias = db.Column(db.Integer)
    umbral_uso = db.Column(db.Numeric(12, 2))
    proxima_fecha = db.Column(db.Date)
    anticipacion_dias = db.Column(db.Integer, nullable=False, default=7)
    # Columnas de apoyo
    uso_referencia = db.Column(db.Numeric(12, 2), default=0)  # uso acumulado en el último mantenimiento
    vigente = db.Column(db.Boolean, nullable=False, default=True)

    activo = db.relationship('Activo')


class Tecnico(db.Model):
    __tablename__ = 'tecnico'
    id = db.Column(ID, primary_key=True)
    empresa_id = db.Column(ID, db.ForeignKey('empresa.id'), nullable=False, index=True)
    nombre = db.Column(db.String(100), nullable=False)
    especialidad = db.Column(db.String(100))
    telefono = db.Column(db.String(20))
    # Columnas de apoyo
    proveedor = db.Column(db.String(100))
    tipo = db.Column(db.String(10), nullable=False, default='externo')  # interno | externo


class OrdenTrabajo(db.Model):
    __tablename__ = 'orden_trabajo'
    id = db.Column(ID, primary_key=True)
    activo_id = db.Column(ID, db.ForeignKey('activo.id', ondelete='CASCADE'), nullable=False, index=True)
    falla_id = db.Column(ID, db.ForeignKey('falla.id', ondelete='SET NULL'))
    programa_id = db.Column(ID, db.ForeignKey('programa_mantenimiento.id', ondelete='SET NULL'))
    usuario_asignado = db.Column(ID, db.ForeignKey('usuario.id'))
    tecnico_id = db.Column(ID, db.ForeignKey('tecnico.id', ondelete='SET NULL'))
    tipo = db.Column(db.String(20), nullable=False)  # preventiva | correctiva
    estado = db.Column(db.String(20), nullable=False, default='pendiente')
    fecha_programada = db.Column(db.Date, nullable=False)
    fecha_cierre = db.Column(db.DateTime)
    trabajo_realizado = db.Column(db.Text)
    # Columnas de apoyo
    codigo = db.Column(db.String(20), nullable=False)
    descripcion = db.Column(db.String(255))
    costo_mano_obra = db.Column(db.Numeric(12, 2), default=0)
    creado_en = db.Column(db.DateTime, nullable=False, default=ahora)
    creado_por = db.Column(ID, db.ForeignKey('usuario.id'))

    activo = db.relationship('Activo')
    falla = db.relationship('Falla')
    programa = db.relationship('ProgramaMantenimiento')
    tecnico = db.relationship('Tecnico')
    asignado = db.relationship('Usuario', foreign_keys=[usuario_asignado])
    movimientos = db.relationship('MovimientoRepuesto', back_populates='orden')

    @property
    def atrasada(self):
        return self.estado in ('pendiente', 'en_proceso') and self.fecha_programada < ahora().date()


# ---------------------------------------------------------------- Repuestos
class Repuesto(db.Model):
    __tablename__ = 'repuesto'
    id = db.Column(ID, primary_key=True)
    empresa_id = db.Column(ID, db.ForeignKey('empresa.id'), nullable=False, index=True)
    nombre = db.Column(db.String(100), nullable=False)
    stock = db.Column(db.Numeric(10, 2), nullable=False, default=0)
    stock_minimo = db.Column(db.Numeric(10, 2), nullable=False, default=0)
    unidad = db.Column(db.String(20), nullable=False, default='unidad')
    # Columnas de apoyo
    codigo = db.Column(db.String(30))
    tipo = db.Column(db.String(10), nullable=False, default='repuesto')  # repuesto | insumo
    costo_unitario = db.Column(db.Numeric(12, 2), default=0)


class MovimientoRepuesto(db.Model):
    __tablename__ = 'movimiento_repuesto'
    id = db.Column(ID, primary_key=True)
    repuesto_id = db.Column(ID, db.ForeignKey('repuesto.id', ondelete='CASCADE'), nullable=False, index=True)
    orden_id = db.Column(ID, db.ForeignKey('orden_trabajo.id', ondelete='SET NULL'))
    tipo = db.Column(db.String(10), nullable=False)  # entrada | salida
    cantidad = db.Column(db.Numeric(10, 2), nullable=False)
    fecha = db.Column(db.DateTime, nullable=False, default=ahora)
    # Columnas de apoyo
    usuario_id = db.Column(ID, db.ForeignKey('usuario.id'))
    costo_unitario = db.Column(db.Numeric(12, 2), default=0)

    repuesto = db.relationship('Repuesto')
    orden = db.relationship('OrdenTrabajo', back_populates='movimientos')
    usuario = db.relationship('Usuario')


# ---------------------------------------------------------------- Tablas de apoyo
class Vencimiento(db.Model):
    __tablename__ = 'vencimiento'
    id = db.Column(ID, primary_key=True)
    activo_id = db.Column(ID, db.ForeignKey('activo.id', ondelete='CASCADE'), nullable=False, index=True)
    tipo = db.Column(db.String(20), nullable=False)
    descripcion = db.Column(db.String(200), nullable=False)
    fecha_vencimiento = db.Column(db.Date, nullable=False)
    anticipacion_dias = db.Column(db.Integer)
    ultimo_resultado = db.Column(db.String(100))
    observacion = db.Column(db.Text)

    activo = db.relationship('Activo')


class ConteoFisico(db.Model):
    __tablename__ = 'conteo_fisico'
    id = db.Column(ID, primary_key=True)
    empresa_id = db.Column(ID, db.ForeignKey('empresa.id'), nullable=False, index=True)
    usuario_id = db.Column(ID, db.ForeignKey('usuario.id'), nullable=False)
    ubicacion = db.Column(db.String(100), nullable=False)
    iniciado_en = db.Column(db.DateTime, nullable=False, default=ahora)
    cerrado_en = db.Column(db.DateTime)
    registrados = db.Column(db.Integer, nullable=False, default=0)
    contados = db.Column(db.Integer, nullable=False, default=0)
    ira = db.Column(db.Numeric(5, 2))
    no_registrados = db.Column(JSON, nullable=False, default=list)

    usuario = db.relationship('Usuario')
    detalles = db.relationship('ConteoDetalle', cascade='all, delete-orphan', back_populates='conteo')


class ConteoDetalle(db.Model):
    __tablename__ = 'conteo_detalle'
    id = db.Column(ID, primary_key=True)
    conteo_id = db.Column(ID, db.ForeignKey('conteo_fisico.id', ondelete='CASCADE'), nullable=False, index=True)
    activo_id = db.Column(ID, db.ForeignKey('activo.id', ondelete='CASCADE'), nullable=False)
    encontrado_en = db.Column(db.DateTime)

    conteo = db.relationship('ConteoFisico', back_populates='detalles')
    activo = db.relationship('Activo')


class Alerta(db.Model):
    __tablename__ = 'alerta'
    id = db.Column(ID, primary_key=True)
    empresa_id = db.Column(ID, db.ForeignKey('empresa.id'), nullable=False, index=True)
    activo_id = db.Column(ID, db.ForeignKey('activo.id', ondelete='CASCADE'))
    tipo = db.Column(db.String(20), nullable=False)  # falla | posible_falla | mantenimiento | vencimiento | stock | inventario
    prioridad = db.Column(db.String(10), nullable=False, default='media')
    titulo = db.Column(db.String(150), nullable=False)
    detalle = db.Column(db.Text)
    clave = db.Column(db.String(120), nullable=False)  # evita duplicar la misma alerta
    ref_tipo = db.Column(db.String(20))
    ref_id = db.Column(ID)
    creada_en = db.Column(db.DateTime, nullable=False, default=ahora)
    leida_por = db.Column(JSON, nullable=False, default=list)
    atendida = db.Column(db.Boolean, nullable=False, default=False)
    atendida_por = db.Column(ID, db.ForeignKey('usuario.id'))
    atendida_en = db.Column(db.DateTime)
    escalada = db.Column(db.Boolean, nullable=False, default=False)
    escalada_en = db.Column(db.DateTime)

    activo = db.relationship('Activo')


class Propuesta(db.Model):
    """Acción propuesta por un agente; no se aplica sin aprobación (RF-030)."""
    __tablename__ = 'propuesta'
    id = db.Column(ID, primary_key=True)
    empresa_id = db.Column(ID, db.ForeignKey('empresa.id'), nullable=False, index=True)
    agente = db.Column(db.String(30), nullable=False)
    tipo = db.Column(db.String(30), nullable=False)  # crear_activo | reportar_falla | crear_orden
    titulo = db.Column(db.String(200), nullable=False)
    detalle = db.Column(db.Text)
    datos = db.Column(JSON, nullable=False, default=dict)
    clave = db.Column(db.String(120))
    estado = db.Column(db.String(20), nullable=False, default='pendiente')  # pendiente | aprobada | rechazada
    solicitada_por = db.Column(ID, db.ForeignKey('usuario.id'))
    creada_en = db.Column(db.DateTime, nullable=False, default=ahora)
    decidida_por = db.Column(ID, db.ForeignKey('usuario.id'))
    decidida_en = db.Column(db.DateTime)
    motivo = db.Column(db.String(255))
    resultado = db.Column(db.String(100))

    solicitante = db.relationship('Usuario', foreign_keys=[solicitada_por])
    decisor = db.relationship('Usuario', foreign_keys=[decidida_por])


class Auditoria(db.Model):
    __tablename__ = 'auditoria'
    id = db.Column(ID, primary_key=True)
    empresa_id = db.Column(ID, db.ForeignKey('empresa.id'), nullable=False, index=True)
    usuario_id = db.Column(ID, db.ForeignKey('usuario.id'))
    accion = db.Column(db.String(80), nullable=False)
    detalle = db.Column(db.Text)
    fecha = db.Column(db.DateTime, nullable=False, default=ahora)

    usuario = db.relationship('Usuario')
