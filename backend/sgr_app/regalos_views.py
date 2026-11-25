"""Regalos niños: inscripción de beneficiarios de las actividades de Navidad,
Día del Niño y Aniversario (hoja «REGALOS NIÑOS» de la matriz SGR).

Reglas:
- Al elegir la unidad municipal, la inscripción queda a nombre del delegado
  municipal de esa delegación (lo asigna el sistema, indicación del docente).
- Un RUT se inscribe una sola vez por campaña: si otra unidad ya lo inscribió,
  se informa «RUT ya ingresado por <delegación> (a nombre de <delegado>)».
- Son datos de menores (RUT, Registro Social de Hogares): cada delegación ve
  solo sus inscripciones; la coordinación ve todas. No hay API ni página pública.
- Nada se borra: las inscripciones se anulan con motivo y todo queda auditado.
"""
from collections import Counter

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from sgr_app.models import (
    CampanaRegalos,
    Delegacion,
    InscripcionRegalo,
    OrganizacionComunitaria,
    RegistroAuditoria,
    normalizar_rut_menor,
)
from sgr_app.services.exportacion import FORMATOS_EXPORTACION, respuesta_exportacion
from sgr_app.services.seguridad_acceso import obtener_ip_cliente


# =============================================================================
# PERMISOS
# =============================================================================
def _ve_todas(user):
    return bool(user.is_superuser or user.es_admin() or user.es_coordinador)


def puede_usar_regalos(user):
    """Inscriben y consultan: coordinación y personal de una delegación (no el perfil de consulta)."""
    if not user.is_authenticated or user.es_consulta:
        return False
    return _ve_todas(user) or bool(user.delegacion_id and (user.es_delegado or user.es_funcionario))


def _inscripciones_visibles(user):
    inscripciones = InscripcionRegalo.objects.select_related(
        'campana', 'delegacion', 'inscrito_a_nombre_de', 'registrado_por', 'organizacion',
    )
    if _ve_todas(user):
        return inscripciones
    return inscripciones.filter(delegacion_id=user.delegacion_id)


def _auditar(request, accion, inscripcion, valor_anterior=None, evento='CREACION'):
    RegistroAuditoria.objects.create(
        usuario=request.user,
        funcionario=request.user,
        evento=evento,
        accion=accion,
        entidad=type(inscripcion).__name__,
        identificador=str(inscripcion.pk),
        identificador_registro=str(inscripcion.pk),
        valor_anterior=valor_anterior,
        # Minimización: en la auditoría no se copian el RUT ni los datos del menor.
        valor_nuevo={
            'campana_id': getattr(inscripcion, 'campana_id', inscripcion.pk),
            'estado': getattr(inscripcion, 'estado', None),
            'delegacion_id': getattr(inscripcion, 'delegacion_id', None),
            'inscrito_a_nombre_de_id': getattr(inscripcion, 'inscrito_a_nombre_de_id', None),
        },
        ip_origen=obtener_ip_cliente(request) or None,
    )


# =============================================================================
# FORMULARIOS
# =============================================================================
class FechaInput(forms.DateInput):
    input_type = 'date'

    def __init__(self, attrs=None):
        super().__init__(attrs=attrs, format='%Y-%m-%d')


class CampanaRegalosForm(forms.ModelForm):
    class Meta:
        model = CampanaRegalos
        fields = ('nombre', 'tipo', 'anio', 'fecha_cierre_inscripcion')
        widgets = {'fecha_cierre_inscripcion': FechaInput()}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['anio'].initial = timezone.localdate().year
        for nombre, campo in self.fields.items():
            campo.widget.attrs.setdefault('class', 'form-select' if nombre == 'tipo' else 'form-control')


