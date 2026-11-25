"""Brechas encontradas al comparar el sistema con la matriz Excel del 3.er trimestre 2026.

Cada prueba indica el ítem EXC de CHECKLIST_REQUISITOS_SGR.md que verifica.
"""
from datetime import timedelta

from django.core.management import call_command
from django.test import Client, TestCase
from django.utils import timezone

from sgr_app.models import (
    Area,
    AtencionSocial,
    AusenciaFuncionario,
    CartaSeguimiento,
    CasoSocial,
    Delegacion,
    DevolucionInformeSocial,
    ItemMedicion,
    PeriodoMedicion,
    RegistroAuditoria,
    TipoActividad,
    TipoAtencionSocial,
    Usuario,
)

PASSWORD = 'TestPassword123!'


class BrechasExcelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.hoy = timezone.localdate()
        cls.del_a = Delegacion.objects.create(nombre='Delegación Las Compañías', codigo='CIA')
        cls.del_b = Delegacion.objects.create(nombre='Delegación La Antena', codigo='ANT')
        cls.area_social = Area.objects.create(nombre='Social')
        TipoAtencionSocial.objects.create(area=cls.area_social, nombre='Orientación')
        crear = Usuario.objects.create_user
        cls.coord = crear(username='e.coord', password=PASSWORD, rol=Usuario.Rol.COORDINADOR)
        cls.delegado = crear(username='e.delegado', password=PASSWORD, rol=Usuario.Rol.DELEGADO,
                             delegacion=cls.del_a)
        cls.func = crear(username='e.func', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO,
                         delegacion=cls.del_a)
        cls.social = crear(username='e.social', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO,
                           delegacion=cls.del_a, area_entidad=cls.area_social)
        cls.func_b = crear(username='e.func.b', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO,
                           delegacion=cls.del_b)
        cls.consulta = crear(username='e.consulta', password=PASSWORD, rol=Usuario.Rol.CONSULTA)

    def _c(self, usuario):
        cliente = Client()
        cliente.force_login(usuario)
        return cliente

    # --- EXC-04 y EXC-05: ítems, metas y ponderadores de la matriz Excel ------------
    def test_exc_04_05_matriz_excel_cargada(self):
        periodo = PeriodoMedicion.objects.create(
            nombre='T actual', fecha_inicio=self.hoy - timedelta(days=10), fecha_termino=self.hoy + timedelta(days=80),
        )
        call_command('cargar_matriz_municipal', periodo=periodo.pk, verbosity=0)
        seguridad = ItemMedicion.objects.filter(cargo__nombre='Gestor de seguridad', periodo=periodo)
        self.assertEqual(seguridad.count(), 7)
        self.assertEqual(sum(i.ponderador for i in seguridad), 100)
        self.assertTrue(TipoActividad.objects.filter(area__nombre='Seguridad', nombre='Gestión de mediación').exists())
        atencion = ItemMedicion.objects.get(
            cargo__nombre='Territorial OO.CC.', periodo=periodo,
            nombre_item='Atención de usuario teléfono y presencial',
        )
        self.assertEqual((atencion.meta_cuantitativa, atencion.ponderador), (60, 15))
        social = ItemMedicion.objects.get(
            cargo__nombre='Gestor social', periodo=periodo, nombre_item='Atención social a usuario presencial',
        )
        self.assertEqual(social.meta_cuantitativa, 90)
        for cargo in ('Territorial OO.CC.', 'Gestor social', 'Apoyo administrativo', 'Coordinador DISERCO',
                      'Planificación y control', 'Proyectos y compras'):
            total = sum(ItemMedicion.objects.filter(cargo__nombre=cargo, periodo=periodo).values_list('ponderador', flat=True))
            self.assertEqual(total, 100, cargo)

    # --- EXC-06: ausencias por emergencia y días compensatorios ---------------------
    def test_exc_06_ausencias_emergencia_y_compensatorio(self):
        respuesta = self._c(self.delegado).post('/semaforo/', {
            'accion': 'registrar_ausencia', 'funcionario': self.func.pk, 'tipo': 'COMPENSATORIO',
            'fecha_inicio': self.hoy.isoformat(), 'fecha_termino': self.hoy.isoformat(),
        })
        self.assertEqual(respuesta.status_code, 302)
        self.assertEqual(AusenciaFuncionario.objects.get().get_tipo_display(), 'Día compensatorio')
        self.assertIn('EMERGENCIA', AusenciaFuncionario.Tipo.values)

    # --- EXC-03: informe social, devoluciones y tiempos de respuesta ----------------
    def test_exc_03_tiempos_de_respuesta_y_devoluciones(self):
        apertura = self.hoy - timedelta(days=20)
        caso = CasoSocial.objects.create(
            codigo_caso='C-1', persona_anonimizada='Usuaria A', delegacion=self.del_a, fecha_apertura=apertura,
        )
        primera = AtencionSocial.objects.create(caso=caso, etapa=1, funcionario=self.social,
                                                tipo_atencion='Orientación', detalle='d', resultado='r',
                                                fecha_visita_programada=self.hoy)
        segunda = AtencionSocial.objects.create(caso=caso, etapa=2, funcionario=self.social,
                                                tipo_atencion='Orientación', detalle='d', resultado='r',
                                                fecha_visita=self.hoy)
        # Caso histórico: las fechas pasadas se fijan directamente en la base.
        AtencionSocial.objects.filter(pk=primera.pk).update(fecha_visita_programada=apertura + timedelta(days=2))
        AtencionSocial.objects.filter(pk=segunda.pk).update(fecha_visita=apertura + timedelta(days=5))
        cliente = self._c(self.social)
        cliente.post('/casos-sociales/', {
            'action': 'registrar_informe', 'caso_id': caso.pk,
            'fecha': (apertura + timedelta(days=9)).isoformat(),
        })
        caso.refresh_from_db()
        self.assertEqual(caso.fecha_entrega_informe, apertura + timedelta(days=9))
        tiempos = {t['clave']: t['dias'] for t in caso.tiempos_respuesta}
        self.assertEqual(
            (tiempos['ingreso_programada'], tiempos['programada_visita'], tiempos['visita_informe']), (2, 3, 4),
        )
        self.assertIsNone(tiempos['ingreso_beneficio'])
        for numero in range(1, 5):
            cliente.post('/casos-sociales/', {'action': 'registrar_devolucion', 'caso_id': caso.pk,
                                              'motivo': f'Falta antecedente {numero}'})
        self.assertEqual(DevolucionInformeSocial.objects.filter(caso=caso).count(), 3)  # máximo 3
        pagina = cliente.get('/casos-sociales/')
        estadisticas = pagina.context['estadisticas_sociales']
        self.assertEqual((estadisticas['devueltos_1ra'], estadisticas['devueltos_2da']), (1, 1))
        self.assertContains(pagina, 'Visita → informe')
        # Fecha futura rechazada.
        cliente.post('/casos-sociales/', {'action': 'registrar_informe', 'caso_id': caso.pk,
                                          'fecha': (self.hoy + timedelta(days=1)).isoformat()})
        caso.refresh_from_db()
        self.assertEqual(caso.fecha_entrega_informe, apertura + timedelta(days=9))

    # --- EXC-02: cartas de Oficina de Partes -----------------------------------------
    def test_exc_02_registrar_y_seguir_cartas(self):
        cliente = self._c(self.func)
        respuesta = cliente.post('/cartas/registrar/', {
            'fecha': self.hoy.isoformat(), 'numero': '10093', 'delegacion': self.del_a.pk, 'para': 'Alcaldesa',
            'remite': 'JJ.VV. Villa Norte', 'fono_contacto': '912345678', 'actividad_tema': 'Solicita poda',
            'estado': 'EN PROCESO', 'pronunciamiento': 'DELEGADO',
        })
        self.assertRedirects(respuesta, '/cartas/')
        carta = CartaSeguimiento.objects.get()
        self.assertEqual((carta.registrado_por, carta.fono_contacto), (self.func, '+56912345678'))
        self.assertTrue(carta.abierta)
        self.assertTrue(RegistroAuditoria.objects.filter(accion='REGISTRAR_CARTA').exists())
        datos = {
            'fecha': self.hoy.isoformat(), 'numero': '10093', 'delegacion': self.del_a.pk, 'para': 'Alcaldesa',
            'remite': 'JJ.VV. Villa Norte', 'actividad_tema': 'Solicita poda', 'estado': 'FINALIZADA',
            'pronunciamiento': 'DELEGADO', 'derivada_a': 'DISERCO',
        }
        self.assertRedirects(cliente.post(f'/cartas/{carta.pk}/', datos), '/cartas/')
        carta.refresh_from_db()
        self.assertFalse(carta.abierta)
        # Otra delegación no la ve; la coordinación sí; el perfil de consulta no entra.
        self.assertNotContains(self._c(self.func_b).get('/cartas/'), 'Villa Norte')
        self.assertEqual(self._c(self.func_b).get(f'/cartas/{carta.pk}/').status_code, 404)
        self.assertContains(self._c(self.coord).get('/cartas/'), 'Villa Norte')
        self.assertEqual(self._c(self.consulta).get('/cartas/').status_code, 403)
        exportado = self._c(self.delegado).get('/cartas/?formato=csv')
        self.assertEqual(exportado['Content-Type'], 'text/csv; charset=utf-8')
