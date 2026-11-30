"""Brecha 8: entrega controlada de los archivos subidos (/media/).

Sin S3, las evidencias y los respaldos de ajustes quedan en el disco del
servidor. Nginx no debe publicar esa carpeta: cada archivo se pide a esta vista,
que exige sesión (LoginRequiredMiddleware), identifica a qué registro pertenece
el archivo y aplica la misma regla de acceso que ese registro:

- Evidencia: el funcionario dueño de la actividad (o quien subió el archivo),
  la jefatura de su delegación y los perfiles de alcance comunal. Una evidencia
  con los archivos deshabilitados por retención (RNF-017) ya no se entrega.
- Respaldo de un ajuste: el funcionario evaluado, quien gestiona ajustes y el
  delegado de la delegación del funcionario.

Un archivo que no pertenece a ningún registro, o al que el usuario no tiene
acceso, responde 404 (no revela si existe) y el intento queda en la auditoría.

En producción la vista no lee el archivo: responde con `X-Accel-Redirect` y
Nginx lo entrega desde una ubicación `internal` (ver deploy/nginx/sgr_media.conf).
Sin `MEDIA_X_ACCEL_PREFIX` (desarrollo) lo entrega Django.
"""

import mimetypes
import posixpath
from urllib.parse import quote

from django.conf import settings
from django.db.models import Q
from django.http import FileResponse, Http404, HttpResponse
from django.utils._os import safe_join
from django.views.decorators.http import require_GET

from sgr_app.models import AjusteIncentivo, Evidencia
from sgr_app.services.auditoria_acceso import registrar_acceso_denegado


def _ruta_normalizada(ruta):
    ruta = (ruta or '').replace('\\', '/')
    normalizada = posixpath.normpath(ruta).lstrip('/')
    if not ruta or normalizada in ('', '.') or normalizada.startswith('..') or '\x00' in ruta:
        raise Http404
    return normalizada


def puede_ver_evidencia(usuario, evidencia):
    actividad = evidencia.actividad
    if usuario.is_superuser or usuario.es_admin():
        return True
    if usuario.pk in (actividad.funcionario_id, evidencia.subido_por_id):
        return True
    # Mismo alcance que la bandeja de validación y los informes.
    if usuario.esta_limitado_a_delegacion:
        return bool(usuario.delegacion_id and usuario.delegacion_id == actividad.delegacion_id)
    return bool(
        usuario.puede_aprobar_evidencias
        or usuario.es_coordinador_o_delegado()
        or usuario.es_consulta
    )


def puede_ver_respaldo_ajuste(usuario, ajuste):
    from sgr_app.web_views import _es_delegado_informante, _puede_gestionar_ajustes

    if usuario.pk == ajuste.funcionario_id or _puede_gestionar_ajustes(usuario):
        return True
    return bool(
        _es_delegado_informante(usuario)
        and ajuste.funcionario.delegacion_id == usuario.delegacion_id
    )


def _autorizar(usuario, ruta):
    """True si el usuario puede ver el archivo; None si no pertenece a ningún registro."""
    evidencia = (
        Evidencia.todas.select_related('actividad')
        .filter(Q(archivo_foto=ruta) | Q(archivo=ruta))
        .first()
    )
    if evidencia:
        if evidencia.archivos_deshabilitados_en:
            return None
        return puede_ver_evidencia(usuario, evidencia)
    ajuste = AjusteIncentivo.objects.select_related('funcionario').filter(respaldo=ruta).first()
    if ajuste:
        return puede_ver_respaldo_ajuste(usuario, ajuste)
    return None


@require_GET
def servir_archivo(request, ruta):
    ruta = _ruta_normalizada(ruta)
    permitido = _autorizar(request.user, ruta)
    if permitido is None:
        raise Http404
    if not permitido:
        registrar_acceso_denegado(request, detalle=f'Archivo {ruta}')
        raise Http404

    tipo, _ = mimetypes.guess_type(ruta)
    prefijo = getattr(settings, 'MEDIA_X_ACCEL_PREFIX', '')
    if prefijo:
        respuesta = HttpResponse(content_type=tipo or 'application/octet-stream')
        respuesta['X-Accel-Redirect'] = f'{prefijo.rstrip("/")}/{quote(ruta)}'
    else:
        try:
            archivo = open(safe_join(settings.MEDIA_ROOT, ruta), 'rb')
        except (OSError, ValueError):
            raise Http404
        respuesta = FileResponse(archivo, content_type=tipo or 'application/octet-stream')
    nombre = posixpath.basename(ruta)
    respuesta['Content-Disposition'] = f"inline; filename*=UTF-8''{quote(nombre)}"
    respuesta['Cache-Control'] = 'private, max-age=0, no-store'
    respuesta['X-Content-Type-Options'] = 'nosniff'
    return respuesta
