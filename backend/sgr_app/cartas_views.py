"""Cartas de Oficina de Partes (hoja «TUBO CARTAS» de la matriz SGR).

Cada delegación registra las cartas que recibe (para la Alcaldesa, el Delegado
u otro), su encargado de seguimiento, estado, pronunciamiento y derivación.
Las cartas importadas de la planilla sin delegación las ve la coordinación.
Nada se borra: una carta se cierra con estado «Finalizada» o «No aplica».
"""
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from sgr_app.models import CartaSeguimiento, Delegacion, RegistroAuditoria
from sgr_app.services.exportacion import FORMATOS_EXPORTACION, respuesta_exportacion
from sgr_app.services.seguridad_acceso import obtener_ip_cliente
from sgr_app.validators import normalize_chilean_phone


def _ve_todas(user):
    return bool(user.is_superuser or user.es_admin() or user.es_coordinador)


def puede_usar_cartas(user):
    if not user.is_authenticated or user.es_consulta:
        return False
    return _ve_todas(user) or bool(user.delegacion_id and (user.es_delegado or user.es_funcionario))


def _cartas_visibles(user):
    cartas = CartaSeguimiento.objects.select_related('delegacion', 'registrado_por')
    if _ve_todas(user):
        return cartas
    return cartas.filter(delegacion_id=user.delegacion_id)


def _snapshot(carta):
    return {
        'numero': carta.numero, 'para': carta.para, 'estado': carta.estado,
        'pronunciamiento': carta.pronunciamiento, 'derivada_a': carta.derivada_a,
        'encargado_seguimiento': carta.encargado_seguimiento, 'delegacion_id': carta.delegacion_id,
    }


class FechaInput(forms.DateInput):
    input_type = 'date'

    def __init__(self, attrs=None):
        super().__init__(attrs=attrs, format='%Y-%m-%d')


