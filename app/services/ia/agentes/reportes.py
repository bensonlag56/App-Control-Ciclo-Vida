"""Agente de revisión y reportes: estado, riesgo, resumen, indicadores, costos y tablas a pedido (RF-036)."""
from datetime import timedelta

from ....models import Activo, Alerta, Falla, Lectura, OrdenTrabajo, Vencimiento, ahora
from ... import activos as svc_activos
from ... import alertas as svc_alertas
from ... import costos as svc_costos
from ... import fallas as svc_fallas
from ... import indicadores
from ... import propuestas as svc_prop
from ... import reglas
from ...formato import etiqueta, fecha, fecha_hora, horas
from ..base import Respuesta, enlace, propuesta, sugerencias, tabla
from . import vida_util

AGENTE = 'revision_reportes'


def estado(analisis, usuario):
    a = analisis.activo
    abiertas = svc_fallas.abiertas(usuario.empresa_id).filter(Falla.activo_id == a.id).all()
    lineas = [f'**{a.nombre}** ({a.codigo}) está **{etiqueta(a.estado).lower()}**; criticidad '
              f'{svc_activos.nivel(a)} ({float(a.criticidad or 0):.2f}).']
    if abiertas:
        lineas.append('Fallas abiertas: ' + '; '.join(f'«{f.sintomas[:80]}» (prioridad {f.prioridad})' for f in abiertas) + '.')
    else:
        lineas.append('No tiene fallas abiertas.')
    al = Alerta.query.filter_by(activo_id=a.id, tipo='posible_falla', atendida=False).first()
    if al:
        lineas.append(f'Alerta de lecturas fuera de lo normal: {al.detalle}')
    txt_vida, r = vida_util.texto_activo(a)
    if r and not r.get('falta_ritmo'):
        lineas.append(f"Uso restante estimado: aproximadamente {r['min']} a {r['max']} meses.")
    prox = svc_activos.proximo_mantenimiento(a)
    if prox:
        lineas.append(f'Próximo mantenimiento: {fecha(prox)}.')
    lec = Lectura.query.filter_by(activo_id=a.id).order_by(Lectura.fecha.desc()).first()
    if lec:
        v = lec.valor_uso(a.unidad_uso)
        lineas.append(f'Última lectura: {fecha_hora(lec.fecha)}' + (f', {v:g} {a.unidad_uso}' if v is not None else '')
                      + (f'. Observación: {lec.observacion}' if lec.observacion else '') + '.')
    return Respuesta(texto='\n'.join(lineas), bloques=[enlace('Ver ficha del equipo', f'/activos/{a.id}')],
                     agente=AGENTE, redactar=True, fuente='Ficha del activo, lecturas y fallas registradas.')


def riesgo(analisis, usuario):
    filas = []
    for a in Activo.query.filter(Activo.empresa_id == usuario.empresa_id, Activo.estado != 'baja').all():
        m = svc_activos.motivos_riesgo(a)
        if m:
            filas.append((len(m), float(a.criticidad or 0), a, m))
    if not filas:
        return Respuesta(texto='Ningún equipo presenta señales de riesgo: no hay fallas abiertas, lecturas fuera de lo '
                               'normal ni desgaste avanzado.', agente=AGENTE)
    filas.sort(key=lambda x: (-x[0], -x[1]))
    texto = 'Equipos con más riesgo de fallar:\n' + '\n'.join(
        f'- **{a.nombre}** (criticidad {svc_activos.nivel(a)}): {", ".join(m)}.' for _, _, a, m in filas[:5])
    return Respuesta(texto=texto, agente=AGENTE, redactar=True,
                     fuente='Fallas abiertas, alertas de lecturas y desgaste de los equipos.')


def resumen(analisis, usuario):
    nuevas = svc_alertas.no_leidas(usuario)
    altas = [x for x in nuevas if x.prioridad == 'alta']
    abiertas = svc_fallas.abiertas(usuario.empresa_id).count()
    props = svc_prop.pendientes(usuario)
    lineas = [f'Tienes **{len(nuevas)} alertas sin leer**' + (f', {len(altas)} de prioridad alta' if altas else '') + '.',
              f'Fallas abiertas: {abiertas}.']
    for x in nuevas[:5]:
        lineas.append(f'- {x.titulo}: {x.detalle}')
    if props:
        lineas.append(f'Propuestas por decidir: {len(props)}.')
    return Respuesta(texto='\n'.join(lineas), bloques=[propuesta(p) for p in props[:3]] + [enlace('Ir al centro de alertas', '/alertas')],
                     agente=AGENTE, redactar=True, fuente='Centro de alertas.')


