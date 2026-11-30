from datetime import date
from django.utils import timezone
from django.db.models import Count, F, Q
from sgr_app.models import (
    MODOS_PORCENTUALES,
    Actividad,
    AjusteIncentivo,
    CompromisoAgenda,
    Delegacion,
    Evidencia,
    PeriodoMedicion,
    Usuario,
    calcular_cumplimiento_por_modo,
    formula_cumplimiento_por_modo,
)
from sgr_app.services.configuracion import (
    items_calculo_funcionario, parametros_calculo, tipos_sin_puntaje_ids,
)
from sgr_app.services.reglas_matriz import condicion_no_puntuable, dias_ausencia


def modo_calculo_item(item):
    """Forma de cálculo del ítem; los snapshots antiguos solo traen `medir_compromisos`."""
    modo = getattr(item, 'modo_calculo', None)
    if modo and modo != 'ACTIVIDADES':
        return modo
    return 'COMPROMISOS' if getattr(item, 'medir_compromisos', False) else 'ACTIVIDADES'


def _base_compromisos_porcentual(funcionario, periodo):
    """Totales del tubo del funcionario en el período, para ítems porcentuales."""
    compromisos = CompromisoAgenda.objects.filter(
        responsable=funcionario,
        fecha_comprometida__range=(periodo.fecha_inicio, periodo.fecha_termino),
    )
    total = compromisos.count()
    realizados = compromisos.filter(estado=CompromisoAgenda.Estado.REALIZADO).count()
    pendientes = compromisos.filter(estado__in=CompromisoAgenda.ESTADOS_PENDIENTES).count()
    return {'total': total, 'realizados': realizados, 'pendientes': pendientes}


def calcular_dias_periodo(periodo: PeriodoMedicion, fecha_corte: date = None):
    """
    Calcula los días computables totales y los días transcurridos hasta la fecha_corte.
    """
    if not fecha_corte:
        fecha_corte = timezone.localdate()

    dias_totales = max((periodo.fecha_termino - periodo.fecha_inicio).days + 1, 1)

    if fecha_corte < periodo.fecha_inicio:
        dias_transcurridos = 0
    elif fecha_corte > periodo.fecha_termino:
        dias_transcurridos = dias_totales
    else:
        dias_transcurridos = (fecha_corte - periodo.fecha_inicio).days + 1

    # Meta esperada al día en % (RN-007): (días transcurridos / días totales) * 100
    meta_esperada_dia_pct = round((dias_transcurridos / dias_totales) * 100.0, 2)
    pct_diario_esperado = round(100.0 / dias_totales, 2)
    parametros = parametros_calculo(periodo)
    umbral_ambar_dia = round(
        meta_esperada_dia_pct * parametros.umbral_semaforo_ambar / 100.0,
        2,
    )
    umbral_verde_dia = round(
        meta_esperada_dia_pct * parametros.umbral_semaforo_verde / 100.0,
        2,
    )

    return {
        'fecha_inicio': periodo.fecha_inicio,
        'fecha_termino': periodo.fecha_termino,
        'dias_totales': dias_totales,
        'dias_transcurridos': dias_transcurridos,
        # Cuadro de fechas de la matriz (diapositivas 17 y 19): días al cierre.
        'dias_restantes': dias_totales - dias_transcurridos,
        'pct_diario_esperado': pct_diario_esperado,
        'meta_esperada_pct': meta_esperada_dia_pct,
        'umbral_verde_ratio': parametros.umbral_semaforo_verde,
        'umbral_ambar_ratio': parametros.umbral_semaforo_ambar,
        'umbral_verde_dia': umbral_verde_dia,
        'umbral_60_dia': umbral_ambar_dia,
        'umbral_ambar_dia': umbral_ambar_dia,
        'fecha_corte': fecha_corte
    }


def determinar_color_semaforo(
    cumplimiento_pct: float,
    meta_esperada_pct: float,
    umbral_verde: float = 100.0,
    umbral_ambar: float = 60.0,
):
    """
    Compara el avance con la meta acumulada esperada usando los umbrales del período.
    """
    if meta_esperada_pct <= 0:
        return 'VERDE' if cumplimiento_pct >= 0 else 'ROJO'

    # Se compara con los mismos umbrales al día (redondeados a 2 decimales) que
    # muestra la pantalla: con E = 60,87 % el umbral ámbar visible es 36,52 % y
    # quien tiene exactamente 36,52 % debe quedar en ámbar, no en rojo (CP-14).
    cumplimiento = round(cumplimiento_pct, 2)
    if cumplimiento >= round(meta_esperada_pct * umbral_verde / 100.0, 2):
        return 'VERDE'
    elif cumplimiento >= round(meta_esperada_pct * umbral_ambar / 100.0, 2):
        return 'AMBAR'
    else:
        return 'ROJO'


