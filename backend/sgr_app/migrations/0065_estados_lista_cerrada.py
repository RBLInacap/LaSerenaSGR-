"""Brecha 7: los estados también se validan en la base de datos (CHECK).

1. `AjusteIncentivo.estado` pasa a lista cerrada: PENDIENTE, APROBADO, RECHAZADO.
   Los estados heredados APLICADO, INCENTIVO y PENALIZACION se contaban como
   aprobados en todo el sistema, así que se convierten a APROBADO. Cada ajuste
   convertido deja un evento de auditoría (`UNIFICAR_ESTADO_AJUSTE`) con su
   estado anterior, y la migración es reversible a partir de esa auditoría.
2. Antes de crear las restricciones se revisa que no haya estados fuera de la
   lista. Si los hay, la migración se detiene con el detalle, en vez de fallar
   con un error de integridad poco claro. Ningún dato se modifica sin auditoría.
3. Se agrega un CHECK por cada columna de estado con lista cerrada.
"""

from django.db import migrations, models

ACCION = 'UNIFICAR_ESTADO_AJUSTE'
ESTADOS_AJUSTE_HEREDADOS = ('APLICADO', 'INCENTIVO', 'PENALIZACION')

ESTADOS = {
    'AjusteIncentivo': ['PENDIENTE', 'APROBADO', 'RECHAZADO'],
    'CompromisoAgenda': ['INGRESADO', 'PENDIENTE', 'EN_PROCESO', 'VENCIDO', 'REPROGRAMADO', 'REALIZADO'],
    'ConsultaInterna': ['ABIERTA', 'RESUELTA'],
    'Evidencia': ['PENDIENTE', 'APROBADA', 'RECHAZADA', 'CORRECCION'],
    'IncidenteSeguridad': ['ABIERTO', 'CONTENIDO', 'CERRADO'],
    'InscripcionRegalo': ['INSCRITO', 'ENTREGADO', 'ANULADO'],
    'OrganizacionComunitaria': ['VIGENTE', 'INACTIVA', 'CERRADA'],
}


def _gestor(modelo):
    # Compromisos y evidencias tienen gestores que ocultan anulados o reemplazados.
    return getattr(modelo, '_base_manager')


def unificar_estados_ajuste(apps, schema_editor):
    Ajuste = apps.get_model('sgr_app', 'AjusteIncentivo')
    Auditoria = apps.get_model('sgr_app', 'RegistroAuditoria')
    for ajuste_id, estado in (
        Ajuste.objects.filter(estado__in=ESTADOS_AJUSTE_HEREDADOS).values_list('pk', 'estado').iterator()
    ):
        Auditoria.objects.create(
            evento='MODIFICACION',
            accion=ACCION,
            entidad='AjusteIncentivo',
            identificador=str(ajuste_id),
            identificador_registro=str(ajuste_id),
            valor_anterior={'estado': estado},
            valor_nuevo={'estado': 'APROBADO'},
        )
        Ajuste.objects.filter(pk=ajuste_id).update(estado='APROBADO')


def restaurar_estados_ajuste(apps, schema_editor):
    Ajuste = apps.get_model('sgr_app', 'AjusteIncentivo')
    Auditoria = apps.get_model('sgr_app', 'RegistroAuditoria')
    for identificador, anterior in (
        Auditoria.objects.filter(accion=ACCION).order_by('pk').values_list('identificador', 'valor_anterior')
    ):
        Ajuste.objects.filter(pk=int(identificador), estado='APROBADO').update(estado=anterior['estado'])


def verificar_estados(apps, schema_editor):
    problemas = []
    for nombre, validos in ESTADOS.items():
        modelo = apps.get_model('sgr_app', nombre)
        invalidos = (
            _gestor(modelo).exclude(estado__in=validos)
            .values_list('estado', flat=True).distinct()
        )
        invalidos = sorted(repr(valor) for valor in invalidos)
        if invalidos:
            problemas.append(f'{nombre}: {", ".join(invalidos)} (válidos: {", ".join(validos)})')
    if problemas:
        raise RuntimeError(
            'No se pueden crear las restricciones CHECK de estado: hay registros con estados '
            'fuera de la lista. Corrígelos (con auditoría) y vuelve a migrar.\n  '
            + '\n  '.join(problemas)
        )


class Migration(migrations.Migration):

    dependencies = [
        ('sgr_app', '0064_indices_compuestos'),
    ]

    operations = [
        migrations.RunPython(unificar_estados_ajuste, restaurar_estados_ajuste),
        migrations.RunPython(verificar_estados, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='ajusteincentivo',
            name='estado',
            field=models.CharField(choices=[('PENDIENTE', 'Pendiente'), ('APROBADO', 'Aprobado'), ('RECHAZADO', 'Rechazado')], default='PENDIENTE', max_length=20),
        ),
        *[
            migrations.AddConstraint(
                model_name=nombre.lower(),
                constraint=models.CheckConstraint(
                    condition=models.Q(estado__in=validos),
                    name=f'{nombre.lower()}_estado_valido',
                ),
            )
            for nombre, validos in ESTADOS.items()
        ],
    ]
