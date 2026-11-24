import hashlib
import io
import os
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from PIL import Image, ImageOps, UnidentifiedImageError

FORMATOS_EVIDENCIA = {
    'JPEG': ('.jpg', 'image/jpeg'),
    'PNG': ('.png', 'image/png'),
    'WEBP': ('.webp', 'image/webp'),
    'PDF': ('.pdf', 'application/pdf'),
}
FORMATOS_DOCUMENTO = ('PDF',)
# Contenido activo que un acta o informe no necesita y que puede usarse para
# atacar a quien abre el archivo: se rechaza (RNF-017).
MARCAS_PDF_ACTIVO = (b'/JavaScript', b'/JS', b'/Launch', b'/EmbeddedFile', b'/RichMedia', b'/XFA')


def _es_pdf(archivo):
    archivo.seek(0)
    cabecera = archivo.read(1024)
    archivo.seek(0)
    return isinstance(cabecera, bytes) and cabecera.lstrip().startswith(b'%PDF-')


def _validar_pdf(archivo):
    archivo.seek(0)
    contenido = archivo.read()
    archivo.seek(0)
    if b'%%EOF' not in contenido[-2048:]:
        raise ValidationError('El documento PDF está incompleto o dañado.')
    if any(marca in contenido for marca in MARCAS_PDF_ACTIVO):
        raise ValidationError(
            'El PDF contiene contenido activo (scripts, archivos incrustados o acciones automáticas) '
            'y no se acepta como evidencia.'
        )
    return {
        'nombre_archivo': os.path.basename((archivo.name or '').replace('\\', '/')),
        'formato': 'PDF',
        'mime_type': 'application/pdf',
        'tamano_bytes': archivo.size,
    }


def validar_archivo_evidencia(archivo):
    if not archivo:
        raise ValidationError('Selecciona un archivo de imagen como evidencia.')

    if archivo.size > settings.EVIDENCE_MAX_FILE_SIZE:
        limite_mib = settings.EVIDENCE_MAX_FILE_SIZE / (1024 * 1024)
        raise ValidationError(
            f'Cada fotografía debe pesar como máximo {limite_mib:g} MiB.'
        )

    # RF-012: además de fotografías se aceptan documentos (actas, informes) en PDF.
    if 'PDF' in getattr(settings, 'EVIDENCE_ALLOWED_DOCUMENTS', ()) and _es_pdf(archivo):
        metadatos = _validar_pdf(archivo)
        from sgr_app.services.antivirus import escanear_archivo

        metadatos['antivirus'] = escanear_archivo(archivo)
        return metadatos

    try:
        archivo.seek(0)
        with Image.open(archivo) as imagen:
            formato = (imagen.format or '').upper()
            if imagen.width * imagen.height > settings.EVIDENCE_MAX_IMAGE_PIXELS:
                raise ValidationError(
                    'La resolución de la imagen supera el máximo permitido.'
                )
            imagen.verify()
    except ValidationError:
        raise
    except (
        Image.DecompressionBombError,
        OSError,
        UnidentifiedImageError,
        ValueError,
    ) as exc:
        raise ValidationError('El archivo no contiene una imagen válida.') from exc
    finally:
        archivo.seek(0)

    formatos_permitidos = set(settings.EVIDENCE_ALLOWED_FORMATS)
    if formato not in formatos_permitidos:
        permitidos = ', '.join(sorted(formatos_permitidos))
        raise ValidationError(
            f'Formato de imagen no permitido. Formatos aceptados: {permitidos}.'
        )

    from sgr_app.services.antivirus import escanear_archivo

    return {
        'nombre_archivo': os.path.basename((archivo.name or '').replace('\\', '/')),
        'formato': formato,
        'mime_type': FORMATOS_EVIDENCIA.get(formato, ('', ''))[1],
        'tamano_bytes': archivo.size,
        'antivirus': escanear_archivo(archivo),
    }


def sha256_archivo(archivo):
    """SHA-256 del contenido real del archivo (RN-010 / RNF-017)."""
    digest = hashlib.sha256()
    archivo.seek(0)
    for bloque in iter(lambda: archivo.read(64 * 1024), b''):
        digest.update(bloque)
    archivo.seek(0)
    return digest.hexdigest()


def _sanear_imagen(archivo, formato):
    """
    Vuelve a codificar la imagen con Pillow (RNF-009 / RNF-017).

    - Elimina EXIF/XMP, incluida la ubicación GPS del dispositivo.
    - Aplica la orientación EXIF a los píxeles para no girar la foto.
    - Descarta cualquier contenido ajeno a la imagen (datos tras el final del
      archivo, cargas ocultas en metadatos).
    El contenido saneado reemplaza al original en el mismo objeto subido.
    """
    archivo.seek(0)
    with Image.open(archivo) as original:
        imagen = ImageOps.exif_transpose(original)
        icc_profile = original.info.get('icc_profile')
        if formato == 'JPEG' and imagen.mode not in ('RGB', 'L'):
            imagen = imagen.convert('RGB')
        salida = io.BytesIO()
        opciones = {'icc_profile': icc_profile} if icc_profile else {}
        if formato == 'JPEG':
            imagen.save(salida, 'JPEG', quality=90, optimize=True, **opciones)
        elif formato == 'WEBP':
            imagen.save(salida, 'WEBP', quality=90, **opciones)
        else:
            imagen.save(salida, 'PNG', optimize=True, **opciones)
    datos = salida.getvalue()

    destino = archivo.file
    destino.seek(0)
    destino.truncate()
    destino.write(datos)
    if hasattr(destino, 'flush'):
        destino.flush()
    destino.seek(0)
    archivo.size = len(datos)


def metadatos_archivo_evidencia(archivo, subido_por):
    metadatos = validar_archivo_evidencia(archivo)
    es_documento = metadatos['formato'] in FORMATOS_DOCUMENTO
    if not getattr(archivo, '_sgr_saneado', False):
        if not es_documento:
            _sanear_imagen(archivo, metadatos['formato'])
        archivo._sgr_saneado = True
        archivo._sgr_sha256 = sha256_archivo(archivo)
    metadatos['tamano_bytes'] = archivo.size
    metadatos['sha256'] = archivo._sgr_sha256
    metadatos['exif_eliminado'] = not es_documento
    if not getattr(archivo, '_sgr_storage_name_set', False):
        extension = FORMATOS_EVIDENCIA[metadatos['formato']][0]
        archivo.name = f'{uuid.uuid4().hex}{extension}'
        archivo._sgr_storage_name_set = True
    metadatos['subido_por'] = subido_por.get_username() if subido_por else None
    return metadatos


def campos_archivo_evidencia(archivo, subido_por):
    """Campos para crear una Evidencia a partir de un archivo subido.

    Las imágenes van en `archivo_foto`; los documentos PDF, en `archivo`.
    """
    metadatos = metadatos_archivo_evidencia(archivo, subido_por)
    campo = 'archivo' if metadatos['formato'] in FORMATOS_DOCUMENTO else 'archivo_foto'
    return {campo: archivo, 'metadatos': metadatos}


# CU-29 (A3): al registrar una actividad se adjuntan hasta tres fotografías.
MAX_FOTOS_POR_REGISTRO = 3
MENSAJE_MAX_FOTOS = f'Puedes adjuntar hasta {MAX_FOTOS_POR_REGISTRO} fotografías por registro.'
