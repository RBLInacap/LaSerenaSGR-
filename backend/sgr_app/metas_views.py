"""Brecha 1: metas por funcionario y trimestre.

Mantenedores > Metas por funcionario. El administrador o el coordinador elige un
trimestre y un funcionario, y ve las metas de su cargo. Puede ajustar la
cantidad y la ponderación solo para ese funcionario, o marcar que una meta no
le aplica. Lo que se deja igual al cargo sigue al cargo; lo ajustado es propio
del funcionario y es lo que usan la ficha personal, el semáforo y los informes.

También permite copiar las metas de todos los cargos a sus funcionarios
(`generar_asignaciones_desde_cargo`), sin tener que usar el servidor.
"""

from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.generic import View

from sgr_app.mantenedores import (
    AdministradorRequiredMixin,
    _auditoria_periodo_snapshot,
    _guardar_version_configuracion_periodo,
    _siguiente_version_parametro,
)
from sgr_app.models import PeriodoMedicion, RegistroAuditoria, Usuario
from sgr_app.services.metas import (
    filas_metas_funcionario,
    generar_asignaciones_desde_cargo,
    guardar_metas_funcionario,
    validar_filas,
)
from sgr_app.services.seguridad_acceso import obtener_ip_cliente


def _decimal(texto):
    try:
        valor = Decimal((texto or '').strip().replace(',', '.'))
    except InvalidOperation:
        return None
    return valor.quantize(Decimal('0.01')) if valor.is_finite() else None


