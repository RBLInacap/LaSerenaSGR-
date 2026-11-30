"""Brecha 3: los permisos de cada rol pasan de una lista JSON a tablas propias.

- `Permiso`: catálogo de permisos (código único). Se carga con los permisos que
  el sistema ya define.
- `RolPermiso`: una fila por par (rol, permiso), única. Quitar un permiso no
  borra la fila: la marca como no vigente con su fecha.

Traslado sin pérdida de datos: cada código de la lista JSON de cada rol pasa a
una fila. Si una lista tenía un código que no existe en el catálogo, se conserva
como permiso no vigente ("heredado"), que no concede acceso, igual que antes.
Después se elimina la columna JSON, porque su contenido ya está en las filas.
La migración es reversible: al revertirla, la lista JSON se reconstruye desde
las filas vigentes.
"""

import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models

PERMISOS = (
    ('ACCESO_ADMINISTRADOR', 'Acceso de administrador'),
    ('GESTIONAR_COORDINACION', 'Gestionar coordinación'),
    ('GESTIONAR_DELEGACION', 'Gestionar delegación'),
    ('CREAR_META', 'Crear metas'),
    ('APROBAR_EVIDENCIA', 'Aprobar evidencias'),
    ('REGISTRAR_ACTIVIDAD', 'Registrar actividades'),
    ('VER_DASHBOARD', 'Ver paneles'),
)


def lista_json_a_filas(apps, schema_editor):
    Permiso = apps.get_model('sgr_app', 'Permiso')
    RolPermiso = apps.get_model('sgr_app', 'RolPermiso')
    Rol = apps.get_model('sgr_app', 'Rol')

    for codigo, descripcion in PERMISOS:
        Permiso.objects.get_or_create(codigo=codigo, defaults={'descripcion': descripcion})

    for rol in Rol.objects.all().iterator():
        codigos = rol.permisos if isinstance(rol.permisos, list) else []
        for codigo in sorted({str(c).strip().upper() for c in codigos if str(c).strip()}):
            permiso, _ = Permiso.objects.get_or_create(
                codigo=codigo[:40],
                defaults={
                    'descripcion': f'Permiso heredado sin definición ({codigo})'[:150],
                    'activo': False,
                },
            )
            RolPermiso.objects.get_or_create(rol=rol, permiso=permiso)


def filas_a_lista_json(apps, schema_editor):
    RolPermiso = apps.get_model('sgr_app', 'RolPermiso')
    Rol = apps.get_model('sgr_app', 'Rol')
    for rol in Rol.objects.all().iterator():
        rol.permisos = sorted(
            RolPermiso.objects.filter(rol=rol, vigente=True)
            .values_list('permiso__codigo', flat=True)
        )
        rol.save(update_fields=['permisos'])


class Migration(migrations.Migration):

    dependencies = [
        ('sgr_app', '0065_estados_lista_cerrada'),
    ]

    operations = [
        migrations.CreateModel(
            name='Permiso',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('codigo', models.CharField(max_length=40, unique=True, verbose_name='Código')),
                ('descripcion', models.CharField(max_length=150, verbose_name='Descripción')),
                ('activo', models.BooleanField(default=True, verbose_name='Vigente')),
            ],
            options={
                'verbose_name': 'Permiso',
                'verbose_name_plural': 'Permisos',
                'ordering': ['codigo'],
            },
        ),
        migrations.CreateModel(
            name='RolPermiso',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('vigente', models.BooleanField(default=True)),
                ('asignado_en', models.DateTimeField(default=django.utils.timezone.now)),
                ('revocado_en', models.DateTimeField(blank=True, null=True)),
                ('permiso', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='asignaciones_rol', to='sgr_app.permiso')),
                ('rol', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='asignaciones_permiso', to='sgr_app.rol')),
            ],
            options={
                'verbose_name': 'Permiso de rol',
                'verbose_name_plural': 'Permisos de roles',
                'constraints': [models.UniqueConstraint(fields=('rol', 'permiso'), name='uniq_rol_permiso')],
            },
        ),
        migrations.RunPython(lista_json_a_filas, filas_a_lista_json),
        migrations.RemoveField(
            model_name='rol',
            name='permisos',
        ),
    ]
