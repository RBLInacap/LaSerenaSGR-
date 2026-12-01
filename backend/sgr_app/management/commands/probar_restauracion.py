"""R5 (Actividad 5): prueba trimestral de restauración de un respaldo (RNF-010).

Toma el respaldo más reciente, preferentemente la copia externa en S3 (si
BACKUP_S3_BUCKET está configurado), verifica su SHA-256 y lo restaura en una
base de datos TEMPORAL, nunca en la de producción:

- MariaDB/MySQL: en la base `<DB_NAME>_prueba_restauracion`, que se crea y se
  elimina al terminar. El usuario de la aplicación necesita permiso para crearla:
      GRANT ALL PRIVILEGES ON `sgr_db_prueba_restauracion`.* TO 'sgr_user'@'localhost';
- SQLite: en un archivo temporal.

Luego compara las tablas y los registros clave con la base en uso, mide el
tiempo total (RTO) y deja el resultado en EjecucionTarea. Si algo falla (copia
externa ausente, SHA-256 distinto, respaldo con más de 48 horas, restauración
con errores o tablas faltantes), la tarea queda fallida y se envía la alerta.

Uso:
    python manage.py probar_restauracion            # copia externa (S3); falla si no está configurada
    python manage.py probar_restauracion --local    # solo la copia local (no cumple R5 por sí sola)
"""

import gzip
import os
import shutil
import sqlite3
# Se ejecuta un binario fijo (mariadb) sin shell.
import subprocess  # nosec B603 B404
import tempfile
import time
from datetime import datetime, timedelta, timezone as dt_timezone
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from sgr_app.management.commands.restaurar_base_datos import Command as Restaurar, _sha256
from sgr_app.services.operacion import registrar_tarea

ANTIGUEDAD_MAXIMA = timedelta(hours=48)
TABLAS_CLAVE = ('sgr_app_usuario', 'sgr_app_actividad', 'sgr_app_evidencia', 'sgr_app_registroauditoria')
SUFIJO_BASE_TEMPORAL = '_prueba_restauracion'


def _momento_del_nombre(nombre):
    """sgr-respaldo-AAAAMMDD-HHMMSS.sql.gz -> datetime UTC (o None)."""
    try:
        sello = nombre.split('sgr-respaldo-', 1)[1][:15]
        return datetime.strptime(sello, '%Y%m%d-%H%M%S').replace(tzinfo=dt_timezone.utc)
    except (IndexError, ValueError):
        return None


