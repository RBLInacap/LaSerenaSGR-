"""Brecha 5, fase 3: se eliminan las columnas heredadas que solo duplicaban a la vigente.

| Tabla              | Heredada (se elimina)          | Vigente (se conserva)                    |
|--------------------|--------------------------------|------------------------------------------|
| actividad          | solicitud_problema             | actividad_solicitud                      |
| actividad          | accion                         | accion_ejecutada                         |
| compromisoagenda   | fecha_compromiso               | fecha_comprometida                       |
| compromisoagenda   | observaciones                  | observacion                              |
| periodomedicion    | umbral_verde, umbral_ambar     | umbral_semaforo_verde, umbral_semaforo_ambar |
| evidencia          | fecha_evidencia                | fecha_subida (su día local)              |

Se conservan, porque guardan datos propios: `Actividad.item` (cargas antiguas sin
`item_medicion`), `Evidencia.archivo` (cargas antiguas y documentos PDF) y las
columnas heredadas de la auditoría (registros inmutables).

Sin pérdida de datos. Antes de eliminar cada columna, fila por fila:
1. Si la vigente está vacía y la heredada no, la vigente se completa con la
   heredada (la misma regla que aplicaba la sincronización al guardar).
2. Si la heredada tiene un valor distinto de la vigente, ese valor queda en la
   auditoría (`ELIMINAR_COLUMNA_HEREDADA`) con el valor vigente, como hacía el
   comando de la fase 2.
La migración es reversible: al revertirla, las columnas vuelven con el valor de
la vigente.
"""

from django.db import migrations
from django.db.models import F, Q
from django.utils import timezone

ACCION = 'ELIMINAR_COLUMNA_HEREDADA'
LARGO_ACTIVIDAD_SOLICITUD = 255


def _vacio(valor):
    return valor is None or (isinstance(valor, str) and not valor.strip())


def _texto(valor):
    return '' if valor is None else str(valor)


def _auditar(Auditoria, entidad, pk, anterior, vigente):
    Auditoria.objects.create(
        evento='MODIFICACION',
        accion=ACCION,
        entidad=entidad,
        identificador=str(pk),
        identificador_registro=str(pk),
        valor_anterior={campo: _texto(valor) for campo, valor in anterior.items()},
        valor_nuevo={campo: _texto(valor) for campo, valor in vigente.items()},
    )


def _unificar_filas(Modelo, Auditoria, filas, pares, entidad):
    """`pares`: (vigente, heredada, ¿completar la vigente vacía?, largo máximo)."""
    for fila in filas:
        completar, anteriores, vigentes = {}, {}, {}
        for vigente, heredada, rellenar, largo in pares:
            valor_vigente, valor_heredada = fila[vigente], fila[heredada]
            if _vacio(valor_heredada) or valor_heredada == valor_vigente:
                continue
            if rellenar and _vacio(valor_vigente):
                nuevo = valor_heredada[:largo] if largo else valor_heredada
                completar[vigente] = nuevo
                if nuevo != valor_heredada:  # no cabía entero: el texto completo queda en la auditoría
                    anteriores[heredada], vigentes[vigente] = valor_heredada, nuevo
                continue
            anteriores[heredada], vigentes[vigente] = valor_heredada, valor_vigente
        if completar:
            Modelo._base_manager.filter(pk=fila['pk']).update(**completar)
        if anteriores:
            _auditar(Auditoria, entidad, fila['pk'], anteriores, vigentes)