def vencimientos(analisis, usuario):
    a = analisis.activo
    q = Vencimiento.query.join(Activo).filter(Activo.empresa_id == usuario.empresa_id)
    if a:
        q = q.filter(Vencimiento.activo_id == a.id)
    vs = q.order_by(Vencimiento.fecha_vencimiento).all()
    if not vs:
        return Respuesta(texto='No hay vencimientos registrados' + (f' para {a.nombre}.' if a else '.'), agente=AGENTE)
    hoy = ahora().date()
    texto = 'Vencimientos:\n' + '\n'.join(
        f"- **{etiqueta(v.tipo)}** · {v.descripcion} ({v.activo.nombre}): {fecha(v.fecha_vencimiento)} "
        f"({'en ' + str((v.fecha_vencimiento - hoy).days) + ' días' if v.fecha_vencimiento >= hoy else 'vencido'})."
        for v in vs[:10])
    return Respuesta(texto=texto, agente=AGENTE, fuente='Control de vencimientos.')


def costos(analisis, usuario):
    if not usuario.es_propietario:
        return Respuesta(texto='La información de costos solo la ve el propietario.', agente=AGENTE)
    a = analisis.activo
    if a:
        t = svc_costos.totales(a)
        texto = (f"Gastos de **{a.nombre}**: compra S/ {t['compra']:,.2f}, mantenimiento S/ {t['mantenimiento']:,.2f}, "
                 f"reparaciones S/ {t['reparacion']:,.2f} y repuestos S/ {t['repuestos']:,.2f}. "
                 f"Total: **S/ {t['total']:,.2f}**. En los últimos 12 meses (sin la compra): "
                 f"S/ {svc_costos.gastado_12_meses(a):,.2f}.")
        return Respuesta(texto=texto, bloques=[enlace('Ver costos en la ficha', f'/activos/{a.id}?tab=costos')], agente=AGENTE,
                         fuente='Compra del activo, órdenes cerradas y repuestos usados.')
    return tablas_respuesta('gastos', usuario)


def reparar(analisis, usuario):
    if not usuario.es_propietario:
        return Respuesta(texto='La decisión de reparar o reemplazar corresponde al propietario (RN01).', agente=AGENTE)
    a = analisis.activo
    if not a:
        return Respuesta(texto='¿De qué equipo quieres evaluar si conviene reparar o reemplazar?', agente=AGENTE)
    return Respuesta(texto=(f'Para comparar, abre la calculadora «¿Reparar o reemplazar?» de **{a.nombre}** e ingresa el '
                            'costo de la reparación, el de un equipo nuevo y el de migrar la información. La recomendación '
                            'sale de una regla fija y la decisión final es tuya.'),
                     bloques=[enlace('Abrir la calculadora', f'/activos/{a.id}?tab=costos')], agente=AGENTE)


def indicador(nombre, usuario):
    from ....extensions import db
    from ....models import Empresa
    e = db.session.get(Empresa, usuario.empresa_id)
    desde, hasta = indicadores.rango('mes')
    if nombre == 'mttd':
        fallas = indicadores.fallas_periodo(e.id, desde, hasta)
        m = indicadores.mttd_horas(fallas)
        texto = (f'El **MTTD** de este mes es **{horas(m)}**, calculado con {len(fallas)} fallas: '
                 'promedio de (hora de detección − hora de inicio).' if m is not None else 'Este mes no hay fallas registradas.')
    elif nombre == 'ira':
        r = indicadores.ira_periodo(e.id, desde - timedelta(days=180), hasta)
        u = r['ultimo']
        texto = (f'El último conteo físico ({fecha(u.cerrado_en)}, {u.ubicacion}) dio un **IRA de {float(u.ira):.1f} %**: '
                 f'{u.contados} ítems contados de {u.registrados} registrados.' if u else 'Aún no hay conteos físicos cerrados.')
    else:
        r = indicadores.tc(e, desde, hasta)
        texto = (f"La **tasa de cumplimiento del mantenimiento preventivo** de este mes es **{r['tc']:.1f} %**: "
                 f"{r['a_tiempo']} de {r['programadas']} preventivos se ejecutaron a tiempo."
                 if r['tc'] is not None else 'Este mes aún no hay mantenimientos preventivos programados que hayan llegado a su fecha.')
    return Respuesta(texto=texto, bloques=[enlace('Ver panel de indicadores', '/panel')] if usuario.es_propietario else [],
                     agente=AGENTE, fuente='Cálculo en Python con los registros de la empresa (RNF-13).')


