"""Menú lateral agrupado por funcionalidad: mismo orden para todos, permisos sin cambios."""
import re

from django.test import Client, TestCase

from sgr_app.menu_lateral import MENU_GRUPOS
from sgr_app.models import Area, Cargo, Delegacion, TipoAtencionSocial, Usuario

PASSWORD = 'TestPassword123!'
ORDEN_GRUPOS = [titulo for _clave, titulo, _opciones in MENU_GRUPOS]


def _texto(fragmento):
    return re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', fragmento)).strip()


class MenuLateralTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.cen = Delegacion.objects.create(nombre='Centro', codigo='CEN')
        social = Area.objects.create(nombre='Social')
        TipoAtencionSocial.objects.create(area=social, nombre='Orientación')
        pyc = Cargo.objects.create(nombre='Planificación y control', ve_equipo=True)
        crear = Usuario.objects.create_user
        cls.usuarios = {
            'admin': Usuario.objects.create_superuser(username='m.admin', password=PASSWORD,
                                                      rol=Usuario.Rol.ADMINISTRADOR),
            'coord': crear(username='m.coord', password=PASSWORD, rol=Usuario.Rol.COORDINADOR),
            'delegado': crear(username='m.del', password=PASSWORD, rol=Usuario.Rol.DELEGADO, delegacion=cls.cen),
            'func': crear(username='m.func', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO, delegacion=cls.cen),
            'social': crear(username='m.social', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO,
                            delegacion=cls.cen, area_entidad=social),
            'pyc': crear(username='m.pyc', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO,
                         delegacion=cls.cen, cargo=pyc),
            'consulta': crear(username='m.cons', password=PASSWORD, rol=Usuario.Rol.CONSULTA),
        }

    def _html(self, perfil, ruta='/dashboard/'):
        cliente = Client()
        cliente.force_login(self.usuarios[perfil])
        respuesta = cliente.get(ruta)
        self.assertEqual(respuesta.status_code, 200)
        return respuesta.content.decode().split('<nav aria-labelledby="appSidebarLabel">')[1].split('</nav>')[0]

    def _grupos(self, perfil):
        nav = self._html(perfil)
        return [_texto(t) for t in re.findall(r'<span class="sgr-nav-titulo"[^>]*>(.*?)</span>', nav)]

    def _opciones(self, perfil, ruta='/dashboard/'):
        nav = self._html(perfil, ruta)
        return [_texto(e) for e in re.findall(r'class="sgr-nav-link[^"]*"[^>]*>(.*?)</(?:a|button)>', nav, re.S)]

    def test_grupos_en_el_mismo_orden_para_todos_los_perfiles(self):
        self.assertEqual(self._grupos('admin'), ORDEN_GRUPOS)
        for perfil in self.usuarios:
            with self.subTest(perfil=perfil):
                grupos = self._grupos(perfil)
                self.assertEqual(grupos, [g for g in ORDEN_GRUPOS if g in grupos])
                self.assertEqual(grupos[0], 'Inicio')

    def test_rotulo_del_panel_segun_el_rol(self):
        self.assertEqual(self._opciones('admin')[0], 'Panel Administrador')
        self.assertEqual(self._opciones('coord')[0], 'Panel Coordinador')
        self.assertEqual(self._opciones('delegado')[0], 'Panel Delegado')
        self.assertEqual(self._opciones('func')[0], 'Panel Funcionario')
        self.assertEqual(self._opciones('consulta')[0], 'Panel de Consulta')

    def test_recorrido_del_trabajo(self):
        # Ciclo real: pendiente → registro en terreno → seguimiento → comunidad → validar → resultados.
        self.assertEqual(ORDEN_GRUPOS, ['Inicio', 'Registro en terreno', 'Seguimiento', 'Comunidad',
                                        'Revisión', 'Resultados', 'Administración'])
        admin = self._opciones('admin')
        self.assertEqual(admin[1:4], ['Alertas operativas', 'Actividad diaria', 'Evidencias de terreno'])
        self.assertEqual(admin[4:9], ['Tubo de trabajo', 'Casos sociales', 'Cartas', 'Regalos niños', 'Consultas'])
        self.assertEqual(admin[-3:], ['Mantenedores', 'Auditoría', 'Incidentes'])
        self.assertLess(admin.index('Validar evidencias'), admin.index('Ficha personal'))
        self.assertLess(admin.index('Ficha personal'), admin.index('Semáforo al día'))

    def test_grupos_vacios_no_aparecen(self):
        self.assertNotIn('Administración', self._grupos('func'))
        self.assertIn('Resultados', self._grupos('pyc'))  # Fortalezas del equipo (DES-03)
        self.assertIn('Fortalezas del equipo', self._opciones('pyc'))

    def test_los_permisos_no_cambian(self):
        func = self._opciones('func')
        for ajena in ('Mantenedores', 'Validar evidencias', 'Auditoría', 'Casos sociales', 'Semáforo al día'):
            self.assertNotIn(ajena, func)
        consulta = self._opciones('consulta')
        for ajena in ('Actividad diaria', 'Evidencias de terreno', 'Cartas', 'Regalos niños', 'Consultas'):
            self.assertNotIn(ajena, consulta)
        self.assertEqual(self._opciones('social').count('Casos sociales'), 1)
        coord = self._html('coord', '/mantenedores/cargos/')
        self.assertNotIn('Conceptos de ajuste', coord)
        self.assertIn('Conceptos de ajuste', self._html('admin', '/mantenedores/cargos/'))

    def test_submenu_abierto_en_sus_paginas_y_cerrado_en_las_demas(self):
        nav = self._html('admin', '/mantenedores/cargos/crear/')
        self.assertIn('class="collapse show" id="submenu-mantenedores"', nav)
        self.assertIn('class="sgr-subnav-link active" href="/mantenedores/cargos/" aria-current="page"', nav)
        self.assertIn('class="collapse" id="submenu-actividad"', nav)
        nav = self._html('admin', '/semaforo/')
        self.assertIn('class="collapse" id="submenu-mantenedores"', nav)
        self.assertEqual(nav.count('aria-current="page"'), 1)
        self.assertIn('href="/semaforo/" aria-current="page"', nav)
