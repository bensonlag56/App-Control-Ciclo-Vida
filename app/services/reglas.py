"""Reglas de negocio deterministas (sin modelo de lenguaje).

Funciones puras, sin base de datos, para poder probarlas con casos resueltos a mano (RNF-13).
"""
import re
import statistics
import unicodedata


def normalizar(texto):
    texto = unicodedata.normalize('NFD', str(texto or '').lower())
    return ''.join(c for c in texto if unicodedata.category(c) != 'Mn')


# ---------------------------------------------------------------- RF-010 Criticidad
UMBRAL_ALTA = 3.8
UMBRAL_MEDIA = 2.6


def criticidad(puntajes, criterios):
    """Promedio ponderado de puntajes de 1 a 5.

    puntajes: {'imp': 5, 'seg': 3, ...}; criterios: [{'id', 'nombre', 'peso'}, ...].
    Devuelve {'puntaje', 'nivel', 'detalle'}; nivel alta desde 3.8, media desde 2.6.
    """
    total = sum(float(c['peso']) for c in criterios) or 1.0
    detalle = []
    for c in criterios:
        p = int((puntajes or {}).get(c['id']) or 1)
        p = min(5, max(1, p))
        detalle.append({'id': c['id'], 'nombre': c['nombre'], 'peso': float(c['peso']), 'puntaje': p,
                        'aporte': round(float(c['peso']) * p / total, 2)})
    puntaje = round(sum(d['peso'] * d['puntaje'] for d in detalle) / total, 2)
    return {'puntaje': puntaje, 'nivel': nivel_criticidad(puntaje), 'detalle': detalle}


def nivel_criticidad(puntaje):
    if puntaje is None:
        return 'baja'
    puntaje = float(puntaje)
    if puntaje >= UMBRAL_ALTA:
        return 'alta'
    if puntaje >= UMBRAL_MEDIA:
        return 'media'
    return 'baja'


def validar_pesos(criterios):
    total = sum(float(c.get('peso') or 0) for c in criterios)
    return abs(total - 100) < 0.01


# ---------------------------------------------------------------- RF-015 Prioridad de la falla
SINTOMAS_GRAVES = ['humo', 'chispa', 'fuego', 'quema', 'quemado', 'fuga de gas', 'descarga', 'corto',
                   'no enciende', 'no arranca', 'no enfria', 'olor', 'explosion', 'electrocut']


def prioridad_falla(nivel_criticidad_activo, sintomas, detenido):
    """Prioridad alta, media o baja con su motivo.

    Puntos: criticidad alta 2, media 1; equipo detenido 2; síntoma grave 1.
    4 o más puntos = alta; 2 o 3 = media; 0 o 1 = baja.
    """
    puntos, motivos = 0, []
    if nivel_criticidad_activo == 'alta':
        puntos += 2
        motivos.append('activo de criticidad alta')
    elif nivel_criticidad_activo == 'media':
        puntos += 1
        motivos.append('activo de criticidad media')
    else:
        motivos.append('activo de criticidad baja')
    if detenido:
        puntos += 2
        motivos.append('equipo detenido')
    texto = normalizar(sintomas)
    grave = next((s for s in SINTOMAS_GRAVES if s in texto), None)
    if grave:
        puntos += 1
        motivos.append(f'síntoma grave («{grave}»)')
    nivel = 'alta' if puntos >= 4 else 'media' if puntos >= 2 else 'baja'
    motivo = ', '.join(motivos)
    return nivel, motivo[0].upper() + motivo[1:] + '.'


# ---------------------------------------------------------------- RF-016 TD y MTTD
def tiempo_deteccion_horas(inicio, deteccion):
    """TD de una falla = hora de detección − hora de inicio, en horas (nunca negativo)."""
    if not inicio or not deteccion:
        return None
    return max(0.0, (deteccion - inicio).total_seconds() / 3600.0)


def mttd(pares):
    """MTTD = Σ(HD − HI) / N, en horas. pares: lista de (inicio, deteccion)."""
    tiempos = [tiempo_deteccion_horas(i, d) for i, d in pares]
    tiempos = [t for t in tiempos if t is not None]
    if not tiempos:
        return None
    return sum(tiempos) / len(tiempos)


