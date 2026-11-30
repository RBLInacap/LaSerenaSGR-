"""Cargos de la directiva de una organización comunitaria (Ley 19.418).

Presidente, vicepresidente, secretario y tesorero los ocupa una sola persona a
la vez en cada organización; director puede tener varias. Si un cargo ya
existe, no se modifica.
"""

from django.db import migrations

CARGOS = (
    ('Presidente', 1, True),
    ('Vicepresidente', 2, True),
    ('Secretario', 3, True),
    ('Tesorero', 4, True),
    ('Director', 5, False),
)


def crear_cargos(apps, schema_editor):
    CargoDirectivo = apps.get_model('sgr_app', 'CargoDirectivo')
    for nombre, orden, unico in CARGOS:
        CargoDirectivo.objects.get_or_create(
            nombre=nombre, defaults={'orden': orden, 'unico_por_organizacion': unico},
        )


class Migration(migrations.Migration):

    dependencies = [
        ('sgr_app', '0071_juntas_vecinos_membresia_dirigencia'),
    ]

    operations = [
        migrations.RunPython(crear_cargos, migrations.RunPython.noop),
    ]
