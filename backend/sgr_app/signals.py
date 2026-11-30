"""Registro técnico de eventos de autenticación (OWASP A09).

Nunca se registran contraseñas, códigos 2FA ni el contenido de formularios.
"""

from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.dispatch import receiver

from sgr_app.services.seguridad_acceso import obtener_ip_cliente, security_logger


@receiver(user_logged_in)
def registrar_inicio_sesion(sender, request, user, **kwargs):
    security_logger.info(
        'Inicio de sesión: usuario=%s ip=%s', user.pk, obtener_ip_cliente(request),
    )


@receiver(user_logged_out)
def registrar_cierre_sesion(sender, request, user, **kwargs):
    security_logger.info(
        'Cierre de sesión: usuario=%s ip=%s',
        getattr(user, 'pk', None), obtener_ip_cliente(request),
    )


@receiver(user_login_failed)
def registrar_login_fallido(sender, credentials, request=None, **kwargs):
    # Django ya enmascara la contraseña en `credentials`; solo se usa el usuario.
    security_logger.warning(
        'Inicio de sesión fallido: usuario=%r ip=%s',
        str(credentials.get('username', ''))[:150], obtener_ip_cliente(request),
    )


# Brecha 3: los permisos de los roles se calculan una vez por instancia de usuario
# (Usuario._permisos_de_roles). Al cambiar sus roles se vuelve a calcular.
from django.db.models.signals import m2m_changed  # noqa: E402

from sgr_app.models import Usuario  # noqa: E402


@receiver(m2m_changed, sender=Usuario.roles.through)
def recalcular_permisos_de_roles(sender, instance, **kwargs):
    if isinstance(instance, Usuario):
        instance._cache_permisos_roles = None


# Brecha 1: las asignaciones de metas que no se ajustaron siguen al cargo. Si el
# administrador cambia la meta o la ponderación de un ítem, se copian.
from django.db.models.signals import post_save  # noqa: E402

from sgr_app.models import ItemMedicion  # noqa: E402


@receiver(post_save, sender=ItemMedicion)
def asignaciones_siguen_al_cargo(sender, instance, raw=False, **kwargs):
    if raw:
        return
    from sgr_app.services.metas import seguir_al_cargo

    seguir_al_cargo(instance)
