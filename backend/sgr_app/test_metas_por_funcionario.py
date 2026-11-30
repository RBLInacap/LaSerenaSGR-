"""Actividad 2: catálogo de metas separado de la asignación por funcionario y trimestre.

Cubre las restricciones de `CatalogoMeta` y `AsignacionMeta` en la base de
datos y en el servidor, que dos funcionarios del mismo cargo tengan cantidades
y ponderaciones propias, el cálculo de avance con la cantidad propia y la
generación de asignaciones desde los ítems del cargo.
"""
from datetime import timedelta
from decimal import Decimal
from io import StringIO

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase
from django.utils import timezone

from sgr_app.models import (
    Actividad,
    Area,
    AsignacionMeta,
    Cargo,
    CatalogoMeta,
    Delegacion,
    Evidencia,
    ItemMedicion,
    PeriodoMedicion,
    RegistroAuditoria,
    Usuario,
)
from sgr_app.services.metas import generar_asignaciones_desde_cargo, siguiente_codigo

PASSWORD = 'TestPassword123!'


class BaseMetas(TestCase):
    @classmethod
    def setUpTestData(cls):
        hoy = timezone.localdate()
        cls.hoy = hoy
        cls.delegacion = Delegacion.objects.create(nombre='Delegación Metas', codigo='DMET')
        cls.area = Area.objects.create(nombre='Área Metas')
        cls.cargo = Cargo.objects.create(nombre='Cargo Metas', area=cls.area)
        cls.ana = Usuario.objects.create_user(
            username='ana.metas', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO,
            cargo=cls.cargo, delegacion=cls.delegacion,
        )
        cls.beto = Usuario.objects.create_user(
            username='beto.metas', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO,
            cargo=cls.cargo, delegacion=cls.delegacion,
        )
        cls.coordinador = Usuario.objects.create_user(
            username='coord.metas', password=PASSWORD, rol=Usuario.Rol.COORDINADOR,
        )
        cls.periodo = PeriodoMedicion.objects.create(
            nombre='Trimestre Metas',
            fecha_inicio=hoy - timedelta(days=10),
            fecha_termino=hoy + timedelta(days=10),
        )
        cls.visitas = CatalogoMeta.objects.create(codigo='M-0100', nombre='Visitas a terreno')
        cls.talleres = CatalogoMeta.objects.create(codigo='M-0101', nombre='Talleres comunitarios')

    def _asignar(self, funcionario, meta, cantidad, ponderacion, **extra):
        return AsignacionMeta.objects.create(
            funcionario=funcionario, periodo=self.periodo, meta=meta,
            cantidad=Decimal(str(cantidad)), ponderacion=Decimal(str(ponderacion)), **extra,
        )