def conservar_y_unificar(apps, schema_editor):
    Auditoria = apps.get_model('sgr_app', 'RegistroAuditoria')

    Actividad = apps.get_model('sgr_app', 'Actividad')
    _unificar_filas(
        Actividad, Auditoria,
        Actividad._base_manager.filter(
            ~Q(actividad_solicitud=F('solicitud_problema')) | ~Q(accion_ejecutada=F('accion'))
        ).values('pk', 'actividad_solicitud', 'solicitud_problema', 'accion_ejecutada', 'accion').iterator(),
        (
            ('actividad_solicitud', 'solicitud_problema', True, LARGO_ACTIVIDAD_SOLICITUD),
            ('accion_ejecutada', 'accion', True, None),
        ),
        'Actividad',
    )

    Compromiso = apps.get_model('sgr_app', 'CompromisoAgenda')
    _unificar_filas(
        Compromiso, Auditoria,
        Compromiso._base_manager.filter(
            ~Q(fecha_comprometida=F('fecha_compromiso'))
            | Q(observacion__isnull=True, observaciones__isnull=False)
            | ~Q(observacion=F('observaciones'))
        ).values('pk', 'fecha_comprometida', 'fecha_compromiso', 'observacion', 'observaciones').iterator(),
        (
            ('fecha_comprometida', 'fecha_compromiso', False, None),
            ('observacion', 'observaciones', True, None),
        ),
        'CompromisoAgenda',
    )

    Periodo = apps.get_model('sgr_app', 'PeriodoMedicion')
    _unificar_filas(
        Periodo, Auditoria,
        Periodo._base_manager.filter(
            ~Q(umbral_semaforo_verde=F('umbral_verde')) | ~Q(umbral_semaforo_ambar=F('umbral_ambar'))
        ).values('pk', 'umbral_semaforo_verde', 'umbral_verde', 'umbral_semaforo_ambar', 'umbral_ambar').iterator(),
        (
            ('umbral_semaforo_verde', 'umbral_verde', False, None),
            ('umbral_semaforo_ambar', 'umbral_ambar', False, None),
        ),
        'PeriodoMedicion',
    )

    Evidencia = apps.get_model('sgr_app', 'Evidencia')
    for pk, fecha_evidencia, fecha_subida in (
        Evidencia._base_manager.values_list('pk', 'fecha_evidencia', 'fecha_subida').iterator()
    ):
        dia_subida = timezone.localdate(fecha_subida) if fecha_subida else None
        if fecha_evidencia and dia_subida and fecha_evidencia != dia_subida:
            _auditar(
                Auditoria, 'Evidencia', pk,
                {'fecha_evidencia': fecha_evidencia}, {'fecha_subida': fecha_subida},
            )


def restaurar_copias(apps, schema_editor):
    Actividad = apps.get_model('sgr_app', 'Actividad')
    Actividad._base_manager.update(solicitud_problema=F('actividad_solicitud'), accion=F('accion_ejecutada'))
    Compromiso = apps.get_model('sgr_app', 'CompromisoAgenda')
    Compromiso._base_manager.update(fecha_compromiso=F('fecha_comprometida'), observaciones=F('observacion'))
    Periodo = apps.get_model('sgr_app', 'PeriodoMedicion')
    Periodo._base_manager.update(umbral_verde=F('umbral_semaforo_verde'), umbral_ambar=F('umbral_semaforo_ambar'))
    Evidencia = apps.get_model('sgr_app', 'Evidencia')
    for pk, fecha_subida in Evidencia._base_manager.values_list('pk', 'fecha_subida').iterator():
        if fecha_subida:
            Evidencia._base_manager.filter(pk=pk).update(fecha_evidencia=timezone.localdate(fecha_subida))


class Migration(migrations.Migration):

    dependencies = [
        ('sgr_app', '0067_compromiso_claves_catalogo'),
    ]

    operations = [
        migrations.RunPython(conservar_y_unificar, restaurar_copias),
        migrations.RemoveField(model_name='actividad', name='solicitud_problema'),
        migrations.RemoveField(model_name='actividad', name='accion'),
        migrations.RemoveField(model_name='compromisoagenda', name='fecha_compromiso'),
        migrations.RemoveField(model_name='compromisoagenda', name='observaciones'),
        migrations.RemoveField(model_name='periodomedicion', name='umbral_verde'),
        migrations.RemoveField(model_name='periodomedicion', name='umbral_ambar'),
        migrations.RemoveField(model_name='evidencia', name='fecha_evidencia'),
    ]
