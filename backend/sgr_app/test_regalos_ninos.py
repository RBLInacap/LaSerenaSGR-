"""Regalos niños (hoja «REGALOS NIÑOS» de la matriz SGR).

Regla del docente: al elegir la unidad municipal, el niño queda inscrito a
nombre del delegado de esa delegación, y un RUT no se inscribe dos veces.
"""
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.utils import timezone

from sgr_app.models import (
    CampanaRegalos,
    Delegacion,
    InscripcionRegalo,
    RegistroAuditoria,
    Usuario,
    normalizar_rut_menor,
)

PASSWORD = 'TestPassword123!'
RUT = '12345678-5'


class RegalosNinosTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.del_a = Delegacion.objects.create(nombre='Delegación Las Compañías', codigo='CIA')
        cls.del_b = Delegacion.objects.create(nombre='Delegación La Antena', codigo='ANT')
        cls.del_sin = Delegacion.objects.create(nombre='Delegación Rural', codigo='RUR')
        crear = Usuario.objects.create_user
        cls.coord = crear(username='r.coord', password=PASSWORD, rol=Usuario.Rol.COORDINADOR,
                          first_name='Carla', last_name='Coordinadora')
        cls.delegado_a = crear(username='r.del.a', password=PASSWORD, rol=Usuario.Rol.DELEGADO,
                               delegacion=cls.del_a, first_name='Andrés', last_name='Delegado')
        cls.delegado_b = crear(username='r.del.b', password=PASSWORD, rol=Usuario.Rol.DELEGADO,
                               delegacion=cls.del_b, first_name='Beatriz', last_name='Delegada')
        cls.func_a = crear(username='r.func.a', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO,
                           delegacion=cls.del_a)
        cls.consulta = crear(username='r.consulta', password=PASSWORD, rol=Usuario.Rol.CONSULTA)
        cls.campana = CampanaRegalos.objects.create(
            nombre='Navidad 2026', tipo='NAVIDAD', anio=2026,
            fecha_cierre_inscripcion=timezone.localdate() + timedelta(days=10),
        )

    def _c(self, usuario):
        cliente = Client()
        cliente.force_login(usuario)
        return cliente

    def _datos(self, **extra):
        datos = {
            'accion': 'inscribir', 'campana': self.campana.pk, 'unidad': f'D:{self.del_a.pk}',
            'nombre_menor': 'Niña de prueba', 'rut_menor': RUT, 'rango_edad': '3-5', 'genero': 'F',
            'folio_rsh': '123456', 'tramo_rsh': 40, 'organizacion_texto': 'JJ.VV. Villa Norte',
            'telefono_contacto': '912345678',
        }
        datos.update(extra)
        return datos

    def test_rut_con_cero_inicial_o_puntos_queda_igual(self):
        self.assertEqual(normalizar_rut_menor('012345678-5'), '12.345.678-5')
        self.assertEqual(normalizar_rut_menor('12.345.678-5'), '12.345.678-5')
        self.assertEqual(normalizar_rut_menor('123456785'), '12.345.678-5')
        with self.assertRaises(ValidationError):
            normalizar_rut_menor('12345678-9')

    def test_al_elegir_la_delegacion_queda_a_nombre_de_su_delegado(self):
        respuesta = self._c(self.func_a).post('/regalos/', self._datos())
        self.assertEqual(respuesta.status_code, 302)
        inscripcion = InscripcionRegalo.objects.get()
        self.assertEqual(inscripcion.inscrito_a_nombre_de, self.delegado_a)
        self.assertEqual(inscripcion.registrado_por, self.func_a)
        self.assertEqual(inscripcion.rut_menor, '12.345.678-5')
        self.assertEqual(inscripcion.telefono_contacto, '+56912345678')
        self.assertTrue(RegistroAuditoria.objects.filter(accion='INSCRIBIR_REGALO').exists())

    def test_el_mismo_rut_no_se_inscribe_dos_veces_y_dice_quien_lo_inscribio(self):
        self._c(self.delegado_a).post('/regalos/', self._datos())
        respuesta = self._c(self.coord).post(
            '/regalos/', self._datos(unidad=f'D:{self.del_b.pk}', rut_menor='012.345.678-5'),
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'RUT ya ingresado por Delegación Las Compañías')
        self.assertContains(respuesta, 'a nombre de Andrés Delegado')
        self.assertEqual(InscripcionRegalo.objects.count(), 1)
        # La consulta del RUT entrega el mismo aviso.
        verificacion = self._c(self.delegado_b).get(f'/regalos/?campana={self.campana.pk}&verificar_rut={RUT}')
        self.assertContains(verificacion, 'RUT ya ingresado por Delegación Las Compañías')

    def test_anular_libera_el_rut_y_otra_campana_lo_acepta(self):
        self._c(self.delegado_a).post('/regalos/', self._datos())
        inscripcion = InscripcionRegalo.objects.get()
        self._c(self.delegado_a).post(f'/regalos/{inscripcion.pk}/estado/',
                                      {'accion': 'anular', 'motivo_anulacion': 'Error de digitación'})
        inscripcion.refresh_from_db()
        self.assertEqual(inscripcion.estado, 'ANULADO')
        respuesta = self._c(self.delegado_b).post('/regalos/', self._datos(unidad=f'D:{self.del_b.pk}'))
        self.assertEqual(respuesta.status_code, 302)
        self.assertEqual(InscripcionRegalo.objects.count(), 2)  # nada se borra
        dia_nino = CampanaRegalos.objects.create(nombre='Día del Niño 2027', tipo='DIA_NINO', anio=2027)
        respuesta = self._c(self.delegado_a).post('/regalos/', self._datos(campana=dia_nino.pk))
        self.assertEqual(respuesta.status_code, 302)

    def test_cada_delegacion_inscribe_solo_en_la_suya_y_ve_solo_lo_suyo(self):
        respuesta = self._c(self.func_a).post('/regalos/', self._datos(unidad=f'D:{self.del_b.pk}'))
        self.assertEqual(respuesta.status_code, 200)  # opción no válida para su perfil
        self.assertFalse(InscripcionRegalo.objects.exists())
        self._c(self.delegado_b).post('/regalos/', self._datos(unidad=f'D:{self.del_b.pk}'))
        self.assertNotContains(self._c(self.delegado_a).get('/regalos/'), 'Niña de prueba')
        self.assertContains(self._c(self.coord).get('/regalos/'), 'Niña de prueba')
        self.assertEqual(self._c(self.consulta).get('/regalos/').status_code, 403)

    def test_otras_unidades_y_delegacion_sin_delegado(self):
        respuesta = self._c(self.coord).post('/regalos/', self._datos(unidad='U:DIDECO'))
        self.assertEqual(respuesta.status_code, 302)
        self.assertEqual(InscripcionRegalo.objects.get().inscrito_a_nombre_de, self.coord)
        respuesta = self._c(self.coord).post(
            '/regalos/', self._datos(unidad=f'D:{self.del_sin.pk}', rut_menor='11111111-1'),
        )
        self.assertContains(respuesta, 'no tiene un delegado activo')

    def test_campana_cerrada_no_acepta_inscripciones_y_entrega_registrada(self):
        self._c(self.delegado_a).post('/regalos/', self._datos())
        inscripcion = InscripcionRegalo.objects.get()
        self._c(self.delegado_a).post(f'/regalos/{inscripcion.pk}/estado/', {'accion': 'entregar'})
        inscripcion.refresh_from_db()
        self.assertEqual(inscripcion.estado, 'ENTREGADO')
        CampanaRegalos.objects.filter(pk=self.campana.pk).update(
            fecha_cierre_inscripcion=timezone.localdate() - timedelta(days=1),
        )
        respuesta = self._c(self.delegado_a).post('/regalos/', self._datos(rut_menor='11111111-1'))
        self.assertEqual(InscripcionRegalo.objects.count(), 1)
        self.assertNotEqual(respuesta.status_code, 302)

    def test_totales_y_exportacion(self):
        self._c(self.delegado_a).post('/regalos/', self._datos())
        self._c(self.delegado_a).post('/regalos/', self._datos(rut_menor='11111111-1', genero='M'))
        pagina = self._c(self.coord).get(f'/regalos/?campana={self.campana.pk}')
        self.assertEqual(pagina.context['totales']['total'], 2)
        fila = next(f for f in pagina.context['totales']['por_edad'] if f['rango'] == '3 a 5 años')
        self.assertEqual((fila['M'], fila['F']), (1, 1))
        exportado = self._c(self.coord).get(f'/regalos/?campana={self.campana.pk}&formato=csv')
        self.assertEqual(exportado['Content-Type'], 'text/csv; charset=utf-8')