# ---------------------------------------------------------------- RF-012 IRA (TE)
def ira(contados, registrados):
    """IRA (%) = (ítems físicos contados / ítems registrados del sistema) × 100."""
    if not registrados:
        return None
    return round(contados / registrados * 100, 2)


# ---------------------------------------------------------------- TC: cumplimiento del preventivo
def tasa_cumplimiento(ordenes, desde, hasta, tolerancia_dias=0):
    """TC (%) = preventivos ejecutados a tiempo / preventivos programados × 100.

    ordenes: iterable de dicts u objetos con tipo, estado, fecha_programada (date) y fecha_cierre (datetime|None).
    Se cuentan como programadas las preventivas no canceladas cuya fecha programada cae entre
    `desde` y `hasta` (ambos date, inclusive). Se ejecutan a tiempo si se cerraron hasta
    `tolerancia_dias` después de la fecha programada.
    Devuelve {'tc', 'programadas', 'a_tiempo'}; tc es None si no hubo programadas.
    """
    def g(o, k):
        return o[k] if isinstance(o, dict) else getattr(o, k)

    programadas = [o for o in ordenes
                   if g(o, 'tipo') == 'preventiva' and g(o, 'estado') != 'cancelada'
                   and desde <= g(o, 'fecha_programada') <= hasta]
    a_tiempo = 0
    for o in programadas:
        cierre = g(o, 'fecha_cierre')
        if g(o, 'estado') == 'cerrada' and cierre is not None:
            dias = (cierre.date() - g(o, 'fecha_programada')).days
            if dias <= tolerancia_dias:
                a_tiempo += 1
    tc = round(a_tiempo / len(programadas) * 100, 2) if programadas else None
    return {'tc': tc, 'programadas': len(programadas), 'a_tiempo': a_tiempo}


# ---------------------------------------------------------------- RF-017 Lecturas fuera de lo normal
PALABRAS_ANOMALIA = ['ruido', 'vibra', 'golpe', 'chirrido', 'humo', 'olor', 'demora', 'recalienta', 'calienta',
                     'fuga', 'chispa']


def detectar_anomalia(historial, nueva, minimo_historial=5, sigmas=2.0):
    """Compara una lectura nueva con el comportamiento normal del activo.

    historial: lista ordenada por fecha de dicts {'fecha', 'uso', 'consumo'} (lecturas previas).
    nueva: dict con las mismas claves y 'observacion'.
    Reglas: (1) uso diario o consumo por unidad de uso por encima de media + 2σ del historial
    (con al menos 5 intervalos previos); (2) observación con ruidos, vibraciones u otros síntomas.
    Devuelve la lista de motivos (vacía si la lectura es normal).
    """
    motivos = []
    texto = normalizar(nueva.get('observacion'))
    encontrados = [p for p in PALABRAS_ANOMALIA if p in texto]
    if encontrados:
        motivos.append('el operario anotó: «' + (nueva.get('observacion') or '').strip() + '»')

    puntos = [h for h in historial if h.get('fecha')] + [nueva]
    tasas, consumos = [], []
    for a, b in zip(puntos, puntos[1:]):
        dias = (b['fecha'] - a['fecha']).total_seconds() / 86400
        if a.get('uso') is not None and b.get('uso') is not None and dias > 0:
            delta = b['uso'] - a['uso']
            if delta >= 0:
                tasas.append(delta / dias)
                if b.get('consumo') is not None and delta > 0:
                    consumos.append(b['consumo'] / delta)
    for serie, nombre, unidad in ((tasas, 'uso diario', 'por día'), (consumos, 'consumo de energía por unidad de uso', '')):
        if len(serie) >= minimo_historial + 1:
            previos, ultimo = serie[:-1], serie[-1]
            media = statistics.mean(previos)
            desv = statistics.pstdev(previos)
            limite = media + sigmas * max(desv, abs(media) * 0.05)
            if ultimo > limite:
                motivos.append(f'{nombre} de {ultimo:.1f} {unidad}'.strip() + f', por encima de lo normal (hasta {limite:.1f})')
    return motivos