class CatalogoMetaTests(BaseMetas):
    def test_el_codigo_del_catalogo_es_unico(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            CatalogoMeta.objects.create(codigo='M-0100', nombre='Otra meta')

    def test_normaliza_el_codigo_y_exige_nombre(self):
        meta = CatalogoMeta.objects.create(codigo=' m-0200 ', nombre=' Operativos ')
        self.assertEqual((meta.codigo, meta.nombre), ('M-0200', 'Operativos'))
        with self.assertRaises(ValidationError):
            CatalogoMeta.objects.create(codigo='M-0201', nombre='  ')

    def test_meta_porcentual_usa_unidad_porcentaje(self):
        meta = CatalogoMeta.objects.create(
            codigo='M-0202', nombre='Compromisos realizados',
            modo_calculo=ItemMedicion.ModoCalculo.PCT_REALIZADOS,
        )
        self.assertEqual(meta.unidad_medida, '%')

    def test_codigo_correlativo(self):
        self.assertEqual(siguiente_codigo(['M-0001', 'M-0007', 'OTRO']), 'M-0008')
        self.assertEqual(siguiente_codigo([]), 'M-0001')

    def test_una_meta_con_asignaciones_no_se_puede_borrar(self):
        self._asignar(self.ana, self.visitas, 10, 50)
        with self.assertRaises(ProtectedError):
            self.visitas.delete()


class AsignacionMetaTests(BaseMetas):
    def test_funcionarios_del_mismo_cargo_tienen_cantidad_y_ponderacion_propias(self):
        """Requisito central: la asignación es por funcionario, no por cargo."""
        ana = self._asignar(self.ana, self.visitas, 10, 60)
        beto = self._asignar(self.beto, self.visitas, 25, 40)
        self.assertEqual(self.ana.cargo, self.beto.cargo)
        self.assertNotEqual((ana.cantidad, ana.ponderacion), (beto.cantidad, beto.ponderacion))
        self.assertEqual(self.visitas.asignaciones.count(), 2)

    def test_una_sola_asignacion_por_funcionario_trimestre_y_meta(self):
        self._asignar(self.ana, self.visitas, 10, 30)
        with self.assertRaises(IntegrityError), transaction.atomic():
            AsignacionMeta.objects.bulk_create([AsignacionMeta(
                funcionario=self.ana, periodo=self.periodo, meta=self.visitas,
                cantidad=Decimal('5'), ponderacion=Decimal('10'),
            )])

    def test_la_base_de_datos_rechaza_cantidad_cero_y_ponderacion_fuera_de_rango(self):
        asignacion = self._asignar(self.ana, self.visitas, 10, 30)
        qs = AsignacionMeta.objects.filter(pk=asignacion.pk)
        with self.assertRaises(IntegrityError), transaction.atomic():
            qs.update(cantidad=Decimal('0'))
        with self.assertRaises(IntegrityError), transaction.atomic():
            qs.update(ponderacion=Decimal('120'))
        with self.assertRaises(IntegrityError), transaction.atomic():
            qs.update(ponderacion=Decimal('-1'))

    def test_el_servidor_valida_cantidad_y_ponderacion(self):
        with self.assertRaises(ValidationError) as ctx:
            self._asignar(self.ana, self.visitas, 0, 30)
        self.assertIn('cantidad', ctx.exception.message_dict)
        with self.assertRaises(ValidationError) as ctx:
            self._asignar(self.ana, self.visitas, 5, 101)
        self.assertIn('ponderacion', ctx.exception.message_dict)

    def test_las_ponderaciones_activas_no_superan_el_100_por_ciento(self):
        self._asignar(self.ana, self.visitas, 10, 70)
        with self.assertRaises(ValidationError) as ctx:
            self._asignar(self.ana, self.talleres, 4, 40)
        self.assertIn('ponderacion', ctx.exception.message_dict)
        # Otro funcionario no se ve afectado por la suma de Ana.
        self._asignar(self.beto, self.talleres, 4, 40)
        self.assertEqual(AsignacionMeta.ponderacion_total(self.ana, self.periodo), Decimal('70'))

    def test_una_asignacion_desactivada_no_cuenta_en_la_suma(self):
        visitas = self._asignar(self.ana, self.visitas, 10, 70)
        visitas.activo = False
        visitas.save()
        self._asignar(self.ana, self.talleres, 4, 60)
        self.assertEqual(AsignacionMeta.ponderacion_total(self.ana, self.periodo), Decimal('60'))

    def test_no_se_asignan_metas_en_un_periodo_cerrado(self):
        PeriodoMedicion.objects.filter(pk=self.periodo.pk).update(cerrado=True)
        self.periodo.refresh_from_db()
        with self.assertRaises(ValidationError) as ctx:
            self._asignar(self.ana, self.visitas, 10, 30)
        self.assertIn('periodo', ctx.exception.message_dict)

    def test_no_se_asigna_una_meta_desactivada_ni_a_un_funcionario_desactivado(self):
        self.talleres.activo = False
        self.talleres.save()
        with self.assertRaises(ValidationError) as ctx:
            self._asignar(self.ana, self.talleres, 3, 20)
        self.assertIn('meta', ctx.exception.message_dict)
        Usuario.objects.filter(pk=self.beto.pk).update(is_active=False)
        self.beto.refresh_from_db()
        with self.assertRaises(ValidationError) as ctx:
            self._asignar(self.beto, self.visitas, 3, 20)
        self.assertIn('funcionario', ctx.exception.message_dict)

    def test_un_funcionario_con_asignaciones_no_se_puede_borrar(self):
        self._asignar(self.ana, self.visitas, 10, 30)
        with self.assertRaises(ProtectedError):
            self.ana.delete()


class AvanceAsignacionTests(BaseMetas):
    def _actividad_aprobada(self, funcionario, item):
        actividad = Actividad.objects.create(
            funcionario=funcionario, delegacion=self.delegacion, item_medicion=item,
            fecha_actividad=self.hoy, actividad_solicitud='Solicitud', accion_ejecutada='Acción',
        )
        Evidencia.objects.create(actividad=actividad, estado=Evidencia.Estado.APROBADA)

    def test_el_cumplimiento_usa_la_cantidad_propia_del_funcionario(self):
        item = ItemMedicion.objects.create(
            cargo=self.cargo, periodo=self.periodo, nombre_item='Visitas a terreno',
            meta_cuantitativa=4, ponderador=50,
        )
        for _ in range(2):
            self._actividad_aprobada(self.ana, item)
            self._actividad_aprobada(self.beto, item)
        ana = self._asignar(self.ana, self.visitas, 2, 50, item_origen=item)
        beto = self._asignar(self.beto, self.visitas, 8, 50, item_origen=item)

        self.assertEqual(ana.calcular_avance(), 2.0)
        self.assertEqual(beto.calcular_avance(), 2.0)
        # Mismo avance, metas distintas: Ana cumple 100 %, Beto 25 %.
        self.assertEqual(ana.calcular_cumplimiento(), 100.0)
        self.assertEqual(beto.calcular_cumplimiento(), 25.0)
        self.assertEqual(ana.calcular_ponderado(), 50.0)
        self.assertEqual(beto.calcular_ponderado(), 12.5)

    def test_sin_item_de_referencia_el_avance_es_cero(self):
        asignacion = self._asignar(self.ana, self.talleres, 3, 20)
        self.assertIsNone(asignacion.item_de_referencia())
        self.assertEqual(asignacion.calcular_avance(), 0.0)


class GenerarAsignacionesTests(BaseMetas):
    def setUp(self):
        self.item_visitas = ItemMedicion.objects.create(
            cargo=self.cargo, periodo=self.periodo, nombre_item='Visitas a terreno',
            meta_cuantitativa=12, ponderador=60,
        )
        self.item_nuevo = ItemMedicion.objects.create(
            cargo=self.cargo, periodo=self.periodo, nombre_item='Atención de público',
            meta_cuantitativa=30, ponderador=40,
        )

    def test_simulacion_no_escribe(self):
        resultado = generar_asignaciones_desde_cargo(self.periodo, aplicar=False)
        self.assertEqual(resultado.metas_creadas, 1)  # «Visitas a terreno» ya está en el catálogo.
        self.assertEqual(resultado.asignaciones_creadas, 4)
        self.assertFalse(AsignacionMeta.objects.exists())
        self.assertFalse(CatalogoMeta.objects.filter(nombre='Atención de público').exists())

    def test_copia_los_items_del_cargo_a_cada_funcionario_y_es_idempotente(self):
        resultado = generar_asignaciones_desde_cargo(self.periodo, aplicar=True, asignado_por=self.coordinador)
        self.assertEqual((resultado.metas_creadas, resultado.asignaciones_creadas), (1, 4))

        asignacion = AsignacionMeta.objects.get(funcionario=self.ana, meta=self.visitas)
        self.assertEqual(asignacion.cantidad, Decimal('12.00'))
        self.assertEqual(asignacion.ponderacion, Decimal('60.00'))
        self.assertEqual(asignacion.item_origen, self.item_visitas)
        self.assertEqual(asignacion.asignado_por, self.coordinador)
        self.assertEqual(AsignacionMeta.ponderacion_total(self.beto, self.periodo), Decimal('100'))
        self.assertTrue(CatalogoMeta.objects.filter(nombre='Atención de público').exists())
        self.assertEqual(
            RegistroAuditoria.objects.filter(accion='CREAR_ASIGNACION_META').count(), 4,
        )

        segunda = generar_asignaciones_desde_cargo(self.periodo, aplicar=True)
        self.assertEqual((segunda.metas_creadas, segunda.asignaciones_creadas), (0, 0))
        self.assertEqual(segunda.asignaciones_existentes, 4)

    def test_despues_de_generar_cada_funcionario_se_ajusta_por_separado(self):
        generar_asignaciones_desde_cargo(self.periodo, aplicar=True)
        ana = AsignacionMeta.objects.get(funcionario=self.ana, meta=self.visitas)
        ana.cantidad = Decimal('20')
        ana.save()
        beto = AsignacionMeta.objects.get(funcionario=self.beto, meta=self.visitas)
        self.assertEqual(beto.cantidad, Decimal('12.00'))
        self.item_visitas.refresh_from_db()
        self.assertEqual(self.item_visitas.meta_cuantitativa, 12)

    def test_no_genera_en_un_periodo_cerrado(self):
        PeriodoMedicion.objects.filter(pk=self.periodo.pk).update(cerrado=True)
        self.periodo.refresh_from_db()
        with self.assertRaises(ValidationError):
            generar_asignaciones_desde_cargo(self.periodo, aplicar=True)

    def test_comando_en_simulacion(self):
        salida = StringIO()
        call_command('generar_asignaciones_meta', periodo=self.periodo.pk, stdout=salida)
        self.assertIn('SIMULACIÓN', salida.getvalue())
        self.assertIn('Asignaciones nuevas:          4', salida.getvalue())
        self.assertFalse(AsignacionMeta.objects.exists())
