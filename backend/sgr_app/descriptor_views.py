"""Descriptor de funciones de las delegaciones (2026) y Nuevo Requerimientos oct. 2026.

- DES-01: registro de organizaciones comunitarias (territoriales y funcionales),
  con su vigencia o cierre. Lo gestiona el cargo de Organizaciones Comunitarias
  (OROC), el delegado de la delegación y la coordinación. Nada se borra.
- DES-03: informe de fortalezas y debilidades de cada colaborador, para que
  Gestión y Planificación informe al delegado sobre el llenado de la matriz.
"""
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from sgr_app.models import Delegacion, OrganizacionComunitaria, PeriodoMedicion, RegistroAuditoria, Usuario
from sgr_app.periodos import get_periodo_trimestre_actual
from sgr_app.services.alertas import reglas_vigentes
from sgr_app.services.calculos import calcular_metricas_funcionario
from sgr_app.services.exportacion import FORMATOS_EXPORTACION, respuesta_exportacion
from sgr_app.services.reglas_matriz import indicadores_registro, motivos_registro_sospechoso
from sgr_app.services.seguridad_acceso import obtener_ip_cliente


def _auditar(request, accion, objeto, valor_nuevo, valor_anterior=None, evento='CREACION'):
    RegistroAuditoria.objects.create(
        usuario=request.user,
        funcionario=request.user,
        evento=evento,
        accion=accion,
        entidad=type(objeto).__name__,
        identificador=str(objeto.pk),
        identificador_registro=str(objeto.pk),
        valor_anterior=valor_anterior,
        valor_nuevo=valor_nuevo,
        ip_origen=obtener_ip_cliente(request) or None,
    )


def _ve_toda_la_comuna(user):
    return bool(user.is_superuser or user.es_admin() or user.es_coordinador)


# =============================================================================
# DES-01: ORGANIZACIONES COMUNITARIAS
# =============================================================================
def _gestiona_organizaciones(user):
    if not user.is_authenticated or user.es_consulta:
        return False
    if _ve_toda_la_comuna(user):
        return True
    if not user.delegacion_id:
        return False
    if user.esta_limitado_a_delegacion:
        return True
    return bool(user.es_funcionario and user.cargo_id and user.cargo.gestiona_organizaciones)


def _organizaciones_visibles(user):
    organizaciones = OrganizacionComunitaria.objects.select_related('delegacion')
    if _ve_toda_la_comuna(user) or (user.es_consulta and not user.delegacion_id):
        return organizaciones
    if user.delegacion_id:
        return organizaciones.filter(delegacion_id=user.delegacion_id)
    return organizaciones.none()


def _snapshot_organizacion(organizacion):
    return {
        'nombre': organizacion.nombre,
        'tipo': organizacion.tipo,
        'estado': organizacion.estado,
        'motivo_estado': organizacion.motivo_estado,
        'delegacion_id': organizacion.delegacion_id,
        'territorio': organizacion.territorio,
        'vigencia_directiva_hasta': (
            organizacion.vigencia_directiva_hasta.isoformat()
            if organizacion.vigencia_directiva_hasta else None
        ),
    }


class FechaInput(forms.DateInput):
    input_type = 'date'

    def __init__(self, attrs=None):
        super().__init__(attrs=attrs, format='%Y-%m-%d')


