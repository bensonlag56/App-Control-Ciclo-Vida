"""Reportes en PDF y Excel (RF-033) y fichas de observación de los indicadores (Anexo 1)."""
from datetime import date, timedelta
from io import BytesIO

from fpdf import FPDF
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from ..models import Activo, ahora
from . import costos, indicadores
from .formato import fecha, fecha_hora, horas

REEMPLAZOS = {'−': '-', '×': 'x', '≥': '>=', '≤': '<=', '₁': '1', '·': '-', '…': '...', '«': '"', '»': '"',
              ' ': ' ', '–': '-', '—': '-', '’': "'"}


def _latin(t):
    t = str('' if t is None else t)
    for a, b in REEMPLAZOS.items():
        t = t.replace(a, b)
    return t.encode('latin-1', 'replace').decode('latin-1')


class _PDF(FPDF):
    titulo = ''
    subtitulo = ''

    def header(self):
        self.set_font('Helvetica', 'B', 13)
        self.set_text_color(21, 32, 42)
        self.cell(0, 7, _latin(self.titulo), new_x='LMARGIN', new_y='NEXT')
        self.set_font('Helvetica', '', 9)
        self.set_text_color(90, 100, 110)
        self.cell(0, 5, _latin(self.subtitulo), new_x='LMARGIN', new_y='NEXT')
        self.ln(3)
        self.set_text_color(0, 0, 0)

    def footer(self):
        self.set_y(-12)
        self.set_font('Helvetica', 'I', 8)
        self.set_text_color(120, 120, 120)
        self.cell(0, 6, f'Página {self.page_no()}', align='R')

    def tabla(self, encabezados, filas, anchos=None):
        anchos = anchos or [self.epw / len(encabezados)] * len(encabezados)
        self.set_font('Helvetica', 'B', 8)
        self.set_fill_color(15, 76, 92)
        self.set_text_color(255, 255, 255)
        for e, w in zip(encabezados, anchos):
            self.cell(w, 7, _latin(e), border=1, fill=True, align='C')
        self.ln()
        self.set_font('Helvetica', '', 8)
        self.set_text_color(0, 0, 0)
        for fila in filas:
            if self.get_y() > self.h - 20:
                self.add_page()
            for v, w in zip(fila, anchos):
                self.cell(w, 6, _latin(v)[:int(w * 0.6)], border=1)
            self.ln()
        self.ln(3)

    def subtitulo_seccion(self, texto):
        self.set_font('Helvetica', 'B', 10)
        self.cell(0, 7, _latin(texto), new_x='LMARGIN', new_y='NEXT')

    def parrafo(self, texto):
        self.set_font('Helvetica', '', 9)
        self.multi_cell(0, 5, _latin(texto))
        self.ln(1)


def _pdf(titulo, subtitulo, horizontal=False):
    pdf = _PDF(orientation='L' if horizontal else 'P', format='A4')
    pdf.titulo, pdf.subtitulo = titulo, subtitulo
    pdf.set_auto_page_break(True, 15)
    pdf.add_page()
    return pdf


def _xlsx_hoja(wb, titulo, encabezados, filas, primera=False):
    ws = wb.active if primera else wb.create_sheet()
    ws.title = titulo[:31]
    ws.append(encabezados)
    for c in ws[1]:
        c.font = Font(bold=True, color='FFFFFF')
        c.fill = PatternFill('solid', fgColor='0F4C5C')
        c.alignment = Alignment(wrap_text=True, vertical='center')
    for f in filas:
        ws.append(list(f))
    for i in range(1, len(encabezados) + 1):
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = 20
    return ws


def _guardar(wb):
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def _periodo_texto(desde, hasta):
    return f'Periodo del {fecha(desde)} al {fecha(hasta)}'


# ---------------------------------------------------------------- Fichas de observación
def ficha_td(empresa, desde, hasta, activo_id=None):
    fallas = indicadores.fallas_periodo(empresa.id, desde, hasta, activo_id)
    filas = [(i, fecha(f.detectada_en), fecha_hora(f.detectada_en), fecha_hora(f.inicio_estimado),
              round(f.tiempo_deteccion_h, 2), f.activo.codigo) for i, f in enumerate(fallas, 1)]
    mttd = indicadores.mttd_horas(fallas)
    return ['Ítem', 'Fecha', 'Hora de detección (HD)', 'Hora de inicio del incidente (HI)',
            'Tiempo de detección (h)', 'Activo'], filas, mttd


def ficha_te(empresa, desde, hasta):
    r = indicadores.ira_periodo(empresa.id, desde, hasta)
    filas = [(i, fecha(c.cerrado_en), c.contados, c.registrados, float(c.ira) if c.ira is not None else None, c.ubicacion)
             for i, c in enumerate(r['conteos'], 1)]
    return ['Ítem', 'Fecha', 'Ítems físicos contados (IFC)', 'Ítems registrados del sistema (IRS)',
            'Tasa de exactitud en el registro (IRA %)', 'Ubicación'], filas, r['promedio']


