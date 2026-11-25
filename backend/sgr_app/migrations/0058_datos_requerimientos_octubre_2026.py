"""
Datos del «Nuevo Requerimientos Octubre 2026».

- Los períodos abiertos con el tope anterior (150 %) pasan a 120 %. Los cerrados
  no se tocan: conservan su configuración congelada.
- Los conceptos de felicitación exigen respaldo formal y los informa el delegado.
- La coordinación con direcciones municipales es una gestión previa: no suma.

La reversa deja los valores anteriores.
"""
from django.db import migrations

TIPOS_SIN_PUNTAJE = ('Coordinación de soluciones con direcciones municipales',)


def aplicar(apps, schema_editor):
    PeriodoMedicion = apps.get_model('sgr_app', 'PeriodoMedicion')
    ConceptoAjuste = apps.get_model('sgr_app', 'ConceptoAjuste')
    TipoActividad = apps.get_model('sgr_app', 'TipoActividad')

    PeriodoMedicion.objects.filter(cerrado=False, tope_cumplimiento=150.0).update(tope_cumplimiento=120.0)
    ConceptoAjuste.objects.filter(nombre__icontains='felicitaci').update(
        requiere_respaldo=True, informa_delegado=True,
    )
    TipoActividad.objects.filter(nombre__in=TIPOS_SIN_PUNTAJE).update(suma_puntaje=False)


def revertir(apps, schema_editor):
    PeriodoMedicion = apps.get_model('sgr_app', 'PeriodoMedicion')
    ConceptoAjuste = apps.get_model('sgr_app', 'ConceptoAjuste')
    TipoActividad = apps.get_model('sgr_app', 'TipoActividad')

    PeriodoMedicion.objects.filter(cerrado=False, tope_cumplimiento=120.0).update(tope_cumplimiento=150.0)
    ConceptoAjuste.objects.filter(nombre__icontains='felicitaci').update(
        requiere_respaldo=False, informa_delegado=False,
    )
    TipoActividad.objects.filter(nombre__in=TIPOS_SIN_PUNTAJE).update(suma_puntaje=True)


class Migration(migrations.Migration):

    dependencies = [
        ('sgr_app', '0057_requerimientos_octubre_2026'),
    ]

    operations = [
        migrations.RunPython(aplicar, revertir),
    ]
