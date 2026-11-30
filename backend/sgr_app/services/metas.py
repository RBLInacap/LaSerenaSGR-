"""Catálogo de metas y asignación por funcionario y trimestre.

El cargo funciona como plantilla: cada ítem activo del cargo en un período
(`ItemMedicion`) se convierte en una meta del catálogo (`CatalogoMeta`) y se
asigna a cada funcionario activo de ese cargo (`AsignacionMeta`) con la misma
cantidad y ponderación. Después, cada asignación se puede ajustar de forma
individual sin afectar a los demás funcionarios del cargo.

Es idempotente: no duplica metas del catálogo ni asignaciones que ya existen.
"""

import re
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.db import transaction

DOS_DECIMALES = Decimal('0.01')
PREFIJO_CODIGO = 'M-'


def a_decimal(valor):
    """Convierte la cantidad o ponderación de un ítem (float) a Decimal con 2 decimales."""
    return Decimal(str(valor or 0)).quantize(DOS_DECIMALES, rounding=ROUND_HALF_UP)


def clave_meta(nombre, modo_calculo, unidad_medida):
    """Dos ítems representan la misma meta si coinciden nombre, forma de cálculo y unidad."""
    return (' '.join((nombre or '').split()).lower(), modo_calculo, (unidad_medida or '').strip().lower())


def siguiente_codigo(codigos_existentes):
    """Siguiente código correlativo del catálogo: M-0001, M-0002, ..."""
    numeros = [
        int(coincidencia.group(1))
        for codigo in codigos_existentes
        if (coincidencia := re.fullmatch(rf'{PREFIJO_CODIGO}(\d+)', codigo or ''))
    ]
    return f'{PREFIJO_CODIGO}{(max(numeros, default=0) + 1):04d}'


@dataclass
class ResultadoGeneracion:
    metas_creadas: int = 0
    asignaciones_creadas: int = 0
    asignaciones_existentes: int = 0
    omitidas: list = field(default_factory=list)


def obtener_meta_del_catalogo(item, catalogo, aplicar):
    """Busca la meta del catálogo que corresponde al ítem; si no existe, la crea.

    `catalogo` es un diccionario {clave_meta: CatalogoMeta} que se va
    completando durante la generación. Devuelve (meta, creada).
    """
    from sgr_app.models import CatalogoMeta

    clave = clave_meta(item.nombre_item, item.modo_calculo, item.unidad_medida)
    if clave in catalogo:
        return catalogo[clave], False
    meta = CatalogoMeta(
        codigo=siguiente_codigo([m.codigo for m in catalogo.values()]),
        nombre=' '.join(item.nombre_item.split()),
        descripcion=item.descripcion or '',
        unidad_medida=item.unidad_medida or 'Actividades',
        modo_calculo=item.modo_calculo,
        area_id=item.cargo.area_id,
    )
    if aplicar:
        meta.save()
    catalogo[clave] = meta
    return meta, True


def cargar_catalogo():
    from sgr_app.models import CatalogoMeta

    return {
        clave_meta(meta.nombre, meta.modo_calculo, meta.unidad_medida): meta
        for meta in CatalogoMeta.objects.all()
    }


def generar_asignaciones_desde_cargo(periodo, aplicar=False, asignado_por=None):
    """Copia los ítems activos de cada cargo a sus funcionarios activos para un período.

    Sin `aplicar` solo informa qué crearía. Con `aplicar` crea las metas del
    catálogo y las asignaciones que falten, y registra cada asignación en la
    auditoría.
    """
    from sgr_app.models import AsignacionMeta, ItemMedicion, RegistroAuditoria, Usuario

    if periodo.cerrado:
        raise ValidationError('El período está cerrado: no se pueden generar asignaciones de metas.')

    resultado = ResultadoGeneracion()
    catalogo = cargar_catalogo()
    items = (
        ItemMedicion.objects.filter(periodo=periodo, activo=True)
        .select_related('cargo')
        .order_by('cargo_id', 'nombre_item')
    )
    with transaction.atomic():
        for item in items:
            meta, creada = obtener_meta_del_catalogo(item, catalogo, aplicar)
            resultado.metas_creadas += int(creada)
            funcionarios = Usuario.objects.filter(cargo_id=item.cargo_id, is_active=True).order_by('pk')
            for funcionario in funcionarios:
                if meta.pk and AsignacionMeta.objects.filter(
                    funcionario=funcionario, periodo=periodo, meta=meta,
                ).exists():
                    resultado.asignaciones_existentes += 1
                    continue
                if not aplicar:
                    resultado.asignaciones_creadas += 1
                    continue
                asignacion = AsignacionMeta(
                    funcionario=funcionario,
                    periodo=periodo,
                    meta=meta,
                    cantidad=a_decimal(item.meta_cuantitativa),
                    ponderacion=a_decimal(item.ponderador),
                    item_origen=item,
                    asignado_por=asignado_por,
                )
                try:
                    asignacion.save()
                except ValidationError as error:
                    resultado.omitidas.append(f'{funcionario.username} / {meta.codigo}: {"; ".join(error.messages)}')
                    continue
                resultado.asignaciones_creadas += 1
                RegistroAuditoria.registrar_auditoria(
                    asignado_por, 'CREAR_ASIGNACION_META', 'AsignacionMeta', asignacion.pk,
                    valor_nuevo={
                        'funcionario': funcionario.pk,
                        'periodo': periodo.pk,
                        'meta': meta.codigo,
                        'cantidad': str(asignacion.cantidad),
                        'ponderacion': str(asignacion.ponderacion),
                        'item_origen': item.pk,
                    },
                )
    return resultado