def semanas(desde, hasta):
    inicio = desde - timedelta(days=desde.weekday())
    while inicio <= hasta:
        fin = inicio + timedelta(days=6)
        yield max(inicio, desde), min(fin, hasta)
        inicio = fin + timedelta(days=1)


def ficha_tc(empresa, desde, hasta, activo_id=None):
    filas = []
    hoy = ahora().date()
    for i, (a, b) in enumerate(semanas(desde, min(hasta, hoy)), 1):
        r = indicadores.tc(empresa, a, b, activo_id)
        filas.append((i, f'{fecha(a)} al {fecha(b)}', r['a_tiempo'], r['programadas'], r['tc']))
    total = indicadores.tc(empresa, desde, hasta, activo_id)
    detalle = [(o.codigo, o.activo.codigo, fecha(o.fecha_programada), fecha_hora(o.fecha_cierre) if o.fecha_cierre else '—',
                o.estado) for o in total['ordenes']]
    return (['Ítem', 'Semana', 'Mantenimientos preventivos ejecutados a tiempo (MPE)',
             'Mantenimientos preventivos programados (MPP)', 'Tasa de cumplimiento (TC %)'], filas, total['tc'], detalle)


def fichas_excel(empresa, desde, hasta, activo_id=None):
    wb = Workbook()
    enc, filas, mttd = ficha_td(empresa, desde, hasta, activo_id)
    ws = _xlsx_hoja(wb, 'TD - MTTD', enc, filas, primera=True)
    ws.append([])
    ws.append(['', '', '', 'MTTD (h)', round(mttd, 2) if mttd is not None else 'sin fallas'])
    enc, filas, prom = ficha_te(empresa, desde, hasta)
    ws = _xlsx_hoja(wb, 'TE - IRA', enc, filas)
    ws.append([])
    ws.append(['', '', '', 'IRA promedio (%)', round(prom, 2) if prom is not None else 'sin conteos'])
    enc, filas, tc, detalle = ficha_tc(empresa, desde, hasta, activo_id)
    ws = _xlsx_hoja(wb, 'TC - Cumplimiento', enc, filas)
    ws.append([])
    ws.append(['', '', '', 'TC del periodo (%)', tc if tc is not None else 'sin preventivos'])
    _xlsx_hoja(wb, 'TC - Órdenes', ['Orden', 'Activo', 'Fecha programada', 'Fecha de cierre', 'Estado'], detalle)
    return _guardar(wb)


def fichas_pdf(empresa, desde, hasta, activo_id=None):
    pdf = _pdf('Fichas de observación de los indicadores', f'{empresa.razon_social} - {_periodo_texto(desde, hasta)}', True)
    enc, filas, mttd = ficha_td(empresa, desde, hasta, activo_id)
    pdf.subtitulo_seccion('Tiempo de detección de fallas (TD): MTTD = suma(HD - HI) / N')
    pdf.tabla(enc, filas, [15, 30, 45, 55, 45, 30])
    pdf.parrafo(f'MTTD del periodo: {horas(mttd) if mttd is not None else "sin fallas"}')
    enc, filas, prom = ficha_te(empresa, desde, hasta)
    pdf.subtitulo_seccion('Tasa de exactitud en el registro (TE): IRA = IFC / IRS x 100')
    pdf.tabla(enc, filas, [15, 30, 55, 60, 60, 40])
    pdf.parrafo(f'IRA promedio: {prom:.2f} %' if prom is not None else 'IRA promedio: sin conteos cerrados')
    enc, filas, tc, _ = ficha_tc(empresa, desde, hasta, activo_id)
    pdf.subtitulo_seccion('Tasa de cumplimiento del mantenimiento preventivo (TC): MPE / MPP x 100')
    pdf.tabla(enc, filas, [15, 55, 70, 70, 50])
    pdf.parrafo(f'TC del periodo: {tc:.2f} %' if tc is not None else 'TC del periodo: sin preventivos programados')
    return bytes(pdf.output())


