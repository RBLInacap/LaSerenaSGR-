"""R6 (Actividad 5): pruebas de interfaz en un navegador real (Playwright + Chromium).

Las 522 pruebas automáticas validaban el servidor, pero no lo que dibuja el
navegador, y por eso no detectaron DEF-08, DEF-10 ni DEF-11. Estas pruebas abren
las pantallas como lo haría un funcionario y fallan si se reintroduce
cualquiera de los tres defectos:

- DEF-08: registrar una actividad con foto termina en "Server Error (500)".
- DEF-10: la ventana "Cambiar estado" de la Planilla queda dentro de la tabla,
  deformada y tapada por el fondo gris.
- DEF-11: el tablero muestra un compromiso en una columna distinta de su estado.

Requisitos: `pip install playwright` y `playwright install --with-deps chromium`
(lo hace el CI). Sin Playwright, las pruebas se omiten. Bootstrap se carga desde
su CDN, así que el navegador necesita internet.

Ejecutar solo estas pruebas: python manage.py test sgr_app --tag navegador
"""

import io
import os
import re
import tempfile
import unittest
from datetime import date, timedelta

from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import Client, override_settings, tag
from django.utils import timezone
from PIL import Image

from sgr_app.models import (
    Actividad, Area, Cargo, CompromisoAgenda, Delegacion, Evidencia, ItemMedicion, PeriodoMedicion,
    Solicitante, Usuario,
)

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:  # pragma: no cover - el CI instala Playwright
    expect = sync_playwright = None

ESPERA_MS = 15000


def _png():
    imagen = io.BytesIO()
    Image.new('RGB', (32, 32), 'red').save(imagen, format='PNG')
    return imagen.getvalue()


