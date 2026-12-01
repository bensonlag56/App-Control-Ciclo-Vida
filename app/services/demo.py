"""Datos de ejemplo ficticios para probar el sistema (comando: flask demo).

Las empresas, personas, marcas y manuales son inventados; no corresponden a las empresas
entrevistadas ni a fabricantes reales. Contraseña de todos los usuarios: demo123.
"""
import random
from datetime import datetime, timedelta

from ..extensions import db
from ..models import (Activo, Documento, Empresa, Falla, Lectura, MovimientoRepuesto, OrdenTrabajo,
                      ProgramaMantenimiento, Repuesto, Tecnico, Usuario, Vencimiento, ahora)
from . import activos as svc_activos
from . import almacenamiento, alertas, conteo
from .ia import rag

MANUALES = {
    'secadora': ('Manual de operación y mantenimiento - Secadora SD-30.txt', [
        (9, 'Limpieza del filtro de pelusa. Limpie el filtro de pelusa al final de cada jornada. Un filtro obstruido '
            'reduce el flujo de aire, alarga el secado y aumenta el riesgo de sobrecalentamiento.'),
        (14, 'Problemas de secado. Si el ciclo se prolonga o la ropa sale húmeda: 1) revise y limpie el filtro de pelusa; '
             '2) verifique que el ducto de salida de aire no esté bloqueado; 3) compruebe el sensor de temperatura o '
             'humedad; 4) revise la resistencia calefactora.'),
        (18, 'Ruidos y vibraciones. Ruido metálico o vibración: revise los rodamientos del tambor y la tensión de la '
             'correa. Detenga el equipo si el ruido aumenta.'),
        (22, 'El equipo no enciende. Verifique la alimentación eléctrica, el interruptor de seguridad de la puerta y el '
             'fusible de control. No abra el tablero eléctrico sin un técnico.'),
    ]),
    'lavadora': ('Manual de operación y mantenimiento - Lavadora LX-25.txt', [
        (21, 'Vibración excesiva al centrifugar. Distribuya la carga de forma uniforme, revise los amortiguadores y los '
             'pernos de anclaje. Una vibración persistente puede indicar rodamientos gastados.'),
        (23, 'Fugas de agua. Revise el empaque de la puerta, las mangueras de ingreso y la válvula de desagüe. Cierre la '
             'llave de agua antes de inspeccionar.'),
        (25, 'No desagua o no centrifuga. Limpie el filtro de la bomba de desagüe y verifique que la manguera no esté '
             'doblada. Si la bomba no gira, consulte a un técnico.'),
    ]),
    'camara': ('Ficha técnica - Cámara frigorífica CF-20.txt', [
        (6, 'La cámara no llega a temperatura. Revise que la puerta cierre bien y que el empaque no esté dañado, limpie el '
            'condensador y verifique el nivel de refrigerante. Si el compresor no arranca, llame al técnico de frío.'),
        (9, 'Formación de hielo en el evaporador. Ejecute un deshielo manual y revise el temporizador de deshielo y el drenaje.'),
    ]),
}


def _texto_manual(paginas):
    return '\n'.join(f'--- página {p} ---\n{t}\n' for p, t in paginas).encode('utf-8')


def _manual(activo, clave, usuario):
    nombre, paginas = MANUALES[clave]
    datos = _texto_manual(paginas)
    # el separador de página del texto se interpreta en rag.extraer_texto
    partes = [(p, t) for p, t in paginas]
    k = almacenamiento.clave_para(activo.empresa_id, nombre)
    almacenamiento.guardar(k, datos, 'text/plain')
    d = Documento(activo_id=activo.id, tipo='manual', url_archivo=k, subido_por=usuario.id, nombre=nombre,
                  tamano=len(datos), content_type='text/plain', subido_en=ahora() - timedelta(days=200))
    db.session.add(d)
    db.session.flush()
    # índice con números de página reales del manual ficticio
    from ..models import FragmentoDocumento
    from .ia import llm
    vectores = [None] * len(partes)
    if llm.disponible():
        try:
            vectores = llm.embeddings([t for _, t in partes], 'documento', nombre)
        except llm.ErrorIA:
            pass
    for i, ((p, t), v) in enumerate(zip(partes, vectores)):
        db.session.add(FragmentoDocumento(documento_id=d.id, empresa_id=activo.empresa_id, activo_id=activo.id,
                                          pagina=p, orden=i, texto=t, embedding=v))
    d.para_asistente = True
    return d