class InscripcionRegaloForm(forms.Form):
    unidad = forms.ChoiceField(label='Unidad municipal que ingresa la solicitud')
    otra_unidad_detalle = forms.CharField(label='¿Cuál unidad? (si eliges «Otra unidad»)', required=False, max_length=100)
    nombre_menor = forms.CharField(label='Nombre del menor beneficiario', max_length=150)
    rut_menor = forms.CharField(
        label='RUT del menor beneficiario', max_length=15,
        help_text='Sin puntos y con guion (ej.: 12345678-K). Se acepta también con un cero al inicio.',
    )
    rango_edad = forms.ChoiceField(label='Rango de edad', choices=InscripcionRegalo.RangoEdad.choices)
    edad_otra = forms.CharField(label='Edad (si es otra)', required=False, max_length=30)
    genero = forms.ChoiceField(label='Género del menor', choices=InscripcionRegalo.Genero.choices)
    folio_rsh = forms.CharField(label='N° de folio de la cartola RSH', max_length=20)
    tramo_rsh = forms.IntegerField(label='Tramo RSH (porcentaje en la cartola)', min_value=0, max_value=100)
    organizacion = forms.ModelChoiceField(
        label='JJ.VV. u organización (del registro)', required=False,
        queryset=OrganizacionComunitaria.objects.none(),
    )
    organizacion_texto = forms.CharField(
        label='JJ.VV. u organización (si no está en el registro)', required=False, max_length=255,
    )
    telefono_contacto = forms.CharField(label='Teléfono de contacto', max_length=20, help_text='Ej.: 912345678')

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        delegaciones = Delegacion.objects.filter(activo=True).order_by('nombre')
        organizaciones = OrganizacionComunitaria.objects.filter(
            estado=OrganizacionComunitaria.Estado.VIGENTE,
        ).order_by('nombre')
        if _ve_todas(user):
            opciones = [(f'D:{d.pk}', d.nombre) for d in delegaciones]
            opciones += [(f'U:{valor}', etiqueta) for valor, etiqueta in InscripcionRegalo.OtraUnidad.choices]
            opciones = [('', 'Elige una unidad')] + opciones
        else:
            delegacion = delegaciones.filter(pk=user.delegacion_id).first()
            opciones = [(f'D:{delegacion.pk}', delegacion.nombre)] if delegacion else []
            organizaciones = organizaciones.filter(delegacion_id=user.delegacion_id)
        self.fields['unidad'].choices = opciones
        self.fields['organizacion'].queryset = organizaciones
        for nombre, campo in self.fields.items():
            campo.widget.attrs.setdefault(
                'class',
                'form-select' if isinstance(campo, (forms.ChoiceField, forms.ModelChoiceField)) else 'form-control',
            )
        self.fields['rut_menor'].widget.attrs['autocomplete'] = 'off'
        self.fields['telefono_contacto'].widget.attrs.update({'inputmode': 'tel', 'type': 'tel'})

    def construir(self, campana, registrante):
        """Instancia sin guardar, con la unidad y el responsable resueltos."""
        datos = self.cleaned_data
        tipo, _, valor = datos['unidad'].partition(':')
        inscripcion = InscripcionRegalo(
            campana=campana,
            delegacion_id=int(valor) if tipo == 'D' else None,
            otra_unidad=valor if tipo == 'U' else '',
            otra_unidad_detalle=datos.get('otra_unidad_detalle', '').strip(),
            nombre_menor=datos['nombre_menor'].strip(),
            rut_menor=datos['rut_menor'],
            rango_edad=datos['rango_edad'],
            edad_otra=datos.get('edad_otra', '').strip(),
            genero=datos['genero'],
            folio_rsh=datos['folio_rsh'].strip(),
            tramo_rsh=datos['tramo_rsh'],
            organizacion=datos.get('organizacion'),
            organizacion_texto=datos.get('organizacion_texto', '').strip(),
            telefono_contacto=datos['telefono_contacto'].strip(),
            registrado_por=registrante,
        )
        inscripcion.asignar_responsable(registrante)
        return inscripcion

    def agregar_errores(self, error):
        if hasattr(error, 'message_dict'):
            for campo, mensajes in error.message_dict.items():
                destino = {'delegacion': 'unidad', 'otra_unidad': 'unidad'}.get(campo, campo)
                self.add_error(destino if destino in self.fields else None, mensajes)
        else:
            self.add_error(None, error.messages)


