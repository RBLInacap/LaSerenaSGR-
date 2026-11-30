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
from django.utils import timezone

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


# ---------------------------------------------------------------------------
# Metas ajustadas por funcionario (pantalla "Metas por funcionario")
# ---------------------------------------------------------------------------
TOLERANCIA_SUMA = Decimal('0.01')


@dataclass
class FilaMeta:
    """Meta de un ítem del cargo, tal como la ve y la ajusta el administrador."""

    item: object
    asignacion: object = None
    aplica: bool = True
    cantidad: Decimal = Decimal('0')
    ponderacion: Decimal = Decimal('0')

    @property
    def cantidad_cargo(self):
        return a_decimal(self.item.meta_cuantitativa)

    @property
    def ponderacion_cargo(self):
        return a_decimal(self.item.ponderador)

    @property
    def personalizada(self):
        return bool(self.asignacion and self.asignacion.personalizada)

    @property
    def igual_al_cargo(self):
        return (
            self.aplica
            and self.cantidad == self.cantidad_cargo
            and self.ponderacion == self.ponderacion_cargo
        )


def filas_metas_funcionario(funcionario, periodo):
    """Ítems vigentes del cargo del funcionario con su meta efectiva (propia o del cargo)."""
    from sgr_app.models import AsignacionMeta, ItemMedicion

    if not funcionario.cargo_id:
        return []
    items = list(
        ItemMedicion.objects.filter(cargo_id=funcionario.cargo_id, periodo=periodo, activo=True)
        .select_related('cargo').order_by('pk')
    )
    asignaciones = {
        asignacion.item_origen_id: asignacion
        for asignacion in AsignacionMeta.objects.filter(
            funcionario=funcionario, periodo=periodo, item_origen__in=items,
        )
    }
    filas = []
    for item in items:
        asignacion = asignaciones.get(item.pk)
        fila = FilaMeta(item=item, asignacion=asignacion)
        if asignacion and asignacion.personalizada:
            fila.aplica = asignacion.activo
            fila.cantidad = asignacion.cantidad
            fila.ponderacion = asignacion.ponderacion
        else:
            fila.cantidad = fila.cantidad_cargo
            fila.ponderacion = fila.ponderacion_cargo
        filas.append(fila)
    return filas


def validar_filas(filas):
    """Errores de las metas ingresadas: ({item_id: mensaje}, [errores generales])."""
    errores, generales = {}, []
    for fila in filas:
        if not fila.aplica:
            continue
        if fila.cantidad <= 0:
            errores[fila.item.pk] = 'La cantidad debe ser mayor que cero.'
        elif fila.item.es_porcentual and fila.cantidad > 100:
            errores[fila.item.pk] = 'En una meta porcentual la cantidad es un porcentaje entre 0 y 100.'
        elif not (0 <= fila.ponderacion <= 100):
            errores[fila.item.pk] = 'La ponderación debe estar entre 0 % y 100 %.'
    if not any(fila.aplica for fila in filas):
        generales.append('El funcionario debe tener al menos una meta que aplique.')
    total = sum((fila.ponderacion for fila in filas if fila.aplica), Decimal('0'))
    if abs(total - Decimal('100')) > TOLERANCIA_SUMA:
        generales.append(
            f'Las ponderaciones de las metas que aplican deben sumar exactamente 100 % (suman {total} %).'
        )
    return errores, generales


def _valor_auditoria(asignacion):
    if asignacion is None:
        return None
    return {
        'cantidad': str(asignacion.cantidad),
        'ponderacion': str(asignacion.ponderacion),
        'activo': asignacion.activo,
        'personalizada': asignacion.personalizada,
    }