class CartaForm(forms.ModelForm):
    para = forms.ChoiceField(label='Para', choices=CartaSeguimiento.Para.choices)
    estado = forms.ChoiceField(label='Estado', choices=CartaSeguimiento.Estado.choices)
    pronunciamiento = forms.ChoiceField(
        label='Pronunciamiento', choices=CartaSeguimiento.Pronunciamiento.choices,
    )

    class Meta:
        model = CartaSeguimiento
        fields = (
            'fecha', 'numero', 'delegacion', 'para', 'remite', 'fono_contacto', 'actividad_tema',
            'fecha_actividad', 'encargado_seguimiento', 'estado', 'pronunciamiento', 'derivada_a',
            'observacion',
        )
        labels = {
            'fecha': 'Fecha de recepción',
            'numero': 'N° de Oficina de Partes',
            'remite': 'Remite',
            'fono_contacto': 'Teléfono de contacto',
            'actividad_tema': 'Actividad o tema',
            'fecha_actividad': 'Fecha de la actividad',
            'encargado_seguimiento': 'Encargado de seguimiento',
            'derivada_a': 'Derivada a',
            'observacion': 'Observación',
        }
        widgets = {
            'fecha': FechaInput(),
            'fecha_actividad': FechaInput(),
            'actividad_tema': forms.Textarea(attrs={'rows': 2}),
            'observacion': forms.Textarea(attrs={'rows': 2}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        delegaciones = Delegacion.objects.filter(activo=True).order_by('nombre')
        if user is not None and not _ve_todas(user):
            delegaciones = delegaciones.filter(pk=user.delegacion_id)
            self.fields['delegacion'].empty_label = None
            self.fields['delegacion'].initial = user.delegacion_id
        self.fields['delegacion'].queryset = delegaciones
        self.fields['delegacion'].required = True
        self.fields['fecha'].required = True
        self.fields['remite'].required = True
        self.fields['actividad_tema'].required = True
        if not self.instance.pk:
            self.fields['fecha'].initial = timezone.localdate()
            self.fields['estado'].initial = CartaSeguimiento.Estado.EN_PROCESO
        for nombre, campo in self.fields.items():
            campo.widget.attrs.setdefault(
                'class',
                'form-select' if isinstance(campo, (forms.ChoiceField, forms.ModelChoiceField)) else 'form-control',
            )

    def clean_fono_contacto(self):
        valor = (self.cleaned_data.get('fono_contacto') or '').strip()
        if not valor:
            return ''
        try:
            return normalize_chilean_phone(valor)
        except forms.ValidationError as error:
            raise forms.ValidationError(error.messages) from error

    def clean_fecha(self):
        fecha = self.cleaned_data['fecha']
        if fecha and fecha > timezone.localdate():
            raise forms.ValidationError('La fecha de recepción no puede ser futura.')
        return fecha


@login_required(login_url='web_login')
def cartas_lista(request):
    user = request.user
    if not puede_usar_cartas(user):
        raise PermissionDenied
    todas = _cartas_visibles(user)
    filtros = {
        'q': request.GET.get('q', '').strip(),
        'estado': request.GET.get('estado', ''),
        'para': request.GET.get('para', ''),
        'delegacion': request.GET.get('delegacion', ''),
    }
    cartas = todas
    if filtros['q']:
        cartas = cartas.filter(
            Q(remite__icontains=filtros['q']) | Q(actividad_tema__icontains=filtros['q'])
            | Q(numero__icontains=filtros['q'])
        )
    if filtros['estado'] == 'ABIERTAS':
        cartas = cartas.exclude(estado__in=(CartaSeguimiento.Estado.FINALIZADA, CartaSeguimiento.Estado.NO_APLICA))
    elif filtros['estado'] in CartaSeguimiento.Estado.values:
        cartas = cartas.filter(estado=filtros['estado'])
    if filtros['para'] in CartaSeguimiento.Para.values:
        cartas = cartas.filter(para=filtros['para'])
    if filtros['delegacion'].isdecimal():
        cartas = cartas.filter(delegacion_id=int(filtros['delegacion']))

    # Resumen de la hoja del Excel: cantidad por estado.
    conteo = dict(todas.values_list('estado').annotate(total=Count('pk')).order_by())
    resumen = [(etiqueta, conteo.get(valor, 0)) for valor, etiqueta in CartaSeguimiento.Estado.choices]

    formato = request.GET.get('formato', '').lower()
    if formato in FORMATOS_EXPORTACION:
        return respuesta_exportacion(
            formato, 'cartas_oficina_partes', 'Seguimiento de cartas de Oficina de Partes', filtros,
            ['Fecha', 'N°', 'Delegación', 'Para', 'Remite', 'Teléfono', 'Actividad o tema',
             'Fecha actividad', 'Encargado', 'Estado', 'Pronunciamiento', 'Derivada a', 'Observación'],
            [
                [c.fecha.strftime('%d/%m/%Y') if c.fecha else '', c.numero,
                 c.delegacion.nombre if c.delegacion_id else '', c.para, c.remite, c.fono_contacto,
                 c.actividad_tema, c.fecha_actividad.strftime('%d/%m/%Y') if c.fecha_actividad else '',
                 c.encargado_seguimiento, c.estado, c.pronunciamiento, c.derivada_a, c.observacion]
                for c in cartas.order_by('-fecha', '-pk')
            ],
        )
    return render(request, 'cartas_lista.html', {
        'cartas': cartas.order_by('-fecha', '-pk')[:500],
        'resumen': resumen,
        'total': sum(conteo.values()),
        'filtros': filtros,
        'estados': CartaSeguimiento.Estado.choices,
        'paras': CartaSeguimiento.Para.choices,
        'delegaciones': Delegacion.objects.filter(activo=True).order_by('nombre') if _ve_todas(user) else [],
    })


@login_required(login_url='web_login')
def carta_formulario(request, pk=None):
    user = request.user
    if not puede_usar_cartas(user):
        raise PermissionDenied
    carta = get_object_or_404(_cartas_visibles(user), pk=pk) if pk else None
    anterior = _snapshot(carta) if carta else None
    form = CartaForm(request.POST or None, instance=carta, user=user)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            carta = form.save(commit=False)
            if not carta.pk:
                carta.registrado_por = user
                carta.registrado_en = timezone.now()
            carta.save()
            RegistroAuditoria.objects.create(
                usuario=user, funcionario=user,
                evento='MODIFICACION' if anterior else 'CREACION',
                accion='MODIFICAR_CARTA' if anterior else 'REGISTRAR_CARTA',
                entidad='CartaSeguimiento', identificador=str(carta.pk), identificador_registro=str(carta.pk),
                valor_anterior=anterior, valor_nuevo=_snapshot(carta),
                ip_origen=obtener_ip_cliente(request) or None,
            )
        messages.success(request, 'Carta guardada.')
        return redirect('web_cartas')
    return render(request, 'carta_form.html', {'form': form, 'carta': carta})
