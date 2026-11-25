"""Comunicación entre delegaciones (COL-06), catastro territorial (CTX-01) y
página pública de transparencia de las delegaciones (CTX-05).

Ningún registro se borra: las consultas se resuelven y los elementos del
catastro se desactivan. Cada operación queda en la auditoría.
"""
from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_not_required, login_required
from django.views.decorators.http import require_POST
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from sgr_app.models import (
    CatalogoServicio,
    CompromisoAgenda,
    ConsultaInterna,
    Delegacion,
    ElementoCatastro,
    MensajeConsulta,
    RegistroAuditoria,
)
from sgr_app.periodos import get_periodo_trimestre_actual
from sgr_app.services.catalogos import opciones_territorio
from sgr_app.services.seguridad_acceso import obtener_ip_cliente


def _auditar(request, accion, entidad, objeto, valor_nuevo=None, valor_anterior=None, evento='CREACION'):
    RegistroAuditoria.objects.create(
        usuario=request.user,
        funcionario=request.user,
        evento=evento,
        accion=accion,
        entidad=entidad,
        identificador=str(objeto.pk),
        identificador_registro=str(objeto.pk),
        valor_anterior=valor_anterior,
        valor_nuevo=valor_nuevo,
        ip_origen=obtener_ip_cliente(request) or None,
    )


# =============================================================================
# CONSULTAS ENTRE DELEGACIONES Y COORDINACIÓN (COL-06, HU-24)
# =============================================================================
class ConsultaInternaForm(forms.Form):
    asunto = forms.CharField(max_length=200, label='Asunto')
    destino = forms.ChoiceField(label='Dirigida a')
    referencia = forms.CharField(
        max_length=120, required=False, label='Registro relacionado (opcional)',
        help_text='Código de actividad, N° de compromiso o caso.',
    )
    mensaje = forms.CharField(label='Mensaje', widget=forms.Textarea(attrs={'rows': 4}), max_length=4000)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['destino'].choices = [('', 'Coordinación del sistema')] + [
            (str(d.pk), d.nombre) for d in Delegacion.objects.filter(activo=True).order_by('nombre')
        ]
        self.fields['destino'].required = False
        for campo in self.fields.values():
            campo.widget.attrs.setdefault(
                'class', 'form-select' if isinstance(campo.widget, forms.Select) else 'form-control',
            )

    def clean_mensaje(self):
        mensaje = self.cleaned_data['mensaje'].strip()
        if not mensaje:
            raise forms.ValidationError('Escribe el mensaje de la consulta.')
        return mensaje


def _es_supervision(user):
    return user.es_admin() or user.es_coordinador


def consultas_visibles(user):
    consultas = ConsultaInterna.objects.select_related(
        'autor', 'delegacion_origen', 'delegacion_destino', 'resuelta_por',
    )
    if _es_supervision(user):
        return consultas
    ambito = Q(autor=user)
    if user.delegacion_id:
        ambito |= Q(delegacion_origen_id=user.delegacion_id) | Q(delegacion_destino_id=user.delegacion_id)
    return consultas.filter(ambito)


def consultas_pendientes_para(user):
    """Consultas abiertas dirigidas al ámbito del usuario y que él no escribió."""
    if not user.is_authenticated or user.es_consulta:
        return 0
    abiertas = ConsultaInterna.objects.filter(estado=ConsultaInterna.Estado.ABIERTA).exclude(autor=user)
    if _es_supervision(user):
        return abiertas.filter(delegacion_destino__isnull=True).count()
    if user.delegacion_id:
        return abiertas.filter(delegacion_destino_id=user.delegacion_id).count()
    return 0


def _puede_resolver(user, consulta):
    if _es_supervision(user) or consulta.autor_id == user.pk:
        return True
    return bool(user.delegacion_id and consulta.delegacion_destino_id == user.delegacion_id)