def _conteos_actividades_por_item_y_estado(actividades_base, items):
    """
    {(item_id, estado): n} = actividades distintas del ítem con al menos una
    evidencia en ese estado (misma semántica que .filter().distinct().count()).
    """
    item_ids = [item.id for item in items]
    if not item_ids:
        return {}
    filas = (
        actividades_base.filter(item_medicion_id__in=item_ids, evidencias__isnull=False)
        .values('item_medicion_id', 'evidencias__estado')
        .annotate(total=Count('id', distinct=True))
        .order_by()
    )
    return {(f['item_medicion_id'], f['evidencias__estado']): f['total'] for f in filas}


def _avances_compromisos_por_item(funcionario, periodo, items):
    """{item_id: compromisos cumplidos con evidencia aprobada} para ítems por compromisos."""
    item_ids = [item.id for item in items if modo_calculo_item(item) == 'COMPROMISOS']
    if not item_ids:
        return {}
    compromisos = CompromisoAgenda.objects.exclude(
        _no_puntuable(periodo, 'actividad'),
    ).filter(
        responsable=funcionario,
        actividad__item_medicion_id__in=item_ids,
        actividad__anulada=False,
        actividad__fecha_actividad__range=(periodo.fecha_inicio, periodo.fecha_termino),
        fecha_comprometida__range=(periodo.fecha_inicio, periodo.fecha_termino),
        estado__in=(
            CompromisoAgenda.Estado.REALIZADO,
        ),
        actividad__evidencias__estado=Evidencia.Estado.APROBADA,
    ).exclude(
        actividad__evidencias__estado__in=(
            Evidencia.Estado.PENDIENTE,
            Evidencia.Estado.RECHAZADA,
            Evidencia.Estado.CORRECCION,
        )
    )
    filas = (
        compromisos.values('actividad__item_medicion_id')
        .annotate(total=Count('id', distinct=True))
        .order_by()
    )
    return {f['actividad__item_medicion_id']: f['total'] for f in filas}


def _no_puntuable(periodo, prefijo=''):
    """
    Nuevo Requerimientos oct. 2026: no suman las actividades sin nombre y teléfono
    del usuario, las pedidas por el delegado ni las gestiones previas. En un
    período cerrado, qué tipos suman sale de la configuración congelada.
    """
    p = f'{prefijo}__' if prefijo else ''
    condicion = condicion_no_puntuable(prefijo)
    congelados = tipos_sin_puntaje_ids(periodo)
    if congelados is not None:
        condicion = (
            condicion_no_puntuable(prefijo, incluir_tipo=False)
            | Q(**{f'{p}tipo_actividad_id__in': congelados})
        )
    return condicion


def tiempo_funcionario(funcionario, periodo, fecha_corte=None, info_tiempo=None):
    """
    Días del período descontando las ausencias del funcionario (Nuevo
    Requerimientos oct. 2026: días libres, vacaciones, administrativos y licencias).
    """
    info = dict(info_tiempo or calcular_dias_periodo(periodo, fecha_corte))
    corte = info['fecha_corte']
    ausencia_total = dias_ausencia(funcionario, periodo.fecha_inicio, periodo.fecha_termino)
    ausencia_transcurrida = (
        dias_ausencia(funcionario, periodo.fecha_inicio, min(corte, periodo.fecha_termino))
        if info['dias_transcurridos'] else 0
    )
    disponibles = max(info['dias_totales'] - ausencia_total, 0)
    transcurridos = max(info['dias_transcurridos'] - ausencia_transcurrida, 0)
    if ausencia_total:
        info['meta_esperada_pct'] = (
            round(transcurridos / disponibles * 100.0, 2) if disponibles else 0.0
        )
    info.update({
        'dias_ausencia': ausencia_total,
        'dias_ausencia_transcurridos': ausencia_transcurrida,
        'dias_disponibles': disponibles,
        'dias_disponibles_transcurridos': transcurridos,
        # Las metas en cantidad se ajustan a los días disponibles.
        'factor_meta': (disponibles / info['dias_totales']) if info['dias_totales'] else 1.0,
    })
    return info


