"""Contador de días restantes del trimestre en el encabezado de cada panel."""
from datetime import date
from unittest import mock

from django.test import Client, TestCase, override_settings
from django.urls import reverse

from sgr_app.models import Delegacion, Usuario

PASSWORD = 'TestPassword123!'


@override_settings(TWO_FACTOR_REQUIRED_ROLES=[])
class ContadorTrimestreTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        delegacion = Delegacion.objects.create(nombre='Centro', codigo='CEN')
        cls.usuarios = {
            'admin': Usuario.objects.create_user(
                username='c.admin', password=PASSWORD, rol=Usuario.Rol.ADMINISTRADOR,
            ),
            'coordinador': Usuario.objects.create_user(
                username='c.coord', password=PASSWORD, rol=Usuario.Rol.COORDINADOR,
            ),
            'delegado': Usuario.objects.create_user(
                username='c.del', password=PASSWORD, rol=Usuario.Rol.DELEGADO, delegacion=delegacion,
            ),
            'funcionario': Usuario.objects.create_user(
                username='c.func', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO, delegacion=delegacion,
            ),
        }

    def _panel(self, usuario, hoy):
        client = Client()
        client.force_login(usuario)
        with mock.patch('django.utils.timezone.localdate', return_value=hoy):
            respuesta = client.get(reverse('web_dashboard'))
        self.assertEqual(respuesta.status_code, 200)
        return respuesta.content.decode()

    def test_todos_los_paneles_muestran_los_dias_restantes(self):
        # 25/11/2026: 4° trimestre (01/10 al 31/12, 92 días); hoy es el día 56.
        for nombre, usuario in self.usuarios.items():
            with self.subTest(perfil=nombre):
                html = self._panel(usuario, date(2026, 11, 25))
                self.assertIn('class="sgr-contador-numero">36</span>', html)
                self.assertIn('días para el cierre del trimestre', html)
                self.assertIn('Día 56 de 92', html)
                self.assertIn('del 01/10/2026 al 31/12/2026', html)

    def test_ultimo_dia_del_trimestre(self):
        html = self._panel(self.usuarios['funcionario'], date(2026, 12, 31))
        self.assertIn('Hoy cierra el trimestre', html)
        self.assertIn('Día 92 de 92', html)

    def test_usa_el_mismo_calculo_que_el_semaforo(self):
        client = Client()
        client.force_login(self.usuarios['admin'])
        with mock.patch('django.utils.timezone.localdate', return_value=date(2026, 11, 25)):
            respuesta = client.get(reverse('web_dashboard'))
        self.assertIs(respuesta.context['dias_periodo'], respuesta.context['comunal']['info_tiempo'])

    def test_sin_resumen_comunal_el_contador_se_calcula_aparte(self):
        with mock.patch('sgr_app.web_views._resumen_comunal_visible', return_value=None):
            html = self._panel(self.usuarios['coordinador'], date(2026, 11, 25))
        self.assertIn('class="sgr-contador-numero">36</span>', html)

    def test_barra_superior_simple(self):
        html = self._panel(self.usuarios['admin'], date(2026, 11, 25))
        self.assertIn('4° Trimestre 2026', html)
        self.assertIn('title="4° Trimestre (Octubre - Diciembre) - 2026"', html)
        self.assertIn('Matriz SGR', html)
        # El botón de la cuenta nombra a la persona aunque el nombre visible se oculte en el celular.
        self.assertIn('class="visually-hidden">c.admin, Administrador. Abrir menú de la cuenta', html)

    def test_queda_un_dia_en_singular(self):
        html = self._panel(self.usuarios['admin'], date(2026, 12, 30))
        self.assertIn('día para el cierre del trimestre', html)
        self.assertNotIn('días para el cierre', html)
