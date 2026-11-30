"""Brechas 1 y 2 en uso: cálculo con la meta propia, pantalla de metas, socios y directiva."""

from datetime import timedelta
from decimal import Decimal

from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from sgr_app.models import (
    Actividad, AsignacionMeta, Cargo, CargoDirectivo, Delegacion, DirigenciaOrganizacion, Evidencia,
    ItemMedicion, MembresiaOrganizacion, OrganizacionComunitaria, PeriodoMedicion, Persona,
    RegistroAuditoria, Usuario, VersionConfiguracionPeriodo,
)
from sgr_app.services.calculos import calcular_metricas_funcionario
from sgr_app.services.metas import generar_asignaciones_desde_cargo

PASSWORD = 'TestPassword123!'


# ---------------------------------------------------------------------------
# Brecha 1: metas por funcionario
# ---------------------------------------------------------------------------
class BaseMetasFuncionario(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.hoy = timezone.localdate()
        cls.delegacion = Delegacion.objects.create(nombre='Delegación Metas F', codigo='DMF')
        cls.cargo = Cargo.objects.create(nombre='Gestor Metas F')
        crear = Usuario.objects.create_user
        cls.ana = crear(username='ana.mf', first_name='Ana', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO,
                        cargo=cls.cargo, delegacion=cls.delegacion)
        cls.beto = crear(username='beto.mf', first_name='Beto', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO,
                         cargo=cls.cargo, delegacion=cls.delegacion)
        cls.admin = crear(username='admin.mf', password=PASSWORD, rol=Usuario.Rol.ADMINISTRADOR)
        cls.coordinador = crear(username='coord.mf', password=PASSWORD, rol=Usuario.Rol.COORDINADOR)
        cls.periodo = PeriodoMedicion.objects.create(
            nombre='Trimestre MF', fecha_inicio=cls.hoy - timedelta(days=10), fecha_termino=cls.hoy + timedelta(days=10),
        )
        cls.visitas = ItemMedicion.objects.create(
            cargo=cls.cargo, periodo=cls.periodo, nombre_item='Visitas', meta_cuantitativa=10, ponderador=60,
        )
        cls.talleres = ItemMedicion.objects.create(
            cargo=cls.cargo, periodo=cls.periodo, nombre_item='Talleres', meta_cuantitativa=4, ponderador=40,
        )

    def _aprobadas(self, funcionario, item, cantidad):
        for _ in range(cantidad):
            actividad = Actividad.objects.create(
                funcionario=funcionario, delegacion=self.delegacion, item_medicion=item, fecha_actividad=self.hoy,
                actividad_solicitud='Solicitud', accion_ejecutada='Acción',
                contacto_nombre='Vecina', contacto_telefono='+56912345678',
            )
            Evidencia.objects.create(actividad=actividad, estado=Evidencia.Estado.APROBADA)

    def _items(self, funcionario, periodo=None):
        metricas = calcular_metricas_funcionario(funcionario, periodo or self.periodo)
        return {item['nombre']: item for item in metricas['items']}

    def _guardar(self, client, funcionario, filas, periodo=None):
        datos = {'accion': 'guardar', 'periodo': (periodo or self.periodo).pk, 'funcionario': funcionario.pk}
        for item, (aplica, cantidad, ponderacion) in filas.items():
            if aplica:
                datos[f'item-{item.pk}-aplica'] = 'on'
            datos[f'item-{item.pk}-cantidad'] = str(cantidad)
            datos[f'item-{item.pk}-ponderacion'] = str(ponderacion)
        return client.post(reverse('mantenedor_metas_funcionario'), datos)

    def _cliente(self, usuario):
        client = Client()
        client.force_login(usuario)
        return client


class CalculoConMetaPropiaTests(BaseMetasFuncionario):
    def test_sin_ajuste_el_funcionario_usa_la_meta_del_cargo(self):
        self._aprobadas(self.ana, self.visitas, 5)
        self.assertEqual(self._items(self.ana)['Visitas']['cumplimiento_pct'], 50.0)

    def test_la_meta_ajustada_cambia_solo_el_resultado_de_ese_funcionario(self):
        self._aprobadas(self.ana, self.visitas, 5)
        self._aprobadas(self.beto, self.visitas, 5)
        respuesta = self._guardar(self._cliente(self.admin), self.ana, {
            self.visitas: (True, 5, 70), self.talleres: (True, 4, 30),
        })
        self.assertEqual(respuesta.status_code, 302)

        ana, beto = self._items(self.ana)['Visitas'], self._items(self.beto)['Visitas']
        self.assertEqual((ana['cumplimiento_pct'], ana['ponderador'], ana['aporte_ponderado']), (100.0, 70.0, 70.0))
        self.assertEqual((beto['cumplimiento_pct'], beto['ponderador'], beto['aporte_ponderado']), (50.0, 60.0, 30.0))

    def test_una_meta_que_no_aplica_no_cuenta(self):
        self._guardar(self._cliente(self.admin), self.ana, {
            self.visitas: (True, 10, 100), self.talleres: (False, 4, 0),
        })
        self.assertEqual(list(self._items(self.ana)), ['Visitas'])
        self.assertEqual(len(self._items(self.beto)), 2)

    def test_lo_que_sigue_al_cargo_cambia_cuando_cambia_el_cargo(self):
        generar_asignaciones_desde_cargo(self.periodo, aplicar=True)
        self.visitas.meta_cuantitativa = 20
        self.visitas.save()
        espejo = AsignacionMeta.objects.get(funcionario=self.ana, item_origen=self.visitas)
        self.assertFalse(espejo.personalizada)
        self.assertEqual(espejo.cantidad, Decimal('20.00'))
        self._aprobadas(self.ana, self.visitas, 5)
        self.assertEqual(self._items(self.ana)['Visitas']['cumplimiento_pct'], 25.0)

    def test_lo_ajustado_no_cambia_cuando_cambia_el_cargo(self):
        self._guardar(self._cliente(self.admin), self.ana, {
            self.visitas: (True, 5, 60), self.talleres: (True, 4, 40),
        })
        self.visitas.meta_cuantitativa = 20
        self.visitas.save()
        self.assertEqual(
            AsignacionMeta.objects.get(funcionario=self.ana, item_origen=self.visitas).cantidad, Decimal('5.00'),
        )

    def test_el_cierre_congela_las_metas_ajustadas(self):
        self._aprobadas(self.ana, self.visitas, 5)
        self._guardar(self._cliente(self.admin), self.ana, {
            self.visitas: (True, 5, 60), self.talleres: (True, 4, 40),
        })
        periodo = PeriodoMedicion.objects.get(pk=self.periodo.pk)
        periodo.cerrado = True
        periodo.save()
        # Un cambio posterior (fuera de la aplicación) no altera el resultado histórico.
        AsignacionMeta.objects.filter(funcionario=self.ana).update(cantidad=Decimal('50'))
        cerrado = PeriodoMedicion.objects.get(pk=self.periodo.pk)
        self.assertEqual(self._items(self.ana, cerrado)['Visitas']['cumplimiento_pct'], 100.0)


class PantallaMetasFuncionarioTests(BaseMetasFuncionario):
    def test_solo_administracion_y_coordinacion_entran(self):
        url = reverse('mantenedor_metas_funcionario')
        self.assertEqual(self._cliente(self.admin).get(url).status_code, 200)
        self.assertEqual(self._cliente(self.coordinador).get(url).status_code, 200)
        self.assertEqual(self._cliente(self.ana).get(url).status_code, 403)

    def test_muestra_las_metas_del_cargo_del_funcionario(self):
        respuesta = self._cliente(self.admin).get(
            reverse('mantenedor_metas_funcionario'), {'periodo': self.periodo.pk, 'funcionario': self.ana.pk},
        )
        self.assertContains(respuesta, 'Visitas')
        self.assertContains(respuesta, 'Talleres')
        self.assertContains(respuesta, 'Sigue al cargo')

    def test_guardar_audita_y_crea_una_version_del_periodo(self):
        version = self.periodo.version_de_parametro
        self._guardar(self._cliente(self.admin), self.ana, {
            self.visitas: (True, 8, 50), self.talleres: (True, 4, 50),
        })
        asignacion = AsignacionMeta.objects.get(funcionario=self.ana, item_origen=self.visitas)
        self.assertTrue(asignacion.personalizada)
        self.assertEqual((asignacion.cantidad, asignacion.ponderacion), (Decimal('8.00'), Decimal('50.00')))
        self.assertTrue(RegistroAuditoria.objects.filter(accion='AJUSTAR_META_FUNCIONARIO').exists())
        periodo = PeriodoMedicion.objects.get(pk=self.periodo.pk)
        self.assertNotEqual(periodo.version_de_parametro, version)
        self.assertTrue(
            VersionConfiguracionPeriodo.objects.filter(periodo=periodo, version=periodo.version_de_parametro).exists()
        )

    def test_rechaza_ponderaciones_que_no_suman_100(self):
        respuesta = self._guardar(self._cliente(self.admin), self.ana, {
            self.visitas: (True, 8, 70), self.talleres: (True, 4, 40),
        })
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'deben sumar exactamente 100')
        self.assertFalse(AsignacionMeta.objects.filter(funcionario=self.ana).exists())

    def test_rechaza_cantidad_cero_y_valores_no_numericos(self):
        respuesta = self._guardar(self._cliente(self.admin), self.ana, {
            self.visitas: (True, 0, 60), self.talleres: (True, 'abc', 40),
        })
        self.assertContains(respuesta, 'La cantidad debe ser mayor que cero')
        self.assertContains(respuesta, 'Ingresa números válidos')

    def test_volver_a_los_valores_del_cargo_deja_de_estar_ajustada(self):
        client = self._cliente(self.admin)
        self._guardar(client, self.ana, {self.visitas: (True, 8, 50), self.talleres: (True, 4, 50)})
        self._guardar(client, self.ana, {self.visitas: (True, 10, 60), self.talleres: (True, 4, 40)})
        self.assertFalse(
            AsignacionMeta.objects.filter(funcionario=self.ana, personalizada=True).exists()
        )

    def test_boton_copiar_metas_del_cargo(self):
        respuesta = self._cliente(self.coordinador).post(
            reverse('mantenedor_metas_funcionario'), {'accion': 'copiar', 'periodo': self.periodo.pk},
        )
        self.assertEqual(respuesta.status_code, 302)
        self.assertEqual(AsignacionMeta.objects.filter(periodo=self.periodo).count(), 4)

    def test_un_periodo_cerrado_no_se_modifica(self):
        PeriodoMedicion.objects.filter(pk=self.periodo.pk).update(cerrado=True)
        self._guardar(self._cliente(self.admin), self.ana, {
            self.visitas: (True, 8, 50), self.talleres: (True, 4, 50),
        })
        self.assertFalse(AsignacionMeta.objects.exists())