# ---------------------------------------------------------------- Panel y gastos
def panel_pdf(empresa, datos):
    pdf = _pdf('Panel de indicadores', f"{empresa.razon_social} - {_periodo_texto(datos['desde'], datos['hasta'])}")
    tc = datos['tc']['tc']
    ira = datos['ira']['ultimo']
    pdf.tabla(['Indicador', 'Valor', 'Base'], [
        ('MTTD (TD)', horas(datos['mttd']) if datos['mttd'] is not None else 'sin fallas', f"{datos['n_fallas']} fallas"),
        ('IRA último conteo (TE)', f'{float(ira.ira):.1f} %' if ira and ira.ira is not None else 'sin conteos',
         f'{ira.contados} de {ira.registrados}' if ira else ''),
        ('Cumplimiento preventivo (TC)', f'{tc:.1f} %' if tc is not None else 'sin preventivos',
         f"{datos['tc']['a_tiempo']} de {datos['tc']['programadas']} a tiempo"),
        ('Activos en riesgo', str(len(datos['riesgo'])), ''),
        ('Pérdidas estimadas', f"S/ {datos['perdidas']:,.2f}", 'horas detenido x costo por hora'),
    ], [70, 50, 70])
    pdf.subtitulo_seccion('MTTD por mes (horas)')
    pdf.tabla(['Mes', 'MTTD (h)', 'Fallas'], [(m['etiqueta'], m['valor'] if m['valor'] is not None else '—', m['n'])
                                              for m in datos['mttd_mes']], [60, 60, 60])
    pdf.subtitulo_seccion('Cumplimiento del preventivo por mes')
    pdf.tabla(['Mes', 'TC (%)', 'Programados'], [(m['etiqueta'], m['valor'] if m['valor'] is not None else '—', m['n'])
                                                 for m in datos['tc_mes']], [60, 60, 60])
    pdf.subtitulo_seccion('Activos en riesgo')
    pdf.tabla(['Activo', 'Motivos'], [(a.nombre, ', '.join(m)) for a, m in datos['riesgo']] or [('—', 'Ninguno')], [60, 130])
    pdf.subtitulo_seccion('Fallas del periodo (registros que originan el MTTD)')
    pdf.tabla(['Detección', 'Activo', 'Prioridad', 'TD'], [
        (fecha_hora(f.detectada_en), f.activo.nombre, f.prioridad, horas(f.tiempo_deteccion_h)) for f in datos['fallas']],
        [45, 70, 30, 45])
    return bytes(pdf.output())


def panel_excel(empresa, datos):
    wb = Workbook()
    tc = datos['tc']['tc']
    ira = datos['ira']['ultimo']
    _xlsx_hoja(wb, 'Resumen', ['Indicador', 'Valor', 'Base'], [
        ('MTTD (h)', round(datos['mttd'], 2) if datos['mttd'] is not None else None, f"{datos['n_fallas']} fallas"),
        ('IRA último conteo (%)', float(ira.ira) if ira and ira.ira is not None else None,
         f'{ira.contados} de {ira.registrados}' if ira else ''),
        ('TC (%)', tc, f"{datos['tc']['a_tiempo']} de {datos['tc']['programadas']}"),
        ('Activos en riesgo', len(datos['riesgo']), ''),
        ('Pérdidas estimadas (S/)', round(datos['perdidas'], 2), ''),
    ], primera=True)
    _xlsx_hoja(wb, 'MTTD por mes', ['Mes', 'MTTD (h)', 'Fallas'], [(m['etiqueta'], m['valor'], m['n']) for m in datos['mttd_mes']])
    _xlsx_hoja(wb, 'TC por mes', ['Mes', 'TC (%)', 'Programados'], [(m['etiqueta'], m['valor'], m['n']) for m in datos['tc_mes']])
    _xlsx_hoja(wb, 'Fallas', ['Detección', 'Inicio estimado', 'Activo', 'Prioridad', 'TD (h)', 'Estado'], [
        (f.detectada_en, f.inicio_estimado, f.activo.nombre, f.prioridad, round(f.tiempo_deteccion_h, 2), f.estado)
        for f in datos['fallas']])
    return _guardar(wb)


def gastos_excel(empresa, desde=None):
    filas = costos.tabla_empresa(empresa.id, desde)
    wb = Workbook()
    _xlsx_hoja(wb, 'Gastos por activo', ['Código', 'Activo', 'Compra', 'Mantenimiento', 'Reparación', 'Repuestos', 'Total'],
               [(f['codigo'], f['nombre'], f['compra'], f['mantenimiento'], f['reparacion'], f['repuestos'], f['total'])
                for f in filas], primera=True)
    ws2 = wb.create_sheet('Detalle')
    ws2.append(['Activo', 'Fecha', 'Tipo', 'Detalle', 'Monto (S/)'])
    for a in Activo.query.filter_by(empresa_id=empresa.id).order_by(Activo.codigo):
        for g in costos.detalle(a, desde):
            ws2.append([a.codigo, g['fecha'], g['tipo'], g['detalle'], g['monto']])
    return _guardar(wb)


def gastos_pdf(empresa, desde=None):
    filas = costos.tabla_empresa(empresa.id, desde)
    pdf = _pdf('Gastos por activo', empresa.razon_social, True)
    pdf.tabla(['Código', 'Activo', 'Compra', 'Mantenimiento', 'Reparación', 'Repuestos', 'Total'],
              [(f['codigo'], f['nombre'], f"{f['compra']:,.2f}", f"{f['mantenimiento']:,.2f}", f"{f['reparacion']:,.2f}",
                f"{f['repuestos']:,.2f}", f"{f['total']:,.2f}") for f in filas], [25, 70, 35, 35, 35, 35, 40])
    return bytes(pdf.output())


def tabla_excel(titulo, encabezados, filas):
    wb = Workbook()
    _xlsx_hoja(wb, titulo, encabezados, filas, primera=True)
    return _guardar(wb)