@login_required(login_url='web_login')
def consultas_lista(request):
    if request.user.es_consulta:
        raise PermissionDenied
    form = ConsultaInternaForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        datos = form.cleaned_data
        with transaction.atomic():
            consulta = ConsultaInterna.objects.create(
                asunto=datos['asunto'].strip(),
                autor=request.user,
                delegacion_origen_id=request.user.delegacion_id,
                delegacion_destino_id=int(datos['destino']) if datos['destino'] else None,
                referencia=(datos.get('referencia') or '').strip(),
            )
            MensajeConsulta.objects.create(consulta=consulta, autor=request.user, texto=datos['mensaje'])
            _auditar(request, 'CREAR_CONSULTA_INTERNA', 'ConsultaInterna', consulta, {
                'asunto': consulta.asunto,
                'destino': consulta.destino_texto,
                'referencia': consulta.referencia,
            })
        messages.success(request, f'Consulta #{consulta.pk} enviada a {consulta.destino_texto}.')
        return redirect('web_consulta_detalle', pk=consulta.pk)

    estado = request.GET.get('estado', 'ABIERTA')
    consultas = consultas_visibles(request.user).annotate(total_mensajes=Count('mensajes'))
    if estado in ConsultaInterna.Estado.values:
        consultas = consultas.filter(estado=estado)
    return render(request, 'consultas_lista.html', {
        'form': form,
        'consultas': consultas[:200],
        'estado': estado,
    })


@login_required(login_url='web_login')
def consulta_detalle(request, pk):
    if request.user.es_consulta:
        raise PermissionDenied
    consulta = get_object_or_404(consultas_visibles(request.user), pk=pk)
    puede_resolver = _puede_resolver(request.user, consulta)
    if request.method == 'POST':
        accion = request.POST.get('accion')
        if accion == 'responder':
            texto = (request.POST.get('texto') or '').strip()
            if not texto:
                messages.error(request, 'Escribe la respuesta antes de enviarla.')
            else:
                with transaction.atomic():
                    mensaje = MensajeConsulta.objects.create(consulta=consulta, autor=request.user, texto=texto[:4000])
                    if consulta.estado == ConsultaInterna.Estado.RESUELTA:
                        consulta.estado = ConsultaInterna.Estado.ABIERTA
                        consulta.resuelta_en = None
                        consulta.resuelta_por = None
                        consulta.save(update_fields=['estado', 'resuelta_en', 'resuelta_por'])
                    _auditar(request, 'RESPONDER_CONSULTA_INTERNA', 'ConsultaInterna', consulta,
                             {'mensaje_id': mensaje.pk})
                messages.success(request, 'Respuesta registrada.')
        elif accion == 'resolver':
            if not puede_resolver:
                raise PermissionDenied
            if consulta.estado != ConsultaInterna.Estado.RESUELTA:
                with transaction.atomic():
                    consulta.estado = ConsultaInterna.Estado.RESUELTA
                    consulta.resuelta_en = timezone.now()
                    consulta.resuelta_por = request.user
                    consulta.save(update_fields=['estado', 'resuelta_en', 'resuelta_por'])
                    _auditar(request, 'RESOLVER_CONSULTA_INTERNA', 'ConsultaInterna', consulta,
                             {'estado': consulta.estado}, {'estado': ConsultaInterna.Estado.ABIERTA},
                             evento='MODIFICACION')
                messages.success(request, 'Consulta marcada como resuelta.')
        else:
            raise PermissionDenied
        return redirect('web_consulta_detalle', pk=consulta.pk)
    return render(request, 'consulta_detalle.html', {
        'consulta': consulta,
        'mensajes': consulta.mensajes.select_related('autor'),
        'puede_resolver': puede_resolver,
    })