# ---------------------------------------------------------------------------
# Brecha 2: socios y directiva
# ---------------------------------------------------------------------------
class SociosYDirectivaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.hoy = timezone.localdate()
        cls.centro = Delegacion.objects.create(nombre='Centro JV', codigo='CJV')
        cls.rural = Delegacion.objects.create(nombre='Rural JV', codigo='RJV')
        crear = Usuario.objects.create_user
        cls.delegado = crear(username='del.jv', password=PASSWORD, rol=Usuario.Rol.DELEGADO, delegacion=cls.centro)
        cls.delegado_otro = crear(username='del2.jv', password=PASSWORD, rol=Usuario.Rol.DELEGADO,
                                  delegacion=cls.rural)
        oroc = Cargo.objects.create(nombre='Organizaciones Comunitarias JV', gestiona_organizaciones=True)
        cls.oroc = crear(username='oroc.jv', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO,
                         delegacion=cls.centro, cargo=oroc)
        cls.funcionario = crear(username='func.jv', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO,
                                delegacion=cls.centro)
        cls.junta = OrganizacionComunitaria.objects.create(nombre='JJVV Los Aromos', delegacion=cls.centro)
        cls.presidente = CargoDirectivo.objects.get(nombre='Presidente')
        cls.director = CargoDirectivo.objects.get(nombre='Director')

    def _cliente(self, usuario):
        client = Client()
        client.force_login(usuario)
        return client

    def _url(self, nombre, *args):
        return reverse(nombre, args=(self.junta.pk, *args))

    def _socio(self, client, rut='12.345.678-5', nombre='María Pérez', **extra):
        datos = {'socio-rut': rut, 'socio-nombre': nombre, 'socio-fecha_ingreso': self.hoy.isoformat(), **extra}
        return client.post(self._url('web_organizacion_agregar_socio'), datos)

    def _cargo(self, client, membresia, cargo, inicio=None, termino=None):
        inicio = inicio or self.hoy
        return client.post(self._url('web_organizacion_asignar_cargo'), {
            'cargo-membresia': membresia.pk, 'cargo-cargo_directivo': cargo.pk,
            'cargo-fecha_inicio': inicio.isoformat(),
            'cargo-fecha_termino': (termino or inicio + timedelta(days=730)).isoformat(),
        })

    def test_registrar_socio_crea_persona_membresia_y_auditoria(self):
        respuesta = self._socio(self._cliente(self.oroc), **{'socio-telefono': '+56 9 1234 5678'})
        self.assertEqual(respuesta.status_code, 302)
        membresia = MembresiaOrganizacion.objects.get(organizacion=self.junta)
        self.assertEqual(membresia.persona.rut, '12.345.678-5')
        self.assertEqual(membresia.persona.telefono, '+56912345678')
        self.assertTrue(membresia.activa)
        self.assertTrue(RegistroAuditoria.objects.filter(accion='AGREGAR_SOCIO').exists())

    def test_la_misma_persona_se_reutiliza_en_otra_organizacion(self):
        client = self._cliente(self.delegado)
        self._socio(client)
        otra = OrganizacionComunitaria.objects.create(nombre='Club Deportivo', delegacion=self.centro)
        client.post(reverse('web_organizacion_agregar_socio', args=(otra.pk,)), {
            'socio-rut': '12345678-5', 'socio-nombre': 'Otro nombre', 'socio-fecha_ingreso': self.hoy.isoformat(),
        })
        self.assertEqual(Persona.objects.count(), 1)
        self.assertEqual(Persona.objects.get().nombre, 'María Pérez')
        self.assertEqual(MembresiaOrganizacion.objects.count(), 2)

    def test_rut_invalido_y_socio_duplicado_se_rechazan(self):
        client = self._cliente(self.oroc)
        self._socio(client, rut='12.345.678-0')
        self.assertFalse(MembresiaOrganizacion.objects.exists())
        self._socio(client)
        respuesta = self._socio(client)
        self.assertEqual(MembresiaOrganizacion.objects.count(), 1)
        self.assertEqual(respuesta.status_code, 302)

    def test_directiva_un_presidente_a_la_vez_y_solo_socios(self):
        client = self._cliente(self.delegado)
        self._socio(client)
        self._socio(client, rut='11.111.111-1', nombre='Juan Soto')
        maria, juan = MembresiaOrganizacion.objects.order_by('persona__nombre').reverse()
        self._cargo(client, maria, self.presidente)
        self._cargo(client, juan, self.presidente)
        self.assertEqual(DirigenciaOrganizacion.objects.filter(cargo_directivo=self.presidente).count(), 1)
        self._cargo(client, juan, self.director)
        self.assertEqual(DirigenciaOrganizacion.objects.count(), 2)
        self.assertTrue(RegistroAuditoria.objects.filter(accion='ASIGNAR_CARGO_DIRECTIVO').exists())

    def test_retirar_socio_termina_su_cargo_sin_borrar(self):
        client = self._cliente(self.delegado)
        self._socio(client)
        membresia = MembresiaOrganizacion.objects.get()
        self._cargo(client, membresia, self.presidente)
        client.post(self._url('web_organizacion_retirar_socio', membresia.pk), {'fecha_salida': self.hoy.isoformat()})
        membresia.refresh_from_db()
        self.assertFalse(membresia.activa)
        self.assertEqual(DirigenciaOrganizacion.objects.get().estado, DirigenciaOrganizacion.Estado.TERMINADA)

    def test_terminar_cargo_exige_motivo(self):
        client = self._cliente(self.delegado)
        self._socio(client)
        self._cargo(client, MembresiaOrganizacion.objects.get(), self.presidente)
        dirigencia = DirigenciaOrganizacion.objects.get()
        client.post(self._url('web_organizacion_terminar_cargo', dirigencia.pk), {'motivo': ''})
        self.assertTrue(DirigenciaOrganizacion.objects.get().vigente)
        client.post(self._url('web_organizacion_terminar_cargo', dirigencia.pk), {'motivo': 'Renuncia'})
        self.assertFalse(DirigenciaOrganizacion.objects.get().vigente)

    def test_permisos_lectura_y_edicion(self):
        detalle = self._url('web_organizacion_detalle')
        # Otro delegado no ve ni edita organizaciones de otra delegación (404: no revela que existe).
        self.assertEqual(self._cliente(self.delegado_otro).get(detalle).status_code, 404)
        self.assertEqual(self._socio(self._cliente(self.delegado_otro)).status_code, 404)
        # Un funcionario sin el cargo de organizaciones solo lee y no ve el RUT.
        self._socio(self._cliente(self.oroc))
        lectura = self._cliente(self.funcionario).get(detalle)
        self.assertEqual(lectura.status_code, 200)
        self.assertContains(lectura, 'María Pérez')
        self.assertNotContains(lectura, '12.345.678-5')
        self.assertNotContains(lectura, 'Registrar un socio')
        self.assertEqual(self._socio(self._cliente(self.funcionario), rut='11.111.111-1').status_code, 403)
        self.assertEqual(MembresiaOrganizacion.objects.count(), 1)

    def test_la_lista_muestra_socios_y_directiva_por_vencer(self):
        client = self._cliente(self.delegado)
        self._socio(client, **{'socio-fecha_ingreso': (self.hoy - timedelta(days=800)).isoformat()})
        self._cargo(client, MembresiaOrganizacion.objects.get(), self.presidente,
                    inicio=self.hoy - timedelta(days=700), termino=self.hoy + timedelta(days=10))
        respuesta = client.get(reverse('web_organizaciones'))
        self.assertContains(respuesta, '1</strong> registrado')
        self.assertContains(respuesta, 'Presidente:')
        self.assertContains(respuesta, 'Por vencer')
        self.assertContains(respuesta, 'con la directiva por vencer')
