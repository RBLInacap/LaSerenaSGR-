"""Membresía y dirigencia en juntas de vecinos y demás organizaciones comunitarias.

Crea `Persona`, `MembresiaOrganizacion` (quién es socio de qué organización),
`CargoDirectivo` (presidente, secretario, tesorero, etc.) y
`DirigenciaOrganizacion` (qué socio ocupa qué cargo y entre qué fechas). No
modifica `OrganizacionComunitaria`.
"""

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('sgr_app', '0070_copiar_items_a_asignaciones_meta'),
    ]

    operations = [
        migrations.CreateModel(
            name='CargoDirectivo',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('nombre', models.CharField(max_length=50, unique=True)),
                ('orden', models.PositiveSmallIntegerField(default=0)),
                ('unico_por_organizacion', models.BooleanField(default=True, help_text='Desmarcar para cargos que pueden ocupar varias personas a la vez (p. ej., director).', verbose_name='Una sola persona por organización')),
                ('activo', models.BooleanField(default=True)),
            ],
            options={
                'verbose_name': 'Cargo directivo',
                'verbose_name_plural': 'Cargos directivos',
                'ordering': ['orden', 'nombre'],
            },
        ),
        migrations.CreateModel(
            name='Persona',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('rut', models.CharField(max_length=12, unique=True, verbose_name='RUT')),
                ('nombre', models.CharField(max_length=150, verbose_name='Nombre completo')),
                ('telefono', models.CharField(blank=True, default='', max_length=16, verbose_name='Teléfono')),
                ('email', models.EmailField(blank=True, default='', max_length=254, verbose_name='Correo electrónico')),
                ('direccion', models.CharField(blank=True, default='', max_length=255, verbose_name='Dirección')),
                ('creado_en', models.DateTimeField(auto_now_add=True)),
            ],
            options={
                'verbose_name': 'Persona',
                'verbose_name_plural': 'Personas',
                'ordering': ['nombre'],
            },
        ),
        migrations.CreateModel(
            name='MembresiaOrganizacion',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('fecha_ingreso', models.DateField(default=django.utils.timezone.localdate, verbose_name='Fecha de ingreso')),
                ('fecha_salida', models.DateField(blank=True, null=True, verbose_name='Fecha de salida')),
                ('estado', models.CharField(choices=[('ACTIVO', 'Activo'), ('RETIRADO', 'Retirado')], default='ACTIVO', max_length=10)),
                ('clave_vigente', models.CharField(blank=True, editable=False, max_length=40, null=True, unique=True)),
                ('registrado_en', models.DateTimeField(auto_now_add=True)),
                ('organizacion', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='membresias', to='sgr_app.organizacioncomunitaria', verbose_name='Organización')),
                ('persona', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='membresias', to='sgr_app.persona', verbose_name='Persona')),
                ('registrado_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='membresias_registradas', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'Membresía en organización',
                'verbose_name_plural': 'Membresías en organizaciones',
                'ordering': ['organizacion', 'persona'],
                'constraints': [models.UniqueConstraint(fields=('persona', 'organizacion', 'fecha_ingreso'), name='uniq_membresia_persona_org_ingreso'), models.CheckConstraint(condition=models.Q(('fecha_salida__isnull', True), ('fecha_salida__gte', models.F('fecha_ingreso')), _connector='OR'), name='membresia_fechas_validas'), models.CheckConstraint(condition=models.Q(('estado__in', ['ACTIVO', 'RETIRADO'])), name='membresia_estado_valido')],
            },
        ),
        migrations.CreateModel(
            name='DirigenciaOrganizacion',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('fecha_inicio', models.DateField(verbose_name='Inicio del período')),
                ('fecha_termino', models.DateField(verbose_name='Término del período')),
                ('estado', models.CharField(choices=[('VIGENTE', 'Vigente'), ('TERMINADA', 'Terminada')], default='VIGENTE', max_length=10)),
                ('motivo_termino', models.TextField(blank=True, default='')),
                ('clave_cargo_vigente', models.CharField(blank=True, editable=False, max_length=40, null=True, unique=True)),
                ('clave_socio_vigente', models.CharField(blank=True, editable=False, max_length=40, null=True, unique=True)),
                ('registrado_en', models.DateTimeField(auto_now_add=True)),
                ('cargo_directivo', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='dirigencias', to='sgr_app.cargodirectivo', verbose_name='Cargo directivo')),
                ('membresia', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='dirigencias', to='sgr_app.membresiaorganizacion', verbose_name='Socio')),
                ('registrado_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='dirigencias_registradas', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'Dirigencia de organización',
                'verbose_name_plural': 'Dirigencias de organizaciones',
                'ordering': ['-fecha_inicio', 'cargo_directivo'],
                'indexes': [models.Index(fields=['estado', 'fecha_termino'], name='dirigencia_estado_termino_idx')],
                'constraints': [models.CheckConstraint(condition=models.Q(('fecha_termino__gt', models.F('fecha_inicio'))), name='dirigencia_fechas_validas'), models.CheckConstraint(condition=models.Q(('estado__in', ['VIGENTE', 'TERMINADA'])), name='dirigencia_estado_valido')],
            },
        ),
    ]