@tag('navegador')
@unittest.skipUnless(sync_playwright, 'Playwright no está instalado (pip install playwright).')
@override_settings(SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False, SECURE_SSL_REDIRECT=False)
class InterfazNavegadorTests(StaticLiveServerTestCase):
    @classmethod
    def setUpClass(cls):
        # Playwright corre su propio ciclo de eventos; el servidor de prueba usa el ORM síncrono.
        os.environ.setdefault('DJANGO_ALLOW_ASYNC_UNSAFE', 'true')
        super().setUpClass()
        cls.playwright = sync_playwright().start()
        cls.navegador = cls.playwright.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.navegador.close()
        cls.playwright.stop()
        super().tearDownClass()

    def setUp(self):
        self.media = tempfile.TemporaryDirectory()
        self.addCleanup(self.media.cleanup)
        ajustes = override_settings(MEDIA_ROOT=self.media.name)
        ajustes.enable()
        self.addCleanup(ajustes.disable)

        hoy = timezone.localdate()
        mes = ((hoy.month - 1) // 3) * 3 + 1
        inicio = date(hoy.year, mes, 1)
        fin = (date(hoy.year + (mes == 10), 1 if mes == 10 else mes + 3, 1)) - timedelta(days=1)
        self.hoy = hoy
        self.delegacion = Delegacion.objects.create(nombre='Delegación Navegador', codigo='NAV')
        area = Area.objects.create(nombre='Área Navegador')
        cargo = Cargo.objects.create(nombre='Gestor Navegador', area=area)
        self.funcionario = Usuario.objects.create_user(
            username='func.navegador', first_name='Mirna', password='TestPassword123!',
            rol=Usuario.Rol.FUNCIONARIO, cargo=cargo, delegacion=self.delegacion, area_entidad=area,
        )
        self.periodo = PeriodoMedicion.objects.create(nombre='Trimestre navegador', fecha_inicio=inicio, fecha_termino=fin)
        self.item = ItemMedicion.objects.create(
            cargo=cargo, periodo=self.periodo, nombre_item='Atención de terreno', meta_cuantitativa=10, ponderador=100,
        )
        self.solicitante = Solicitante.objects.create(
            run='11.111.111-1', nombre='Juan', apellido='Pérez', tipo_solicitante='VECINO', telefono='+56923756398',
        )
        self.pagina = self._pagina_con_sesion(self.funcionario)

    def _pagina_con_sesion(self, usuario):
        client = Client()
        client.force_login(usuario)
        contexto = self.navegador.new_context(locale='es-CL')
        contexto.add_cookies([{
            'name': 'sessionid', 'value': client.cookies['sessionid'].value, 'url': self.live_server_url,
        }])
        self.addCleanup(contexto.close)
        pagina = contexto.new_page()
        pagina.set_default_timeout(ESPERA_MS)
        return pagina

    def _ir(self, ruta):
        respuesta = self.pagina.goto(f'{self.live_server_url}{ruta}')
        self.assertLess(respuesta.status, 500, f'{ruta} respondió {respuesta.status}')
        return respuesta

    # ------------------------------------------------------------------
    def test_registrar_actividad_con_foto(self):
        """DEF-08: el registro con foto se guarda y no termina en error 500."""
        pagina = self.pagina
        self._ir('/actividad-diaria/registrar-actividad/')
        pagina.wait_for_selector(f'select[name="item_medicion_id"] option[value="{self.item.pk}"]', state='attached')
        pagina.fill('input[name="fecha_actividad"]', self.hoy.isoformat())
        pagina.select_option('select[name="item_medicion_id"]', str(self.item.pk))
        pagina.select_option('select[name="solicitante_id"]', str(self.solicitante.pk))
        pagina.fill('input[name="contacto_telefono"]', '923756398')
        pagina.fill('#direccion', 'Calle de prueba 123')
        pagina.fill('#problema', 'Luminaria apagada')
        pagina.fill('#accion', 'Se inspeccionó el poste')
        crear_compromiso = pagina.locator('input[name="crear_compromiso"]')
        if crear_compromiso.count() and crear_compromiso.is_checked():
            crear_compromiso.uncheck()
        pagina.set_input_files('#fotos', files=[{'name': 'foto.png', 'mimeType': 'image/png', 'buffer': _png()}])

        with pagina.expect_navigation():
            pagina.click('form[enctype="multipart/form-data"] button[type="submit"]')

        self.assertNotIn('Server Error', pagina.content())
        actividad = Actividad.objects.get(funcionario=self.funcionario)
        self.assertEqual(actividad.actividad_solicitud, 'Luminaria apagada')
        self.assertEqual(Evidencia.objects.filter(actividad=actividad).count(), 1)

    def test_cambiar_estado_desde_la_planilla_y_verlo_en_el_tablero(self):
        """DEF-10: la ventana se ve completa y funciona. DEF-11: el tablero refleja el estado guardado."""
        actividad = Actividad.objects.create(
            funcionario=self.funcionario, delegacion=self.delegacion, item_medicion=self.item,
            fecha_actividad=self.hoy, actividad_solicitud='Calle con bache', accion_ejecutada='Inspección',
        )
        Evidencia.objects.create(actividad=actividad, estado=Evidencia.Estado.PENDIENTE)
        compromiso = CompromisoAgenda.objects.create(
            solicitante='Junta de vecinos', territorio='Sector Norte', delegacion=self.delegacion,
            responsable=self.funcionario, creado_por=self.funcionario, actividad=actividad,
            fecha_comprometida=min(self.hoy + timedelta(days=3), self.periodo.fecha_termino),
            estado=CompromisoAgenda.Estado.EN_PROCESO, descripcion='Reparar bache',
        )
        pagina = self.pagina
        self._ir('/tubo/')

        pagina.click(f'button[data-bs-target="#modalEstadoFila{compromiso.pk}"]')
        ventana = pagina.locator(f'#modalEstadoFila{compromiso.pk}')
        ventana.locator('.modal-dialog').wait_for(state='visible')
        # DEF-10: la ventana está fuera de la tabla (en el cuerpo de la página) y sobre el fondo gris.
        self.assertTrue(pagina.evaluate(
            f"document.getElementById('modalEstadoFila{compromiso.pk}').parentElement === document.body"
        ))
        self.assertTrue(pagina.evaluate(f"""() => {{
            const ventana = document.querySelector('#modalEstadoFila{compromiso.pk} .modal-content');
            const caja = ventana.getBoundingClientRect();
            const encima = document.elementFromPoint(caja.left + caja.width / 2, caja.top + caja.height / 2);
            return caja.width > 250 && ventana.contains(encima);
        }}"""))

        ventana.locator('select[name="estado"]').select_option('PENDIENTE')
        ventana.locator('textarea[name="observacion"]').fill('Queda pendiente de materiales')
        with pagina.expect_navigation():
            ventana.locator('button[type="submit"]').click()

        compromiso.refresh_from_db()
        self.assertEqual(compromiso.estado, CompromisoAgenda.Estado.PENDIENTE)

        # DEF-11: en el tablero aparece en la columna de su estado guardado.
        pagina.click('[data-bs-target="#tab-kanban"]')
        pendiente = pagina.locator('#tab-kanban .sgr-columna', has=pagina.locator('h2', has_text='Pendiente'))
        en_proceso = pagina.locator('#tab-kanban .sgr-columna', has=pagina.locator('h2', has_text='En proceso'))
        pendiente.wait_for(state='visible')
        self.assertIn(f'#{compromiso.pk}', pendiente.inner_text())
        self.assertNotIn(f'#{compromiso.pk}', en_proceso.inner_text())

    # ------------------------------------------------------------------
    def _recorrer_sin_bloqueos(self, usuario, rutas):
        """Abre cada ruta y devuelve los bloqueos de la CSP y los errores de JavaScript."""
        pagina = self._pagina_con_sesion(usuario) if usuario else self.navegador.new_page()
        if not usuario:
            self.addCleanup(pagina.close)
        problemas = []
        pagina.on('console', lambda m: problemas.append(f'{pagina.url}: {m.text}')
                  if m.type == 'error' and 'Content Security Policy' in m.text else None)
        pagina.on('pageerror', lambda e: problemas.append(f'{pagina.url}: {e}'))
        for ruta in rutas:
            respuesta = pagina.goto(f'{self.live_server_url}{ruta}')
            self.assertLess(respuesta.status, 400, f'{ruta} respondió {respuesta.status}')
            self.assertIn(ruta.split('?')[0], pagina.url, f'{ruta} redirigió a {pagina.url}')
            pagina.wait_for_load_state('load')
        return pagina, problemas

    def test_las_pantallas_no_tienen_scripts_bloqueados_por_la_csp(self):
        """Observación 9.7 (Evaluación 4): sin 'unsafe-inline', ningún script queda bloqueado."""
        admin = Usuario.objects.create_user(
            username='admin.navegador', password='TestPassword123!', rol=Usuario.Rol.ADMINISTRADOR,
        )
        delegado = Usuario.objects.create_user(
            username='delegado.navegador', password='TestPassword123!', rol=Usuario.Rol.DELEGADO,
            delegacion=self.delegacion,
        )
        problemas = []
        problemas += self._recorrer_sin_bloqueos(None, ['/login/'])[1]
        problemas += self._recorrer_sin_bloqueos(delegado, ['/dashboard/'])[1]
        problemas += self._recorrer_sin_bloqueos(admin, [
            '/dashboard/', '/semaforo/', '/verificacion/', '/casos-sociales/', '/tubo/crear/',
            '/mantenedores/metas-funcionario/', '/mantenedores/ponderaciones/',
        ])[1]
        pagina, propios = self._recorrer_sin_bloqueos(self.funcionario, [
            '/actividad-diaria/registrar-actividad/', '/actividad-diaria/registrar-solicitante/',
            '/terreno/', '/tubo/', '/personal/',
        ])
        problemas += propios

        # El atributo onerror de la foto de /personal/ se reemplazó por data-respaldo (static/js/eventos.js).
        pagina.evaluate("document.getElementById('modalFotoImg').src = '/no-existe.png'")
        # Se espera con un localizador: wait_for_function evalúa texto en la página y la CSP
        # (sin 'unsafe-eval') lo bloquea.
        expect(pagina.locator('#modalFotoImg')).to_have_attribute('src', re.compile(r'evidencia_terreno_placeholder\.svg$'))

        self.assertEqual(problemas, [])

    def test_filtro_con_envio_automatico_sin_onchange(self):
        """Observación 9.7: el select con data-autoenviar envía el formulario al cambiar."""
        admin = Usuario.objects.create_user(
            username='admin.filtro', password='TestPassword123!', rol=Usuario.Rol.ADMINISTRADOR,
        )
        pagina, _ = self._recorrer_sin_bloqueos(admin, ['/verificacion/'])
        with pagina.expect_navigation():
            pagina.select_option('select[name="delegacion_id"]', str(self.delegacion.pk))
        self.assertIn(f'delegacion_id={self.delegacion.pk}', pagina.url)