def calcular_metricas_funcionario(funcionario: Usuario, periodo: PeriodoMedicion, fecha_corte: date = None):
    """
    Calcula el cumplimiento detallado por ítem de medición, cumplimiento ponderado total
    y estado del semáforo para un funcionario en un período dado.
    """
    info_tiempo = tiempo_funcionario(funcionario, periodo, fecha_corte)
    meta_esperada_pct = info_tiempo['meta_esperada_pct']
    factor_meta = info_tiempo['factor_meta']
    # RF-038: un período cerrado se calcula con su configuración congelada.
    parametros = parametros_calculo(periodo)
    # Brecha 1: la meta propia del funcionario, si se ajustó; si no, la del cargo.
    items = items_calculo_funcionario(periodo, funcionario)
    detalles_items = []
    total_ponderado_acumulado = 0.0

    # Todas las actividades del funcionario en el rango de fechas del periodo
    actividades_base = Actividad.objects.filter(
        funcionario=funcionario,
        fecha_actividad__gte=periodo.fecha_inicio,
        fecha_actividad__lte=periodo.fecha_termino,
        anulada=False,
    )

    # Nuevo Requerimientos oct. 2026: solo suman las actividades puntuables.
    actividades_puntuables = actividades_base.exclude(_no_puntuable(periodo))
    otras_gestiones = actividades_base.count() - actividades_puntuables.count()

    # RNF-002: conteos agregados en 2 consultas en lugar de 4 por ítem.
    items = list(items)
    conteos_evidencia = _conteos_actividades_por_item_y_estado(actividades_puntuables, items)
    avances_compromisos = _avances_compromisos_por_item(funcionario, periodo, items)
    base_porcentual = (
        _base_compromisos_porcentual(funcionario, periodo)
        if any(modo_calculo_item(item) in MODOS_PORCENTUALES for item in items)
        else None
    )

    for item in items:
        modo = modo_calculo_item(item)
        hay_base = True
        # Solo actividades cuya evidencia esté APROBADA (RN-009, CA-01, CA-02)
        if modo == 'COMPROMISOS':
            avance_aprobado = avances_compromisos.get(item.id, 0)
        elif modo in MODOS_PORCENTUALES:
            # RN-002: ítems porcentuales del tubo (p. ej. "Soluciones al ingreso al
            # tubo", meta 80 %, o "Pendientes en tubo menor a 10 %").
            total = base_porcentual['total']
            hay_base = total > 0
            parte = (
                base_porcentual['realizados']
                if modo == 'PCT_REALIZADOS'
                else base_porcentual['pendientes']
            )
            avance_aprobado = round(parte / total * 100.0, 2) if hay_base else 0.0
        else:
            avance_aprobado = conteos_evidencia.get((item.id, Evidencia.Estado.APROBADA), 0)

        # Evidencias en otros estados para seguimiento
        evidencias_pendientes = conteos_evidencia.get((item.id, Evidencia.Estado.PENDIENTE), 0)
        evidencias_rechazadas = conteos_evidencia.get((item.id, Evidencia.Estado.RECHAZADA), 0)
        evidencias_correccion = conteos_evidencia.get((item.id, Evidencia.Estado.CORRECCION), 0)

        # Las metas en cantidad se ajustan por ausencias; las porcentuales no.
        meta_item = item.meta_cuantitativa
        if modo not in MODOS_PORCENTUALES and meta_item and factor_meta < 1:
            meta_item = round(meta_item * factor_meta, 2)

        # % Cumplimiento del ítem según su fórmula declarada (RN-002, RN-004)
        cumplimiento_item_pct = calcular_cumplimiento_por_modo(
            modo, avance_aprobado, meta_item, hay_base,
        )

        # Ponderación con tope máximo (RN-005; Nuevo Requerimientos oct. 2026: 120 %)
        tope = parametros.tope_cumplimiento or 120.0
        cumplimiento_con_tope = min(cumplimiento_item_pct, tope)
        aporte_ponderado = round(
            (item.ponderador * cumplimiento_con_tope) / 100.0,
            2,
        )
        total_ponderado_acumulado += aporte_ponderado

        color_item = determinar_color_semaforo(
            cumplimiento_item_pct,
            meta_esperada_pct,
            parametros.umbral_semaforo_verde,
            parametros.umbral_semaforo_ambar,
        )

        detalles_items.append({
            'item_id': item.id,
            'nombre': item.nombre_item,
            'descripcion': item.descripcion,
            'meta': item.meta_cuantitativa,
            'meta_ajustada': meta_item,
            'meta_ajustada_por_ausencias': meta_item != item.meta_cuantitativa,
            'tope_pct': tope,
            'tope_alcanzado': cumplimiento_item_pct >= tope,
            'unidad': item.unidad_medida,
            'ponderador': item.ponderador,
            'medir_compromisos': modo == 'COMPROMISOS',
            'modo_calculo': modo,
            'es_porcentual': modo in MODOS_PORCENTUALES,
            'formula': formula_cumplimiento_por_modo(modo),
            'base_compromisos': base_porcentual if modo in MODOS_PORCENTUALES else None,
            'avance_aprobado': avance_aprobado,
            'evidencias_pendientes': evidencias_pendientes,
            'evidencias_rechazadas': evidencias_rechazadas,
            'evidencias_correccion': evidencias_correccion,
            'cumplimiento_pct': round(cumplimiento_item_pct, 1),
            'aporte_ponderado': round(aporte_ponderado, 2),
            'semaforo': color_item
        })

    ajustes_aprobados = (
        AjusteIncentivo.objects.filter(
            funcionario=funcionario,
            periodo=periodo,
            estado=AjusteIncentivo.Estado.APROBADO,
        ).select_related('registrado_por', 'aprobado_por').order_by('fecha_registro', 'pk')
        if periodo.pk
        else AjusteIncentivo.objects.none()
    )
    total_ajustado = total_ponderado_acumulado
    detalles_ajustes = []
    for ajuste in ajustes_aprobados:
        total_anterior = total_ajustado
        total_ajustado = ajuste.aplicar_ajuste(total_anterior)
        detalles_ajustes.append({
            'id': ajuste.pk,
            'tipo': ajuste.get_tipo_display(),
            'motivo': ajuste.motivo,
            'valor_porcentaje': ajuste.valor_porcentaje,
            'responsable': (
                ajuste.registrado_por.get_full_name()
                or ajuste.registrado_por.username
                if ajuste.registrado_por
                else 'Responsable no registrado'
            ),
            'aprobado_por': (
                ajuste.aprobado_por.get_full_name()
                or ajuste.aprobado_por.username
                if ajuste.aprobado_por
                else 'Aprobación no registrada'
            ),
            'estado': ajuste.estado,
            'efecto_pct': round(total_ajustado - total_anterior, 2),
            'resultado_pct': round(total_ajustado, 2),
        })

    # Semáforo global del funcionario
    color_global = determinar_color_semaforo(
        total_ponderado_acumulado,
        meta_esperada_pct,
        parametros.umbral_semaforo_verde,
        parametros.umbral_semaforo_ambar,
    )

    # Métricas de inactividad y actividad reciente (RF-030)
    ultima_actividad = actividades_base.order_by('-fecha_registro').first()
    fecha_ultimo_ingreso = ultima_actividad.fecha_registro if ultima_actividad else None

    dias_sin_ingreso = None
    if fecha_ultimo_ingreso:
        dias_sin_ingreso = (timezone.now() - fecha_ultimo_ingreso).days

    total_actividades_registradas = actividades_base.count()
    promedio_diario = round(total_actividades_registradas / max(info_tiempo['dias_transcurridos'], 1), 2)

    # Compromisos asignados en el Tubo de Trabajo
    compromisos_periodo = CompromisoAgenda.objects.filter(
        responsable=funcionario,
        fecha_comprometida__range=(periodo.fecha_inicio, periodo.fecha_termino),
    )
    compromisos_total = compromisos_periodo.count()
    compromisos_realizados = compromisos_periodo.filter(
        estado__in=(
            CompromisoAgenda.Estado.REALIZADO,
        )
    ).count()
    compromisos_realizados_fuera_plazo = compromisos_periodo.filter(
        fecha_realizacion__date__gt=F('fecha_comprometida'),
    ).count()
    compromisos_pendientes = compromisos_total - compromisos_realizados

    return {
        'funcionario_id': funcionario.id,
        'nombre_completo': funcionario.get_full_name() or funcionario.username,
        'username': funcionario.username,
        'cargo_id': funcionario.cargo_id,
        'cargo': funcionario.cargo.nombre if funcionario.cargo else "Sin Cargo",
        'delegacion': funcionario.delegacion.nombre if funcionario.delegacion else "Central",
        'delegacion_codigo': funcionario.delegacion.codigo if funcionario.delegacion else "SGR",
        'periodo_nombre': periodo.nombre,
        'meta_esperada_pct': meta_esperada_pct,
        'dias_ausencia': info_tiempo['dias_ausencia'],
        'dias_disponibles': info_tiempo['dias_disponibles'],
        'otras_gestiones': otras_gestiones,
        'dias_transcurridos': info_tiempo['dias_transcurridos'],
        'dias_totales': info_tiempo['dias_totales'],
        'dias_restantes': info_tiempo['dias_restantes'],
        'fecha_termino': info_tiempo['fecha_termino'],
        'total_ponderado_pct': round(total_ponderado_acumulado, 2),
        'total_ajustado_pct': round(total_ajustado, 2),
        'ajustes': detalles_ajustes,
        'semaforo_global': color_global,
        'items': detalles_items,
        'ultima_actividad': fecha_ultimo_ingreso.isoformat() if fecha_ultimo_ingreso else None,
        'ultima_actividad_fecha': fecha_ultimo_ingreso,
        'dias_sin_ingreso': dias_sin_ingreso,
        'total_actividades': total_actividades_registradas,
        'promedio_diario': promedio_diario,
        'compromisos': {
            'total': compromisos_total,
            'realizados': compromisos_realizados,
            'pendientes': compromisos_pendientes,
            'realizados_fuera_plazo': compromisos_realizados_fuera_plazo,
            'porcentaje_realizado': round((compromisos_realizados / max(compromisos_total, 1)) * 100, 1)
        }
    }