class MetasFuncionarioView(AdministradorRequiredMixin, View):
    allow_coordinador = True
    template_name = 'mantenedores/metas_funcionario.html'

    @staticmethod
    def _periodos():
        return PeriodoMedicion.objects.filter(estado=True).order_by('-fecha_inicio')

    @staticmethod
    def _funcionarios():
        return (
            Usuario.objects.filter(is_active=True, cargo__isnull=False)
            .select_related('cargo', 'delegacion')
            .order_by('first_name', 'last_name', 'username')
        )

    def _seleccion(self, request):
        datos = request.POST if request.method == 'POST' else request.GET
        periodo_id, funcionario_id = datos.get('periodo', ''), datos.get('funcionario', '')
        periodo = self._periodos().filter(pk=int(periodo_id)).first() if periodo_id.isdecimal() else None
        funcionario = (
            self._funcionarios().filter(pk=int(funcionario_id)).first() if funcionario_id.isdecimal() else None
        )
        return periodo, funcionario

    def _render(self, request, periodo, funcionario, filas=None, errores=None, generales=None):
        if filas is None and periodo and funcionario:
            filas = filas_metas_funcionario(funcionario, periodo)
        for fila in filas or []:
            fila.error = (errores or {}).get(fila.item.pk, '')
        total = sum((fila.ponderacion for fila in filas or [] if fila.aplica), Decimal('0'))
        return render(request, self.template_name, {
            'title': 'Metas por funcionario',
            'periodos': self._periodos(),
            'funcionarios': self._funcionarios(),
            'periodo': periodo,
            'funcionario': funcionario,
            'filas': filas or [],
            'errores': errores or {},
            'errores_generales': generales or [],
            'total': total,
            'periodo_cerrado': bool(periodo and periodo.cerrado),
        })

    def get(self, request, *args, **kwargs):
        periodo, funcionario = self._seleccion(request)
        return self._render(request, periodo, funcionario)

    def post(self, request, *args, **kwargs):
        periodo, funcionario = self._seleccion(request)
        if not periodo:
            messages.error(request, 'Selecciona un período vigente.')
            return redirect('mantenedor_metas_funcionario')
        if periodo.cerrado:
            messages.error(request, 'El período está cerrado: sus metas no se pueden modificar.')
            return redirect(self._url(periodo, funcionario))
        if request.POST.get('accion') == 'copiar':
            return self._copiar_metas_de_cargos(request, periodo, funcionario)
        if not funcionario:
            messages.error(request, 'Selecciona un funcionario con cargo.')
            return redirect(self._url(periodo, None))

        filas = filas_metas_funcionario(funcionario, periodo)
        errores = {}
        for fila in filas:
            prefijo = f'item-{fila.item.pk}'
            fila.aplica = request.POST.get(f'{prefijo}-aplica') == 'on'
            cantidad = _decimal(request.POST.get(f'{prefijo}-cantidad'))
            ponderacion = _decimal(request.POST.get(f'{prefijo}-ponderacion'))
            if cantidad is None or ponderacion is None:
                errores[fila.item.pk] = 'Ingresa números válidos en la cantidad y la ponderación.'
                continue
            fila.cantidad, fila.ponderacion = cantidad, ponderacion
        errores_filas, generales = validar_filas(filas)
        errores.update(errores_filas)
        if errores or generales:
            return self._render(request, periodo, funcionario, filas, errores, generales)

        ip = obtener_ip_cliente(request) or None
        try:
            with transaction.atomic():
                periodo = PeriodoMedicion.objects.select_for_update().get(pk=periodo.pk)
                cambios = guardar_metas_funcionario(funcionario, periodo, filas, request.user, ip)
                if cambios:
                    self._versionar(request, periodo, ip, funcionario)
        except ValidationError as error:
            return self._render(request, periodo, funcionario, filas, generales=error.messages)
        if cambios:
            messages.success(
                request,
                f'Metas de {funcionario.get_full_name() or funcionario.username} guardadas '
                f'({cambios} cambio{"s" if cambios != 1 else ""}). Suman 100 %.',
            )
        else:
            messages.info(request, 'No hubo cambios que guardar.')
        return redirect(self._url(periodo, funcionario))

    def _copiar_metas_de_cargos(self, request, periodo, funcionario):
        try:
            resultado = generar_asignaciones_desde_cargo(periodo, aplicar=True, asignado_por=request.user)
        except ValidationError as error:
            messages.error(request, '; '.join(error.messages))
            return redirect(self._url(periodo, funcionario))
        texto = (
            f'Metas de los cargos copiadas a sus funcionarios en {periodo.nombre}: '
            f'{resultado.asignaciones_creadas} asignación(es) nueva(s), '
            f'{resultado.asignaciones_existentes} ya existían, '
            f'{resultado.metas_creadas} meta(s) nueva(s) en el catálogo.'
        )
        messages.success(request, texto)
        for omitida in resultado.omitidas[:10]:
            messages.warning(request, f'Omitida: {omitida}')
        return redirect(self._url(periodo, funcionario))

    @staticmethod
    def _versionar(request, periodo, ip, funcionario):
        """RF-038: como en la configuración por cargo, cada cambio crea una versión."""
        anterior = _auditoria_periodo_snapshot(periodo)
        periodo.version_de_parametro = _siguiente_version_parametro(periodo.version_de_parametro)
        periodo.save(update_fields=['version_de_parametro'])
        RegistroAuditoria.objects.create(
            usuario=request.user, funcionario=request.user, evento='MODIFICACION',
            accion='VERSIONAR_PARAMETROS_PERIODO', entidad='PeriodoMedicion',
            identificador=str(periodo.pk), identificador_registro=str(periodo.pk),
            valor_anterior=anterior,
            valor_nuevo={**_auditoria_periodo_snapshot(periodo), 'metas_de_funcionario': funcionario.pk},
            ip_origen=ip,
        )
        _guardar_version_configuracion_periodo(periodo, request.user)

    @staticmethod
    def _url(periodo, funcionario):
        url = reverse('mantenedor_metas_funcionario')
        partes = []
        if periodo:
            partes.append(f'periodo={periodo.pk}')
        if funcionario:
            partes.append(f'funcionario={funcionario.pk}')
        return f'{url}?{"&".join(partes)}' if partes else url
