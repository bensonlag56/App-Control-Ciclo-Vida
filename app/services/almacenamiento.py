"""Almacenamiento de documentos: carpeta local o Neon Object Storage (compatible con S3).

Con ALMACENAMIENTO=s3 se usan las variables AWS_ENDPOINT_URL_S3, AWS_ACCESS_KEY_ID,
AWS_SECRET_ACCESS_KEY, AWS_REGION y S3_BUCKET que entrega Neon (o cualquier proveedor S3).
"""
import os
import re
import secrets

from flask import current_app

IMAGENES = {'image/jpeg', 'image/png', 'image/webp', 'image/gif'}
PERMITIDOS = IMAGENES | {'application/pdf', 'text/plain', 'video/mp4', 'video/quicktime', 'video/webm',
                         'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                         'application/vnd.openxmlformats-officedocument.wordprocessingml.document'}


def nombre_seguro(nombre):
    base = re.sub(r'[^A-Za-z0-9._-]+', '_', os.path.basename(nombre or 'archivo'))[-80:]
    return base or 'archivo'


def clave_para(empresa_id, nombre):
    return f'empresa-{empresa_id}/{secrets.token_hex(8)}-{nombre_seguro(nombre)}'


def _cliente_s3():
    import boto3
    return boto3.client('s3', endpoint_url=current_app.config['AWS_ENDPOINT_URL_S3'] or None,
                        region_name=current_app.config['AWS_REGION'] or None)


def guardar(clave, datos, content_type=None):
    if current_app.config['ALMACENAMIENTO'] == 's3':
        _cliente_s3().put_object(Bucket=current_app.config['S3_BUCKET'], Key=clave, Body=datos,
                                 ContentType=content_type or 'application/octet-stream')
        return clave
    ruta = os.path.join(current_app.config['ALMACENAMIENTO_LOCAL'], *clave.split('/'))
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    with open(ruta, 'wb') as f:
        f.write(datos)
    return clave


def leer(clave):
    if current_app.config['ALMACENAMIENTO'] == 's3':
        resp = _cliente_s3().get_object(Bucket=current_app.config['S3_BUCKET'], Key=clave)
        return resp['Body'].read()
    ruta = os.path.join(current_app.config['ALMACENAMIENTO_LOCAL'], *clave.split('/'))
    with open(ruta, 'rb') as f:
        return f.read()


def eliminar(clave):
    try:
        if current_app.config['ALMACENAMIENTO'] == 's3':
            _cliente_s3().delete_object(Bucket=current_app.config['S3_BUCKET'], Key=clave)
        else:
            ruta = os.path.join(current_app.config['ALMACENAMIENTO_LOCAL'], *clave.split('/'))
            if os.path.exists(ruta):
                os.remove(ruta)
    except Exception:  # el registro se borra aunque el archivo ya no exista
        current_app.logger.warning('No se pudo eliminar el archivo %s', clave)


def reducir_imagen(datos, max_lado=1280, calidad=82):
    """Reduce fotos de la cámara para ahorrar espacio (JPEG)."""
    from io import BytesIO
    from PIL import Image, ImageOps
    try:
        img = Image.open(BytesIO(datos))
        img = ImageOps.exif_transpose(img).convert('RGB')
        img.thumbnail((max_lado, max_lado))
        out = BytesIO()
        img.save(out, 'JPEG', quality=calidad, optimize=True)
        return out.getvalue(), 'image/jpeg'
    except Exception:
        return datos, None