def _activo(empresa, usuario, **kw):
    criterios = kw.pop('criterios')
    a = svc_activos.guardar({**kw, 'criterios': criterios}, usuario)
    a.creado_en = datetime.combine(a.fecha_compra, datetime.min.time()) if a.fecha_compra else ahora()
    return a


def _lecturas(activo, usuario, dias, por_dia, inicial, consumo_por_unidad=None, extra=None):
    hoy = ahora()
    valor = inicial
    rnd = random.Random(activo.codigo)
    for d in range(dias, 0, -1):
        valor += por_dia * rnd.uniform(0.85, 1.15)
        f = (hoy - timedelta(days=d)).replace(hour=18, minute=rnd.randint(0, 40), second=0)
        lec = Lectura(activo_id=activo.id, usuario_id=usuario.id, fecha=f)
        setattr(lec, {'ciclos': 'ciclos', 'horas': 'horas', 'km': 'kilometraje'}[activo.unidad_uso], round(valor, 1))
        if consumo_por_unidad:
            lec.consumo_energia = round(por_dia * consumo_por_unidad * rnd.uniform(0.9, 1.1), 1)
        db.session.add(lec)
    if extra:
        valor += extra['uso']
        lec = Lectura(activo_id=activo.id, usuario_id=usuario.id, fecha=hoy - timedelta(hours=extra.get('horas', 20)),
                      observacion=extra.get('observacion'))
        setattr(lec, {'ciclos': 'ciclos', 'horas': 'horas', 'km': 'kilometraje'}[activo.unidad_uso], round(valor, 1))
        if extra.get('consumo') is not None:
            lec.consumo_energia = extra['consumo']
        db.session.add(lec)
    return valor


def _ot_preventiva(activo, usuario, tecnico, programada, cierre_dias_despues, costo, descripcion, programa=None):
    from . import mantenimiento
    ot = mantenimiento.crear_orden(activo, 'preventiva', programada, usuario, descripcion=descripcion, programa=programa,
                                   tecnico_id=tecnico.id if tecnico else None)
    if cierre_dias_despues is not None:
        ot.estado = 'cerrada'
        ot.fecha_cierre = datetime.combine(programada + timedelta(days=cierre_dias_despues), datetime.min.time()).replace(hour=16)
        ot.trabajo_realizado = 'Limpieza, lubricación y ajuste general.'
        ot.costo_mano_obra = costo
    return ot


def _falla_historica(activo, usuario, tecnico, dias_atras, td_horas, sintomas, detenido, costo, repuesto=None, cant=0):
    from . import reglas
    det = (ahora() - timedelta(days=dias_atras)).replace(hour=15, minute=0, second=0)
    ini = det - timedelta(hours=td_horas)
    nivel, motivo = reglas.prioridad_falla(svc_activos.nivel(activo), sintomas, detenido)
    f = Falla(activo_id=activo.id, reportado_por=usuario.id, inicio_estimado=ini, detectada_en=det, sintomas=sintomas,
              equipo_detenido=detenido, prioridad=nivel, prioridad_motivo=motivo, estado='cerrada', origen='formulario',
              parada_fin=det + timedelta(hours=6) if detenido else None)
    db.session.add(f)
    db.session.flush()
    from . import mantenimiento
    ot = mantenimiento.crear_orden(activo, 'correctiva', det.date(), usuario, descripcion=f'Atender falla: {sintomas[:120]}',
                                   falla=f, tecnico_id=tecnico.id)
    ot.estado = 'cerrada'
    ot.fecha_cierre = det + timedelta(hours=6)
    ot.trabajo_realizado = 'Reparación y prueba de funcionamiento.'
    ot.costo_mano_obra = costo
    if repuesto and cant:
        repuesto.stock = float(repuesto.stock) - cant
        db.session.add(MovimientoRepuesto(repuesto_id=repuesto.id, orden_id=ot.id, tipo='salida', cantidad=cant,
                                          fecha=ot.fecha_cierre, usuario_id=usuario.id, costo_unitario=repuesto.costo_unitario))
    return f


