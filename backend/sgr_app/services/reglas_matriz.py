"""
Reglas de ingreso y de puntaje de la matriz SGR.

Fuente: «Nuevo Requerimientos Octubre 2026» (Coordinación de Delegaciones).

Ingreso (se validan en todas las vías: web, terreno, atención social y API):
- REQ-OCT-03: un funcionario no puede tener más de N actividades en un mismo
  día (N = `PeriodoMedicion.max_actividades_diarias`, 7 por defecto).
- REQ-OCT-04: la semana (lunes a domingo) se cierra el lunes siguiente; desde
  el martes no se puede ingresar nada de la semana anterior.

Puntaje (solo suman las actividades «puntuables»):
- REQ-OCT-02: sin nombre y teléfono del usuario no hay puntaje.
- REQ-OCT-05: si el usuario es el delegado, es «otra gestión» y no suma.
- REQ-OCT-06: las gestiones previas (correos, coordinaciones, invitaciones)
  no suman; el tipo de actividad lo indica con `suma_puntaje`.
"""
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

MAX_ACTIVIDADES_DIARIAS_POR_DEFECTO = 7
TIPO_SOLICITANTE_DELEGADO = 'DELEGADO'

MOTIVO_SIN_CONTACTO = 'Sin nombre y teléfono del usuario'
MOTIVO_USUARIO_DELEGADO = 'El usuario es el delegado (otra gestión)'
MOTIVO_TIPO_SIN_PUNTAJE = 'Gestión previa: el tipo de actividad no suma puntaje'


# ---------------------------------------------------------------------------
# Puntaje
# ---------------------------------------------------------------------------

def _sin_texto(campo):
    return Q(**{f'{campo}__isnull': True}) | Q(**{campo: ''})


def condicion_no_puntuable(prefijo='', incluir_tipo=True):
    """Q que identifica las actividades que no suman (prefijo para relaciones)."""
    p = f'{prefijo}__' if prefijo else ''
    condicion = (
        _sin_texto(f'{p}contacto_nombre')
        | _sin_texto(f'{p}contacto_telefono')
        | Q(**{f'{p}solicitante__tipo_solicitante': TIPO_SOLICITANTE_DELEGADO})
    )
    if incluir_tipo:
        condicion |= Q(**{f'{p}tipo_actividad__suma_puntaje': False})
    return condicion


def filtrar_puntuables(queryset, prefijo=''):
    return queryset.exclude(condicion_no_puntuable(prefijo))


def motivos_sin_puntaje(actividad):
    """Lista de razones por las que una actividad no suma (vacía si suma)."""
    motivos = []
    if not (actividad.contacto_nombre or '').strip() or not (actividad.contacto_telefono or '').strip():
        motivos.append(MOTIVO_SIN_CONTACTO)
    solicitante = actividad.solicitante if actividad.solicitante_id else None
    if solicitante and solicitante.tipo_solicitante == TIPO_SOLICITANTE_DELEGADO:
        motivos.append(MOTIVO_USUARIO_DELEGADO)
    tipo = actividad.tipo_actividad if actividad.tipo_actividad_id else None
    if tipo and not tipo.suma_puntaje:
        motivos.append(MOTIVO_TIPO_SIN_PUNTAJE)
    return motivos


# ---------------------------------------------------------------------------
# Ingreso
# ---------------------------------------------------------------------------

def fecha_minima_ingreso(hoy=None):
    """
    Primer día que todavía se puede ingresar.

    La semana va de lunes a domingo y se cierra el lunes siguiente: el lunes aún
    se ingresa la semana anterior; desde el martes, solo la semana en curso.
    """
    hoy = hoy or timezone.localdate()
    lunes = hoy - timedelta(days=hoy.weekday())
    return lunes - timedelta(days=7) if hoy.weekday() == 0 else lunes


def mensaje_semana_cerrada(fecha_actividad, hoy=None):
    minima = fecha_minima_ingreso(hoy)
    if fecha_actividad and fecha_actividad < minima:
        return (
            f'La semana del {fecha_actividad:%d/%m/%Y} ya cerró: las actividades se ingresan '
            f'a más tardar el lunes siguiente. Hoy se puede ingresar desde el {minima:%d/%m/%Y}.'
        )
    return ''


def limite_diario(periodo=None):
    valor = getattr(periodo, 'max_actividades_diarias', None)
    return MAX_ACTIVIDADES_DIARIAS_POR_DEFECTO if valor is None else valor


def periodo_de_fecha(fecha):
    from sgr_app.models import PeriodoMedicion

    if not fecha:
        return None
    return (
        PeriodoMedicion.objects.filter(fecha_inicio__lte=fecha, fecha_termino__gte=fecha)
        .order_by('-fecha_inicio', '-pk')
        .first()
    )


def mensaje_limite_diario(funcionario, fecha_actividad, nuevas=1, excluir_pk=None, periodo=None):
    """Mensaje de error si el funcionario supera el máximo diario (0 = sin límite)."""
    from sgr_app.models import Actividad

    if not funcionario or not getattr(funcionario, 'pk', None) or not fecha_actividad:
        return ''
    maximo = limite_diario(periodo or periodo_de_fecha(fecha_actividad))
    if not maximo:
        return ''
    registradas = Actividad.objects.filter(
        funcionario=funcionario,
        fecha_actividad=fecha_actividad,
        anulada=False,
    )
    if excluir_pk:
        registradas = registradas.exclude(pk=excluir_pk)
    if registradas.count() + nuevas > maximo:
        return (
            f'Ya hay {registradas.count()} actividad(es) ingresadas el {fecha_actividad:%d/%m/%Y}: '
            f'el máximo diario por funcionario es {maximo}.'
        )
    return ''