def guardar_metas_funcionario(funcionario, periodo, filas, usuario=None, ip=None):
    """Guarda las metas ajustadas del funcionario y devuelve cuántas cambiaron.

    Una fila igual a la del cargo deja de estar personalizada (vuelve a seguir al
    cargo); una distinta se guarda como propia del funcionario. Las filas ya se
    validaron en conjunto (suman 100 %), por eso se escriben con `update()`: la
    regla de "no superar 100 %" fila por fila fallaría a mitad de un intercambio
    de ponderaciones. Las restricciones CHECK de la base siguen protegiendo la
    cantidad y la ponderación. Cada cambio queda en la auditoría.
    """
    from sgr_app.models import AsignacionMeta, RegistroAuditoria

    if periodo.cerrado:
        raise ValidationError('El período está cerrado: sus metas no se pueden modificar.')
    catalogo = cargar_catalogo()
    cambios = 0
    ahora = timezone.now()
    with transaction.atomic():
        for fila in filas:
            anterior = _valor_auditoria(fila.asignacion)
            if fila.igual_al_cargo:
                if not fila.personalizada:
                    continue
                valores = {
                    'cantidad': fila.cantidad_cargo, 'ponderacion': fila.ponderacion_cargo,
                    'activo': True, 'personalizada': False,
                }
            else:
                valores = {
                    'cantidad': fila.cantidad if fila.cantidad > 0 else fila.cantidad_cargo,
                    'ponderacion': fila.ponderacion, 'activo': fila.aplica, 'personalizada': True,
                }
                if fila.personalizada and anterior == {
                    'cantidad': str(valores['cantidad']), 'ponderacion': str(valores['ponderacion']),
                    'activo': valores['activo'], 'personalizada': True,
                }:
                    continue
            if fila.asignacion is None:
                meta, _ = obtener_meta_del_catalogo(fila.item, catalogo, aplicar=True)
                nueva = AsignacionMeta.objects.bulk_create([AsignacionMeta(
                    funcionario=funcionario, periodo=periodo, meta=meta, item_origen=fila.item,
                    asignado_por=usuario, asignado_en=ahora, **valores,
                )])[0]
                # Algunas bases no devuelven el id al insertar en bloque.
                fila.asignacion = nueva if nueva.pk else AsignacionMeta.objects.get(
                    funcionario=funcionario, periodo=periodo, meta=meta,
                )
                evento = 'CREACION'
            else:
                AsignacionMeta.objects.filter(pk=fila.asignacion.pk).update(
                    asignado_por=usuario, actualizado_en=ahora, **valores,
                )
                fila.asignacion.refresh_from_db()
                evento = 'MODIFICACION'
            cambios += 1
            RegistroAuditoria.objects.create(
                usuario=usuario, funcionario=usuario, evento=evento,
                accion='AJUSTAR_META_FUNCIONARIO', entidad='AsignacionMeta',
                identificador=str(fila.asignacion.pk), identificador_registro=str(fila.asignacion.pk),
                valor_anterior=anterior,
                valor_nuevo={
                    **_valor_auditoria(fila.asignacion),
                    'funcionario_id': funcionario.pk, 'periodo_id': periodo.pk, 'item_id': fila.item.pk,
                },
                ip_origen=ip,
            )
    return cambios


def seguir_al_cargo(item):
    """Copia la meta del ítem del cargo a las asignaciones que no se ajustaron.

    Se ejecuta al guardar un `ItemMedicion` (señal), para que las asignaciones
    que siguen al cargo no queden con valores antiguos. Las personalizadas no se
    tocan. Si el ítem tiene valores que la base rechazaría, no se copia.
    """
    from sgr_app.models import AsignacionMeta

    cantidad, ponderacion = a_decimal(item.meta_cuantitativa), a_decimal(item.ponderador)
    if cantidad <= 0 or not (0 <= ponderacion <= 100):
        return 0
    return AsignacionMeta.objects.filter(item_origen_id=item.pk, personalizada=False).exclude(
        cantidad=cantidad, ponderacion=ponderacion, activo=item.activo,
    ).update(cantidad=cantidad, ponderacion=ponderacion, activo=item.activo, actualizado_en=timezone.now())