# Nuevo Requerimientos oct. 2026 (REQ-OCT-09): «los puntajes deben verlos como de
# equipo, juntos suman más que de manera individual, de forma equilibrada».
# Supuesto (Anexo B del checklist): el equipo está equilibrado si la diferencia
# entre el mayor y el menor resultado no supera 30 puntos porcentuales.
BRECHA_EQUILIBRIO_PP = 30.0
ITEMS_DEBILES_EQUIPO = 3


def puntaje_equipo(metricas_funcionarios):
    """Puntaje del equipo de una delegación a partir de las métricas de sus funcionarios."""
    integrantes = [
        {
            'funcionario_id': m['funcionario_id'],
            'nombre': m['nombre_completo'],
            'cargo': m['cargo'],
            'puntaje': m['total_ponderado_pct'],
        }
        for m in metricas_funcionarios
    ]
    if not integrantes:
        return {
            'puntaje': 0.0, 'integrantes': [], 'total_integrantes': 0, 'minimo': 0.0, 'maximo': 0.0,
            'brecha_pp': 0.0, 'equilibrado': True, 'bajo_promedio': [], 'items_debiles': [],
            'brecha_equilibrio_pp': BRECHA_EQUILIBRIO_PP,
        }
    puntajes = [i['puntaje'] for i in integrantes]
    promedio = round(sum(puntajes) / len(puntajes), 2)
    brecha = round(max(puntajes) - min(puntajes), 2)
    total = sum(puntajes)
    for integrante in integrantes:
        integrante['aporte_pct'] = round(integrante['puntaje'] / total * 100, 1) if total else 0.0
    integrantes.sort(key=lambda i: i['puntaje'])

    # Ítems con menor cumplimiento del equipo (con el tope aplicado), para
    # «fijarse en los ítems que tienen bajo puntaje».
    por_item = {}
    for m in metricas_funcionarios:
        for item in m['items']:
            cumplimiento = min(item['cumplimiento_pct'], item.get('tope_pct') or item['cumplimiento_pct'])
            por_item.setdefault(item['nombre'], []).append(cumplimiento)
    items = sorted(
        (
            {'nombre': nombre, 'cumplimiento_pct': round(sum(valores) / len(valores), 1),
             'funcionarios': len(valores)}
            for nombre, valores in por_item.items()
        ),
        key=lambda i: (i['cumplimiento_pct'], i['nombre']),
    )
    return {
        'puntaje': promedio,
        'integrantes': integrantes,
        'total_integrantes': len(integrantes),
        'minimo': min(puntajes),
        'maximo': max(puntajes),
        'brecha_pp': brecha,
        'brecha_equilibrio_pp': BRECHA_EQUILIBRIO_PP,
        'equilibrado': brecha <= BRECHA_EQUILIBRIO_PP,
        'bajo_promedio': [i for i in integrantes if i['puntaje'] < promedio],
        'items_debiles': items[:ITEMS_DEBILES_EQUIPO],
    }


