"""Errores informados en «cosas por arreglar» (revisión en AWS, diciembre 2026)."""
import io
import re
import tempfile
from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from sgr_app.forms import CompromisoAgendaForm
from sgr_app.periodos import get_periodo_trimestre_actual
from sgr_app.menu_lateral import ACTIVIDAD_DIARIA, MANTENEDORES, MENU_GRUPOS
from sgr_app.models import (
    Actividad, Area, AtencionSocial, CasoSocial, Delegacion, Evidencia, PeriodoMedicion,
    Territorio, TipoAtencionSocial, Usuario,
)

PASSWORD = 'TestPassword123!'


def _foto(nombre='foto.jpg'):
    buffer = io.BytesIO()
    Image.new('RGB', (40, 40), (200, 30, 30)).save(buffer, format='JPEG')
    return SimpleUploadedFile(nombre, buffer.getvalue(), content_type='image/jpeg')


class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        hoy = timezone.localdate()
        trimestre, _ = get_periodo_trimestre_actual()
        cls.periodo = PeriodoMedicion.objects.create(
            nombre='Trimestre actual', fecha_inicio=trimestre.fecha_inicio, fecha_termino=trimestre.fecha_termino,
        )
        cls.centro = Delegacion.objects.create(nombre='Centro', codigo='CEN')
        cls.mar = Delegacion.objects.create(nombre='Avenida del Mar', codigo='ADM')
        cls.admin = Usuario.objects.create_superuser(
            username='c.admin', password=PASSWORD, rol=Usuario.Rol.ADMINISTRADOR,
        )
        cls.func = Usuario.objects.create_user(
            username='c.func', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO, delegacion=cls.centro,
        )
        cls.func_mar = Usuario.objects.create_user(
            username='c.func.mar', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO, delegacion=cls.mar,
        )
        # Primer funcionario por orden: antes la vuelta sin ?id= caía en su ficha.
        cls.actividad = Actividad.objects.create(
            funcionario=cls.func, delegacion=cls.centro, fecha_actividad=hoy,
            actividad_solicitud='Atención de usuario', contacto_nombre='Elena',
        )

    def _cliente(self, usuario):
        cliente = Client()
        cliente.force_login(usuario)
        return cliente


class MenuActivoTests(TestCase):
    """Error 7: «Incentivos y penalizaciones» no se marcaba al estar en su página."""

    def test_cada_opcion_del_menu_se_marca_en_su_propia_pagina(self):
        enlaces = []
        for _clave, _titulo, opciones in MENU_GRUPOS:
            enlaces.extend(opciones)
        for _titulo, seccion in MANTENEDORES + ACTIVIDAD_DIARIA:
            enlaces.extend(seccion)
        for enlace in enlaces:
            if enlace['url']:
                with self.subTest(opcion=enlace['etiqueta']):
                    self.assertTrue(enlace['activo'](enlace['url']))

    def test_incentivos_resaltado_en_la_pagina_de_ajustes(self):
        admin = Usuario.objects.create_superuser(username='m.a', password=PASSWORD, rol=Usuario.Rol.ADMINISTRADOR)
        cliente = Client()
        cliente.force_login(admin)
        html = cliente.get(reverse('web_ajustes_incentivo')).content.decode()
        activo = re.search(r'<a[^>]*aria-current="page"[^>]*>(.*?)</a>', html, re.S)
        self.assertIsNotNone(activo)
        self.assertIn('Incentivos y penalizaciones', activo.group(1))


class TuboPestanasTests(Base):
    """Error 8: la barra de pestañas flotaba sobre la planilla al desplazarse."""

    def test_pestanas_no_son_flotantes(self):
        html = self._cliente(self.admin).get(reverse('web_tubo')).content.decode()
        barra = html.split('id="tuboTabs"')[0].rsplit('<div', 1)[1]
        self.assertNotIn('sticky', barra)


