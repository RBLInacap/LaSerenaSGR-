"""
Datos del descriptor de funciones de las delegaciones (2026).

- Las organizaciones ya importadas reciben un tipo probable según su nombre
  (todas quedaron como junta de vecinos al agregar el campo).
- «Planificación y control» ve el informe de su equipo y «Territorial OO.CC.»
  gestiona el registro de organizaciones.

La reversa deja los valores por defecto.
"""
from django.db import migrations

# Copia de OrganizacionComunitaria.inferir_tipo: una migración no debe depender
# del código actual del modelo.
REGLAS_TIPO = (
    (('JUNTA DE VECINOS', 'JUNTA VECINAL', 'JJVV', 'J.V.'), 'JUNTA_VECINOS'),
    (('ADULTO MAYOR', 'ADULTOS MAYORES', 'TERCERA EDAD'), 'ADULTO_MAYOR'),
    (('DEPORTIV', 'FUTBOL', 'FÚTBOL'), 'DEPORTIVA'),
    (('CENTRO DE MADRES', 'CEMA'), 'CENTRO_MADRES'),
    (('CULTURAL', 'FOLCL', 'FOLKL'), 'CENTRO_CULTURAL'),
    (('JUVENIL', 'JOVENES', 'JÓVENES'), 'AGRUPACION_JUVENIL'),
    (('COMITE', 'COMITÉ'), 'COMITE'),
)


def _tipo(nombre):
    texto = (nombre or '').upper()
    for claves, tipo in REGLAS_TIPO:
        if any(clave in texto for clave in claves):
            return tipo
    return 'JUNTA_VECINOS'


def aplicar(apps, schema_editor):
    OrganizacionComunitaria = apps.get_model('sgr_app', 'OrganizacionComunitaria')
    Cargo = apps.get_model('sgr_app', 'Cargo')
    for organizacion in OrganizacionComunitaria.objects.only('pk', 'nombre'):
        tipo = _tipo(organizacion.nombre)
        if tipo != 'JUNTA_VECINOS':
            OrganizacionComunitaria.objects.filter(pk=organizacion.pk).update(tipo=tipo)
    Cargo.objects.filter(nombre__iexact='Planificación y control').update(ve_equipo=True)
    Cargo.objects.filter(nombre__iexact='Territorial OO.CC.').update(gestiona_organizaciones=True)


def revertir(apps, schema_editor):
    OrganizacionComunitaria = apps.get_model('sgr_app', 'OrganizacionComunitaria')
    Cargo = apps.get_model('sgr_app', 'Cargo')
    OrganizacionComunitaria.objects.update(tipo='JUNTA_VECINOS')
    Cargo.objects.update(ve_equipo=False, gestiona_organizaciones=False)


class Migration(migrations.Migration):

    dependencies = [
        ('sgr_app', '0060_descriptor_funciones'),
    ]

    operations = [
        migrations.RunPython(aplicar, revertir),
    ]
