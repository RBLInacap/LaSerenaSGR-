"""Actividad 2: membresía y dirigencia en juntas de vecinos.

Cubre `Persona`, `MembresiaOrganizacion`, `CargoDirectivo` y
`DirigenciaOrganizacion`: restricciones en la base de datos, reglas del
servidor (un socio activo por organización, un presidente a la vez, solo los
socios integran la directiva) y el retiro de un socio sin borrar registros.
"""
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase
from django.utils import timezone

from sgr_app.models import (
    CargoDirectivo,
    Delegacion,
    DirigenciaOrganizacion,
    MembresiaOrganizacion,
    OrganizacionComunitaria,
    Persona,
    RegistroAuditoria,
    Usuario,
)


class BaseJuntas(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.hoy = timezone.localdate()
        cls.inicio = cls.hoy - timedelta(days=200)
        cls.delegacion = Delegacion.objects.create(nombre='Delegación Juntas', codigo='DJJV')
        cls.delegado = Usuario.objects.create_user(
            username='delegado.juntas', password='TestPassword123!', rol=Usuario.Rol.DELEGADO,
            delegacion=cls.delegacion,
        )
        cls.junta = OrganizacionComunitaria.objects.create(
            nombre='Junta de Vecinos Las Compañías', delegacion=cls.delegacion,
        )
        cls.otra_junta = OrganizacionComunitaria.objects.create(
            nombre='Junta de Vecinos El Milagro', delegacion=cls.delegacion,
        )
        cls.ana = Persona.objects.create(rut='11111111-1', nombre='Ana Rojas')
        cls.beto = Persona.objects.create(rut='22.222.222-2', nombre='Beto Díaz')
        cls.carla = Persona.objects.create(rut='33.333.333-3', nombre='Carla Pérez')
        cls.presidente = CargoDirectivo.objects.get(nombre='Presidente')
        cls.tesorero = CargoDirectivo.objects.get(nombre='Tesorero')
        cls.director = CargoDirectivo.objects.get(nombre='Director')

    def _socio(self, persona, organizacion=None, ingreso=None):
        return MembresiaOrganizacion.objects.create(
            persona=persona, organizacion=organizacion or self.junta,
            fecha_ingreso=ingreso or self.inicio, registrado_por=self.delegado,
        )

    def _dirigente(self, membresia, cargo, inicio=None, termino=None):
        inicio = inicio or self.inicio + timedelta(days=10)
        return DirigenciaOrganizacion.objects.create(
            membresia=membresia, cargo_directivo=cargo,
            fecha_inicio=inicio, fecha_termino=termino or inicio + timedelta(days=730),
        )


class PersonaTests(BaseJuntas):
    def test_normaliza_y_valida_el_rut(self):
        self.assertEqual(self.ana.rut, '11.111.111-1')
        with self.assertRaises(ValidationError):
            Persona.objects.create(rut='11.111.111-2', nombre='RUT inválido')

    def test_el_rut_es_unico_en_la_base_de_datos(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Persona.objects.bulk_create([Persona(rut='11.111.111-1', nombre='Duplicada')])

    def test_normaliza_telefono_y_correo(self):
        persona = Persona.objects.create(
            rut='12.345.678-5', nombre='  Daniela   Soto ', telefono='9 8765 4321', email=' DANI@Correo.CL ',
        )
        self.assertEqual(
            (persona.nombre, persona.telefono, persona.email),
            ('Daniela Soto', '+56987654321', 'dani@correo.cl'),
        )


class MembresiaTests(BaseJuntas):
    def test_una_persona_puede_ser_socia_de_varias_organizaciones(self):
        self._socio(self.ana)
        self._socio(self.ana, organizacion=self.otra_junta)
        self.assertEqual(self.ana.membresias.count(), 2)
        self.assertEqual(list(self.junta.socios_registrados()), [self.ana])

    def test_una_sola_membresia_activa_por_persona_y_organizacion(self):
        self._socio(self.ana)
        with self.assertRaises(ValidationError):
            self._socio(self.ana, ingreso=self.hoy)

    def test_la_base_de_datos_impide_dos_membresias_activas(self):
        socio = self._socio(self.ana)
        with self.assertRaises(IntegrityError), transaction.atomic():
            MembresiaOrganizacion.objects.bulk_create([MembresiaOrganizacion(
                persona=self.ana, organizacion=self.junta, fecha_ingreso=self.hoy,
                clave_vigente=socio.clave_vigente,
            )])

    def test_la_base_de_datos_rechaza_salida_anterior_al_ingreso(self):
        socio = self._socio(self.ana)
        with self.assertRaises(IntegrityError), transaction.atomic():
            MembresiaOrganizacion.objects.filter(pk=socio.pk).update(
                estado='RETIRADO', fecha_salida=self.inicio - timedelta(days=1), clave_vigente=None,
            )

    def test_retirar_conserva_el_registro_y_permite_volver_a_ingresar(self):
        socio = self._socio(self.ana)
        socio.retirar(fecha=self.hoy, usuario=self.delegado)
        socio.refresh_from_db()
        self.assertEqual((socio.estado, socio.fecha_salida, socio.clave_vigente), ('RETIRADO', self.hoy, None))
        self.assertTrue(RegistroAuditoria.objects.filter(accion='RETIRAR_SOCIO', identificador=str(socio.pk)).exists())
        self.assertEqual(self.junta.socios_registrados().count(), 0)

        nuevo = self._socio(self.ana, ingreso=self.hoy + timedelta(days=1))
        self.assertTrue(nuevo.activa)
        self.assertEqual(self.ana.membresias.count(), 2)

    def test_no_se_agregan_socios_a_una_organizacion_cerrada(self):
        OrganizacionComunitaria.objects.filter(pk=self.otra_junta.pk).update(
            estado=OrganizacionComunitaria.Estado.CERRADA,
        )
        self.otra_junta.refresh_from_db()
        with self.assertRaises(ValidationError):
            self._socio(self.beto, organizacion=self.otra_junta)

    def test_una_organizacion_con_socios_no_se_puede_borrar(self):
        self._socio(self.ana)
        with self.assertRaises(ProtectedError):
            self.junta.delete()


class DirigenciaTests(BaseJuntas):
    def test_directiva_vigente_con_sus_cargos(self):
        self._dirigente(self._socio(self.ana), self.presidente)
        self._dirigente(self._socio(self.beto), self.tesorero)
        directiva = self.junta.directiva_vigente()
        self.assertEqual(
            [(d.cargo_directivo.nombre, d.membresia.persona.nombre) for d in directiva],
            [('Presidente', 'Ana Rojas'), ('Tesorero', 'Beto Díaz')],
        )
        self.assertFalse(self.otra_junta.directiva_vigente().exists())

    def test_un_solo_presidente_a_la_vez_por_organizacion(self):
        self._dirigente(self._socio(self.ana), self.presidente)
        with self.assertRaises(ValidationError):
            self._dirigente(self._socio(self.beto), self.presidente)
        # En otra organización sí puede haber otro presidente.
        self._dirigente(self._socio(self.beto, organizacion=self.otra_junta), self.presidente)

    def test_la_base_de_datos_impide_dos_presidentes_vigentes(self):
        dirigencia = self._dirigente(self._socio(self.ana), self.presidente)
        socio_beto = self._socio(self.beto)
        with self.assertRaises(IntegrityError), transaction.atomic():
            DirigenciaOrganizacion.objects.bulk_create([DirigenciaOrganizacion(
                membresia=socio_beto, cargo_directivo=self.presidente,
                fecha_inicio=self.hoy, fecha_termino=self.hoy + timedelta(days=30),
                clave_cargo_vigente=dirigencia.clave_cargo_vigente,
            )])

    def test_director_puede_tener_varias_personas(self):
        self._dirigente(self._socio(self.ana), self.director)
        self._dirigente(self._socio(self.beto), self.director)
        self.assertEqual(self.junta.directiva_vigente().count(), 2)

    def test_una_persona_ocupa_un_solo_cargo_a_la_vez(self):
        socio = self._socio(self.ana)
        self._dirigente(socio, self.presidente)
        with self.assertRaises(ValidationError):
            self._dirigente(socio, self.tesorero)

    def test_solo_un_socio_activo_integra_la_directiva(self):
        socio = self._socio(self.carla)
        socio.retirar(fecha=self.hoy)
        with self.assertRaises(ValidationError):
            self._dirigente(socio, self.presidente, inicio=self.hoy - timedelta(days=5))

    def test_el_cargo_no_empieza_antes_del_ingreso(self):
        socio = self._socio(self.ana, ingreso=self.hoy - timedelta(days=5))
        with self.assertRaises(ValidationError):
            self._dirigente(socio, self.presidente, inicio=self.hoy - timedelta(days=30))

    def test_el_termino_debe_ser_posterior_al_inicio(self):
        socio = self._socio(self.ana)
        with self.assertRaises(ValidationError):
            self._dirigente(socio, self.presidente, inicio=self.hoy, termino=self.hoy)
        dirigencia = self._dirigente(socio, self.presidente)
        with self.assertRaises(IntegrityError), transaction.atomic():
            DirigenciaOrganizacion.objects.filter(pk=dirigencia.pk).update(fecha_termino=dirigencia.fecha_inicio)

    def test_retirar_al_socio_termina_su_cargo_y_libera_la_presidencia(self):
        socio_ana = self._socio(self.ana)
        presidencia = self._dirigente(socio_ana, self.presidente)
        socio_ana.retirar(fecha=self.hoy)
        presidencia.refresh_from_db()
        self.assertEqual(presidencia.estado, DirigenciaOrganizacion.Estado.TERMINADA)
        self.assertEqual(presidencia.fecha_termino, self.hoy)
        self.assertIsNone(presidencia.clave_cargo_vigente)
        self.assertFalse(self.junta.directiva_vigente().exists())

        nueva = self._dirigente(self._socio(self.beto), self.presidente, inicio=self.hoy)
        self.assertTrue(nueva.vigente)
        self.assertEqual(DirigenciaOrganizacion.objects.filter(membresia=socio_ana).count(), 1)

    def test_cargos_directivos_iniciales(self):
        self.assertEqual(
            list(CargoDirectivo.objects.values_list('nombre', 'unico_por_organizacion')),
            [('Presidente', True), ('Vicepresidente', True), ('Secretario', True),
             ('Tesorero', True), ('Director', False)],
        )
