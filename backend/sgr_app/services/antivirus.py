"""Escaneo antivirus de evidencias con ClamAV (RNF-017).

Usa el protocolo INSTREAM del demonio `clamd` (socket Unix o TCP), sin
dependencias adicionales. Se activa con EVIDENCE_ANTIVIRUS=clamd; en desarrollo
queda en "off". Si el antivirus está activo pero no responde, la carga se
rechaza (EVIDENCE_ANTIVIRUS_REQUIRED=True) o se acepta dejando una alerta.
"""
import logging
import socket
import struct

from django.conf import settings
from django.core.exceptions import ValidationError

logger = logging.getLogger('sgr.security')

TAMANO_BLOQUE = 64 * 1024
MENSAJE_INFECTADO = 'El archivo fue bloqueado por el antivirus y no se guardó.'
MENSAJE_NO_DISPONIBLE = (
    'No fue posible verificar el archivo con el antivirus. Intenta nuevamente en unos minutos.'
)


def _conectar():
    timeout = getattr(settings, 'CLAMD_TIMEOUT', 30)
    ruta_socket = getattr(settings, 'CLAMD_SOCKET', '')
    if ruta_socket and hasattr(socket, 'AF_UNIX'):
        conexion = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        conexion.settimeout(timeout)
        conexion.connect(ruta_socket)
        return conexion
    return socket.create_connection(
        (getattr(settings, 'CLAMD_HOST', '127.0.0.1'), getattr(settings, 'CLAMD_PORT', 3310)),
        timeout=timeout,
    )


def _respuesta_instream(archivo):
    """Envía el archivo a clamd y devuelve su respuesta (p. ej. 'stream: OK')."""
    conexion = _conectar()
    try:
        conexion.sendall(b'zINSTREAM\0')
        archivo.seek(0)
        for bloque in iter(lambda: archivo.read(TAMANO_BLOQUE), b''):
            conexion.sendall(struct.pack('!L', len(bloque)) + bloque)
        conexion.sendall(struct.pack('!L', 0))
        respuesta = b''
        while not respuesta.endswith(b'\0'):
            parte = conexion.recv(4096)
            if not parte:
                break
            respuesta += parte
    finally:
        conexion.close()
        archivo.seek(0)
    return respuesta.rstrip(b'\0').decode('utf-8', errors='replace').strip()


def escanear_archivo(archivo):
    """Devuelve el resultado para los metadatos o lanza ValidationError si se bloquea."""
    if getattr(settings, 'EVIDENCE_ANTIVIRUS', 'off') != 'clamd':
        return 'no_configurado'
    if getattr(archivo, '_sgr_antivirus', None):
        return archivo._sgr_antivirus
    try:
        respuesta = _respuesta_instream(archivo)
    except OSError as exc:
        logger.error('Antivirus no disponible al revisar una evidencia: %s', exc)
        if getattr(settings, 'EVIDENCE_ANTIVIRUS_REQUIRED', True):
            raise ValidationError(MENSAJE_NO_DISPONIBLE) from exc
        archivo._sgr_antivirus = 'no_disponible'
        return archivo._sgr_antivirus
    if respuesta.endswith('OK'):
        archivo._sgr_antivirus = 'limpio'
        return archivo._sgr_antivirus
    if respuesta.endswith('FOUND'):
        firma = respuesta.split(':', 1)[-1].replace('FOUND', '').strip()
        logger.warning('Evidencia bloqueada por el antivirus: %s', firma)
        from sgr_app.services.eventos_seguridad import registrar_evento

        registrar_evento(
            'EVIDENCIA_INFECTADA',
            f'Se bloqueó la carga de un archivo de evidencia con la firma «{firma}».',
            agrupar_por=firma[:100],
        )
        raise ValidationError(MENSAJE_INFECTADO)
    logger.error('Respuesta inesperada del antivirus: %s', respuesta[:200])
    if getattr(settings, 'EVIDENCE_ANTIVIRUS_REQUIRED', True):
        raise ValidationError(MENSAJE_NO_DISPONIBLE)
    archivo._sgr_antivirus = 'no_disponible'
    return archivo._sgr_antivirus
