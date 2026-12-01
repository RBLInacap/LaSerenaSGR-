"""Recomendaciones de la Actividad 5 (sección 5.5) que se resuelven en el código."""

import gzip
import hashlib
import shutil
import sqlite3
import tempfile
from datetime import timedelta
from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from sgr_app.models import (
    Actividad, CompromisoAgenda, Delegacion, EjecucionTarea, Evidencia, RegistroAuditoria, Usuario,
)
from sgr_app.services.coherencia import verificar_coherencia

PASSWORD = 'TestPassword123!'


class BaseRecomendaciones(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.delegacion = Delegacion.objects.create(nombre='Delegación R', codigo='DLR')
        cls.coordinador = Usuario.objects.create_user(
            username='coord.r', password=PASSWORD, rol=Usuario.Rol.COORDINADOR,
        )
        cls.funcionario = Usuario.objects.create_user(
            username='func.r', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO, delegacion=cls.delegacion,
        )

    def _cliente(self, usuario):
        client = Client()
        client.force_login(usuario)
        return client


class PaginacionTests(BaseRecomendaciones):
    """R7: la API y la bandeja de validación ya no entregan todo de una vez."""

    def setUp(self):
        Actividad.objects.bulk_create([
            Actividad(funcionario=self.funcionario, delegacion=self.delegacion, codigo_registro=f'PAG{n:04d}')
            for n in range(130)
        ])

    def test_api_pagina_con_encabezados_y_mantiene_la_lista(self):
        respuesta = self._cliente(self.coordinador).get('/api/actividades/')
        self.assertEqual(respuesta.status_code, 200)
        datos = respuesta.json()
        self.assertIsInstance(datos, list)
        self.assertEqual(len(datos), 100)
        self.assertEqual(respuesta['X-Total-Count'], '130')
        self.assertIn('rel="next"', respuesta['Link'])

        segunda = self._cliente(self.coordinador).get('/api/actividades/', {'page': 2})
        self.assertEqual(len(segunda.json()), 30)
        self.assertIn('rel="prev"', segunda['Link'])
        self.assertEqual(len(self._cliente(self.coordinador).get('/api/actividades/', {'por_pagina': 10}).json()), 10)

    def test_bandeja_de_validacion_paginada(self):
        Evidencia.objects.bulk_create([
            Evidencia(actividad=actividad, codigo_verificador=f'EVR-{actividad.pk:05d}')
            for actividad in Actividad.objects.all()
        ])
        respuesta = self._cliente(self.coordinador).get('/verificacion/')
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(len(respuesta.context['evidencias']), 48)
        self.assertTrue(respuesta.context['is_paginated'])
        self.assertContains(respuesta, '130 evidencias en este filtro')
        ultima = self._cliente(self.coordinador).get('/verificacion/', {'page': 3})
        self.assertEqual(len(ultima.context['evidencias']), 34)


class EtiquetaAlertaTests(BaseRecomendaciones):
    """R9: la alerta muestra «Plazo próximo», no el código interno."""

    def test_plazo_proximo_con_etiqueta_legible(self):
        CompromisoAgenda.objects.create(
            solicitante='Vecino', delegacion=self.delegacion, responsable=self.funcionario,
            fecha_comprometida=timezone.localdate() + timedelta(days=2),
        )
        respuesta = self._cliente(self.coordinador).get('/alertas/', {'periodo': 'todos'})
        self.assertContains(respuesta, 'Plazo próximo')
        self.assertNotContains(respuesta, 'Plazo_Proximo')
        self.assertNotContains(respuesta, 'Plazo_Próximo')

    def test_periodo_invalido_no_produce_error_500(self):
        self.assertEqual(self._cliente(self.coordinador).get('/alertas/', {'periodo': 'abc'}).status_code, 404)


class CorreosRepetidosTests(TestCase):
    """R3 / DEF-02: cada cuenta queda con un correo propio."""

    def setUp(self):
        crear = Usuario.objects.create_user
        self.admin = crear(username='admin', email='equipo@inacapmail.cl', password=PASSWORD, is_superuser=True)
        self.coord = crear(username='coordinador_sgr', email='EQUIPO@inacapmail.cl', password=PASSWORD)
        self.delegado = crear(username='delegado_sgr', email='equipo@inacapmail.cl', password=PASSWORD)
        self.otro = crear(username='otro', email='otro@inacapmail.cl', password=PASSWORD)

    def test_simulacion_no_cambia_nada(self):
        salida = StringIO()
        call_command('separar_correos_repetidos', stdout=salida)
        self.assertIn('SIMULACIÓN', salida.getvalue())
        self.assertEqual(Usuario.objects.filter(email__iexact='equipo@inacapmail.cl').count(), 3)

    def test_aplicar_deja_alias_unicos_y_audita(self):
        self.assertIn('usuario.email_duplicado', {h.codigo for h in verificar_coherencia()})
        call_command('separar_correos_repetidos', '--aplicar', stdout=StringIO())
        self.admin.refresh_from_db()
        self.coord.refresh_from_db()
        self.delegado.refresh_from_db()
        self.assertEqual(self.admin.email, 'equipo@inacapmail.cl')
        self.assertEqual(self.coord.email, 'equipo+coordinador-sgr@inacapmail.cl')
        self.assertEqual(self.delegado.email, 'equipo+delegado-sgr@inacapmail.cl')
        self.assertNotIn('usuario.email_duplicado', {h.codigo for h in verificar_coherencia()})
        self.assertEqual(RegistroAuditoria.objects.filter(accion='SEPARAR_CORREO_REPETIDO').count(), 2)


class ProbarRestauracionTests(TestCase):
    """R5: la restauración se prueba en una base temporal, nunca en la de uso."""

    def setUp(self):
        self.carpeta = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.carpeta, ignore_errors=True)
        Usuario.objects.create_user(username='en.respaldo', password=PASSWORD)

    def _respaldo(self, momento=None, con_sha=True, usuarios=3):
        """Respaldo SQLite .gz con las tablas clave, con el formato de respaldar_base_datos.

        No se copia la base de prueba en uso: está dentro de la transacción de la
        prueba y la copia en caliente quedaría bloqueada.
        """
        momento = momento or timezone.now()
        nombre = f'sgr-respaldo-{momento:%Y%m%d-%H%M%S}.sqlite3.gz'
        copia = self.carpeta / f'copia-{momento:%H%M%S%f}.sqlite3'
        destino = sqlite3.connect(copia)
        for tabla in ('sgr_app_usuario', 'sgr_app_actividad', 'sgr_app_evidencia', 'sgr_app_registroauditoria'):
            destino.execute(f'CREATE TABLE "{tabla}" (id INTEGER PRIMARY KEY)')
        destino.executemany('INSERT INTO "sgr_app_usuario" (id) VALUES (?)', [(n,) for n in range(1, usuarios + 1)])
        destino.commit()
        destino.close()
        ruta = self.carpeta / nombre
        with open(copia, 'rb') as entrada, gzip.open(ruta, 'wb') as salida:
            shutil.copyfileobj(entrada, salida)
        if con_sha:
            suma = hashlib.sha256(ruta.read_bytes()).hexdigest()
            ruta.with_name(nombre + '.sha256').write_text(f'{suma}  {nombre}\n', encoding='utf-8')
        return ruta

    def _ejecutar(self, *args):
        with override_settings(BACKUP_DIR=str(self.carpeta), BACKUP_S3_BUCKET='', ALERTAS_EMAIL=[]):
            call_command('probar_restauracion', *args, stdout=StringIO())

    def test_restaura_en_una_base_temporal_y_registra_el_rto(self):
        self._respaldo(usuarios=3)
        usuarios = Usuario.objects.count()
        self._ejecutar('--local')
        tarea = EjecucionTarea.objects.get(nombre='probar_restauracion')
        self.assertTrue(tarea.exito)
        self.assertIn('RTO', tarea.detalle)
        self.assertIn(f'usuario 3/{usuarios}', tarea.detalle)
        self.assertEqual(Usuario.objects.count(), usuarios)  # la base en uso no se tocó

    def test_respaldo_sin_las_tablas_clave_falla(self):
        ruta = self._respaldo()
        copia = self.carpeta / 'incompleta.sqlite3'
        conexion = sqlite3.connect(copia)
        conexion.execute('CREATE TABLE "otra" (id INTEGER)')
        conexion.commit()
        conexion.close()
        with open(copia, 'rb') as entrada, gzip.open(ruta, 'wb') as salida:
            shutil.copyfileobj(entrada, salida)
        suma = hashlib.sha256(ruta.read_bytes()).hexdigest()
        ruta.with_name(ruta.name + '.sha256').write_text(f'{suma}  {ruta.name}\n', encoding='utf-8')
        with self.assertRaisesMessage(CommandError, 'incompleto'):
            self._ejecutar('--local')

    def test_sin_copia_externa_falla(self):
        self._respaldo()
        with self.assertRaisesMessage(CommandError, 'fuera de la instancia'):
            self._ejecutar()
        self.assertFalse(EjecucionTarea.objects.get(nombre='probar_restauracion').exito)

    def test_respaldo_alterado_o_sin_huella_falla(self):
        ruta = self._respaldo()
        ruta.write_bytes(ruta.read_bytes() + b'alterado')
        with self.assertRaisesMessage(CommandError, 'no coincide'):
            self._ejecutar('--local')
        self._respaldo(momento=timezone.now() + timedelta(seconds=1), con_sha=False)
        with self.assertRaisesMessage(CommandError, 'SHA-256'):
            self._ejecutar('--local')

    def test_respaldo_antiguo_falla(self):
        self._respaldo(momento=timezone.now() - timedelta(days=3))
        with self.assertRaisesMessage(CommandError, 'más de 48 horas'):
            self._ejecutar('--local')


class DosFactoresPorDefectoTests(TestCase):
    """R8: fuera de las pruebas, la 2FA es obligatoria para las jefaturas si el .env no dice otra cosa."""

    def test_valor_por_defecto_en_produccion(self):
        import ast
        from pathlib import Path as Ruta

        from django.conf import settings

        fuente = (Ruta(settings.BASE_DIR) / 'sgr_backend' / 'settings.py').read_text(encoding='utf-8')
        self.assertIn("default='' if TESTING else 'ADMINISTRADOR,COORDINADOR,DELEGADO'", fuente)
        ejemplo = (Ruta(settings.BASE_DIR) / '.env.example').read_text(encoding='utf-8')
        self.assertIn('TWO_FACTOR_REQUIRED_ROLES=ADMINISTRADOR,COORDINADOR,DELEGADO', ejemplo)
        ast.parse(fuente)
