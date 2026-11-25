"""Nuevo Requerimientos Octubre 2026 (Coordinación de Delegaciones).

Cada prueba indica el ítem REQ-OCT de CHECKLIST_REQUISITOS_SGR.md que verifica.
"""
from datetime import date, timedelta
from io import BytesIO

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from sgr_app.models import (
    Actividad,
    AjusteIncentivo,
    Area,
    AusenciaFuncionario,
    Cargo,
    ConceptoAjuste,
    Delegacion,
    Evidencia,
    ItemMedicion,
    PeriodoMedicion,
    RegistroAuditoria,
    Solicitante,
    TipoActividad,
    Usuario,
)
from sgr_app.services.calculos import calcular_metricas_funcionario
from sgr_app.services.reglas_matriz import (
    MOTIVO_SIN_CONTACTO,
    MOTIVO_TIPO_SIN_PUNTAJE,
    MOTIVO_USUARIO_DELEGADO,
    fecha_minima_ingreso,
    mensaje_limite_diario,
    mensaje_semana_cerrada,
)

PASSWORD = 'TestPassword123!'
CONTACTO = {'contacto_nombre': 'Vecina Rosa', 'contacto_telefono': '+56912345678'}
PDF = b'%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n'


def _pdf():
    return SimpleUploadedFile('carta.pdf', PDF, content_type='application/pdf')


def _imagen():
    buffer = BytesIO()
    Image.new('RGB', (8, 8), color='green').save(buffer, format='JPEG')
    return SimpleUploadedFile('foto.jpg', buffer.getvalue(), content_type='image/jpeg')


class RequerimientosOctubreTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.hoy = timezone.localdate()
        # Período amplio que contiene la semana anterior y la actual.
        cls.inicio = cls.hoy - timedelta(days=60)
        cls.fin = cls.hoy + timedelta(days=39)
        cls.del_a = Delegacion.objects.create(nombre='Delegación Norte', codigo='NOR')
        cls.del_b = Delegacion.objects.create(nombre='Delegación Sur', codigo='SUR')
        cls.area = Area.objects.create(nombre='Territorial')
        cls.cargo = Cargo.objects.create(nombre='Gestor', area=cls.area)
        cls.periodo = PeriodoMedicion.objects.create(
            nombre='Período de prueba', fecha_inicio=cls.inicio, fecha_termino=cls.fin,
        )
        cls.item = ItemMedicion.objects.create(
            cargo=cls.cargo, periodo=cls.periodo, nombre_item='Atenciones',
            meta_cuantitativa=10, ponderador=100,
        )
        crear = Usuario.objects.create_user
        cls.admin = crear(username='o.admin', password=PASSWORD, rol=Usuario.Rol.ADMINISTRADOR)
        cls.coord = crear(username='o.coord', password=PASSWORD, rol=Usuario.Rol.COORDINADOR)
        cls.delegado = crear(username='o.delegado', password=PASSWORD, rol=Usuario.Rol.DELEGADO,
                             delegacion=cls.del_a)
        cls.delegado_b = crear(username='o.delegado.b', password=PASSWORD, rol=Usuario.Rol.DELEGADO,
                               delegacion=cls.del_b)
        cls.func = crear(username='o.func', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO,
                         delegacion=cls.del_a, cargo=cls.cargo, area_entidad=cls.area)
        cls.func_b = crear(username='o.func.b', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO,
                           delegacion=cls.del_b, cargo=cls.cargo, area_entidad=cls.area)
        cls.vecina = Solicitante.objects.create(nombre='Rosa', apellido='Pérez', telefono='+56912345678')
        cls.solicitante_delegado = Solicitante.objects.create(
            nombre='Delegado', apellido='Norte', tipo_solicitante='DELEGADO',
        )
        cls.tipo_accion = TipoActividad.objects.create(area=cls.area, nombre='Taller realizado')
        cls.tipo_previo = TipoActividad.objects.create(
            area=cls.area, nombre='Coordinación de taller', suma_puntaje=False,
        )
        cls.felicitacion = ConceptoAjuste.objects.create(
            nombre='Felicitación', naturaleza='POSITIVO', valor_por_defecto=10, maximo_por_periodo=3,
            requiere_respaldo=True, informa_delegado=True,
        )

    def _c(self, usuario):
        cliente = Client()
        cliente.force_login(usuario)
        return cliente

    def _aprobada(self, fecha=None, funcionario=None, **extra):
        datos = dict(
            funcionario=funcionario or self.func, delegacion=self.del_a, item_medicion=self.item,
            fecha_actividad=fecha or self.hoy, **CONTACTO,
        )
        datos.update(extra)
        actividad = Actividad.objects.create(**datos)
        Evidencia.objects.create(actividad=actividad, estado=Evidencia.Estado.APROBADA)
        return actividad

    def _avance(self, funcionario=None):
        metricas = calcular_metricas_funcionario(funcionario or self.func, self.periodo)
        return metricas, metricas['items'][0]

    # --- REQ-OCT-01: tope de 120 % por ítem -------------------------------------------
    def test_req_oct_01_tope_120_por_defecto_y_no_sube_mas(self):
        self.assertEqual(PeriodoMedicion._meta.get_field('tope_cumplimiento').default, 120.0)
        self.assertEqual(self.periodo.tope_cumplimiento, 120.0)
        for dias in range(15):  # 15 de 10 = 150 %
            self._aprobada(fecha=self.inicio + timedelta(days=dias))
        _, item = self._avance()
        self.assertEqual(item['cumplimiento_pct'], 150.0)
        self.assertEqual(item['aporte_ponderado'], 120.0)
        self.assertTrue(item['tope_alcanzado'])

    # --- REQ-OCT-02: sin nombre y teléfono del usuario no hay puntaje -------------------
    def test_req_oct_02_sin_nombre_o_telefono_no_suma(self):
        self._aprobada()
        sin_telefono = self._aprobada(contacto_telefono='')
        self._aprobada(contacto_nombre=None)
        metricas, item = self._avance()
        self.assertEqual(item['avance_aprobado'], 1)
        self.assertEqual(metricas['otras_gestiones'], 2)
        self.assertEqual(sin_telefono.motivos_sin_puntaje, [MOTIVO_SIN_CONTACTO])

    def test_req_oct_02_terreno_exige_nombre_del_usuario(self):
        respuesta = self._c(self.func).post('/terreno/', {
            'direccion': 'Balmaceda 1234', 'accion_ejecutada': 'Retiro de microbasural',
            'contacto_telefono': '912345678', 'item_medicion': self.item.pk, 'fotos': [_imagen()],
        }, follow=True)
        self.assertContains(respuesta, 'Nombre del usuario: Este campo es obligatorio.')
        self.assertFalse(Actividad.objects.exists())

    # --- REQ-OCT-03: máximo de 7 actividades por día --------------------------------------
    def test_req_oct_03_maximo_diario_en_api_y_servicio(self):
        for _ in range(7):
            self._aprobada()
        self.assertIn('máximo diario', mensaje_limite_diario(self.func, self.hoy))
        cliente = self._c(self.func)
        respuesta = cliente.post('/api/actividades/', {
            'funcionario': self.func.pk, 'delegacion': self.del_a.pk, 'fecha_actividad': self.hoy.isoformat(),
            'item_medicion': self.item.pk, 'tipo_actividad': self.tipo_accion.pk,
            'actividad_solicitud': 'Atención', 'accion_ejecutada': 'Orientación', 'direccion': 'Calle 1',
            **CONTACTO,
        }, content_type='application/json')
        self.assertEqual(respuesta.status_code, 400, respuesta.content)
        self.assertIn('fecha_actividad', respuesta.json().get('errors', respuesta.json()))
        # Las anuladas no cuentan y otro día sí se puede.
        Actividad.objects.filter(funcionario=self.func).first().anular(self.delegado, 'Duplicada')
        self.assertEqual(mensaje_limite_diario(self.func, self.hoy), '')

    def test_req_oct_03_limite_configurable_y_cero_es_sin_limite(self):
        PeriodoMedicion.objects.filter(pk=self.periodo.pk).update(max_actividades_diarias=0)
        for _ in range(9):
            self._aprobada()
        self.assertEqual(mensaje_limite_diario(self.func, self.hoy), '')

    # --- REQ-OCT-04: cierre semanal -------------------------------------------------------
    def test_req_oct_04_la_semana_se_cierra_el_lunes_siguiente(self):
        lunes = date(2026, 11, 23)
        self.assertEqual(fecha_minima_ingreso(lunes), date(2026, 11, 16))          # lunes: aún la semana anterior
        self.assertEqual(fecha_minima_ingreso(lunes + timedelta(days=1)), lunes)   # martes: solo la actual
        self.assertEqual(fecha_minima_ingreso(lunes + timedelta(days=6)), lunes)   # domingo
        self.assertTrue(mensaje_semana_cerrada(date(2026, 11, 20), lunes + timedelta(days=1)))
        self.assertEqual(mensaje_semana_cerrada(date(2026, 11, 20), lunes), '')

    def test_req_oct_04_web_y_api_rechazan_la_semana_cerrada(self):
        cerrada = fecha_minima_ingreso() - timedelta(days=1)
        respuesta = self._c(self.func).post('/api/actividades/', {
            'funcionario': self.func.pk, 'delegacion': self.del_a.pk, 'fecha_actividad': cerrada.isoformat(),
            'item_medicion': self.item.pk, 'tipo_actividad': self.tipo_accion.pk,
            'actividad_solicitud': 'Atención', 'accion_ejecutada': 'Orientación', 'direccion': 'Calle 1',
            **CONTACTO,
        }, content_type='application/json')
        self.assertEqual(respuesta.status_code, 400)
        self.assertIn('ya cerró', str(respuesta.json()))

        respuesta = self._c(self.func).post('/personal/registrar-actividad/', {
            'fecha_actividad': cerrada.isoformat(), 'item_medicion_id': self.item.pk,
            'tipo_actividad_id': self.tipo_accion.pk, 'solicitante_id': self.vecina.pk,
            'contacto_telefono': '912345678', 'direccion': 'Calle 1',
            'solicitud_problema': 'Consulta', 'accion_ejecutada': 'Orientación',
        }, follow=True)
        self.assertContains(respuesta, 'ya cerró')
        self.assertFalse(Actividad.objects.exists())

    # --- REQ-OCT-05: si el usuario es el delegado, es «otra gestión» --------------------
    def test_req_oct_05_lo_pedido_por_el_delegado_no_suma(self):
        self._aprobada()
        del_delegado = self._aprobada(solicitante=self.solicitante_delegado)
        _, item = self._avance()
        self.assertEqual(item['avance_aprobado'], 1)
        self.assertEqual(del_delegado.motivos_sin_puntaje, [MOTIVO_USUARIO_DELEGADO])

    # --- REQ-OCT-06: las gestiones previas no dan punto --------------------------------
    def test_req_oct_06_gestion_previa_no_suma_y_se_registra_sin_item(self):
        self._aprobada(tipo_actividad=self.tipo_accion)
        previa = self._aprobada(tipo_actividad=self.tipo_previo)
        _, item = self._avance()
        self.assertEqual(item['avance_aprobado'], 1)
        self.assertEqual(previa.motivos_sin_puntaje, [MOTIVO_TIPO_SIN_PUNTAJE])

        respuesta = self._c(self.func).post('/personal/registrar-actividad/', {
            'funcionario_id': self.func.pk,
            'fecha_actividad': self.hoy.isoformat(), 'tipo_actividad_id': self.tipo_previo.pk,
            'solicitante_id': self.vecina.pk,
            'contacto_telefono': '912345678', 'direccion': 'Calle 1',
            'solicitud_problema': 'Invitar a la JJVV', 'accion_ejecutada': 'Correo enviado',
        })
        self.assertEqual(respuesta.status_code, 302)
        registrada = Actividad.objects.get(accion_ejecutada='Correo enviado')
        self.assertIsNone(registrada.item_medicion)

    # --- REQ-OCT-07: ausencias registradas por el delegado ajustan las metas -----------
    def test_req_oct_07_ausencia_ajusta_meta_y_objetivo_al_dia(self):
        dias_totales = (self.fin - self.inicio).days + 1  # 100
        AusenciaFuncionario.objects.create(
            funcionario=self.func, tipo='VACACIONES', registrado_por=self.delegado,
            fecha_inicio=self.inicio, fecha_termino=self.inicio + timedelta(days=49),
        )
        metricas, item = self._avance()
        self.assertEqual(metricas['dias_ausencia'], 50)
        self.assertEqual(item['meta_ajustada'], round(10 * (dias_totales - 50) / dias_totales, 2))
        self.assertTrue(item['meta_ajustada_por_ausencias'])
        transcurridos = (self.hoy - self.inicio).days + 1 - 50
        self.assertEqual(metricas['meta_esperada_pct'], round(transcurridos / 50 * 100, 2))

    def test_req_oct_07_delegado_registra_y_anula_ausencias_en_el_semaforo(self):
        cliente = self._c(self.delegado)
        datos = {
            'accion': 'registrar_ausencia', 'funcionario': self.func.pk, 'tipo': 'LICENCIA',
            'fecha_inicio': self.hoy.isoformat(), 'fecha_termino': (self.hoy + timedelta(days=2)).isoformat(),
        }
        self.assertEqual(cliente.post('/semaforo/', datos).status_code, 302)
        ausencia = AusenciaFuncionario.objects.get()
        self.assertEqual(ausencia.registrado_por, self.delegado)
        self.assertTrue(RegistroAuditoria.objects.filter(accion='REGISTRAR_AUSENCIA').exists())
        # Traslape rechazado; funcionario de otra delegación fuera de su alcance.
        self.assertContains(cliente.post('/semaforo/', datos), 'ya tiene una ausencia')
        otra = dict(datos, funcionario=self.func_b.pk)
        cliente.post('/semaforo/', otra)
        self.assertEqual(AusenciaFuncionario.objects.count(), 1)
        # El funcionario no puede registrar ausencias.
        self.assertNotEqual(self._c(self.func).post('/semaforo/', datos).status_code, 200)
        # Se anula con motivo, sin borrarse.
        cliente.post('/semaforo/', {'accion': 'anular_ausencia', 'ausencia_id': ausencia.pk,
                                    'motivo_anulacion': 'Ingresada por error'})
        ausencia.refresh_from_db()
        self.assertTrue(ausencia.anulada)
        self.assertEqual(AusenciaFuncionario.objects.count(), 1)

    def test_req_oct_07_no_se_ajusta_un_periodo_cerrado(self):
        cerrado = PeriodoMedicion.objects.create(
            nombre='Cerrado', fecha_inicio=date(2020, 1, 1), fecha_termino=date(2020, 3, 31),
        )
        PeriodoMedicion.objects.filter(pk=cerrado.pk).update(cerrado=True)
        ausencia = AusenciaFuncionario(
            funcionario=self.func, tipo='DIA_LIBRE', registrado_por=self.delegado,
            fecha_inicio=date(2020, 2, 3), fecha_termino=date(2020, 2, 3),
        )
        with self.assertRaises(ValidationError):
            ausencia.full_clean()

    # --- REQ-OCT-08: felicitaciones con respaldo, informadas por el delegado -----------
    def test_req_oct_08_felicitacion_exige_respaldo_y_canal(self):
        ajuste = AjusteIncentivo(
            funcionario=self.func, registrado_por=self.delegado, periodo=self.periodo,
            concepto=self.felicitacion, motivo='Carta de la JJVV', valor_porcentaje=10,
        )
        with self.assertRaises(ValidationError) as error:
            ajuste.full_clean()
        self.assertIn('respaldo', error.exception.message_dict)
        self.assertIn('canal_recepcion', error.exception.message_dict)

    def test_req_oct_08_solo_el_delegado_de_la_delegacion_la_informa(self):
        ajuste = AjusteIncentivo(
            funcionario=self.func, registrado_por=self.delegado_b, periodo=self.periodo,
            concepto=self.felicitacion, motivo='Carta', valor_porcentaje=10,
            canal_recepcion='DELEGACION', respaldo=_pdf(),
        )
        with self.assertRaises(ValidationError) as error:
            ajuste.full_clean()
        self.assertIn('concepto', error.exception.message_dict)

    def test_req_oct_08_delegado_informa_y_coordinacion_aprueba(self):
        cliente = self._c(self.delegado)
        self.assertEqual(cliente.get('/ajustes/').status_code, 200)
        respuesta = cliente.post('/ajustes/', {
            'periodo': self.periodo.pk, 'funcionario': self.func.pk, 'concepto': self.felicitacion.pk,
            'motivo': 'Carta de agradecimiento de la JJVV', 'canal_recepcion': 'DELEGACION',
            'respaldo': _pdf(),
        })
        self.assertEqual(respuesta.status_code, 302)
        ajuste = AjusteIncentivo.objects.get()
        self.assertEqual(ajuste.estado, 'PENDIENTE')
        self.assertTrue(ajuste.respaldo.name.startswith('respaldos_ajustes/NOR/'))
        # El delegado no aprueba; tampoco ve ni elige funcionarios de otra delegación.
        decidir = reverse('web_decidir_ajuste_incentivo', args=[ajuste.pk])
        self.assertEqual(cliente.post(decidir, {'decision': 'APROBAR'}).status_code, 403)
        respuesta = cliente.post('/ajustes/', {
            'periodo': self.periodo.pk, 'funcionario': self.func_b.pk, 'concepto': self.felicitacion.pk,
            'motivo': 'Otra', 'canal_recepcion': 'DELEGADO', 'respaldo': _pdf(),
        })
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(AjusteIncentivo.objects.count(), 1)
        # La coordinación no la registra (no aparece el concepto) pero sí la aprueba.
        coordinacion = self._c(self.coord)
        self.assertNotContains(coordinacion.get('/ajustes/'), f'<option value="{self.felicitacion.pk}"')
        coordinacion.post(decidir, {'decision': 'APROBAR'})
        ajuste.refresh_from_db()
        self.assertEqual(ajuste.estado, 'APROBADO')

    # --- REQ-OCT-09: el puntaje se ve como de equipo -----------------------------------
    def test_req_oct_09_puntaje_de_equipo_y_equilibrio(self):
        from sgr_app.services.calculos import puntaje_equipo

        def metricas(pk, nombre, puntaje, cumplimiento):
            return {
                'funcionario_id': pk, 'nombre_completo': nombre, 'cargo': 'Gestor',
                'total_ponderado_pct': puntaje,
                'items': [{'nombre': 'Atenciones', 'cumplimiento_pct': cumplimiento, 'tope_pct': 120.0}],
            }

        equipo = puntaje_equipo([metricas(1, 'Ana', 80.0, 150.0), metricas(2, 'Luis', 20.0, 20.0)])
        self.assertEqual(equipo['puntaje'], 50.0)
        self.assertEqual(equipo['brecha_pp'], 60.0)
        self.assertFalse(equipo['equilibrado'])
        self.assertEqual([i['nombre'] for i in equipo['bajo_promedio']], ['Luis'])
        self.assertEqual(equipo['items_debiles'][0]['cumplimiento_pct'], 70.0)  # (120 + 20) / 2, con tope
        self.assertEqual(sum(i['aporte_pct'] for i in equipo['integrantes']), 100.0)

    def test_req_oct_09_panel_del_delegado_y_ficha_muestran_el_equipo(self):
        self.func.first_name, self.func.last_name = 'Ana', 'Rojas'
        self.func.save()
        otro = Usuario.objects.create_user(
            username='o.otro', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO, delegacion=self.del_a,
            cargo=self.cargo, area_entidad=self.area, first_name='Luis', last_name='Soto',
        )
        panel = self._c(self.delegado).get('/dashboard/')
        self.assertContains(panel, 'Puntaje del equipo')
        self.assertContains(panel, 'Luis Soto')
        ficha = self._c(self.func).get(f'/personal/?id={self.func.pk}&periodo={self.periodo.pk}')
        self.assertContains(ficha, 'Puntaje del equipo')
        self.assertContains(ficha, 'aporta el')
        self.assertNotContains(ficha, otro.get_full_name())

    # --- REQ-OCT-10: indicadores de «registro solo para cumplir» ----------------------
    def test_req_oct_10_indicadores_de_registro_en_bloque(self):
        from sgr_app.services.reglas_matriz import indicadores_registro, motivos_registro_sospechoso

        for _ in range(6):  # realizadas hace 3 días e ingresadas hoy
            self._aprobada(fecha=self.hoy - timedelta(days=3))
        indicadores = indicadores_registro(self.func, self.hoy)
        self.assertEqual((indicadores['total'], indicadores['atrasadas']), (6, 6))
        self.assertEqual(indicadores['pct_atrasadas'], 100.0)
        self.assertEqual(len(motivos_registro_sospechoso(indicadores, 50)), 1)
        # Con pocas actividades no alerta; con 3 días al máximo diario sí.
        self.assertEqual(motivos_registro_sospechoso(dict(indicadores, total=4), 50), [])
        al_maximo = dict(indicadores, total=0, dias_al_maximo=3)
        self.assertIn('máximo diario', motivos_registro_sospechoso(al_maximo, 50)[0])

    def test_req_oct_10_alerta_para_la_supervision_y_no_para_el_funcionario(self):
        for _ in range(6):
            self._aprobada(fecha=self.hoy - timedelta(days=3))
        url = f'/alertas/?periodo={self.periodo.pk}'
        self.assertContains(self._c(self.delegado).get(url), 'Patrón de registro para revisar')
        self.assertNotContains(self._c(self.func).get(url), 'Patrón de registro para revisar')
        # El semáforo del delegado también marca a quien conviene revisar.
        self.assertContains(self._c(self.delegado).get('/semaforo/'), 'Revisar registro')
