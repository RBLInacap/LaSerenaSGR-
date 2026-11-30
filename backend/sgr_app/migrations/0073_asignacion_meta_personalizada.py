"""Brecha 1: distingue las metas ajustadas para un funcionario de las que siguen al cargo.

Las asignaciones que copió la migración 0070 quedan como "siguen al cargo"
(personalizada = False), así que el cálculo del cumplimiento no cambia hasta que
alguien ajuste la meta de una persona en Mantenedores > Metas por funcionario.
"""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('sgr_app', '0072_cargos_directivos_iniciales'),
    ]

    operations = [
        migrations.AddField(
            model_name='asignacionmeta',
            name='personalizada',
            field=models.BooleanField(default=False, verbose_name='Ajustada para el funcionario'),
        ),
    ]