def cargar():
    if Empresa.query.filter_by(ruc='20000000001').first():
        return False
    hoy = ahora().date()

    # ------------------------------------------------------------ Empresa 1: lavandería
    e1 = Empresa(ruc='20000000001', razon_social='Lavandería Demo E.I.R.L.', rubro='Lavandería industrial',
                 configuracion={**Empresa.CONFIG_DEFECTO, 'anticipacion_dias': 30, 'ubicaciones': ['Local principal', 'Almacén']})
    db.session.add(e1)
    db.session.flush()
    prop = Usuario(empresa_id=e1.id, nombre='Rosa Díaz', usuario='propietario', rol='propietario', telefono='900000001',
                   acepto_privacidad_en=ahora())
    op = Usuario(empresa_id=e1.id, nombre='Luis Rojas', usuario='operario', rol='operario', telefono='900000002',
                 acepto_privacidad_en=ahora())
    op2 = Usuario(empresa_id=e1.id, nombre='Ana Vega', usuario='operario.b', rol='operario', acepto_privacidad_en=ahora())
    for u in (prop, op, op2):
        u.set_password('demo123')
        db.session.add(u)
    db.session.flush()

    lav1 = _activo(e1, prop, nombre='Lavadora 1', categoria='Lavadora industrial', marca='Lavanor', modelo='LX-25',
                   numero_serie='LX25-0193', ubicacion='Local principal', fecha_compra=(hoy - timedelta(days=1100)).isoformat(),
                   costo_compra=18500, vida_util_total=40000, unidad_uso='ciclos', costo_hora_parada=45, estado='operativo',
                   codigo='LAV-01', criterios={'imp': 5, 'seg': 3, 'cos': 4, 'rep': 4})
    lav2 = _activo(e1, prop, nombre='Lavadora 2', categoria='Lavadora industrial', marca='Lavanor', modelo='LX-25',
                   numero_serie='LX25-0418', ubicacion='Local principal', fecha_compra=(hoy - timedelta(days=700)).isoformat(),
                   costo_compra=19200, vida_util_total=40000, unidad_uso='ciclos', costo_hora_parada=45, estado='operativo',
                   codigo='LAV-02', criterios={'imp': 4, 'seg': 3, 'cos': 4, 'rep': 4})
    sec1 = _activo(e1, prop, nombre='Secadora 1', categoria='Secadora industrial', marca='Secanor', modelo='SD-30',
                   numero_serie='SD30-1102', ubicacion='Local principal', fecha_compra=(hoy - timedelta(days=900)).isoformat(),
                   costo_compra=15800, vida_util_total=30000, unidad_uso='ciclos', costo_hora_parada=40, estado='operativo',
                   codigo='SEC-01', criterios={'imp': 4, 'seg': 4, 'cos': 3, 'rep': 3})
    sec2 = _activo(e1, prop, nombre='Secadora 2', categoria='Secadora industrial', marca='Secanor', modelo='SD-30',
                   numero_serie='SD30-1187', ubicacion='Local principal', fecha_compra=(hoy - timedelta(days=1000)).isoformat(),
                   costo_compra=15800, vida_util_total=12000, unidad_uso='ciclos', costo_hora_parada=40, estado='operativo',
                   codigo='SEC-02', criterios={'imp': 5, 'seg': 4, 'cos': 4, 'rep': 3})
    pla = _activo(e1, prop, nombre='Plancha industrial', categoria='Calandra', marca='Planor', modelo='CL-120',
                  numero_serie='CL120-0077', ubicacion='Local principal', fecha_compra=(hoy - timedelta(days=1300)).isoformat(),
                  costo_compra=22400, vida_util_total=20000, unidad_uso='horas', costo_hora_parada=30, estado='operativo',
                  codigo='PLA-01', criterios={'imp': 3, 'seg': 4, 'cos': 3, 'rep': 4})
    pc = _activo(e1, prop, nombre='Computadora de caja', categoria='Equipo de cómputo', marca='Genérica', modelo='PC-5',
                 ubicacion='Almacén', fecha_compra=(hoy - timedelta(days=500)).isoformat(), costo_compra=2800,
                 vida_util_total=60, unidad_uso='meses', costo_hora_parada=20, estado='operativo', codigo='PC-01',
                 criterios={'imp': 4, 'seg': 1, 'cos': 2, 'rep': 3})

    t1 = Tecnico(empresa_id=e1.id, nombre='Luis Rojas', especialidad='Mantenimiento general', telefono='900000002', tipo='interno')
    t2 = Tecnico(empresa_id=e1.id, nombre='Jorge Paredes', especialidad='Electromecánica industrial', telefono='900000102',
                 tipo='externo', proveedor='Servicio Técnico Paredes')
    db.session.add_all([t1, t2])
    r1 = Repuesto(empresa_id=e1.id, codigo='REP-001', nombre='Filtro de pelusa', stock=2, stock_minimo=3, unidad='unid.', costo_unitario=45)
    r2 = Repuesto(empresa_id=e1.id, codigo='REP-002', nombre='Correa de transmisión', stock=4, stock_minimo=2, unidad='unid.', costo_unitario=120)
    r3 = Repuesto(empresa_id=e1.id, codigo='REP-003', nombre='Rodamiento 6205', stock=6, stock_minimo=2, unidad='unid.', costo_unitario=35)
    r4 = Repuesto(empresa_id=e1.id, codigo='INS-001', nombre='Grasa multiuso', tipo='insumo', stock=3, stock_minimo=1, unidad='kg', costo_unitario=28)
    db.session.add_all([r1, r2, r3, r4])
    db.session.flush()
    for r in (r1, r2, r3, r4):
        db.session.add(MovimientoRepuesto(repuesto_id=r.id, tipo='entrada', cantidad=float(r.stock) + 2,
                                          fecha=ahora() - timedelta(days=200), usuario_id=prop.id, costo_unitario=r.costo_unitario))
        r.stock = float(r.stock) + 2

    # Lecturas: 40 días; la Secadora 2 tiene una lectura reciente fuera de lo normal
    _lecturas(lav1, op, 40, 48, 8200, 0.9)
    _lecturas(lav2, op, 40, 44, 5600, 0.9)
    _lecturas(sec1, op, 40, 40, 6100, 1.6)
    v_sec2 = _lecturas(sec2, op, 40, 38, 5000, 1.6)
    db.session.flush()
    from . import lecturas
    lecturas.registrar(sec2, op, {'uso': round(v_sec2 + 39, 1), 'consumo_energia': 118,
                                  'observacion': 'Ruido metálico y el secado demora más de lo normal'},
                       fecha=ahora() - timedelta(minutes=90))
    _lecturas(pla, op, 40, 7, 15400, 4.0)

    # Programas preventivos
    p1 = ProgramaMantenimiento(activo_id=lav1.id, descripcion='Mantenimiento preventivo general', disparador='fecha',
                               frecuencia_dias=90, proxima_fecha=hoy + timedelta(days=6), anticipacion_dias=30)
    p2 = ProgramaMantenimiento(activo_id=lav2.id, descripcion='Mantenimiento preventivo general', disparador='fecha',
                               frecuencia_dias=90, proxima_fecha=hoy + timedelta(days=50), anticipacion_dias=30)
    uso_sec1 = svc_activos.uso_actual(sec1)
    p3 = ProgramaMantenimiento(activo_id=sec1.id, descripcion='Cambio de correa y revisión de tambor', disparador='uso',
                               umbral_uso=500, uso_referencia=(uso_sec1 or 0) - 470, anticipacion_dias=7)
    p4 = ProgramaMantenimiento(activo_id=sec2.id, descripcion='Mantenimiento preventivo general', disparador='fecha',
                               frecuencia_dias=120, proxima_fecha=hoy + timedelta(days=26), anticipacion_dias=30)
    p5 = ProgramaMantenimiento(activo_id=pla.id, descripcion='Lubricación y revisión de rodillos', disparador='fecha',
                               frecuencia_dias=60, proxima_fecha=hoy + timedelta(days=12), anticipacion_dias=15)
    db.session.add_all([p1, p2, p3, p4, p5])
    db.session.flush()

    # Historial de preventivas (para TC) y de fallas (para MTTD) en los últimos 6 meses
    hist = [(lav1, 170, 0, 180), (lav2, 150, 1, 180), (sec1, 140, 4, 160), (sec2, 120, 0, 160), (pla, 110, 0, 120),
            (lav1, 80, 1, 180), (lav2, 60, 0, 180), (sec1, 45, 6, 160), (pla, 50, 0, 120), (sec2, 25, 2, 160),
            (pc, 20, 0, 60), (pla, 8, None, 0)]
    for a, dias, retraso, costo in hist:
        _ot_preventiva(a, prop, t1, hoy - timedelta(days=dias), retraso, costo, 'Mantenimiento preventivo programado',
                       programa=p5 if (a is pla and retraso is None) else None)
    fallas_hist = [(lav2, 160, 26, 'Fuga de agua por la puerta durante el lavado', False, 150, None, 0),
                   (sec1, 130, 20, 'Ruido metálico al girar el tambor', False, 180, r3, 2),
                   (lav1, 100, 15, 'Vibración excesiva al centrifugar', True, 220, r3, 1),
                   (sec2, 75, 10, 'La ropa sale húmeda al terminar el ciclo', False, 120, r1, 1),
                   (pla, 50, 8, 'No calienta de forma pareja', True, 260, None, 0),
                   (lav2, 30, 5, 'No desagua al terminar el ciclo', True, 140, None, 0),
                   (sec1, 12, 4, 'Olor a quemado al iniciar el ciclo', True, 300, r2, 1)]
    for args in fallas_hist:
        _falla_historica(args[0], op, t2, *args[1:])

    # Falla abierta de hoy
    from . import fallas
    fallas.reportar(lav2, op, ahora() - timedelta(hours=3), 'Fuga de agua por la puerta durante el lavado', True)

    # Vencimientos
    db.session.add_all([
        Vencimiento(activo_id=lav2.id, tipo='garantia', descripcion='Garantía del fabricante', fecha_vencimiento=hoy + timedelta(days=20), anticipacion_dias=30),
        Vencimiento(activo_id=sec1.id, tipo='inspeccion', descripcion='Inspección eléctrica anual', fecha_vencimiento=hoy + timedelta(days=75)),
        Vencimiento(activo_id=pc.id, tipo='licencia', descripcion='Licencia del sistema de facturación', fecha_vencimiento=hoy - timedelta(days=3)),
    ])

    # Manuales para el asistente (RAG)
    _manual(sec1, 'secadora', prop)
    _manual(sec2, 'secadora', prop)
    _manual(lav1, 'lavadora', prop)
    _manual(lav2, 'lavadora', prop)

    # Conteos físicos cerrados (IRA)
    db.session.flush()
    for dias, encontrados in ((40, 5), (19, 4), (5, 5)):
        c = conteo.iniciar(e1.id, op, 'Local principal')
        c.iniciado_en = ahora() - timedelta(days=dias, hours=1)
        for d in c.detalles[:encontrados]:
            d.encontrado_en = ahora() - timedelta(days=dias)
        if encontrados < 5:
            c.no_registrados = ['Centrifugadora pequeña sin etiqueta']
        conteo.cerrar(c, op)
        c.cerrado_en = ahora() - timedelta(days=dias)

    # ------------------------------------------------------------ Empresa 2: distribuidora
    e2 = Empresa(ruc='20000000002', razon_social='Distribuidora Demo S.A.C.', rubro='Distribución de perecibles',
                 configuracion={**Empresa.CONFIG_DEFECTO, 'anticipacion_dias': 7, 'ubicaciones': ['Almacén central', 'Flota']})
    db.session.add(e2)
    db.session.flush()
    prop2 = Usuario(empresa_id=e2.id, nombre='Carlos Mendoza', usuario='distribuidora', rol='propietario', acepto_privacidad_en=ahora())
    op3 = Usuario(empresa_id=e2.id, nombre='Pedro Ruiz', usuario='operario.d', rol='operario', acepto_privacidad_en=ahora())
    for u in (prop2, op3):
        u.set_password('demo123')
        db.session.add(u)
    db.session.flush()
    cam = _activo(e2, prop2, nombre='Camión refrigerado 3 t', categoria='Vehículo', marca='Rutanor', modelo='CR-3T',
                  numero_serie='Placa T1Z-482', ubicacion='Flota', fecha_compra=(hoy - timedelta(days=1500)).isoformat(),
                  costo_compra=128000, vida_util_total=400000, unidad_uso='km', costo_hora_parada=90, estado='operativo',
                  codigo='VEH-01', criterios={'imp': 5, 'seg': 4, 'cos': 5, 'rep': 5})
    cf = _activo(e2, prop2, nombre='Cámara frigorífica', categoria='Equipo de frío', marca='Frionor', modelo='CF-20',
                 numero_serie='CF20-332', ubicacion='Almacén central', fecha_compra=(hoy - timedelta(days=1200)).isoformat(),
                 costo_compra=46000, vida_util_total=60000, unidad_uso='horas', costo_hora_parada=120, estado='operativo',
                 codigo='CAM-01', criterios={'imp': 5, 'seg': 3, 'cos': 4, 'rep': 4})
    bal = _activo(e2, prop2, nombre='Balanza de plataforma', categoria='Balanza', marca='Pesanor', modelo='BP-500',
                  ubicacion='Almacén central', fecha_compra=(hoy - timedelta(days=800)).isoformat(), costo_compra=3900,
                  vida_util_total=96, unidad_uso='meses', costo_hora_parada=25, estado='operativo', codigo='BAL-01',
                  criterios={'imp': 4, 'seg': 1, 'cos': 2, 'rep': 2})
    tra = _activo(e2, prop2, nombre='Transpaleta eléctrica', categoria='Equipo de carga', marca='Carganor', modelo='TE-15',
                  ubicacion='Almacén central', fecha_compra=(hoy - timedelta(days=600)).isoformat(), costo_compra=14500,
                  vida_util_total=15000, unidad_uso='horas', costo_hora_parada=30, estado='operativo', codigo='TRA-01',
                  criterios={'imp': 3, 'seg': 3, 'cos': 3, 'rep': 2})
    _lecturas(cam, op3, 30, 180, 142000)
    _lecturas(cf, op3, 30, 22, 25600, 1.2)
    _lecturas(tra, op3, 30, 4, 1850)
    db.session.add_all([
        ProgramaMantenimiento(activo_id=cam.id, descripcion='Cambio de aceite y filtro', disparador='uso', umbral_uso=5000,
                              uso_referencia=(svc_activos.uso_actual(cam) or 0) - 4600, anticipacion_dias=7),
        Vencimiento(activo_id=bal.id, tipo='calibracion', descripcion='Calibración anual con patrón', fecha_vencimiento=hoy + timedelta(days=5)),
        Repuesto(empresa_id=e2.id, codigo='REP-101', nombre='Filtro de aceite', stock=3, stock_minimo=2, unidad='unid.', costo_unitario=60),
        Tecnico(empresa_id=e2.id, nombre='Frío Técnico del Norte', especialidad='Refrigeración', telefono='900000201', tipo='externo',
                proveedor='Frío Técnico del Norte'),
    ])
    _manual(cf, 'camara', prop2)
    db.session.flush()

    alertas.refrescar(e1)
    alertas.refrescar(e2)
    db.session.commit()
    _ = (Activo, OrdenTrabajo)
    return True