def calcular_puntaje_equipo(delegacion, periodo, fecha_corte=None):
    """Puntaje del equipo de la delegación (para la ficha personal)."""
    if not delegacion or not getattr(periodo, 'pk', None):
        return None
    funcionarios = Usuario.objects.filter(
        delegacion=delegacion, rol=Usuario.Rol.FUNCIONARIO, is_active=True,
    ).select_related('cargo', 'delegacion')
    return puntaje_equipo([calcular_metricas_funcionario(f, periodo, fecha_corte) for f in funcionarios])


def calcular_resumen_delegacion(delegacion: Delegacion, periodo: PeriodoMedicion, fecha_corte: date = None):
    """
    Consolida métricas para el Delegado y Coordinador (RF-029).
    """
    info_tiempo = calcular_dias_periodo(periodo, fecha_corte)
    funcionarios = Usuario.objects.filter(
        delegacion=delegacion,
        rol=Usuario.Rol.FUNCIONARIO,
        is_active=True,
    )

    metricas_funcionarios = [
        calcular_metricas_funcionario(f, periodo, fecha_corte) for f in funcionarios
    ]

    total_f = len(metricas_funcionarios)
    if total_f > 0:
        promedio_ponderado = round(
            sum(m['total_ponderado_pct'] for m in metricas_funcionarios) / total_f,
            2,
        )
        conteo_verde = sum(1 for m in metricas_funcionarios if m['semaforo_global'] == 'VERDE')
        conteo_ambar = sum(1 for m in metricas_funcionarios if m['semaforo_global'] == 'AMBAR')
        conteo_rojo = sum(1 for m in metricas_funcionarios if m['semaforo_global'] == 'ROJO')
    else:
        promedio_ponderado = 0.0
        conteo_verde = 0
        conteo_ambar = 0
        conteo_rojo = 0

    parametros = parametros_calculo(periodo)
    semaforo_delegacion = determinar_color_semaforo(
        promedio_ponderado,
        info_tiempo['meta_esperada_pct'],
        parametros.umbral_semaforo_verde,
        parametros.umbral_semaforo_ambar,
    )

    # Compromisos de la delegación en la agenda colectiva
    compromisos_del = CompromisoAgenda.objects.filter(
        delegacion=delegacion,
        fecha_comprometida__range=(periodo.fecha_inicio, periodo.fecha_termino),
    )
    comp_total = compromisos_del.count()
    comp_realizados = compromisos_del.filter(
        estado__in=(
            CompromisoAgenda.Estado.REALIZADO,
        )
    ).count()
    comp_realizados_fuera_plazo = compromisos_del.filter(
        fecha_realizacion__date__gt=F('fecha_comprometida'),
    ).count()
    fecha_referencia = fecha_corte or timezone.localdate()
    comp_vencidos = compromisos_del.filter(
        Q(estado=CompromisoAgenda.Estado.VENCIDO)
        | Q(
            fecha_comprometida__lt=fecha_referencia,
            estado__in=(
                CompromisoAgenda.Estado.INGRESADO,
                CompromisoAgenda.Estado.PENDIENTE,
                CompromisoAgenda.Estado.EN_PROCESO,
                CompromisoAgenda.Estado.REPROGRAMADO,
            ),
        )
    ).count()
    comp_reprogramados = compromisos_del.filter(
        estado=CompromisoAgenda.Estado.REPROGRAMADO,
        fecha_comprometida__gte=fecha_referencia,
    ).count()

    # Evidencias pendientes de validación ("Check" del Delegado)
    evidencias_pendientes = Evidencia.objects.filter(
        actividad__delegacion=delegacion,
        estado=Evidencia.Estado.PENDIENTE
    ).count()

    # Datos del Delegado y estadísticas de ingreso en terreno
    delegado = Usuario.objects.filter(
        delegacion=delegacion,
        rol=Usuario.Rol.DELEGADO,
        is_active=True,
    ).first()
    nombre_responsable = delegado.get_full_name() if (delegado and delegado.get_full_name()) else (delegado.username if delegado else f"Delegado(a) {delegacion.nombre}")

    corte = fecha_referencia
    acts_delegacion = Actividad.objects.filter(
        delegacion=delegacion,
        fecha_actividad__gte=periodo.fecha_inicio,
        fecha_actividad__lte=min(corte, periodo.fecha_termino),
        anulada=False,
    )
    total_ingresos = acts_delegacion.count()
    ultima_act = acts_delegacion.order_by('-fecha_actividad').first()
    fecha_ultimo_ingreso = ultima_act.fecha_actividad if ultima_act else None
    dias_pasados = (timezone.now().date() - fecha_ultimo_ingreso).days if fecha_ultimo_ingreso else None
    promedio_ingresos_diarios = round(total_ingresos / max(info_tiempo['dias_transcurridos'], 1), 2)

    return {
        'delegacion_id': delegacion.id,
        'nombre': delegacion.nombre,
        'codigo': delegacion.codigo,
        'responsable': nombre_responsable,
        'periodo_nombre': periodo.nombre,
        'meta_esperada_pct': info_tiempo['meta_esperada_pct'],
        'objetivo_al_dia': info_tiempo['meta_esperada_pct'],
        'umbral_60': info_tiempo['umbral_60_dia'],
        'promedio_ponderado_pct': promedio_ponderado,
        'semaforo_delegacion': semaforo_delegacion,
        'total_funcionarios': total_f,
        'total_ingresos': total_ingresos,
        'ultimo_ingreso': fecha_ultimo_ingreso,
        'dias_pasados_ultimo_ingreso': dias_pasados,
        'promedio_ingresos_diarios': promedio_ingresos_diarios,
        'distribucion_semaforo': {
            'verde': conteo_verde,
            'ambar': conteo_ambar,
            'rojo': conteo_rojo
        },
        'compromisos': {
            'total': comp_total,
            'realizados': comp_realizados,
            'pendientes': comp_total - comp_realizados,
            'vencidos': comp_vencidos,
            'reprogramados': comp_reprogramados,
            'realizados_fuera_plazo': comp_realizados_fuera_plazo,
        },
        'evidencias_pendientes_check': evidencias_pendientes,
        'equipo': puntaje_equipo(metricas_funcionarios),
        'funcionarios': metricas_funcionarios
    }


