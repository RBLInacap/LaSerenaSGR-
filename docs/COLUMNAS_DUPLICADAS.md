# Columnas duplicadas heredadas

Algunas tablas guardaban el mismo dato en dos columnas: la **vigente**, que usa la lógica actual, y una **heredada** de versiones anteriores. Este documento registra cuáles eran, cómo se unificaron y cuáles se conservan.

Por normativa ningún dato se pierde: antes de eliminar una columna, cualquier valor que no coincidía con la vigente quedó en la auditoría.

## Fase 3 (migración `0068`): columnas eliminadas

Estas columnas heredadas solo duplicaban a la vigente y se eliminaron de la base de datos.

| Tabla | Heredada (eliminada) | Vigente | Nombre heredado en el código |
|---|---|---|---|
| `sgr_app_actividad` | `solicitud_problema` | `actividad_solicitud` | alias de la vigente |
| `sgr_app_actividad` | `accion` | `accion_ejecutada` | alias de la vigente |
| `sgr_app_compromisoagenda` | `fecha_compromiso` | `fecha_comprometida` | alias de la vigente |
| `sgr_app_compromisoagenda` | `observaciones` | `observacion` | alias de la vigente |
| `sgr_app_periodomedicion` | `umbral_verde` / `umbral_ambar` | `umbral_semaforo_verde` / `_ambar` | alias de solo lectura |
| `sgr_app_evidencia` | `fecha_evidencia` | `fecha_subida` (su día local) | alias de solo lectura |

**Alias.** El nombre heredado sigue disponible en los modelos (`alias_heredado` y `alias_solo_lectura` en `sgr_app/models.py`) para no romper el código, los comandos ni la API que lo usan:

- Al leer, devuelve la columna vigente.
- Al asignar, aplica la misma regla que la sincronización anterior: solo completa la vigente si está vacía. Antes, un valor escrito solo en la heredada se reemplazaba al guardar.
- Los umbrales y `fecha_evidencia` son de solo lectura, porque antes cualquier valor escrito en ellos también se reemplazaba.
- No sirven en consultas (`filter`, `order_by`, `values`, `update`): ahí se usa la columna vigente.

**API.** `CompromisoAgenda` sigue entregando `observaciones` (solo lectura) y acepta `fecha_compromiso` al crear o editar, y la guarda en `fecha_comprometida`. `PeriodoMedicion` sigue entregando `umbral_verde` y `umbral_ambar` como solo lectura.

**Qué hizo la migración, fila por fila** (`ELIMINAR_COLUMNA_HEREDADA` en la auditoría):

1. Si la vigente estaba vacía y la heredada no, completó la vigente. Si el texto no cabía en `actividad_solicitud` (255 caracteres), el texto completo quedó en la auditoría.
2. Si la heredada tenía un valor distinto de la vigente, ese valor quedó en la auditoría junto al vigente.
3. Eliminó la columna.

La migración es reversible: al revertirla, las columnas vuelven con el valor de la vigente. Los valores distintos que había antes se pueden consultar en la auditoría.

## Columnas que se conservan

Guardan datos que no existen en otra columna, así que no se eliminaron:

| Tabla | Vigente | Heredada | Motivo | Cómo se mantiene alineada |
|---|---|---|---|---|
| `sgr_app_actividad` | `item_medicion` | `item` | Cargas antiguas solo tienen `item`; copiarlo a la vigente cambiaría los indicadores | `Actividad.save()` copia la vigente a la heredada |
| `sgr_app_evidencia` | `archivo_foto` | `archivo` | Cargas antiguas y documentos PDF (RF-012) | La foto heredada completa la vigente vacía (`unificar_columnas_duplicadas`) |
| `sgr_app_registroauditoria` | `funcionario`, `identificador_registro`, `fecha_auditoria` | `usuario`, `identificador`, `fecha` | Registros inmutables (triggers) | `RegistroAuditoria.save()` al crear |
| Actividades ↔ Compromisos | `CompromisoAgenda.actividad` | `Actividad.compromiso_agenda` | Vínculo recíproco que requiere revisión manual | A mano en `web_views.py`; lo vigila `verificar_coherencia` |

El sistema de metas heredado (`MetaModel` / `Indicador`) está **congelado**: según la especificación (CU-10) las metas viven en `ItemMedicion`. Sus registros se conservan como histórico y la aplicación ya no los recalcula.

**No son duplicados**, aunque lo parezcan:
- **Fotografías históricas del nombre:** `tipo_actividad_nombre`, `catalogo_servicio_nombre`, el texto de `AtencionSocial.tipo_atencion`, los campos `AlertaGenerada.regla_*` y los textos `territorio`, `area_apoyo` y `solicitante` de los compromisos (que desde la migración `0067` tienen además su clave foránea al catálogo) guardan el valor que tenía el catálogo en ese momento, para que el historial no cambie.
- **Valores derivados:** `Solicitante.apellido` y `CasoSocial.persona_clave`.
- **Columnas con significados distintos:** `PeriodoMedicion.cerrado` frente a `estado`, y `RegistroAuditoria.evento` frente a `accion`.

## Fases

| Fase | Contenido | Estado |
|---|---|---|
| 1 | Sincronización en `save()`, lecturas desde la vigente, columna heredada de solo lectura en la API, chequeos en `verificar_coherencia` | ✅ Implementada |
| 2 | Corrección de datos anteriores, con el valor anterior en la auditoría (`python manage.py unificar_columnas_duplicadas --aplicar`) | ✅ Implementada |
| 3 | Eliminar las heredadas que solo duplicaban a la vigente (migración `0068`) y dejar sus nombres como alias | ✅ Implementada |

## Revisar la base real

```bash
python manage.py verificar_coherencia
python manage.py unificar_columnas_duplicadas             # simulación de las columnas que se conservan
python manage.py unificar_columnas_duplicadas --aplicar   # corrige y audita cada registro
```

Los hallazgos `actividad.item_divergente` y `duplicada.evidencia_foto_solo_heredada` corresponden a las columnas que se conservan.

Las escrituras masivas con `QuerySet.update()` no pasan por `save()`: no deben usarse para dejar `item` distinto de `item_medicion`.
