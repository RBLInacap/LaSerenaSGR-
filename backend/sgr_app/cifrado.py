"""Cifrado en reposo de secretos guardados en la base de datos.

Observación 9.7 del plan de pruebas (Evaluación 4, OWASP A02): el secreto TOTP
de la verificación en dos pasos se guardaba en texto plano, así que quien
obtuviera un respaldo de la base podía generar los códigos de cualquier cuenta.
Ahora se guarda cifrado con Fernet (AES-128-CBC + HMAC-SHA256) usando una clave
que vive fuera de la base: TOTP_ENCRYPTION_KEY o, si no se define, una derivada
de SECRET_KEY.
"""
import base64
import hashlib
import logging

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.db import models

logger = logging.getLogger('sgr.security')

# Todo token Fernet comienza con el byte de versión 0x80, que en base64 es "gAAAAA".
PREFIJO_FERNET = 'gAAAAA'


def _fernet():
    clave = getattr(settings, 'TOTP_ENCRYPTION_KEY', '') or settings.SECRET_KEY
    # Se acepta cualquier texto como clave: se deriva a los 32 bytes que exige Fernet.
    derivada = hashlib.sha256(f'sgr-totp:{clave}'.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(derivada))


def cifrar(texto):
    if texto in (None, '') or str(texto).startswith(PREFIJO_FERNET):
        return texto
    return _fernet().encrypt(str(texto).encode()).decode()


def descifrar(valor):
    if valor in (None, '') or not str(valor).startswith(PREFIJO_FERNET):
        # Valores en texto plano anteriores a la migración 0075.
        return valor
    try:
        return _fernet().decrypt(str(valor).encode()).decode()
    except InvalidToken:
        # Falla cerrada: sin secreto no se acepta ningún código 2FA, pero el
        # resto del sistema sigue funcionando. Ocurre si cambió la clave.
        logger.error('No se pudo descifrar un secreto 2FA: revisa TOTP_ENCRYPTION_KEY/SECRET_KEY.')
        return None


class SecretoCifradoField(models.CharField):
    """CharField que guarda el valor cifrado y lo entrega descifrado al código."""

    def from_db_value(self, value, expression, connection):
        return descifrar(value)

    def to_python(self, value):
        return descifrar(super().to_python(value))

    def get_prep_value(self, value):
        return cifrar(super().get_prep_value(value))