# =============================================================================
# CATASTRO TERRITORIAL (CTX-01)
# =============================================================================
class ElementoCatastroForm(forms.ModelForm):
    class Meta:
        model = ElementoCatastro
        fields = ('tipo', 'nombre', 'delegacion', 'territorio', 'direccion',
                  'nivel_criticidad', 'descripcion', 'latitud', 'longitud')
        widgets = {'descripcion': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        delegaciones = Delegacion.objects.filter(activo=True)
        if user.esta_limitado_a_delegacion:
            delegaciones = delegaciones.filter(pk=user.delegacion_id)
        self.fields['delegacion'].queryset = delegaciones
        delegacion_id = user.delegacion_id if user.esta_limitado_a_delegacion else None
        territorios = opciones_territorio(
            delegacion_id,
            incluir=self.instance.territorio if self.instance.pk else None,
            todas=not delegacion_id,
        )
        self.fields['territorio'] = forms.ChoiceField(
            required=False, label='Territorio / sector',
            choices=[('', 'Sin territorio específico')] + [(t, t) for t in territorios],
        )
        self.fields['latitud'].widget.attrs.update({'step': 'any', 'min': '-90', 'max': '90'})
        self.fields['longitud'].widget.attrs.update({'step': 'any', 'min': '-180', 'max': '180'})
        for campo in self.fields.values():
            campo.widget.attrs.setdefault(
                'class', 'form-select' if isinstance(campo.widget, forms.Select) else 'form-control',
            )

    def clean(self):
        datos = super().clean()
        lat, lng = datos.get('latitud'), datos.get('longitud')
        if (lat is None) != (lng is None):
            raise forms.ValidationError('Indica latitud y longitud juntas, o deja ambas vacías.')
        if lat is not None and not (-90 <= lat <= 90 and -180 <= lng <= 180):
            raise forms.ValidationError('Las coordenadas están fuera de rango.')
        return datos


def _puede_gestionar_catastro(user):
    return bool(
        user.is_authenticated and not user.es_consulta and (
            user.es_admin() or user.es_coordinador
            or (user.esta_limitado_a_delegacion and user.delegacion_id)
        )
    )


def _catastro_visible(user):
    elementos = ElementoCatastro.objects.select_related('delegacion')
    if user.esta_limitado_a_delegacion:
        return elementos.filter(delegacion_id=user.delegacion_id) if user.delegacion_id else elementos.none()
    return elementos


def _snapshot_catastro(elemento):
    return {
        'tipo': elemento.tipo, 'nombre': elemento.nombre, 'delegacion_id': elemento.delegacion_id,
        'territorio': elemento.territorio, 'direccion': elemento.direccion,
        'nivel_criticidad': elemento.nivel_criticidad, 'activo': elemento.activo,
    }


@login_required(login_url='web_login')
def catastro_lista(request):
    if not (_puede_gestionar_catastro(request.user) or request.user.es_consulta):
        raise PermissionDenied
    elementos = _catastro_visible(request.user)
    ver_inactivos = request.GET.get('estado') == 'inactivos'
    elementos = elementos.filter(activo=not ver_inactivos)
    tipo = request.GET.get('tipo', '')
    if tipo in ElementoCatastro.Tipo.values:
        elementos = elementos.filter(tipo=tipo)
    delegacion = request.GET.get('delegacion', '')
    if delegacion.isdecimal():
        elementos = elementos.filter(delegacion_id=int(delegacion))
    resumen = _catastro_visible(request.user).filter(activo=True).values('tipo').annotate(total=Count('pk'))
    totales = {fila['tipo']: fila['total'] for fila in resumen}
    return render(request, 'catastro_lista.html', {
        'elementos': elementos[:500],
        'tipos': ElementoCatastro.Tipo.choices,
        'resumen': [(valor, etiqueta, totales.get(valor, 0)) for valor, etiqueta in ElementoCatastro.Tipo.choices],
        'delegaciones': Delegacion.objects.filter(activo=True).order_by('nombre')
        if not request.user.esta_limitado_a_delegacion else [],
        'filtro_tipo': tipo,
        'filtro_delegacion': delegacion,
        'ver_inactivos': ver_inactivos,
        'puede_gestionar': _puede_gestionar_catastro(request.user),
    })


@login_required(login_url='web_login')
def catastro_formulario(request, pk=None):
    if not _puede_gestionar_catastro(request.user):
        raise PermissionDenied
    elemento = get_object_or_404(_catastro_visible(request.user), pk=pk, activo=True) if pk else None
    anterior = _snapshot_catastro(elemento) if elemento else None
    form = ElementoCatastroForm(request.POST or None, instance=elemento, user=request.user)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            elemento = form.save()
            _auditar(
                request,
                'MODIFICAR_ELEMENTO_CATASTRO' if anterior else 'CREAR_ELEMENTO_CATASTRO',
                'ElementoCatastro', elemento, _snapshot_catastro(elemento), anterior,
                evento='MODIFICACION' if anterior else 'CREACION',
            )
        messages.success(request, 'Elemento del catastro guardado.')
        return redirect('web_catastro')
    return render(request, 'catastro_form.html', {'form': form, 'elemento': elemento})


@login_required(login_url='web_login')
@require_POST
def catastro_cambiar_estado(request, pk):
    if not _puede_gestionar_catastro(request.user):
        raise PermissionDenied
    elemento = get_object_or_404(_catastro_visible(request.user), pk=pk)
    anterior = _snapshot_catastro(elemento)
    with transaction.atomic():
        elemento.activo = not elemento.activo
        elemento.save(update_fields=['activo', 'actualizado_en'])
        _auditar(request, 'REACTIVAR_ELEMENTO_CATASTRO' if elemento.activo else 'DESACTIVAR_ELEMENTO_CATASTRO',
                 'ElementoCatastro', elemento, _snapshot_catastro(elemento), anterior, evento='MODIFICACION')
    messages.success(
        request,
        'Elemento reactivado.' if elemento.activo else 'Elemento desactivado; se conserva en el historial.',
    )
    return redirect('web_catastro')


# =============================================================================
# TRANSPARENCIA: CARTERA, HORARIOS, CONTACTOS Y RESULTADOS (CTX-05)
# =============================================================================
@login_not_required
def transparencia_delegaciones(request):
    """Página pública con información de cada delegación y resultados agregados.

    Solo muestra datos institucionales y totales: nunca nombres de vecinos,
    funcionarios ni detalles de casos (RNF-009).
    """
    if not getattr(settings, 'TRANSPARENCIA_PUBLICA', True):
        raise Http404
    periodo, _ = get_periodo_trimestre_actual()
    servicios = list(
        CatalogoServicio.objects.filter(activo=True).order_by('area', 'nombre').values_list('nombre', 'area')
    )
    delegaciones = []
    for delegacion in Delegacion.objects.filter(activo=True).order_by('nombre'):
        resultados = None
        if periodo and periodo.pk:
            compromisos = CompromisoAgenda.objects.filter(
                delegacion=delegacion,
                fecha_comprometida__range=(periodo.fecha_inicio, periodo.fecha_termino),
            )
            total = compromisos.count()
            realizados = compromisos.filter(estado=CompromisoAgenda.Estado.REALIZADO).count()
            resultados = {
                'solicitudes': delegacion.actividades.filter(
                    anulada=False,
                    fecha_actividad__range=(periodo.fecha_inicio, periodo.fecha_termino),
                ).count(),
                'compromisos': total,
                'realizados': realizados,
                'pct_realizados': round(realizados / total * 100, 1) if total else None,
            }
        delegaciones.append({'delegacion': delegacion, 'resultados': resultados})
    return render(request, 'transparencia_delegaciones.html', {
        'delegaciones': delegaciones,
        'servicios': servicios,
        'periodo': periodo if periodo and periodo.pk else None,
        'generado': timezone.localtime(),
    })
