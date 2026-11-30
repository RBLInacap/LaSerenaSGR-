"""Descriptor de funciones de las delegaciones (2026) y Nuevo Requerimientos oct. 2026.

- DES-01: registro de organizaciones comunitarias (territoriales y funcionales),
  con su vigencia o cierre. Lo gestiona el cargo de Organizaciones Comunitarias
  (OROC), el delegado de la delegación y la coordinación. Nada se borra.
- DES-03: informe de fortalezas y debilidades de cada colaborador, para que
  Gestión y Planificación informe al delegado sobre el llenado de la matriz.
"""
from datetime import timedelta

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date

from sgr_app.models import (
    CargoDirectivo, Delegacion, DirigenciaOrganizacion, MembresiaOrganizacion, OrganizacionComunitaria,
    PeriodoMedicion, Persona, RegistroAuditoria, Usuario,
)
from sgr_app.periodos import get_periodo_trimestre_actual
from sgr_app.services.alertas import reglas_vigentes
from sgr_app.services.calculos import calcular_metricas_funcionario
from sgr_app.services.exportacion import FORMATOS_EXPORTACION, respuesta_exportacion
from sgr_app.services.reglas_matriz import indicadores_registro, motivos_registro_sospechoso
from sgr_app.services.seguridad_acceso import obtener_ip_cliente
from sgr_app.validators import normalize_chilean_rut, validate_chilean_phone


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
    # Brecha 2: socios registrados con membresía activa (además del número declarado).
    organizaciones = organizaciones.annotate(
        socios_registrados=Count(
            'membresias', filter=Q(membresias__estado=MembresiaOrganizacion.Estado.ACTIVO), distinct=True,
        ),
    )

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
             'Socios registrados', 'Directiva vigente hasta', 'N° registro P.J.'],
            [
                [o.nombre, o.get_tipo_display(), 'Funcional' if o.es_funcional else 'Territorial',
                 o.get_estado_display(), o.delegacion.nombre if o.delegacion_id else '', o.territorio,
                 o.socios_activos if o.socios_activos is not None else '',
                 o.socios_registrados,
                 o.vigencia_directiva_hasta.strftime('%d/%m/%Y') if o.vigencia_directiva_hasta else '',
                 o.numero_registro_pj]
                for o in organizaciones
            ],
        )
    listado = list(organizaciones.order_by('nombre')[:500])
    resumen = _resumen_directivas(listado, hoy)
    limite_aviso = hoy + timedelta(days=DIAS_AVISO_DIRECTIVA)
    for organizacion in listado:
        directiva = resumen.get(organizacion.pk)
        organizacion.directiva_registrada = directiva['cargos'] if directiva else []
        # La vigencia se calcula desde la directiva registrada; si no hay, se usa la declarada.
        organizacion.directiva_termina = directiva['termina'] if directiva else organizacion.vigencia_directiva_hasta
        organizacion.directiva_por_vencer = bool(
            organizacion.directiva_termina and hoy <= organizacion.directiva_termina <= limite_aviso
        )
    return render(request, 'organizaciones_lista.html', {
        'organizaciones': listado,
        'directivas_por_vencer': sum(1 for o in listado if o.directiva_por_vencer),
        'hoy': hoy,
        'dias_aviso_directiva': DIAS_AVISO_DIRECTIVA,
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
# Brecha 2: SOCIOS Y DIRECTIVA DE CADA ORGANIZACIÓN
# =============================================================================
# Editan los mismos perfiles que gestionan el registro de organizaciones: el
# cargo de Organizaciones Comunitarias y el delegado, solo en su delegación, y
# la coordinación y la administración en toda la comuna. Los demás perfiles que
# ven organizaciones solo leen, y no ven el RUT ni los datos de contacto.
DIAS_AVISO_DIRECTIVA = 30


class SocioForm(forms.Form):
    rut = forms.CharField(label='RUT', max_length=12, help_text='Con o sin puntos, por ejemplo 12.345.678-5.')
    nombre = forms.CharField(label='Nombre completo', max_length=150)
    telefono = forms.CharField(label='Teléfono', max_length=20, required=False)
    email = forms.EmailField(label='Correo electrónico', required=False)
    direccion = forms.CharField(label='Dirección', max_length=255, required=False)
    fecha_ingreso = forms.DateField(label='Fecha de ingreso', widget=FechaInput(), initial=timezone.localdate)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for campo in self.fields.values():
            campo.widget.attrs.setdefault('class', 'form-control')

    def clean_rut(self):
        # Acepta el RUT con o sin puntos; valida el dígito verificador.
        return normalize_chilean_rut(self.cleaned_data['rut'])

    def clean_telefono(self):
        telefono = (self.cleaned_data.get('telefono') or '').strip()
        if telefono:
            validate_chilean_phone(telefono)
        return telefono

    def clean_fecha_ingreso(self):
        fecha = self.cleaned_data['fecha_ingreso']
        if fecha > timezone.localdate():
            raise forms.ValidationError('La fecha de ingreso no puede ser futura.')
        return fecha


class DirigenciaForm(forms.Form):
    membresia = forms.ModelChoiceField(label='Socio', queryset=MembresiaOrganizacion.objects.none())
    cargo_directivo = forms.ModelChoiceField(
        label='Cargo', queryset=CargoDirectivo.objects.filter(activo=True).order_by('orden', 'nombre'),
    )
    fecha_inicio = forms.DateField(label='Inicio del período', widget=FechaInput())
    fecha_termino = forms.DateField(label='Término del período', widget=FechaInput())

    def __init__(self, *args, organizacion=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['membresia'].queryset = (
            MembresiaOrganizacion.objects.filter(
                organizacion=organizacion, estado=MembresiaOrganizacion.Estado.ACTIVO,
            ).select_related('persona').order_by('persona__nombre')
        )
        self.fields['membresia'].label_from_instance = lambda m: m.persona.nombre
        for nombre, campo in self.fields.items():
            campo.widget.attrs.setdefault(
                'class', 'form-select' if nombre in ('membresia', 'cargo_directivo') else 'form-control',
            )


def _organizacion_gestionable(request, pk):
    if not _gestiona_organizaciones(request.user):
        raise PermissionDenied
    return get_object_or_404(_organizaciones_visibles(request.user), pk=pk)


def _resumen_directivas(organizaciones, hoy=None):
    """{organizacion_id: {'cargos': [...], 'termina': fecha}} con la directiva registrada vigente."""
    hoy = hoy or timezone.localdate()
    resumen = {}
    dirigencias = (
        DirigenciaOrganizacion.objects.filter(
            membresia__organizacion_id__in=[o.pk for o in organizaciones],
            estado=DirigenciaOrganizacion.Estado.VIGENTE,
            fecha_inicio__lte=hoy, fecha_termino__gte=hoy,
        )
        .select_related('membresia__persona', 'cargo_directivo')
        .order_by('cargo_directivo__orden', 'membresia__persona__nombre')
    )
    for dirigencia in dirigencias:
        datos = resumen.setdefault(dirigencia.membresia.organizacion_id, {'cargos': [], 'termina': None})
        datos['cargos'].append(dirigencia)
        if datos['termina'] is None or dirigencia.fecha_termino < datos['termina']:
            datos['termina'] = dirigencia.fecha_termino
    return resumen


@login_required(login_url='web_login')
def organizacion_detalle(request, pk):
    user = request.user
    if not puede_ver_organizaciones(user):
        raise PermissionDenied
    organizacion = get_object_or_404(_organizaciones_visibles(user), pk=pk)
    puede_gestionar = _gestiona_organizaciones(user)
    hoy = timezone.localdate()
    membresias = (
        organizacion.membresias.select_related('persona')
        .order_by('estado', 'persona__nombre')
    )
    dirigencias = (
        DirigenciaOrganizacion.objects.filter(membresia__organizacion=organizacion)
        .select_related('membresia__persona', 'cargo_directivo')
        .order_by('estado', 'cargo_directivo__orden', '-fecha_inicio')
    )
    resumen = _resumen_directivas([organizacion], hoy).get(organizacion.pk, {'cargos': [], 'termina': None})
    termina = resumen['termina']
    return render(request, 'organizacion_detalle.html', {
        'organizacion': organizacion,
        'membresias': membresias,
        'socios_activos': sum(1 for m in membresias if m.activa),
        'dirigencias': dirigencias,
        'directiva_vigente': resumen['cargos'],
        'directiva_termina': termina,
        'directiva_por_vencer': bool(termina and termina <= hoy + timedelta(days=DIAS_AVISO_DIRECTIVA)),
        'puede_gestionar': puede_gestionar,
        'organizacion_cerrada': organizacion.estado == OrganizacionComunitaria.Estado.CERRADA,
        'socio_form': SocioForm(prefix='socio') if puede_gestionar else None,
        'dirigencia_form': DirigenciaForm(prefix='cargo', organizacion=organizacion) if puede_gestionar else None,
        'hoy': hoy,
    })


def _errores(error):
    if hasattr(error, 'message_dict'):
        return '; '.join(m for mensajes in error.message_dict.values() for m in mensajes)
    return '; '.join(error.messages)


@login_required(login_url='web_login')
@require_POST
def organizacion_agregar_socio(request, pk):
    organizacion = _organizacion_gestionable(request, pk)
    form = SocioForm(request.POST, prefix='socio')
    if not form.is_valid():
        errores = '; '.join(f'{form.fields[c].label}: {m}' for c, ms in form.errors.items() for m in ms)
        messages.error(request, f'No se registró el socio. {errores}')
        return redirect('web_organizacion_detalle', pk=organizacion.pk)
    datos = form.cleaned_data
    try:
        with transaction.atomic():
            rut = normalize_chilean_rut(datos['rut'])
            persona = Persona.objects.filter(rut=rut).first()
            if persona is None:
                persona = Persona(rut=rut, nombre=datos['nombre'])
            # Se completan los datos de contacto que falten; no se reemplaza lo registrado.
            for campo in ('telefono', 'email', 'direccion'):
                if datos[campo] and not getattr(persona, campo):
                    setattr(persona, campo, datos[campo])
            persona.save()
            membresia = MembresiaOrganizacion(
                persona=persona, organizacion=organizacion,
                fecha_ingreso=datos['fecha_ingreso'], registrado_por=request.user,
            )
            membresia.save()
            _auditar(request, 'AGREGAR_SOCIO', membresia, {
                'organizacion_id': organizacion.pk, 'persona_id': persona.pk,
                'fecha_ingreso': datos['fecha_ingreso'].isoformat(),
            })
    except ValidationError as error:
        messages.error(request, f'No se registró el socio. {_errores(error)}')
        return redirect('web_organizacion_detalle', pk=organizacion.pk)
    messages.success(request, f'{persona.nombre} quedó registrado como socio de «{organizacion.nombre}».')
    return redirect('web_organizacion_detalle', pk=organizacion.pk)


@login_required(login_url='web_login')
@require_POST
def organizacion_retirar_socio(request, pk, membresia_id):
    organizacion = _organizacion_gestionable(request, pk)
    membresia = get_object_or_404(
        MembresiaOrganizacion.objects.select_related('persona'),
        pk=membresia_id, organizacion=organizacion,
    )
    if not membresia.activa:
        messages.error(request, 'El socio ya estaba retirado.')
        return redirect('web_organizacion_detalle', pk=organizacion.pk)
    fecha = parse_date(request.POST.get('fecha_salida', '')) or timezone.localdate()
    if fecha > timezone.localdate():
        messages.error(request, 'La fecha de salida no puede ser futura.')
        return redirect('web_organizacion_detalle', pk=organizacion.pk)
    try:
        membresia.retirar(fecha=fecha, usuario=request.user)
    except ValidationError as error:
        messages.error(request, f'No se pudo retirar al socio. {_errores(error)}')
        return redirect('web_organizacion_detalle', pk=organizacion.pk)
    messages.success(
        request,
        f'{membresia.persona.nombre} quedó retirado; su historial y sus cargos se conservan.',
    )
    return redirect('web_organizacion_detalle', pk=organizacion.pk)


@login_required(login_url='web_login')
@require_POST
def organizacion_asignar_cargo(request, pk):
    organizacion = _organizacion_gestionable(request, pk)
    form = DirigenciaForm(request.POST, prefix='cargo', organizacion=organizacion)
    if not form.is_valid():
        errores = '; '.join(f'{form.fields[c].label}: {m}' for c, ms in form.errors.items() for m in ms)
        messages.error(request, f'No se asignó el cargo. {errores}')
        return redirect('web_organizacion_detalle', pk=organizacion.pk)
    datos = form.cleaned_data
    try:
        with transaction.atomic():
            dirigencia = DirigenciaOrganizacion(
                membresia=datos['membresia'], cargo_directivo=datos['cargo_directivo'],
                fecha_inicio=datos['fecha_inicio'], fecha_termino=datos['fecha_termino'],
                registrado_por=request.user,
            )
            dirigencia.save()
            _auditar(request, 'ASIGNAR_CARGO_DIRECTIVO', dirigencia, {
                'organizacion_id': organizacion.pk, 'membresia_id': dirigencia.membresia_id,
                'cargo': dirigencia.cargo_directivo.nombre,
                'fecha_inicio': dirigencia.fecha_inicio.isoformat(),
                'fecha_termino': dirigencia.fecha_termino.isoformat(),
            })
    except ValidationError as error:
        messages.error(request, f'No se asignó el cargo. {_errores(error)}')
        return redirect('web_organizacion_detalle', pk=organizacion.pk)
    messages.success(
        request,
        f'{dirigencia.membresia.persona.nombre} quedó como {dirigencia.cargo_directivo.nombre.lower()} '
        f'hasta el {dirigencia.fecha_termino:%d/%m/%Y}.',
    )
    return redirect('web_organizacion_detalle', pk=organizacion.pk)


@login_required(login_url='web_login')
@require_POST
def organizacion_terminar_cargo(request, pk, dirigencia_id):
    organizacion = _organizacion_gestionable(request, pk)
    dirigencia = get_object_or_404(
        DirigenciaOrganizacion.objects.select_related('membresia__persona', 'cargo_directivo'),
        pk=dirigencia_id, membresia__organizacion=organizacion,
    )
    motivo = (request.POST.get('motivo') or '').strip()
    if not dirigencia.vigente:
        messages.error(request, 'Ese cargo ya estaba terminado.')
        return redirect('web_organizacion_detalle', pk=organizacion.pk)
    if not motivo:
        messages.error(request, 'Indica el motivo del término del cargo.')
        return redirect('web_organizacion_detalle', pk=organizacion.pk)
    anterior = {'estado': dirigencia.estado, 'fecha_termino': dirigencia.fecha_termino.isoformat()}
    try:
        with transaction.atomic():
            dirigencia.terminar(fecha=timezone.localdate(), motivo=motivo[:1000])
            _auditar(request, 'TERMINAR_CARGO_DIRECTIVO', dirigencia, {
                'estado': dirigencia.estado, 'fecha_termino': dirigencia.fecha_termino.isoformat(),
                'motivo': dirigencia.motivo_termino,
            }, anterior, evento='MODIFICACION')
    except ValidationError as error:
        messages.error(request, f'No se pudo terminar el cargo. {_errores(error)}')
        return redirect('web_organizacion_detalle', pk=organizacion.pk)
    messages.success(
        request,
        f'Terminó el cargo de {dirigencia.cargo_directivo.nombre.lower()} de '
        f'{dirigencia.membresia.persona.nombre}; el registro se conserva.',
    )
    return redirect('web_organizacion_detalle', pk=organizacion.pk)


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