def calcular_resumen_comunal(periodo: PeriodoMedicion, fecha_corte: date = None):
    """
    Consolida métricas para el Coordinador Comunal transversal sobre las 6 delegaciones.
    """
    delegaciones = Delegacion.objects.filter(activo=True)
    resumenes = [calcular_resumen_delegacion(d, periodo, fecha_corte) for d in delegaciones]

    info_tiempo = calcular_dias_periodo(periodo, fecha_corte)
    total_delegaciones = len(resumenes)
    promedio_comunal = round(sum(r['promedio_ponderado_pct'] for r in resumenes) / max(total_delegaciones, 1), 2)
    parametros = parametros_calculo(periodo)
    semaforo_comunal = determinar_color_semaforo(
        promedio_comunal,
        info_tiempo['meta_esperada_pct'],
        parametros.umbral_semaforo_verde,
        parametros.umbral_semaforo_ambar,
    )

    total_evidencias_pendientes = sum(r['evidencias_pendientes_check'] for r in resumenes)
    total_compromisos_vencidos = sum(r['compromisos']['vencidos'] for r in resumenes)
    total_ingresos_comunales = sum(r['total_ingresos'] for r in resumenes)

    return {
        'periodo_nombre': periodo.nombre,
        'info_tiempo': info_tiempo,
        'meta_esperada_pct': info_tiempo['meta_esperada_pct'],
        'promedio_comunal_pct': promedio_comunal,
        'semaforo_comunal': semaforo_comunal,
        'total_evidencias_pendientes': total_evidencias_pendientes,
        'total_compromisos_vencidos': total_compromisos_vencidos,
        'total_ingresos_comunales': total_ingresos_comunales,
        'delegaciones': resumenes
    }
