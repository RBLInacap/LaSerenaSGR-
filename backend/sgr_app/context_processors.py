import logging

from django.utils import timezone
from sgr_app.models import PeriodoMedicion, Evidencia
from sgr_app.periodos import get_nombre_trimestre_actual, get_nombre_trimestre_corto
from sgr_app.menu_lateral import construir_menu

logger = logging.getLogger(__name__)


def sgr_global_context(request):
    try:
        periodo = PeriodoMedicion.objects.filter(cerrado=False).order_by('-fecha_inicio').first()
        if not periodo:
            periodo = PeriodoMedicion.objects.order_by('-fecha_inicio').first()
    except Exception:
        periodo = None

    # Conteo de evidencias pendientes de validación
    try:
        pendientes_count = Evidencia.objects.filter(estado=Evidencia.Estado.PENDIENTE).count()
    except Exception:
        pendientes_count = 0

    try:
        from sgr_app.gestion_territorial_views import consultas_pendientes_para
        consultas_pendientes = (
            consultas_pendientes_para(request.user) if getattr(request, 'user', None) else 0
        )
    except Exception:
        consultas_pendientes = 0

    # Menú lateral agrupado por funcionalidad (ver menu_lateral.py).
    try:
        resolver = getattr(request, 'resolver_match', None)
        menu_lateral = construir_menu(
            getattr(request, 'user', None),
            getattr(resolver, 'url_name', None),
            {'consultas_pendientes': consultas_pendientes},
        )
    except Exception:
        logger.exception('No se pudo construir el menú lateral')
        menu_lateral = []

    return {
        'menu_lateral': menu_lateral,
        'consultas_pendientes': consultas_pendientes,
        'periodo_activo': periodo,
        'nombre_periodo_activo': get_nombre_trimestre_actual(),
        'nombre_periodo_corto': get_nombre_trimestre_corto(),
        'fecha_hoy_sistema': timezone.localtime(timezone.now()).strftime('%d/%m/%Y'),
        'total_pendientes_global': pendientes_count,
    }