class OrganizacionComunitariaForm(forms.ModelForm):
    class Meta:
        model = OrganizacionComunitaria
        fields = (
            'nombre', 'tipo', 'delegacion', 'territorio', 'domicilio_legal', 'socios_activos',
            'fecha_constitucion', 'numero_registro_pj', 'fecha_inscripcion_registro',
            'vigencia_directiva_hasta',
        )
        labels = {
            'territorio': 'Territorio o sector',
            'domicilio_legal': 'Domicilio legal',
            'socios_activos': 'Socios activos',
            'fecha_constitucion': 'Fecha de constitución',
            'numero_registro_pj': 'N° de registro de personalidad jurídica',
            'fecha_inscripcion_registro': 'Fecha de inscripción en el registro',
        }
        widgets = {
            'fecha_constitucion': FechaInput(),
            'fecha_inscripcion_registro': FechaInput(),
            'vigencia_directiva_hasta': FechaInput(),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        delegaciones = Delegacion.objects.filter(activo=True).order_by('nombre')
        if user is not None and not _ve_toda_la_comuna(user):
            delegaciones = delegaciones.filter(pk=user.delegacion_id)
            self.fields['delegacion'].initial = user.delegacion_id
            self.fields['delegacion'].empty_label = None
        self.fields['delegacion'].queryset = delegaciones
        self.fields['delegacion'].required = True
        for nombre, campo in self.fields.items():
            campo.widget.attrs.setdefault(
                'class', 'form-select' if nombre in ('tipo', 'delegacion') else 'form-control',
            )

    def clean_nombre(self):
        nombre = self.cleaned_data['nombre'].strip()
        if not nombre:
            raise forms.ValidationError('El nombre es obligatorio.')
        return nombre


def puede_ver_organizaciones(user):
    return bool(
        user.is_authenticated
        and (
            _gestiona_organizaciones(user)
            or user.es_consulta
            or user.esta_limitado_a_delegacion
            or (user.es_funcionario and user.delegacion_id)
        )
    )


@login_required(login_url='web_login')
def organizaciones_lista(request):
    user = request.user
    if not puede_ver_organizaciones(user):
        raise PermissionDenied
    todas = _organizaciones_visibles(user)
    organizaciones = todas
    filtros = {
        'q': request.GET.get('q', '').strip(),
        'tipo': request.GET.get('tipo', ''),
        'clase': request.GET.get('clase', ''),
        'estado': request.GET.get('estado', OrganizacionComunitaria.Estado.VIGENTE),
        'delegacion': request.GET.get('delegacion', ''),
    }
    if filtros['q']:
        organizaciones = organizaciones.filter(
            Q(nombre__icontains=filtros['q']) | Q(domicilio_legal__icontains=filtros['q'])
        )
    if filtros['tipo'] in OrganizacionComunitaria.Tipo.values:
        organizaciones = organizaciones.filter(tipo=filtros['tipo'])
    if filtros['clase'] == 'territorial':
        organizaciones = organizaciones.filter(tipo=OrganizacionComunitaria.Tipo.JUNTA_VECINOS)
    elif filtros['clase'] == 'funcional':
        organizaciones = organizaciones.exclude(tipo=OrganizacionComunitaria.Tipo.JUNTA_VECINOS)
    if filtros['estado'] in OrganizacionComunitaria.Estado.values:
        organizaciones = organizaciones.filter(estado=filtros['estado'])
    else:
        filtros['estado'] = ''
    if filtros['delegacion'].isdecimal():
        organizaciones = organizaciones.filter(delegacion_id=int(filtros['delegacion']))

    hoy = timezone.localdate()
    conteo_tipo = dict(
        todas.filter(estado=OrganizacionComunitaria.Estado.VIGENTE)
        .values_list('tipo').annotate(total=Count('pk')).order_by()
    )
    conteo_estado = dict(todas.values_list('estado').annotate(total=Count('pk')).order_by())
    formato = request.GET.get('formato', '').lower()
    if formato in FORMATOS_EXPORTACION:
        return respuesta_exportacion(
            formato, 'organizaciones_comunitarias', 'Registro de organizaciones comunitarias', filtros,
            ['Organización', 'Tipo', 'Clase', 'Estado', 'Delegación', 'Territorio', 'Socios activos',
             'Directiva vigente hasta', 'N° registro P.J.'],
            [
                [o.nombre, o.get_tipo_display(), 'Funcional' if o.es_funcional else 'Territorial',
                 o.get_estado_display(), o.delegacion.nombre if o.delegacion_id else '', o.territorio,
                 o.socios_activos if o.socios_activos is not None else '',
                 o.vigencia_directiva_hasta.strftime('%d/%m/%Y') if o.vigencia_directiva_hasta else '',
                 o.numero_registro_pj]
                for o in organizaciones
            ],
        )
    return render(request, 'organizaciones_lista.html', {
        'organizaciones': organizaciones.order_by('nombre')[:500],
        'filtros': filtros,
        'tipos': OrganizacionComunitaria.Tipo.choices,
        'estados': OrganizacionComunitaria.Estado.choices,
        'resumen_tipos': [
            (etiqueta, conteo_tipo.get(valor, 0)) for valor, etiqueta in OrganizacionComunitaria.Tipo.choices
        ],
        'resumen_estados': [
            (etiqueta, conteo_estado.get(valor, 0)) for valor, etiqueta in OrganizacionComunitaria.Estado.choices
        ],
        'directivas_vencidas': todas.filter(
            estado=OrganizacionComunitaria.Estado.VIGENTE, vigencia_directiva_hasta__lt=hoy,
        ).count(),
        'delegaciones': (
            Delegacion.objects.filter(activo=True).order_by('nombre') if _ve_toda_la_comuna(user) else []
        ),
        'puede_gestionar': _gestiona_organizaciones(user),
    })


@login_required(login_url='web_login')
def organizacion_formulario(request, pk=None):
    if not _gestiona_organizaciones(request.user):
        raise PermissionDenied
    organizacion = get_object_or_404(_organizaciones_visibles(request.user), pk=pk) if pk else None
    anterior = _snapshot_organizacion(organizacion) if organizacion else None
    form = OrganizacionComunitariaForm(request.POST or None, instance=organizacion, user=request.user)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            organizacion = form.save()
            _auditar(
                request,
                'MODIFICAR_ORGANIZACION' if anterior else 'CREAR_ORGANIZACION',
                organizacion, _snapshot_organizacion(organizacion), anterior,
                evento='MODIFICACION' if anterior else 'CREACION',
            )
        messages.success(request, f'Organización «{organizacion.nombre}» guardada.')
        return redirect('web_organizaciones')
    return render(request, 'organizacion_form.html', {'form': form, 'organizacion': organizacion})


@login_required(login_url='web_login')
@require_POST
def organizacion_cambiar_estado(request, pk):
    if not _gestiona_organizaciones(request.user):
        raise PermissionDenied
    organizacion = get_object_or_404(_organizaciones_visibles(request.user), pk=pk)
    estado = request.POST.get('estado', '')
    motivo = (request.POST.get('motivo') or '').strip()
    if estado not in OrganizacionComunitaria.Estado.values or estado == organizacion.estado:
        messages.error(request, 'Selecciona un estado distinto del actual.')
        return redirect('web_organizaciones')
    if not motivo:
        messages.error(request, 'Indica el motivo del cambio de estado.')
        return redirect('web_organizaciones')
    anterior = _snapshot_organizacion(organizacion)
    with transaction.atomic():
        organizacion.estado = estado
        organizacion.motivo_estado = motivo[:1000]
        organizacion.estado_actualizado_en = timezone.now()
        organizacion.save(update_fields=['estado', 'motivo_estado', 'estado_actualizado_en', 'importado_en'])
        _auditar(request, 'CAMBIAR_ESTADO_ORGANIZACION', organizacion,
                 _snapshot_organizacion(organizacion), anterior, evento='MODIFICACION')
    messages.success(
        request,
        f'«{organizacion.nombre}» quedó {organizacion.get_estado_display().lower()}; se conserva en el registro.',
    )
    return redirect('web_organizaciones')


# =============================================================================
# DES-03: FORTALEZAS Y DEBILIDADES DEL EQUIPO
# =============================================================================
def _ve_informe_equipo(user):
    if not user.is_authenticated or user.es_consulta:
        return False
    if _ve_toda_la_comuna(user):
        return True
    if not user.delegacion_id:
        return False
    if user.esta_limitado_a_delegacion:
        return True
    return bool(user.es_funcionario and user.cargo_id and user.cargo.ve_equipo)


def _fila_colaborador(metricas, indicadores, umbral_registro):
    items = [i for i in metricas['items']]
    fuerte = max(items, key=lambda i: i['cumplimiento_pct'], default=None)
    debil = min(items, key=lambda i: i['cumplimiento_pct'], default=None)
    return {
        'id': metricas['funcionario_id'],
        'nombre': metricas['nombre_completo'],
        'cargo': metricas['cargo'],
        'resultado': metricas['total_ajustado_pct'],
        'objetivo': metricas['meta_esperada_pct'],
        'semaforo': metricas['semaforo_global'],
        'fuerte': fuerte,
        'debil': debil if debil is not fuerte else None,
        'evidencias_pendientes': sum(i['evidencias_pendientes'] for i in items),
        'evidencias_correccion': sum(i['evidencias_correccion'] for i in items),
        'dias_sin_ingreso': metricas['dias_sin_ingreso'],
        'otras_gestiones': metricas['otras_gestiones'],
        'dias_ausencia': metricas['dias_ausencia'],
        'motivos_registro': motivos_registro_sospechoso(indicadores, umbral_registro),
    }


@login_required(login_url='web_login')
def informe_equipo(request):
    user = request.user
    if not _ve_informe_equipo(user):
        raise PermissionDenied
    periodos = PeriodoMedicion.objects.order_by('-fecha_inicio', '-pk')
    periodo_param = request.GET.get('periodo', '')
    periodo = periodos.filter(pk=int(periodo_param)).first() if periodo_param.isdecimal() else None
    if periodo is None:
        periodo, _ = get_periodo_trimestre_actual()
    delegaciones = Delegacion.objects.filter(activo=True).order_by('nombre')
    if _ve_toda_la_comuna(user):
        param = request.GET.get('delegacion', '')
        delegacion = (
            delegaciones.filter(pk=int(param)).first() if param.isdecimal() else None
        ) or delegaciones.first()
    else:
        delegacion = user.delegacion
        delegaciones = delegaciones.filter(pk=user.delegacion_id)

    filas = []
    if delegacion and periodo and periodo.pk:
        regla = reglas_vigentes()['REGISTRO_SOLO_PUNTAJE']
        umbral = regla.umbral if regla.activa else None
        hoy = timezone.localdate()
        funcionarios = Usuario.objects.filter(
            delegacion=delegacion, rol=Usuario.Rol.FUNCIONARIO, is_active=True,
        ).select_related('cargo', 'delegacion').order_by('last_name', 'first_name', 'username')
        for funcionario in funcionarios:
            filas.append(_fila_colaborador(
                calcular_metricas_funcionario(funcionario, periodo),
                indicadores_registro(funcionario, hoy) if regla.activa else {'total': 0, 'dias_al_maximo': 0},
                umbral,
            ))
        filas.sort(key=lambda f: f['resultado'])

    formato = request.GET.get('formato', '').lower()
    if formato in FORMATOS_EXPORTACION:
        return respuesta_exportacion(
            formato, 'fortalezas_debilidades_equipo', 'Fortalezas y debilidades del equipo',
            {'delegacion': delegacion.nombre if delegacion else '', 'periodo': periodo.nombre if periodo else ''},
            ['Colaborador', 'Cargo', 'Resultado (%)', 'Objetivo al día (%)', 'Semáforo', 'Fortaleza',
             'Debilidad', 'Evidencias pendientes', 'Por corregir', 'Días sin ingresar', 'Otras gestiones',
             'Días de ausencia', 'Revisar registro'],
            [
                [f['nombre'], f['cargo'], f['resultado'], f['objetivo'], f['semaforo'],
                 f"{f['fuerte']['nombre']} ({f['fuerte']['cumplimiento_pct']}%)" if f['fuerte'] else '',
                 f"{f['debil']['nombre']} ({f['debil']['cumplimiento_pct']}%)" if f['debil'] else '',
                 f['evidencias_pendientes'], f['evidencias_correccion'],
                 f['dias_sin_ingreso'] if f['dias_sin_ingreso'] is not None else '',
                 f['otras_gestiones'], f['dias_ausencia'], '; '.join(f['motivos_registro'])]
                for f in filas
            ],
        )
    return render(request, 'informe_equipo.html', {
        'filas': filas,
        'periodo': periodo,
        'periodos': periodos,
        'delegacion': delegacion,
        'delegaciones': delegaciones if _ve_toda_la_comuna(user) else [],
        'puede_ver_fichas': not user.es_funcionario,
    })
