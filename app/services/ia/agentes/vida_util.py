"""Estimación aproximada del uso restante de un equipo (función de apoyo; no es un indicador de la investigación)."""
from ....models import Activo
from ... import activos as svc_activos
from ..base import Respuesta, enlace

AGENTE = 'vida_util'


def texto_activo(a):
    r = svc_activos.vida_util(a)
    if r is None:
        return (f'No puedo estimarlo para **{a.nombre}** porque falta registrar su vida útil esperada '
                '(según el manual del fabricante).'), None
    if r.get('falta_ritmo'):
        return f'Aún no hay suficientes lecturas de **{a.nombre}** para estimar cuánto uso le queda.', r
    return (f"A **{a.nombre}** le quedan aproximadamente **{r['min']} a {r['max']} meses** de uso, según su vida útil "
            'esperada y el uso registrado. Es una referencia para planificar, no una fecha exacta.'), r


def responder(analisis, usuario):
    a = analisis.activo
    if a:
        texto, _ = texto_activo(a)
        return Respuesta(texto=texto, bloques=[enlace('Ver ficha del equipo', f'/activos/{a.id}')], agente=AGENTE,
                         fuente='Ficha del activo y lecturas de uso.')
    filas = []
    for x in Activo.query.filter(Activo.empresa_id == usuario.empresa_id, Activo.estado != 'baja').order_by(Activo.codigo):
        r = svc_activos.vida_util(x)
        if r and not r.get('falta_ritmo'):
            filas.append((r['max'], f"- **{x.nombre}**: aprox. {r['min']} a {r['max']} meses."))
    if not filas:
        return Respuesta(texto='Aún no hay datos suficientes para estimar el uso restante de tus equipos.', agente=AGENTE)
    filas.sort()
    return Respuesta(texto='Uso restante aproximado, de menor a mayor:\n' + '\n'.join(t for _, t in filas),
                     agente=AGENTE, fuente='Vida útil esperada del fabricante y lecturas de uso.')