"""Descriptor de funciones de las delegaciones (2026) y organizaciones funcionales.

Cada prueba indica el ítem DES de CHECKLIST_REQUISITOS_SGR.md que verifica.
"""
from datetime import timedelta

from django.core.management import call_command
from django.test import Client, TestCase
from django.utils import timezone

from sgr_app.models import (
    Actividad,
    Area,
    Cargo,
    Delegacion,
    ItemMedicion,
    OrganizacionComunitaria,
    PeriodoMedicion,
    RegistroAuditoria,
    Solicitante,
    TipoActividad,
    Usuario,
)

PASSWORD = 'TestPassword123!'
CONTACTO = {'contacto_nombre': 'Vecina Rosa', 'contacto_telefono': '+56912345678'}


class DescriptorFuncionesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.hoy = timezone.localdate()
        cls.del_a = Delegacion.objects.create(nombre='Delegación Norte', codigo='NOR')
        cls.del_b = Delegacion.objects.create(nombre='Delegación Sur', codigo='SUR')
        cls.area = Area.objects.create(nombre='Territorial')
        cls.cargo_orc = Cargo.objects.create(nombre='OO.CC.', area=cls.area, gestiona_organizaciones=True)
        cls.cargo_pyc = Cargo.objects.create(nombre='Planificación', area=cls.area, ve_equipo=True)
        cls.cargo_apa = Cargo.objects.create(nombre='Apoyo', area=cls.area)
        crear = Usuario.objects.create_user
        cls.delegado = crear(username='d.delegado', password=PASSWORD, rol=Usuario.Rol.DELEGADO,
                             delegacion=cls.del_a)
        cls.delegado_b = crear(username='d.delegado.b', password=PASSWORD, rol=Usuario.Rol.DELEGADO,
                               delegacion=cls.del_b)
        cls.orc = crear(username='d.orc', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO,
                        delegacion=cls.del_a, cargo=cls.cargo_orc, area_entidad=cls.area)
        cls.pyc = crear(username='d.pyc', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO,
                        delegacion=cls.del_a, cargo=cls.cargo_pyc, area_entidad=cls.area)
        cls.apa = crear(username='d.apa', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO,
                        delegacion=cls.del_a, cargo=cls.cargo_apa, area_entidad=cls.area,
                        first_name='Paula', last_name='Apoyo')
        cls.apa_b = crear(username='d.apa.b', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO,
                          delegacion=cls.del_b, cargo=cls.cargo_apa, area_entidad=cls.area,
                          first_name='Pedro', last_name='Sur')
        cls.junta = OrganizacionComunitaria.objects.create(
            nombre='Junta de Vecinos Villa Norte', delegacion=cls.del_a, fila_origen=2,
        )
        cls.club = OrganizacionComunitaria.objects.create(
            nombre='Club Adulto Mayor Los Aromos', delegacion=cls.del_a,
            tipo=OrganizacionComunitaria.Tipo.ADULTO_MAYOR,
        )

    def _c(self, usuario):
        cliente = Client()
        cliente.force_login(usuario)
        return cliente

    # --- DES-01: organizaciones territoriales y funcionales, vigencia o cierre -------
    def test_des_01_tipo_probable_segun_el_nombre(self):
        inferir = OrganizacionComunitaria.inferir_tipo
        self.assertEqual(inferir('JUNTA DE VECINOS N° 12 LAS COMPAÑÍAS'), 'JUNTA_VECINOS')
        self.assertEqual(inferir('Club de Adulto Mayor Renacer'), 'ADULTO_MAYOR')
        self.assertEqual(inferir('Club Deportivo Unión'), 'DEPORTIVA')
        self.assertEqual(inferir('Centro de Madres Esperanza'), 'CENTRO_MADRES')
        self.assertEqual(inferir('Agrupación Juvenil Ruta 5'), 'AGRUPACION_JUVENIL')
        self.assertEqual(inferir('Comité de Allegados El Sol'), 'COMITE')
        self.assertTrue(self.club.es_funcional)
        self.assertFalse(self.junta.es_funcional)

    def test_des_01_oroc_registra_en_su_delegacion_y_otros_solo_consultan(self):
        respuesta = self._c(self.orc).post('/organizaciones/registrar/', {
            'nombre': 'Centro Cultural Raíces', 'tipo': 'CENTRO_CULTURAL', 'delegacion': self.del_b.pk,
            'vigencia_directiva_hasta': (self.hoy - timedelta(days=1)).isoformat(),
        })
        self.assertEqual(respuesta.status_code, 200)  # otra delegación: opción no válida
        respuesta = self._c(self.orc).post('/organizaciones/registrar/', {
            'nombre': 'Centro Cultural Raíces', 'tipo': 'CENTRO_CULTURAL', 'delegacion': self.del_a.pk,
            'vigencia_directiva_hasta': (self.hoy - timedelta(days=1)).isoformat(),
        })
        self.assertRedirects(respuesta, '/organizaciones/')
        nueva = OrganizacionComunitaria.objects.get(nombre='Centro Cultural Raíces')
        self.assertIsNone(nueva.fila_origen)
        self.assertTrue(nueva.directiva_vencida)
        self.assertTrue(RegistroAuditoria.objects.filter(accion='CREAR_ORGANIZACION').exists())
        # Un funcionario sin ese cargo consulta pero no registra.
        self.assertEqual(self._c(self.apa).get('/organizaciones/').status_code, 200)
        self.assertEqual(self._c(self.apa).get('/organizaciones/registrar/').status_code, 403)
        # El delegado de otra delegación no ve ni modifica estas organizaciones.
        self.assertEqual(
            self._c(self.delegado_b).get(f'/organizaciones/{self.club.pk}/modificar/').status_code, 404,
        )

    def test_des_01_filtra_funcionales_y_cambia_estado_sin_borrar(self):
        lista = self._c(self.delegado).get('/organizaciones/?clase=funcional')
        self.assertContains(lista, 'Club Adulto Mayor Los Aromos')
        self.assertNotContains(lista, 'Junta de Vecinos Villa Norte')
        cliente = self._c(self.orc)
        cliente.post(f'/organizaciones/{self.club.pk}/estado/', {'estado': 'INACTIVA', 'motivo': ''})
        self.club.refresh_from_db()
        self.assertEqual(self.club.estado, 'VIGENTE')  # sin motivo no cambia
        cliente.post(f'/organizaciones/{self.club.pk}/estado/',
                     {'estado': 'CERRADA', 'motivo': 'Sin directiva desde 2024'})
        self.club.refresh_from_db()
        self.assertEqual(self.club.estado, 'CERRADA')
        self.assertTrue(RegistroAuditoria.objects.filter(accion='CAMBIAR_ESTADO_ORGANIZACION').exists())
        self.assertEqual(OrganizacionComunitaria.objects.count(), 2)
        self.assertNotContains(self._c(self.delegado).get('/organizaciones/'), 'Los Aromos')
        self.assertContains(self._c(self.delegado).get('/organizaciones/?estado=CERRADA'), 'Los Aromos')

    # --- DES-02, DES-04, DES-06: carga de la matriz según el descriptor ---------------
    def test_des_02_04_06_cargar_matriz_con_el_descriptor(self):
        periodo = PeriodoMedicion.objects.create(
            nombre='T actual', fecha_inicio=self.hoy - timedelta(days=10), fecha_termino=self.hoy + timedelta(days=80),
        )
        call_command('cargar_matriz_municipal', periodo=periodo.pk, verbosity=0)
        compras = Cargo.objects.get(nombre='Proyectos y compras')
        items = ItemMedicion.objects.filter(cargo=compras, periodo=periodo)
        self.assertEqual(items.count(), 5)
        self.assertEqual(sum(i.ponderador for i in items), 100)
        self.assertIn('Plan Anual de Compras', compras.descripcion)
        self.assertTrue(Cargo.objects.get(nombre='Planificación y control').ve_equipo)
        self.assertTrue(Cargo.objects.get(nombre='Territorial OO.CC.').gestiona_organizaciones)
        self.assertTrue(TipoActividad.objects.filter(
            area__nombre='Servicios a la Comunidad',
            nombre='Denuncia ciudadana por uso indebido del espacio público',
        ).exists())
        # No está en el descriptor, pero la matriz Excel trae sus ítems (EXC-04).
        self.assertEqual(ItemMedicion.objects.filter(cargo__nombre='Gestor de seguridad').count(), 7)

    # --- DES-03: informe de fortalezas y debilidades del equipo ------------------------
    def test_des_03_planificacion_ve_su_equipo_y_otros_funcionarios_no(self):
        periodo = PeriodoMedicion.objects.create(
            nombre='T actual', fecha_inicio=self.hoy - timedelta(days=10), fecha_termino=self.hoy + timedelta(days=80),
        )
        respuesta = self._c(self.pyc).get(f'/equipo/fortalezas/?periodo={periodo.pk}')
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'Paula Apoyo')
        self.assertNotContains(respuesta, 'Pedro Sur')
        self.assertContains(respuesta, 'Fortalezas del equipo')  # enlace del menú
        self.assertEqual(self._c(self.apa).get('/equipo/fortalezas/').status_code, 403)
        self.assertEqual(self._c(self.delegado).get('/equipo/fortalezas/').status_code, 200)
        exportado = self._c(self.delegado).get('/equipo/fortalezas/?formato=csv')
        self.assertEqual(exportado['Content-Type'], 'text/csv; charset=utf-8')

    # --- DES-05: la llamada preventiva queda ligada a la atención original -----------
    def test_des_05_llamada_preventiva_ligada_a_la_atencion(self):
        vecina = Solicitante.objects.create(nombre='Rosa', apellido='Pérez', telefono='+56912345678')
        atencion = Actividad.objects.create(
            funcionario=self.apa, delegacion=self.del_a, fecha_actividad=self.hoy, **CONTACTO,
        )
        ajena = Actividad.objects.create(
            funcionario=self.apa_b, delegacion=self.del_b, fecha_actividad=self.hoy, **CONTACTO,
        )
        datos = {
            'funcionario_id': self.apa.pk, 'fecha_actividad': self.hoy.isoformat(),
            'solicitante_id': vecina.pk, 'contacto_telefono': '912345678', 'direccion': 'Calle 1',
            'solicitud_problema': 'Seguimiento', 'accion_ejecutada': 'Llamada preventiva',
        }
        cliente = self._c(self.apa)
        formulario = cliente.get('/personal/registrar-actividad/')
        self.assertContains(formulario, 'sin llamada preventiva')
        cliente.post('/personal/registrar-actividad/', dict(datos, actividad_origen_id=ajena.pk))
        self.assertFalse(Actividad.objects.filter(accion_ejecutada='Llamada preventiva').exists())
        respuesta = cliente.post('/personal/registrar-actividad/', dict(datos, actividad_origen_id=atencion.pk))
        self.assertEqual(respuesta.status_code, 302)
        llamada = Actividad.objects.get(accion_ejecutada='Llamada preventiva')
        self.assertEqual(llamada.actividad_origen, atencion)
        self.assertEqual(list(atencion.seguimientos.all()), [llamada])
