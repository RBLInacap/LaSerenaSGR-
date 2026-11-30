"""Brecha 4: índices compuestos para las búsquedas más frecuentes.

- Actividades por funcionario y fecha (ficha personal, cálculo del cumplimiento).
- Actividades por delegación y fecha (informes y paneles territoriales).
- Evidencias por estado y fecha de carga (bandeja de validación).
- Compromisos por estado y fecha comprometida (tablero, vencidos, alertas).
- Compromisos por responsable y estado (tubo de trabajo de cada funcionario).

Solo agrega índices: no modifica datos.
"""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('sgr_app', '0063_brechas_matriz_excel'),
    ]

    operations = [
        migrations.AddIndex(
            model_name='actividad',
            index=models.Index(fields=['funcionario', 'fecha_actividad'], name='act_funcionario_fecha_idx'),
        ),
        migrations.AddIndex(
            model_name='actividad',
            index=models.Index(fields=['delegacion', 'fecha_actividad'], name='act_delegacion_fecha_idx'),
        ),
        migrations.AddIndex(
            model_name='evidencia',
            index=models.Index(fields=['estado', 'fecha_subida'], name='evid_estado_fecha_idx'),
        ),
        migrations.AddIndex(
            model_name='compromisoagenda',
            index=models.Index(fields=['estado', 'fecha_comprometida'], name='comp_estado_fecha_idx'),
        ),
        migrations.AddIndex(
            model_name='compromisoagenda',
            index=models.Index(fields=['responsable', 'estado'], name='comp_responsable_estado_idx'),
        ),
    ]
