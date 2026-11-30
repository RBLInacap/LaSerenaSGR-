"""Separa el catálogo de metas de su asignación por funcionario y trimestre.

Crea `CatalogoMeta` (qué se mide) y `AsignacionMeta` (cuánto y con qué peso
lo mide cada funcionario en cada trimestre). Los datos actuales se trasladan en
la migración 0070. No modifica ni borra `ItemMedicion`.
"""

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('sgr_app', '0068_eliminar_columnas_heredadas'),
    ]

    operations = [
        migrations.CreateModel(
            name='CatalogoMeta',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('codigo', models.CharField(max_length=20, unique=True, verbose_name='Código')),
                ('nombre', models.CharField(max_length=150, verbose_name='Nombre de la meta')),
                ('descripcion', models.TextField(blank=True, default='', verbose_name='Descripción')),
                ('unidad_medida', models.CharField(default='Actividades', max_length=50, verbose_name='Unidad de medida')),
                ('modo_calculo', models.CharField(choices=[('ACTIVIDADES', 'Cantidad de actividades con evidencia aprobada'), ('COMPROMISOS', 'Cantidad de compromisos realizados con evidencia aprobada'), ('PCT_REALIZADOS', '% de compromisos del tubo realizados'), ('PCT_PENDIENTES', '% de compromisos pendientes en el tubo (menos es mejor)')], default='ACTIVIDADES', max_length=20, verbose_name='Forma de cálculo del avance')),
                ('activo', models.BooleanField(default=True)),
                ('creado_en', models.DateTimeField(auto_now_add=True)),
                ('area', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='catalogo_metas', to='sgr_app.area', verbose_name='Área')),
            ],
            options={
                'verbose_name': 'Meta del catálogo',
                'verbose_name_plural': 'Catálogo de metas',
                'ordering': ['codigo'],
            },
        ),
        migrations.CreateModel(
            name='AsignacionMeta',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('cantidad', models.DecimalField(decimal_places=2, max_digits=10, verbose_name='Cantidad comprometida')),
                ('ponderacion', models.DecimalField(decimal_places=2, max_digits=5, verbose_name='Ponderación (%)')),
                ('activo', models.BooleanField(default=True)),
                ('asignado_en', models.DateTimeField(default=django.utils.timezone.now, verbose_name='Asignado el')),
                ('actualizado_en', models.DateTimeField(auto_now=True)),
                ('asignado_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='asignaciones_meta_realizadas', to=settings.AUTH_USER_MODEL, verbose_name='Asignado por')),
                ('funcionario', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='asignaciones_meta', to=settings.AUTH_USER_MODEL, verbose_name='Funcionario')),
                ('item_origen', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='asignaciones', to='sgr_app.itemmedicion', verbose_name='Ítem del cargo de origen')),
                ('meta', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='asignaciones', to='sgr_app.catalogometa', verbose_name='Meta')),
                ('periodo', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='asignaciones_meta', to='sgr_app.periodomedicion', verbose_name='Trimestre')),
            ],
            options={
                'verbose_name': 'Asignación de meta',
                'verbose_name_plural': 'Asignaciones de metas',
                'ordering': ['periodo', 'funcionario', 'meta'],
                'indexes': [models.Index(fields=['periodo', 'funcionario'], name='asig_meta_periodo_func_idx')],
                'constraints': [models.UniqueConstraint(fields=('funcionario', 'periodo', 'meta'), name='uniq_asignacion_meta_funcionario'), models.CheckConstraint(condition=models.Q(('cantidad__gt', 0)), name='asignacion_meta_cantidad_positiva'), models.CheckConstraint(condition=models.Q(('ponderacion__gte', 0), ('ponderacion__lte', 100)), name='asignacion_meta_ponderacion_rango')],
            },
        ),
    ]