def errores_reglas_ingreso(funcionario, fecha_actividad, hoy=None, excluir_pk=None, periodo=None):
    """{campo: mensaje} con las reglas de ingreso que no se cumplen."""
    mensaje = mensaje_semana_cerrada(fecha_actividad, hoy)
    if mensaje:
        return {'fecha_actividad': mensaje}
    mensaje = mensaje_limite_diario(funcionario, fecha_actividad, excluir_pk=excluir_pk, periodo=periodo)
    if mensaje:
        return {'fecha_actividad': mensaje}
    return {}


# ---------------------------------------------------------------------------
# Ausencias (REQ-OCT-07)
# ---------------------------------------------------------------------------

def dias_ausencia(funcionario, desde, hasta):
    """Días corridos de ausencia vigente del funcionario dentro de [desde, hasta]."""
    from sgr_app.models import AusenciaFuncionario

    if not funcionario or not getattr(funcionario, 'pk', None) or not desde or not hasta or hasta < desde:
        return 0
    dias = set()
    ausencias = AusenciaFuncionario.objects.filter(
        funcionario=funcionario,
        anulada=False,
        fecha_inicio__lte=hasta,
        fecha_termino__gte=desde,
    ).values_list('fecha_inicio', 'fecha_termino')
    for inicio, termino in ausencias:
        dia = max(inicio, desde)
        fin = min(termino, hasta)
        while dia <= fin:
            dias.add(dia)
            dia += timedelta(days=1)
    return len(dias)


# ---------------------------------------------------------------------------
# Indicadores de «registro solo para cumplir» (REQ-OCT-10)
# ---------------------------------------------------------------------------
# El documento dice que hay indicadores que muestran si la matriz es un registro
# de lo que se hace o si se registra solo para cumplir, pero no los define.
# Supuesto (Anexo B del checklist): se miran las últimas 2 semanas y se marca
# el patrón si se cumple alguna de estas señales:
#   1. Ingreso atrasado: al menos el umbral de la regla (50 % por defecto) de
#      las actividades se ingresó uno o más días después de realizada, con un
#      mínimo de 5 actividades para no alertar por pocos datos.
#   2. Días al máximo: 3 o más días con el máximo diario de actividades.
VENTANA_INDICADORES_DIAS = 14
MINIMO_ACTIVIDADES_INDICADOR = 5
DIAS_AL_MAXIMO_ALERTA = 3


def indicadores_registro(funcionario, hoy=None, dias=VENTANA_INDICADORES_DIAS):
    """Señales de registro en bloque del funcionario en las últimas `dias` jornadas."""
    from collections import Counter

    from sgr_app.models import Actividad, PeriodoMedicion

    hoy = hoy or timezone.localdate()
    desde = hoy - timedelta(days=dias - 1)
    filas = list(
        Actividad.objects.filter(
            funcionario=funcionario,
            anulada=False,
            fecha_actividad__range=(desde, hoy),
        ).values_list('fecha_actividad', 'fecha_registro')
    )
    total = len(filas)
    atrasadas = sum(
        1 for fecha_actividad, registrada in filas
        if registrada and timezone.localtime(registrada).date() > fecha_actividad
    )
    por_dia = Counter(fecha_actividad for fecha_actividad, _ in filas)
    # Una sola consulta de períodos para toda la ventana.
    periodos = list(
        PeriodoMedicion.objects.filter(fecha_inicio__lte=hoy, fecha_termino__gte=desde)
        .order_by('-fecha_inicio', '-pk')
    )
    dias_al_maximo = 0
    for dia, cantidad in por_dia.items():
        periodo = next((p for p in periodos if p.fecha_inicio <= dia <= p.fecha_termino), None)
        maximo = limite_diario(periodo)
        if maximo and cantidad >= maximo:
            dias_al_maximo += 1
    return {
        'desde': desde,
        'hasta': hoy,
        'total': total,
        'atrasadas': atrasadas,
        'pct_atrasadas': round(atrasadas / total * 100, 1) if total else 0.0,
        'dias_al_maximo': dias_al_maximo,
    }


def motivos_registro_sospechoso(indicadores, umbral_pct_atrasadas=50):
    """Señales que se cumplen (lista vacía si el registro parece diario y normal)."""
    motivos = []
    if (
        umbral_pct_atrasadas is not None
        and indicadores['total'] >= MINIMO_ACTIVIDADES_INDICADOR
        and indicadores['pct_atrasadas'] >= umbral_pct_atrasadas
    ):
        motivos.append(
            f"{indicadores['pct_atrasadas']:.0f} % de las actividades ({indicadores['atrasadas']} de "
            f"{indicadores['total']}) se ingresó días después de realizada"
        )
    if indicadores['dias_al_maximo'] >= DIAS_AL_MAXIMO_ALERTA:
        motivos.append(f"{indicadores['dias_al_maximo']} días con el máximo diario de actividades")
    return motivos