# =============================================================================
# VISTAS
# =============================================================================
def _verificar_rut(user, campana, rut):
    """Resultado de la consulta «RUT del menor»: si ya está inscrito y por quién."""
    try:
        rut_normalizado = normalizar_rut_menor(rut)
    except ValidationError as error:
        return {'valido': False, 'mensaje': ' '.join(error.messages)}
    existente = (
        InscripcionRegalo.objects.filter(campana=campana, rut_vigente=rut_normalizado)
        .select_related('delegacion', 'inscrito_a_nombre_de').first()
    )
    if not existente:
        return {'valido': True, 'disponible': True, 'rut': rut_normalizado,
                'mensaje': f'El RUT {rut_normalizado} no está inscrito en {campana.nombre}.'}
    delegado = existente.inscrito_a_nombre_de
    return {
        'valido': True, 'disponible': False, 'rut': rut_normalizado,
        'mensaje': (
            f'RUT ya ingresado por {existente.unidad_nombre} '
            f'(a nombre de {delegado.get_full_name() or delegado.username}) '
            f'el {timezone.localtime(existente.registrado_en):%d/%m/%Y}.'
        ),
    }


def _totales(inscripciones):
    vigentes = [i for i in inscripciones if i.estado != InscripcionRegalo.Estado.ANULADO]
    por_unidad = Counter((i.unidad_nombre, i.inscrito_a_nombre_de.get_full_name() or i.inscrito_a_nombre_de.username)
                         for i in vigentes)
    por_edad_genero = Counter((i.rango_edad, i.genero) for i in vigentes)
    filas_edad = [
        {
            'rango': etiqueta,
            'M': por_edad_genero.get((valor, 'M'), 0),
            'F': por_edad_genero.get((valor, 'F'), 0),
            'total': por_edad_genero.get((valor, 'M'), 0) + por_edad_genero.get((valor, 'F'), 0),
        }
        for valor, etiqueta in InscripcionRegalo.RangoEdad.choices
    ]
    return {
        'total': len(vigentes),
        'entregados': sum(1 for i in vigentes if i.estado == InscripcionRegalo.Estado.ENTREGADO),
        'anulados': len(inscripciones) - len(vigentes),
        'por_unidad': sorted(
            ({'unidad': u, 'a_nombre_de': d, 'total': n} for (u, d), n in por_unidad.items()),
            key=lambda f: f['unidad'],
        ),
        'por_edad': filas_edad,
    }


