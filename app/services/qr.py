"""Etiquetas QR por activo (RF-011)."""
from io import BytesIO

import qrcode
from flask import current_app
from fpdf import FPDF


def url_activo(activo):
    return f"{current_app.config['BASE_URL']}/qr/{activo.codigo_qr}"


def png(texto, caja=8):
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=caja, border=2)
    q.add_data(texto)
    q.make(fit=True)
    img = q.make_image(fill_color='black', back_color='white')
    out = BytesIO()
    img.save(out, format='PNG')
    return out.getvalue()


def hoja_pdf(activos, empresa_nombre=''):
    """Hoja A4 con etiquetas de 63 × 38 mm (3 columnas × 7 filas)."""
    pdf = FPDF(format='A4', unit='mm')
    pdf.set_auto_page_break(False)
    pdf.set_margins(8, 10, 8)
    ancho, alto, cols, filas = 63, 38, 3, 7
    for i, a in enumerate(activos):
        if i % (cols * filas) == 0:
            pdf.add_page()
        pos = i % (cols * filas)
        x = 8 + (pos % cols) * (ancho + 2)
        y = 10 + (pos // cols) * (alto + 1)
        pdf.set_draw_color(180, 180, 180)
        pdf.rect(x, y, ancho, alto)
        pdf.image(BytesIO(png(url_activo(a), 6)), x=x + 2, y=y + 3, w=32, h=32)
        pdf.set_xy(x + 35, y + 5)
        pdf.set_font('Helvetica', 'B', 11)
        pdf.multi_cell(ancho - 37, 5, _latin(a.codigo))
        pdf.set_x(x + 35)
        pdf.set_font('Helvetica', '', 8)
        pdf.multi_cell(ancho - 37, 4, _latin(a.nombre[:60]))
        pdf.set_xy(x + 35, y + alto - 8)
        pdf.set_font('Helvetica', 'I', 6)
        pdf.multi_cell(ancho - 37, 3, _latin(empresa_nombre[:40]))
    return bytes(pdf.output())


def _latin(texto):
    return str(texto or '').encode('latin-1', 'replace').decode('latin-1')