# ---------------------------------------------------------------- Tablas a pedido (RF-036)
def _tabla_datos(tipo, usuario):
    eid = usuario.empresa_id
    if tipo == 'gastos':
        if not usuario.es_propietario:
            return None
        filas = svc_costos.tabla_empresa(eid)
        return tabla('Gastos por activo', ['Código', 'Activo', 'Compra', 'Mantenimiento', 'Reparación', 'Repuestos', 'Total'],
                     [[f['codigo'], f['nombre'], round(f['compra'], 2), round(f['mantenimiento'], 2), round(f['reparacion'], 2),
                       round(f['repuestos'], 2), round(f['total'], 2)] for f in filas], clave='gastos')
    if tipo == 'fallas':
        fs = svc_fallas.de_empresa(eid).order_by(reglas_orden()).limit(100).all()
        return tabla('Fallas', ['Detección', 'Activo', 'Síntoma', 'Prioridad', 'TD (h)', 'Estado'],
                     [[fecha_hora(f.detectada_en), f.activo.nombre, f.sintomas[:80], f.prioridad, round(f.tiempo_deteccion_h, 2),
                       etiqueta(f.estado)] for f in fs], clave='fallas')
    if tipo == 'lecturas':
        ls = Lectura.query.join(Activo).filter(Activo.empresa_id == eid).order_by(Lectura.fecha.desc()).limit(100).all()
        return tabla('Lecturas de uso', ['Fecha', 'Activo', 'Valor', 'Unidad', 'Consumo (kWh)', 'Observación'],
                     [[fecha_hora(x.fecha), x.activo.nombre, x.valor_uso(x.activo.unidad_uso), x.activo.unidad_uso,
                       float(x.consumo_energia) if x.consumo_energia is not None else None, x.observacion or ''] for x in ls],
                     clave='lecturas')
    if tipo == 'ordenes':
        os_ = OrdenTrabajo.query.join(Activo).filter(Activo.empresa_id == eid).order_by(OrdenTrabajo.fecha_programada.desc()).limit(100).all()
        return tabla('Órdenes de trabajo', ['Código', 'Tipo', 'Activo', 'Programada', 'Cierre', 'Estado'],
                     [[o.codigo, etiqueta(o.tipo), o.activo.nombre, fecha(o.fecha_programada),
                       fecha_hora(o.fecha_cierre) if o.fecha_cierre else '', etiqueta(o.estado)] for o in os_], clave='ordenes')
    acts = Activo.query.filter_by(empresa_id=eid).order_by(Activo.codigo).all()
    return tabla('Activos', ['Código', 'Nombre', 'Categoría', 'Ubicación', 'Estado', 'Criticidad'],
                 [[a.codigo, a.nombre, a.categoria, a.ubicacion or '', etiqueta(a.estado),
                   reglas.nivel_criticidad(a.criticidad)] for a in acts], clave='activos')


def reglas_orden():
    from ....models import Falla
    return Falla.detectada_en.desc()


def tipo_tabla(texto_normal):
    for clave, palabras in (('gastos', ('gasto', 'costo')), ('fallas', ('falla',)), ('lecturas', ('lectura',)),
                            ('ordenes', ('orden', 'mantenimiento')), ('activos', ('activo', 'equipo', 'inventario'))):
        if any(p in texto_normal for p in palabras):
            return clave
    return 'activos'


def tablas_respuesta(tipo, usuario):
    t = _tabla_datos(tipo, usuario)
    if t is None:
        return Respuesta(texto='Esa tabla incluye montos y solo la ve el propietario.', agente=AGENTE)
    if not t['filas']:
        return Respuesta(texto=f"No hay datos para la tabla de {t['titulo'].lower()}.", agente=AGENTE)
    return Respuesta(texto=f"Armé la tabla de **{t['titulo'].lower()}** con {len(t['filas'])} filas. Puedes exportarla a Excel.",
                     bloques=[t], agente=AGENTE, fuente='Registros de la empresa.')


def tabla_pedida(analisis, usuario):
    return tablas_respuesta(tipo_tabla(analisis.normal), usuario)


def ayuda(usuario):
    items = ['- Decirte cómo está un equipo y cuándo le toca mantenimiento.',
             '- Recibir el reporte de una falla y sugerir causas con el manual.',
             '- Contarte qué mantenimientos vienen y proponer órdenes de trabajo.',
             '- Responder con lo que dicen los manuales cargados.']
    if usuario.es_propietario:
        items += ['- Registrar un equipo nuevo conversando.', '- Armar tablas con tus datos para exportarlas a Excel.']
    return Respuesta(texto=f"Hola, {usuario.nombre.split()[0]}. Puedo ayudarte con esto:\n" + '\n'.join(items)
                     + '\nSolo informo y propongo: nada se guarda sin tu confirmación.',
                     bloques=[sugerencias(*sugeridas(usuario))], agente='orquestador')


def sugeridas(usuario):
    a = Activo.query.filter_by(empresa_id=usuario.empresa_id).order_by(Activo.codigo).first()
    s = ['¿Qué equipo tiene más riesgo de fallar?']
    if a:
        s.append(f'¿Cómo está {a.nombre.lower()}?')
    s.append('¿Qué mantenimientos vienen?')
    if usuario.es_propietario:
        s.append('Tabla de gastos por activo')
    else:
        s.append('Tabla de fallas')
    return s


_ = reglas