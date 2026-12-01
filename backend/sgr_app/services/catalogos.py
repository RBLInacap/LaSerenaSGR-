"""Opciones de los catálogos de la agenda colectiva (RF-017, RNF-015).

Los territorios y las áreas de apoyo se administran desde los mantenedores; los
formularios leen aquí las opciones vigentes. Un registro antiguo conserva su
valor aunque el elemento del catálogo se haya desactivado o renombrado.
"""
from django.db.models import F, Q

from sgr_app.models import AreaApoyo, Territorio, TipoAtencionSocial


def _con_valor_actual(opciones, incluir):
    incluir = (incluir or '').strip()
    if incluir and incluir not in opciones:
        return [incluir, *opciones]
    return opciones


def opciones_territorio(delegacion_id=None, incluir=None, todas=False):
    """Nombres de territorios vigentes: los de la delegación y los comunales.

    Con `todas=True` (validación de formularios) incluye los de cualquier delegación.
    """
    territorios = Territorio.objects.filter(activo=True)
    if not todas:
        filtro = Q(delegacion__isnull=True)
        if delegacion_id:
            filtro |= Q(delegacion_id=delegacion_id)
        territorios = territorios.filter(filtro)
    nombres = []
    # Primero los de la delegación, luego los comunales; sin repetir nombres.
    for nombre in territorios.order_by(F('delegacion_id').asc(nulls_last=True), 'nombre').values_list('nombre', flat=True):
        if nombre not in nombres:
            nombres.append(nombre)
    return _con_valor_actual(nombres, incluir)


def tipos_atencion_social(area_id=None):
    """Tipos de atención social vigentes para el área del funcionario.

    Si el área no tiene tipos propios (por ejemplo, un administrador o un
    funcionario de otra unidad que gestiona un caso), se ofrecen todos los tipos
    vigentes: antes la lista quedaba vacía y el formulario de la etapa no se
    podía completar.
    """
    tipos = TipoAtencionSocial.objects.filter(activo=True, area__estado=True)
    if area_id and tipos.filter(area_id=area_id).exists():
        tipos = tipos.filter(area_id=area_id)
    return tipos.select_related('area').order_by('nombre')


def opciones_area_apoyo(incluir=None):
    nombres = list(AreaApoyo.objects.filter(activo=True).order_by('nombre').values_list('nombre', flat=True))
    return _con_valor_actual(nombres, incluir)
