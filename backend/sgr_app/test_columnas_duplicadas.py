"""Columnas duplicadas heredadas, fase 3 (ver docs/COLUMNAS_DUPLICADAS.md).

Las heredadas que solo duplicaban a la vigente se eliminaron (migración 0068).
Su nombre sigue disponible como alias de la vigente, con la misma regla que la
sincronización anterior: asignarlo solo completa la vigente si está vacía.
Las que guardan datos propios (`Actividad.item`, `Evidencia.archivo`) se conservan.
"""

import io
import tempfile
from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase, override_settings
from django.utils import timezone
from PIL import Image

from sgr_app.models import (
    Actividad, Cargo, CompromisoAgenda, Delegacion, Evidencia, ItemMedicion,
    PeriodoMedicion, Usuario,
)
from sgr_app.serializers import CompromisoAgendaSerializer


class BaseDuplicadas(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.hoy = timezone.localdate()
        cls.delegacion = Delegacion.objects.create(nombre='Delegación Dup', codigo='DUP')
        cls.cargo = Cargo.objects.create(nombre='Gestor Dup')
        cls.funcionario = Usuario.objects.create_user(
            username='dup@laserena.cl', password='TestPassword123!', rol=Usuario.Rol.FUNCIONARIO,
            delegacion=cls.delegacion, cargo=cls.cargo,
        )
        cls.periodo = PeriodoMedicion.objects.create(
            nombre='Período Dup', fecha_inicio=cls.hoy - timedelta(days=10),
            fecha_termino=cls.hoy + timedelta(days=30),
        )
        cls.item = ItemMedicion.objects.create(
            cargo=cls.cargo, periodo=cls.periodo, nombre_item='Ítem Dup', ponderador=100,
            meta_cuantitativa=5,
        )

    def compromiso(self, **campos):
        return CompromisoAgenda.objects.create(
            solicitante='Junta Vecinal', delegacion=self.delegacion, responsable=self.funcionario,
            **campos,
        )


class ColumnasEliminadasTests(BaseDuplicadas):
    def test_las_columnas_heredadas_ya_no_existen_en_la_base(self):
        eliminadas = {
            Actividad: {'solicitud_problema', 'accion'},
            CompromisoAgenda: {'fecha_compromiso', 'observaciones'},
            PeriodoMedicion: {'umbral_verde', 'umbral_ambar'},
            Evidencia: {'fecha_evidencia'},
        }
        with connection.cursor() as cursor:
            for modelo, columnas in eliminadas.items():
                existentes = {
                    c.name for c in connection.introspection.get_table_description(cursor, modelo._meta.db_table)
                }
                with self.subTest(tabla=modelo._meta.db_table):
                    self.assertFalse(columnas & existentes)

    def test_se_conservan_las_que_guardan_datos_propios(self):
        self.assertTrue(Actividad._meta.get_field('item'))
        self.assertTrue(Evidencia._meta.get_field('archivo'))


class CompromisoAliasTests(BaseDuplicadas):
    def test_los_nombres_heredados_leen_la_vigente(self):
        fecha = self.hoy + timedelta(days=5)
        c = self.compromiso(fecha_comprometida=fecha, observacion='Primera visita')
        c.refresh_from_db()
        self.assertEqual(c.fecha_compromiso, fecha)
        self.assertEqual(c.observaciones, 'Primera visita')

    def test_alta_que_solo_usa_el_nombre_heredado_respeta_la_fecha(self):
        fecha = self.hoy + timedelta(days=7)
        c = self.compromiso(fecha_compromiso=fecha, observaciones='Solo heredada')
        c.refresh_from_db()
        self.assertEqual((c.fecha_comprometida, c.observacion), (fecha, 'Solo heredada'))

    def test_el_nombre_heredado_no_reemplaza_a_la_vigente(self):
        vigente = self.hoy + timedelta(days=3)
        c = self.compromiso(fecha_comprometida=vigente, observacion='Vigente')
        c.fecha_compromiso = self.hoy - timedelta(days=20)
        c.observaciones = 'Otra'
        c.save()
        c.refresh_from_db()
        self.assertEqual((c.fecha_comprometida, c.observacion), (vigente, 'Vigente'))
        self.assertFalse(c.fecha_vencida())

    def test_la_api_mantiene_los_nombres_heredados(self):
        campos = CompromisoAgendaSerializer().fields
        self.assertTrue(campos['observaciones'].read_only)
        self.assertFalse(campos['fecha_compromiso'].read_only)


class ActividadAliasTests(BaseDuplicadas):
    def actividad(self, **campos):
        return Actividad.objects.create(
            funcionario=self.funcionario, delegacion=self.delegacion, fecha_actividad=self.hoy,
            **campos,
        )

    def test_alta_heredada_completa_la_columna_vigente(self):
        a = self.actividad(solicitud_problema='Poda', accion='Retiro de ramas')
        a.refresh_from_db()
        self.assertEqual((a.actividad_solicitud, a.accion_ejecutada), ('Poda', 'Retiro de ramas'))
        self.assertEqual(
            (a.solicitud_problema, a.accion, a.solicitudProblema), ('Poda', 'Retiro de ramas', 'Poda'),
        )

    def test_el_nombre_heredado_no_reemplaza_a_la_vigente(self):
        a = self.actividad(actividad_solicitud='Luminaria', solicitud_problema='Otro texto')
        self.assertEqual(a.actividad_solicitud, 'Luminaria')

    def test_item_heredado_no_se_copia_al_vigente(self):
        """Copiarlo cambiaría los indicadores: `item` se conserva con sus datos."""
        a = self.actividad(actividad_solicitud='x', accion_ejecutada='y')
        Actividad.objects.filter(pk=a.pk).update(item=self.item, item_medicion=None)
        a = Actividad.objects.get(pk=a.pk)
        a.save()
        a.refresh_from_db()
        self.assertEqual((a.item_id, a.item_medicion_id), (self.item.pk, None))

    def test_item_vigente_se_copia_al_heredado(self):
        a = self.actividad(item_medicion=self.item)
        a.refresh_from_db()
        self.assertEqual(a.item_id, self.item.pk)


class PeriodoYEvidenciaAliasTests(BaseDuplicadas):
    def test_umbrales_heredados_son_de_solo_lectura(self):
        self.assertEqual(self.periodo.umbral_verde, self.periodo.umbral_semaforo_verde)
        self.assertEqual(self.periodo.umbral_ambar, self.periodo.umbral_semaforo_ambar)
        with self.assertRaises(AttributeError):
            self.periodo.umbral_verde = 10

    def test_fecha_evidencia_es_el_dia_local_de_la_carga(self):
        actividad = Actividad.objects.create(
            funcionario=self.funcionario, delegacion=self.delegacion, fecha_actividad=self.hoy,
        )
        evidencia = Evidencia.objects.create(actividad=actividad)
        self.assertEqual(evidencia.fecha_evidencia, timezone.localdate(evidencia.fecha_subida))

    def test_cargar_archivo_usa_la_columna_vigente(self):
        actividad = Actividad.objects.create(
            funcionario=self.funcionario, delegacion=self.delegacion, fecha_actividad=self.hoy,
        )
        imagen = io.BytesIO()
        Image.new('RGB', (4, 4), 'red').save(imagen, format='PNG')
        foto = SimpleUploadedFile('foto.png', imagen.getvalue(), content_type='image/png')
        with tempfile.TemporaryDirectory() as media, override_settings(MEDIA_ROOT=media):
            evidencia = Evidencia.objects.create(actividad=actividad)
            evidencia.cargar_archivo(foto)
            evidencia.refresh_from_db()
            self.assertTrue(evidencia.archivo_foto)
            self.assertFalse(evidencia.archivo)
            self.assertEqual(evidencia.get_foto_url, evidencia.archivo_foto.url)