class Command(BaseCommand):
    help = 'Restaura el último respaldo en una base temporal y verifica que esté completo (RTO).'

    def add_arguments(self, parser):
        parser.add_argument('--local', action='store_true', help='Usa el respaldo local aunque exista copia en S3.')

    # ------------------------------------------------------------------
    # Obtener el respaldo
    # ------------------------------------------------------------------
    def _ultimo_en_s3(self, carpeta):
        restaurar = Restaurar()
        cliente = restaurar._cliente_s3()
        prefijo = settings.BACKUP_S3_PREFIX.rstrip('/') + '/'
        objetos = cliente.list_objects_v2(Bucket=settings.BACKUP_S3_BUCKET, Prefix=prefijo).get('Contents', [])
        respaldos = sorted(o['Key'] for o in objetos if Path(o['Key']).name.startswith('sgr-respaldo-'))
        if not respaldos:
            raise CommandError('No hay respaldos en la copia externa (S3).')
        return restaurar._descargar(Path(respaldos[-1]).name, carpeta)

    @staticmethod
    def _ultimo_local():
        locales = sorted(Path(settings.BACKUP_DIR).glob('sgr-respaldo-*.gz'))
        if not locales:
            raise CommandError(f'No hay respaldos locales en {settings.BACKUP_DIR}.')
        ruta = locales[-1]
        suma = ruta.with_name(ruta.name + '.sha256')
        return ruta, (suma.read_text(encoding='utf-8').split()[0] if suma.exists() else None)

    # ------------------------------------------------------------------
    # Restaurar en una base temporal y contar
    # ------------------------------------------------------------------
    @staticmethod
    def _conteos_actuales():
        tablas = set(connection.introspection.table_names())
        with connection.cursor() as cursor:
            filas = {}
            for tabla in TABLAS_CLAVE:
                if tabla in tablas:
                    cursor.execute(f'SELECT COUNT(*) FROM {connection.ops.quote_name(tabla)}')  # nosec B608
                    filas[tabla] = cursor.fetchone()[0]
        return tablas, filas

    @staticmethod
    def _probar_sqlite(ruta, carpeta):
        destino = Path(carpeta) / 'restaurada.sqlite3'
        with gzip.open(ruta, 'rb') as entrada, open(destino, 'wb') as salida:
            shutil.copyfileobj(entrada, salida)
        conexion = sqlite3.connect(destino)
        try:
            tablas = {
                fila[0] for fila in conexion.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                )
            }
            filas = {
                tabla: conexion.execute(f'SELECT COUNT(*) FROM "{tabla}"').fetchone()[0]  # nosec B608
                for tabla in TABLAS_CLAVE if tabla in tablas
            }
        finally:
            conexion.close()
        return tablas, filas

    @staticmethod
    def _probar_mysql(ruta):
        binario = shutil.which('mariadb') or shutil.which('mysql')
        if not binario:
            raise CommandError('No se encontró el cliente mariadb/mysql.')
        db = settings.DATABASES['default']
        temporal = f'{db["NAME"]}{SUFIJO_BASE_TEMPORAL}'
        nombre_sql = connection.ops.quote_name(temporal)
        with connection.cursor() as cursor:
            try:
                cursor.execute(f'DROP DATABASE IF EXISTS {nombre_sql}')
                cursor.execute(f'CREATE DATABASE {nombre_sql} CHARACTER SET utf8mb4')
            except Exception as error:
                raise CommandError(
                    f'No se pudo crear la base temporal {temporal}: {error}. '
                    f"Otorga el permiso: GRANT ALL PRIVILEGES ON `{temporal}`.* TO '{db['USER']}'@'localhost';"
                ) from error
        try:
            comando = [
                binario, '--default-character-set=utf8mb4',
                f'--host={db.get("HOST") or "localhost"}', f'--port={db.get("PORT") or "3306"}',
                f'--user={db["USER"]}', temporal,
            ]
            entorno = {**os.environ, 'MYSQL_PWD': db.get('PASSWORD', '')}
            with gzip.open(ruta, 'rb') as entrada:
                proceso = subprocess.Popen(  # nosec B603
                    comando, stdin=subprocess.PIPE, stderr=subprocess.PIPE, env=entorno,
                )
                shutil.copyfileobj(entrada, proceso.stdin)
                proceso.stdin.close()
                errores = proceso.stderr.read()
                proceso.wait()
            if proceso.returncode != 0:
                raise CommandError(f'La restauración de prueba falló: {errores.decode("utf-8", "replace")[:500]}')
            with connection.cursor() as cursor:
                cursor.execute(
                    'SELECT table_name FROM information_schema.tables WHERE table_schema = %s', [temporal],
                )
                tablas = {fila[0] for fila in cursor.fetchall()}
                filas = {}
                for tabla in TABLAS_CLAVE:
                    if tabla in tablas:
                        cursor.execute(
                            f'SELECT COUNT(*) FROM {nombre_sql}.{connection.ops.quote_name(tabla)}'  # nosec B608
                        )
                        filas[tabla] = cursor.fetchone()[0]
            return tablas, filas
        finally:
            with connection.cursor() as cursor:
                cursor.execute(f'DROP DATABASE IF EXISTS {nombre_sql}')

    # ------------------------------------------------------------------
    def handle(self, *args, **options):
        with registrar_tarea('probar_restauracion') as resultado:
            inicio = time.monotonic()
            with tempfile.TemporaryDirectory() as carpeta:
                externa = not options['local']
                if externa and not settings.BACKUP_S3_BUCKET:
                    raise CommandError(
                        'No hay copia de los respaldos fuera de la instancia: configura BACKUP_S3_BUCKET (R5). '
                        'Para probar solo la copia local usa --local.'
                    )
                if externa:
                    ruta, esperado = self._ultimo_en_s3(carpeta)
                else:
                    ruta, esperado = self._ultimo_local()
                    self.stdout.write(self.style.WARNING(
                        'Se prueba la copia LOCAL: si la instancia se pierde, esta copia también (R5).'
                    ))
                if not esperado:
                    raise CommandError(f'El respaldo {ruta.name} no tiene SHA-256 registrado.')
                if _sha256(ruta) != esperado:
                    raise CommandError(f'El SHA-256 de {ruta.name} no coincide: archivo dañado o alterado.')
                momento = _momento_del_nombre(ruta.name)
                if momento and datetime.now(dt_timezone.utc) - momento > ANTIGUEDAD_MAXIMA:
                    raise CommandError(
                        f'El último respaldo ({ruta.name}) tiene más de 48 horas: los respaldos diarios no se están generando.'
                    )

                if connection.vendor == 'mysql':
                    tablas, filas = self._probar_mysql(ruta)
                elif connection.vendor == 'sqlite':
                    tablas, filas = self._probar_sqlite(ruta, carpeta)
                else:
                    raise CommandError(f'Motor no soportado: {connection.vendor}')

            tablas_actuales, filas_actuales = self._conteos_actuales()
            faltantes = sorted(t for t in TABLAS_CLAVE if t in tablas_actuales and t not in tablas)
            if not tablas or faltantes:
                raise CommandError(
                    'El respaldo restaurado está incompleto. Faltan tablas: ' + (', '.join(faltantes) or 'todas')
                )
            segundos = time.monotonic() - inicio
            comparacion = ', '.join(
                f'{tabla.replace("sgr_app_", "")} {filas.get(tabla, 0)}/{filas_actuales.get(tabla, 0)}'
                for tabla in TABLAS_CLAVE
            )
            resultado['detalle'] = (
                f'{ruta.name} ({"copia externa S3" if externa else "copia local"}): '
                f'{len(tablas)} tablas restauradas (en uso: {len(tablas_actuales)}); '
                f'registros respaldo/en uso: {comparacion}; RTO {segundos:.1f} s'
            )
            self.stdout.write(self.style.SUCCESS(f'Prueba de restauración correcta: {resultado["detalle"]}'))