# ---------------------------------------------------------------- RF-023 Vida útil restante
def vida_util_restante(vida_total, unidad, edad_meses, uso_actual, ritmo_uso_mensual, fallas_6m,
                       anomalias_abiertas, lecturas, mantenimientos):
    """E[y₁] = E[Z] − t, expresado en meses, con ajustes y nivel de confianza.

    vida_total = E[Z] en la unidad de uso (meses, horas, ciclos o km);
    t = edad en meses o uso acumulado. Para unidades de uso, el resto se pasa a meses con el
    ritmo de uso mensual observado en las lecturas.
    """
    if not vida_total:
        return None
    vida_total = float(vida_total)
    if unidad == 'meses':
        t = float(edad_meses or 0)
        restante_unidad = max(0.0, vida_total - t)
        base_meses = restante_unidad
    else:
        t = float(uso_actual or 0)
        restante_unidad = max(0.0, vida_total - t)
        if not ritmo_uso_mensual or ritmo_uso_mensual <= 0:
            return {'falta_ritmo': True, 'ez': vida_total, 't': t, 'restante_unidad': restante_unidad, 'unidad': unidad}
        base_meses = restante_unidad / ritmo_uso_mensual
    factor, ajustes = 1.0, []
    if fallas_6m:
        f = min(0.3, 0.06 * fallas_6m)
        factor -= f
        ajustes.append(f'{fallas_6m} falla(s) en los últimos 6 meses: −{round(f * 100)} %')
    if anomalias_abiertas:
        factor -= 0.08
        ajustes.append('Lecturas fuera de lo normal sin atender: −8 %')
    ajustada = base_meses * factor
    if lecturas >= 8 and mantenimientos >= 2:
        confianza, margen = 'alta', 0.10
    elif lecturas >= 4 and mantenimientos >= 1:
        confianza, margen = 'media', 0.15
    else:
        confianza, margen = 'baja', 0.25
    minimo = max(0, int(ajustada * (1 - margen)))
    maximo = max(minimo + 1, int(-(-ajustada * (1 + margen) // 1)))
    return {'ez': vida_total, 't': t, 'unidad': unidad, 'restante_unidad': restante_unidad,
            'base_meses': round(base_meses, 1), 'ajustada': round(ajustada, 1), 'min': minimo, 'max': maximo,
            'confianza': confianza, 'ajustes': ajustes}


# ---------------------------------------------------------------- RF-026 Reparar o reemplazar
def reparar_o_reemplazar(reparacion, reemplazo, migracion, gastado_12m, rul_max_meses=None):
    """Si reparar + lo gastado en 12 meses supera el 50 % de reemplazar (equipo + migración),
    o la vida útil restante es de 3 meses o menos, conviene reemplazar (RN17 incluye la migración)."""
    seguir = float(reparacion) + float(gastado_12m)
    nuevo = float(reemplazo) + float(migracion)
    ratio = seguir / nuevo if nuevo else 0.0
    reemplazar = ratio >= 0.5 or (rul_max_meses is not None and rul_max_meses <= 3)
    return {'costo_seguir': round(seguir, 2), 'costo_nuevo': round(nuevo, 2), 'ratio_pct': round(ratio * 100, 1),
            'recomendacion': 'reemplazar' if reemplazar else 'reparar'}


# ---------------------------------------------------------------- Utilidades de texto
def extraer_hora(texto, referencia):
    """Interpreta 'desde las 9', 'a las 14:30', 'hace 2 horas' respecto de una fecha de referencia."""
    t = normalizar(texto)
    m = re.search(r'hace\s+(\d+)\s*(hora|horas|h|min|minutos)', t)
    if m:
        from datetime import timedelta
        n = int(m.group(1))
        return referencia - (timedelta(minutes=n) if m.group(2).startswith('min') else timedelta(hours=n))
    m = re.search(r'(?:desde|a)\s+las?\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm|de la manana|de la tarde|de la noche)?', t)
    if m:
        h = int(m.group(1))
        mi = int(m.group(2) or 0)
        suf = m.group(3) or ''
        if ('pm' in suf or 'tarde' in suf or 'noche' in suf) and h < 12:
            h += 12
        if h > 23 or mi > 59:
            return None
        candidato = referencia.replace(hour=h, minute=mi, second=0, microsecond=0)
        if candidato > referencia:  # la hora aún no llega hoy: fue el día anterior
            from datetime import timedelta
            candidato -= timedelta(days=1)
        return candidato
    return None
