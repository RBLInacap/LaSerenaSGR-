"""Traslada las metas actuales (por cargo) al catálogo y a asignaciones por funcionario.

Por cada ítem de medición (`ItemMedicion`):
1. Crea, si no existe, la meta del catálogo con su nombre, forma de cálculo y unidad.
2. La asigna a cada funcionario del cargo con la misma cantidad y ponderación,
   guardando en `item_origen` el ítem del que salió.

Incluye los períodos cerrados para conservar el historial: lo que cada
funcionario tenía comprometido queda registrado como su asignación. Los ítems
inactivos generan asignaciones inactivas. Se usa el cargo actual de cada
funcionario. No modifica ni borra ningún ítem, y
la reversión no elimina datos (por normativa nada se borra).
"""

import re
from decimal import Decimal, ROUND_HALF_UP

from django.db import migrations

DOS_DECIMALES = Decimal('0.01')


def _decimal(valor):
    return Decimal(str(valor or 0)).quantize(DOS_DECIMALES, rounding=ROUND_HALF_UP)


def _clave(nombre, modo_calculo, unidad_medida):
    return (' '.join((nombre or '').split()).lower(), modo_calculo, (unidad_medida or '').strip().lower())


def copiar_items_a_asignaciones(apps, schema_editor):
    ItemMedicion = apps.get_model('sgr_app', 'ItemMedicion')
    CatalogoMeta = apps.get_model('sgr_app', 'CatalogoMeta')
    AsignacionMeta = apps.get_model('sgr_app', 'AsignacionMeta')
    Usuario = apps.get_model('sgr_app', 'Usuario')

    catalogo = {_clave(m.nombre, m.modo_calculo, m.unidad_medida): m for m in CatalogoMeta.objects.all()}
    numeros = [
        int(coincidencia.group(1))
        for codigo in CatalogoMeta.objects.values_list('codigo', flat=True)
        if (coincidencia := re.fullmatch(r'M-(\d+)', codigo or ''))
    ]
    siguiente = max(numeros, default=0) + 1

    items = ItemMedicion.objects.select_related('cargo').order_by('periodo_id', 'cargo_id', 'nombre_item', 'pk')
    for item in items:
        cantidad = _decimal(item.meta_cuantitativa)
        ponderacion = _decimal(item.ponderador)
        # Valores que la base de datos rechazaría (datos heredados fuera de rango).
        if cantidad <= 0 or not (0 <= ponderacion <= 100):
            continue

        clave = _clave(item.nombre_item, item.modo_calculo, item.unidad_medida)
        meta = catalogo.get(clave)
        if meta is None:
            meta = CatalogoMeta.objects.create(
                codigo=f'M-{siguiente:04d}',
                nombre=' '.join(item.nombre_item.split())[:150],
                descripcion=item.descripcion or '',
                unidad_medida='%' if item.modo_calculo in ('PCT_REALIZADOS', 'PCT_PENDIENTES') else (item.unidad_medida or 'Actividades'),
                modo_calculo=item.modo_calculo,
                area_id=item.cargo.area_id if item.cargo_id else None,
            )
            siguiente += 1
            catalogo[clave] = meta

        funcionarios = Usuario.objects.filter(cargo_id=item.cargo_id).values_list('pk', flat=True)
        existentes = set(
            AsignacionMeta.objects.filter(periodo_id=item.periodo_id, meta=meta).values_list('funcionario_id', flat=True)
        )
        AsignacionMeta.objects.bulk_create([
            AsignacionMeta(
                funcionario_id=funcionario_id,
                periodo_id=item.periodo_id,
                meta=meta,
                cantidad=cantidad,
                ponderacion=ponderacion,
                item_origen=item,
                activo=item.activo,
            )
            for funcionario_id in funcionarios
            if funcionario_id not in existentes
        ])


class Migration(migrations.Migration):

    dependencies = [
        ('sgr_app', '0069_catalogo_asignacion_meta'),
    ]

    operations = [
        migrations.RunPython(copiar_items_a_asignaciones, migrations.RunPython.noop),
    ]