@login_required(login_url='web_login')
def regalos(request):
    user = request.user
    if not puede_usar_regalos(user):
        raise PermissionDenied
    campanas = CampanaRegalos.objects.all()
    param = request.GET.get('campana') or request.POST.get('campana') or ''
    campana = (campanas.filter(pk=int(param)).first() if param.isdecimal() else None) or (
        campanas.filter(activa=True).first() or campanas.first()
    )

    campana_form = CampanaRegalosForm(prefix='campana') if _ve_todas(user) else None
    form = InscripcionRegaloForm(user=user)
    if request.method == 'POST':
        accion = request.POST.get('accion')
        if accion == 'crear_campana':
            if not _ve_todas(user):
                raise PermissionDenied
            campana_form = CampanaRegalosForm(request.POST, prefix='campana')
            if campana_form.is_valid():
                with transaction.atomic():
                    nueva = campana_form.save(commit=False)
                    nueva.creada_por = user
                    nueva.save()
                    _auditar(request, 'CREAR_CAMPANA_REGALOS', nueva)
                messages.success(request, f'Campaña «{nueva.nombre}» creada.')
                return redirect(f"{reverse('web_regalos')}?campana={nueva.pk}")
        elif accion == 'inscribir':
            if not campana:
                raise PermissionDenied
            form = InscripcionRegaloForm(request.POST, user=user)
            if form.is_valid():
                try:
                    inscripcion = form.construir(campana, user)
                    inscripcion.full_clean()
                    with transaction.atomic():
                        inscripcion.save()
                        _auditar(request, 'INSCRIBIR_REGALO', inscripcion)
                except ValidationError as error:
                    form.agregar_errores(error)
                except IntegrityError:
                    # Dos inscripciones simultáneas del mismo RUT: gana la primera.
                    form.add_error('rut_menor', _verificar_rut(user, campana, form.cleaned_data['rut_menor'])['mensaje'])
                else:
                    delegado = inscripcion.inscrito_a_nombre_de
                    messages.success(
                        request,
                        f'{inscripcion.nombre_menor} quedó inscrito en {campana.nombre} a nombre de '
                        f'{delegado.get_full_name() or delegado.username} ({inscripcion.unidad_nombre}).',
                    )
                    return redirect(f"{reverse('web_regalos')}?campana={campana.pk}")
            messages.error(request, 'Revisa los datos de la inscripción.')

    visibles = _inscripciones_visibles(user).filter(campana=campana) if campana else InscripcionRegalo.objects.none()
    filtros = {
        'q': request.GET.get('q', '').strip(),
        'estado': request.GET.get('estado', ''),
        'unidad': request.GET.get('unidad', ''),
    }
    listado = visibles
    if filtros['q']:
        listado = listado.filter(Q(nombre_menor__icontains=filtros['q']) | Q(rut_menor__icontains=filtros['q']))
    if filtros['estado'] in InscripcionRegalo.Estado.values:
        listado = listado.filter(estado=filtros['estado'])
    if filtros['unidad'].isdecimal():
        listado = listado.filter(delegacion_id=int(filtros['unidad']))
    elif filtros['unidad'] in InscripcionRegalo.OtraUnidad.values:
        listado = listado.filter(otra_unidad=filtros['unidad'])

    formato = request.GET.get('formato', '').lower()
    if campana and formato in FORMATOS_EXPORTACION:
        return respuesta_exportacion(
            formato, 'regalos_ninos', f'Inscripción de beneficiarios: {campana.nombre}', filtros,
            ['Unidad', 'Inscrito a nombre de', 'Nombre del menor', 'RUT', 'Rango de edad', 'Género',
             'Folio RSH', 'Tramo RSH (%)', 'Organización', 'Teléfono', 'Estado', 'Fecha de inscripción'],
            [
                [i.unidad_nombre, i.inscrito_a_nombre_de.get_full_name() or i.inscrito_a_nombre_de.username,
                 i.nombre_menor, i.rut_menor,
                 i.edad_otra if i.rango_edad == InscripcionRegalo.RangoEdad.OTRO else i.get_rango_edad_display(),
                 i.get_genero_display(), i.folio_rsh, i.tramo_rsh, i.organizacion_nombre, i.telefono_contacto,
                 i.get_estado_display(), timezone.localtime(i.registrado_en).strftime('%d/%m/%Y %H:%M')]
                for i in listado
            ],
        )

    verificacion = None
    if campana and request.GET.get('verificar_rut'):
        verificacion = _verificar_rut(user, campana, request.GET['verificar_rut'])

    return render(request, 'regalos_ninos.html', {
        'campanas': campanas,
        'campana': campana,
        'campana_form': campana_form,
        'form': form,
        'inscripciones': listado[:500],
        'totales': _totales(list(visibles)),
        'filtros': filtros,
        'estados': InscripcionRegalo.Estado.choices,
        'unidades_filtro': (
            [(str(d.pk), d.nombre) for d in Delegacion.objects.filter(activo=True).order_by('nombre')]
            + list(InscripcionRegalo.OtraUnidad.choices)
            if _ve_todas(user) else []
        ),
        'verificacion': verificacion,
        've_todas': _ve_todas(user),
    })


@login_required(login_url='web_login')
@require_POST
def regalo_cambiar_estado(request, pk):
    if not puede_usar_regalos(request.user):
        raise PermissionDenied
    inscripcion = get_object_or_404(_inscripciones_visibles(request.user), pk=pk)
    anterior = {'estado': inscripcion.estado}
    accion = request.POST.get('accion')
    try:
        with transaction.atomic():
            if accion == 'entregar':
                inscripcion.marcar_entregado(request.user)
                _auditar(request, 'ENTREGAR_REGALO', inscripcion, anterior, evento='MODIFICACION')
                messages.success(request, f'Entrega registrada para {inscripcion.nombre_menor}.')
            elif accion == 'anular':
                inscripcion.anular(request.user, request.POST.get('motivo_anulacion', ''))
                _auditar(request, 'ANULAR_INSCRIPCION_REGALO', inscripcion, anterior, evento='MODIFICACION')
                messages.success(request, 'Inscripción anulada; se conserva en el registro y el RUT queda libre.')
            else:
                raise PermissionDenied
    except ValidationError as error:
        messages.error(request, ' '.join(error.messages))
    return redirect(f"{reverse('web_regalos')}?campana={inscripcion.campana_id}")