class CompromisoPorDelegacionTests(Base):
    """Error 5: las listas del compromiso dependen de la delegación."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        Territorio.objects.create(nombre='El Faro', delegacion=cls.mar)
        Territorio.objects.create(nombre='Barrio Estación', delegacion=cls.centro)
        Territorio.objects.create(nombre='Comunal', delegacion=None)

    def test_opciones_llevan_su_delegacion(self):
        html = self._cliente(self.admin).get(reverse('web_crear_compromiso')).content.decode()
        self.assertIn('data-delegacion-origen', html)
        self.assertRegex(html, rf'value="El Faro"[^>]*data-delegacion="{self.mar.pk}"')
        self.assertRegex(html, r'value="Comunal"[^>]*data-delegacion=""')
        self.assertRegex(html, rf'value="{self.func.pk}"[^>]*data-delegacion="{self.centro.pk}"')
        self.assertRegex(html, rf'value="{self.actividad.pk}"[^>]*data-delegacion="{self.centro.pk}"')

    def test_el_formulario_sigue_validando_en_el_servidor(self):
        datos = {
            'solicitante': 'Vecino', 'origen': 'INT', 'territorio': 'El Faro',
            'delegacion': self.mar.pk, 'responsable': self.func.pk,
            'fecha_comprometida': timezone.localdate() + timedelta(days=1),
            'actividad': self.actividad.pk, 'area_apoyo': '', 'descripcion': 'x',
        }
        form = CompromisoAgendaForm(datos, user=self.admin, periodo=self.periodo)
        self.assertFalse(form.is_valid())
        self.assertIn('responsable', form.errors)
        self.assertIn('actividad', form.errors)


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class TerrenoActividadExistenteTests(Base):
    """Errores 1 a 4: fotos agregadas a una actividad existente desde terreno."""

    def test_vuelve_a_la_ficha_del_dueno_en_su_periodo_y_fila(self):
        respuesta = self._cliente(self.admin).post(reverse('web_terreno'), {
            'actividad_id': self.actividad.pk, 'fotos': [_foto()],
        })
        self.assertRedirects(
            respuesta,
            f"{reverse('web_personal')}?id={self.func.pk}&periodo={self.periodo.pk}#actividad-{self.actividad.pk}",
            fetch_redirect_response=False,
        )
        ficha = self._cliente(self.admin).get(respuesta.url.split('#')[0])
        fila = ficha.content.decode().split(f'id="actividad-{self.actividad.pk}"')[1].split('</tr>')[0]
        self.assertNotIn('Sin foto', fila)
        self.assertIn(self.actividad.evidencias.get().codigo_verificador, fila)

    def test_no_agrega_fotos_a_actividad_anulada_ni_cerrada(self):
        Actividad.objects.filter(pk=self.actividad.pk).update(anulada=True)
        self._cliente(self.func).post(reverse('web_terreno'), {
            'actividad_id': self.actividad.pk, 'fotos': [_foto()],
        })
        self.assertFalse(Evidencia.objects.filter(actividad=self.actividad).exists())

        Actividad.objects.filter(pk=self.actividad.pk).update(anulada=False)
        Evidencia.objects.create(actividad=self.actividad, estado=Evidencia.Estado.APROBADA)
        self._cliente(self.func).post(reverse('web_terreno'), {
            'actividad_id': self.actividad.pk, 'fotos': [_foto()],
        })
        self.assertEqual(Evidencia.objects.filter(actividad=self.actividad).count(), 1)
        pagina = self._cliente(self.func).get(reverse('web_terreno'))
        self.assertNotIn(self.actividad, pagina.context['actividades_existentes'])

    def test_resumen_de_solo_lectura_en_lugar_de_campos_bloqueados(self):
        html = self._cliente(self.func).get(reverse('web_terreno')).content.decode()
        self.assertIn('id="actividad-resumen"', html)
        self.assertIn('data-telefono=', html)
        self.assertNotIn('contactPhone.disabled = existing', html)


class CasoSocialSinTiposDelAreaTests(Base):
    """Error 6: «Registrar etapa 1» quedaba sin tipos de atención seleccionables."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        social = Area.objects.create(nombre='DIDECO Social')
        cls.territorial = Area.objects.create(nombre='Gestión Territorial')
        cls.tipo = TipoAtencionSocial.objects.create(area=social, nombre='Derivación')
        cls.admin.area_entidad = cls.territorial
        cls.admin.save(update_fields=['area_entidad'])
        cls.caso = CasoSocial.objects.create(
            delegacion=cls.centro, persona_anonimizada='Persona A', codigo_caso='CS-T1',
        )

    def test_ofrece_y_acepta_los_tipos_vigentes_si_el_area_no_tiene_propios(self):
        cliente = self._cliente(self.admin)
        pagina = cliente.get(reverse('web_casos_sociales'))
        self.assertIn(self.tipo, pagina.context['tipos_atencion'])
        cliente.post(reverse('web_casos_sociales'), {
            'action': 'registrar_atencion', 'caso_id': self.caso.pk,
            'tipo_atencion_catalogo_id': self.tipo.pk, 'detalle': 'Detalle', 'resultado': 'Derivado',
            'fecha_gestion': (timezone.localdate() + timedelta(days=3)).isoformat(),
        })
        self.assertTrue(AtencionSocial.objects.filter(caso=self.caso, etapa=1).exists())

    def test_si_el_area_tiene_tipos_propios_se_limita_a_ellos(self):
        propio = TipoAtencionSocial.objects.create(area=self.territorial, nombre='Propio')
        pagina = self._cliente(self.admin).get(reverse('web_casos_sociales'))
        self.assertEqual(list(pagina.context['tipos_atencion']), [propio])
