"""Brecha 6: los compromisos se vinculan con Territorio, AreaApoyo y Solicitante.

Se agregan tres claves foráneas (PROTECT, opcionales). Los textos `territorio`,
`area_apoyo` y `solicitante` no se tocan: quedan como histórico, con el nombre
que tenía el catálogo al registrar el compromiso.

Vinculación de los compromisos existentes (no modifica ningún texto):
- Territorio: mismo nombre (sin distinguir mayúsculas), primero en la delegación
  del compromiso o comunal; si no, solo cuando el nombre no es ambiguo.
- Área de apoyo: mismo nombre (es único en el catálogo).
- Solicitante: el de la actividad de origen del compromiso. No se adivina por
  nombre, para no vincular a una persona equivocada.
Lo que no coincide queda sin vínculo y conserva su texto.
"""

import django.db.models.deletion
from django.db import migrations, models
from django.db.models import F, Q


def vincular(apps, schema_editor):
    Compromiso = apps.get_model('sgr_app', 'CompromisoAgenda')
    Territorio = apps.get_model('sgr_app', 'Territorio')
    AreaApoyo = apps.get_model('sgr_app', 'AreaApoyo')

    areas = {nombre.lower(): pk for pk, nombre in AreaApoyo.objects.values_list('pk', 'nombre')}
    territorios_cache = {}

    def territorio_para(nombre, delegacion_id):
        clave = (nombre.lower(), delegacion_id)
        if clave not in territorios_cache:
            coincidencias = Territorio.objects.filter(nombre__iexact=nombre)
            propio = (
                coincidencias.filter(Q(delegacion_id=delegacion_id) | Q(delegacion__isnull=True))
                .order_by(F('delegacion_id').asc(nulls_last=True), 'pk')
                .values_list('pk', flat=True).first()
            )
            if not propio:
                otros = list(coincidencias.values_list('pk', flat=True)[:2])
                propio = otros[0] if len(otros) == 1 else None
            territorios_cache[clave] = propio
        return territorios_cache[clave]

    filas = Compromiso._base_manager.values_list(
        'pk', 'territorio', 'area_apoyo', 'delegacion_id', 'actividad__solicitante_id',
    )
    for pk, territorio, area_apoyo, delegacion_id, solicitante_id in filas.iterator():
        cambios = {}
        if (territorio or '').strip():
            territorio_id = territorio_para(territorio.strip(), delegacion_id)
            if territorio_id:
                cambios['territorio_catalogo_id'] = territorio_id
        area_id = areas.get((area_apoyo or '').strip().lower())
        if area_id:
            cambios['area_apoyo_catalogo_id'] = area_id
        if solicitante_id:
            cambios['solicitante_registrado_id'] = solicitante_id
        if cambios:
            Compromiso._base_manager.filter(pk=pk).update(**cambios)


class Migration(migrations.Migration):

    dependencies = [
        ('sgr_app', '0066_permisos_relacionales'),
    ]

    operations = [
        migrations.AddField(
            model_name='compromisoagenda',
            name='territorio_catalogo',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='compromisos', to='sgr_app.territorio', verbose_name='Territorio (catálogo)'),
        ),
        migrations.AddField(
            model_name='compromisoagenda',
            name='area_apoyo_catalogo',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='compromisos', to='sgr_app.areaapoyo', verbose_name='Área de apoyo (catálogo)'),
        ),
        migrations.AddField(
            model_name='compromisoagenda',
            name='solicitante_registrado',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='compromisos', to='sgr_app.solicitante', verbose_name='Solicitante (registro)'),
        ),
        migrations.RunPython(vincular, migrations.RunPython.noop),
    ]
