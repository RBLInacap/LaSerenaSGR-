"""Pruebas de las brechas 3, 4, 6, 7 y 8 de la Actividad 2 (sección 2.7)."""

import shutil
import tempfile
from pathlib import Path

from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from sgr_app.forms import RolForm
from sgr_app.models import (
    Actividad, AjusteIncentivo, AreaApoyo, CompromisoAgenda, ConsultaInterna, Delegacion, Evidencia,
    IncidenteSeguridad, InscripcionRegalo, OrganizacionComunitaria, Permiso, PERMISOS_ROL,
    RegistroAuditoria, Rol, RolPermiso, Solicitante, Territorio, Usuario,
)
from sgr_app.serializers import RolSerializer

PASSWORD = 'TestPassword123!'


# ---------------------------------------------------------------------------
# Brecha 3: permisos en tablas propias
# ---------------------------------------------------------------------------
class PermisosRelacionalesTests(TestCase):
    def test_la_migracion_carga_el_catalogo_de_permisos(self):
        codigos = set(Permiso.objects.filter(activo=True).values_list('codigo', flat=True))
        self.assertTrue({codigo for codigo, _ in PERMISOS_ROL} <= codigos)

    def test_asignar_permisos_crea_filas_y_quitar_no_borra(self):
        rol = Rol.objects.create(nombre_rol='Revisor', permisos=['APROBAR_EVIDENCIA', 'ver_dashboard'])
        self.assertEqual(rol.permisos, ['APROBAR_EVIDENCIA', 'VER_DASHBOARD'])
        self.assertEqual(RolPermiso.objects.filter(rol=rol, vigente=True).count(), 2)

        rol.permisos = ['VER_DASHBOARD']
        rol.save()

        self.assertEqual(Rol.objects.get(pk=rol.pk).permisos, ['VER_DASHBOARD'])
        revocada = RolPermiso.objects.get(rol=rol, permiso__codigo='APROBAR_EVIDENCIA')
        self.assertFalse(revocada.vigente)
        self.assertIsNotNone(revocada.revocado_en)

        rol.permisos = ['VER_DASHBOARD', 'APROBAR_EVIDENCIA']
        rol.save()
        revocada.refresh_from_db()
        self.assertTrue(revocada.vigente)
        self.assertEqual(RolPermiso.objects.filter(rol=rol).count(), 2)

    def test_un_permiso_inexistente_se_rechaza(self):
        with self.assertRaises(ValidationError):
            Rol.objects.create(nombre_rol='Malo', permisos=['PERMISO_INVENTADO'])
        self.assertFalse(Rol.objects.filter(nombre_rol='Malo').exists())

    def test_la_base_impide_repetir_el_par_rol_permiso(self):
        rol = Rol.objects.create(nombre_rol='Unico', permisos=['VER_DASHBOARD'])
        with self.assertRaises(IntegrityError), transaction.atomic():
            RolPermiso.objects.create(rol=rol, permiso=Permiso.objects.get(codigo='VER_DASHBOARD'))

    def test_permiso_efectivo_por_rol_adicional(self):
        rol = Rol.objects.create(nombre_rol='Validador extra', permisos=['APROBAR_EVIDENCIA'])
        usuario = Usuario.objects.create_user(username='p.extra', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO)
        self.assertFalse(usuario.tiene_permiso('APROBAR_EVIDENCIA'))
        usuario.roles.add(rol)
        self.assertTrue(usuario.tiene_permiso('APROBAR_EVIDENCIA'))
        self.assertTrue(rol.tienePermiso('aprobar_evidencia'))

        Permiso.objects.filter(codigo='APROBAR_EVIDENCIA').update(activo=False)
        usuario.refresh_from_db()  # cada petición carga al usuario de nuevo
        self.assertFalse(usuario.tiene_permiso('APROBAR_EVIDENCIA'))

    def test_los_permisos_de_roles_se_consultan_una_vez_por_usuario(self):
        rol = Rol.objects.create(nombre_rol='Validador', permisos=['APROBAR_EVIDENCIA'])
        usuario = Usuario.objects.create_user(username='p.cache', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO)
        usuario.roles.add(rol)
        usuario = Usuario.objects.get(pk=usuario.pk)
        with self.assertNumQueries(2):
            for _ in range(50):
                usuario.tiene_permiso('APROBAR_EVIDENCIA')
                usuario.tiene_permiso('GESTIONAR_COORDINACION')

    def test_formulario_y_api_usan_la_tabla_de_permisos(self):
        Permiso.objects.create(codigo='NUEVO_PERMISO', descripcion='Permiso nuevo')
        opciones = {codigo for codigo, _ in RolForm().fields['permisos'].choices}
        self.assertIn('NUEVO_PERMISO', opciones)

        serializer = RolSerializer(data={'nombre_rol': 'Desde API', 'permisos': ['NO_EXISTE']})
        self.assertFalse(serializer.is_valid())
        self.assertIn('permisos', serializer.errors)

        serializer = RolSerializer(data={'nombre_rol': 'Desde API', 'permisos': ['nuevo_permiso']})
        self.assertTrue(serializer.is_valid(), serializer.errors)
        rol = serializer.save()
        self.assertEqual(RolSerializer(rol).data['permisos'], ['NUEVO_PERMISO'])


# ---------------------------------------------------------------------------
# Brecha 4: índices compuestos
# ---------------------------------------------------------------------------
class IndicesCompuestosTests(TestCase):
    def test_los_indices_existen_en_la_base(self):
        esperados = {
            Actividad: {'act_funcionario_fecha_idx': ['funcionario_id', 'fecha_actividad'],
                        'act_delegacion_fecha_idx': ['delegacion_id', 'fecha_actividad']},
            Evidencia: {'evid_estado_fecha_idx': ['estado', 'fecha_subida']},
            CompromisoAgenda: {'comp_estado_fecha_idx': ['estado', 'fecha_comprometida'],
                               'comp_responsable_estado_idx': ['responsable_id', 'estado']},
        }
        with connection.cursor() as cursor:
            for modelo, indices in esperados.items():
                existentes = connection.introspection.get_constraints(cursor, modelo._meta.db_table)
                for nombre, columnas in indices.items():
                    with self.subTest(indice=nombre):
                        self.assertIn(nombre, existentes)
                        self.assertEqual(existentes[nombre]['columns'], columnas)


# ---------------------------------------------------------------------------
# Brecha 6: compromisos vinculados a los catálogos
# ---------------------------------------------------------------------------
class CompromisoCatalogosTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.centro = Delegacion.objects.create(nombre='Centro', codigo='CEN')
        cls.rural = Delegacion.objects.create(nombre='Rural', codigo='RUR')
        cls.funcionario = Usuario.objects.create_user(username='c.func', password=PASSWORD, delegacion=cls.centro)
        cls.sector_centro = Territorio.objects.create(nombre='Sector Norte', delegacion=cls.centro)
        cls.sector_rural = Territorio.objects.create(nombre='Sector Norte', delegacion=cls.rural)
        cls.area = AreaApoyo.objects.create(nombre='Unidad de Prueba')
        cls.solicitante = Solicitante.objects.create(nombre='Ana', apellido='Rojas')

    def _compromiso(self, **datos):
        datos = {'delegacion': self.centro, 'responsable': self.funcionario, 'solicitante': 'Ana Rojas', **datos}
        return CompromisoAgenda.objects.create(**datos)

    def test_se_vincula_por_nombre_en_la_delegacion_del_compromiso(self):
        compromiso = self._compromiso(territorio='sector norte', area_apoyo='UNIDAD DE PRUEBA')
        self.assertEqual(compromiso.territorio_catalogo, self.sector_centro)
        self.assertEqual(compromiso.area_apoyo_catalogo, self.area)
        self.assertEqual(compromiso.territorio, 'sector norte')  # el texto no se reescribe

    def test_texto_sin_catalogo_queda_sin_vinculo(self):
        compromiso = self._compromiso(territorio='Calle sin catálogo', area_apoyo='Otra unidad')
        self.assertIsNone(compromiso.territorio_catalogo_id)
        self.assertIsNone(compromiso.area_apoyo_catalogo_id)

    def test_el_texto_es_historico_si_el_catalogo_se_renombra(self):
        compromiso = self._compromiso(territorio='Sector Norte', area_apoyo='Unidad de Prueba')
        AreaApoyo.objects.filter(pk=self.area.pk).update(nombre='Unidad Renombrada')

        compromiso = CompromisoAgenda.objects.get(pk=compromiso.pk)
        compromiso.descripcion = 'Edición posterior'
        compromiso.save()

        compromiso.refresh_from_db()
        self.assertEqual(compromiso.area_apoyo, 'Unidad de Prueba')
        self.assertEqual(compromiso.area_apoyo_catalogo_id, self.area.pk)

    def test_cambiar_el_texto_vuelve_a_resolver_el_vinculo(self):
        compromiso = self._compromiso(territorio='Sector Norte', area_apoyo='Unidad de Prueba')
        compromiso.area_apoyo = 'Sin catálogo'
        compromiso.save()
        compromiso.refresh_from_db()
        self.assertIsNone(compromiso.area_apoyo_catalogo_id)

    def test_vinculo_explicito_completa_el_texto_vacio(self):
        compromiso = self._compromiso(territorio='', territorio_catalogo=self.sector_rural)
        self.assertEqual(compromiso.territorio, 'Sector Norte')
        self.assertEqual(compromiso.territorio_catalogo, self.sector_rural)

    def test_solicitante_se_toma_de_la_actividad_de_origen(self):
        actividad = Actividad.objects.create(
            funcionario=self.funcionario, delegacion=self.centro, solicitante=self.solicitante,
        )
        compromiso = self._compromiso(actividad=actividad)
        self.assertEqual(compromiso.solicitante_registrado, self.solicitante)
        self.assertEqual(compromiso.solicitante, 'Ana Rojas')

    def test_actualizacion_parcial_agrega_el_vinculo_a_los_campos_guardados(self):
        compromiso = self._compromiso(territorio='Otro', area_apoyo='Otra')
        compromiso.area_apoyo = 'Unidad de Prueba'
        compromiso.save(update_fields=['area_apoyo'])
        compromiso.refresh_from_db()
        self.assertEqual(compromiso.area_apoyo_catalogo, self.area)


# ---------------------------------------------------------------------------
# Brecha 7: estados validados en la base de datos
# ---------------------------------------------------------------------------
class RestriccionesEstadoTests(TestCase):
    MODELOS = (
        AjusteIncentivo, CompromisoAgenda, ConsultaInterna, Evidencia, IncidenteSeguridad,
        InscripcionRegalo, OrganizacionComunitaria,
    )

    def test_cada_check_coincide_con_los_choices_del_modelo(self):
        for modelo in self.MODELOS:
            with self.subTest(modelo=modelo.__name__):
                tabla = modelo._meta.model_name
                restriccion = next(
                    c for c in modelo._meta.constraints if c.name == f'{tabla}_estado_valido'
                )
                valores = dict(restriccion.condition.children)['estado__in']
                choices = [valor for valor, _ in modelo._meta.get_field('estado').choices]
                self.assertEqual(sorted(valores), sorted(choices))

    def test_ajuste_tiene_lista_cerrada_y_la_base_la_exige(self):
        funcionario = Usuario.objects.create_user(username='a.func', password=PASSWORD)
        ajuste = AjusteIncentivo.objects.create(motivo='m', funcionario=funcionario, valor_porcentaje=5)
        with self.assertRaises(IntegrityError), transaction.atomic():
            AjusteIncentivo.objects.filter(pk=ajuste.pk).update(estado='APLICADO')
        self.assertEqual(
            [valor for valor, _ in AjusteIncentivo._meta.get_field('estado').choices],
            ['PENDIENTE', 'APROBADO', 'RECHAZADO'],
        )

    def test_solo_el_ajuste_aprobado_modifica_el_cumplimiento(self):
        funcionario = Usuario.objects.create_user(username='a.func2', password=PASSWORD)
        ajuste = AjusteIncentivo(motivo='m', funcionario=funcionario, valor_porcentaje=5, tipo='INCENTIVO')
        self.assertEqual(ajuste.aplicar_ajuste(50.0), 50.0)
        ajuste.estado = AjusteIncentivo.Estado.APROBADO
        self.assertEqual(ajuste.aplicar_ajuste(50.0), 55.0)


# ---------------------------------------------------------------------------
# Brecha 8: /media/ solo con sesión y permiso sobre el registro
# ---------------------------------------------------------------------------
class ArchivosProtegidosTests(TestCase):
    RUTA = 'evidencias/CEN/2026/11/foto.jpg'

    @classmethod
    def setUpTestData(cls):
        cls.centro = Delegacion.objects.create(nombre='Centro', codigo='CEN')
        cls.rural = Delegacion.objects.create(nombre='Rural', codigo='RUR')
        crear = Usuario.objects.create_user
        cls.duena = crear(username='f.duena', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO, delegacion=cls.centro)
        cls.colega = crear(username='f.colega', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO, delegacion=cls.centro)
        cls.delegado = crear(username='d.centro', password=PASSWORD, rol=Usuario.Rol.DELEGADO, delegacion=cls.centro)
        cls.delegado_otro = crear(username='d.rural', password=PASSWORD, rol=Usuario.Rol.DELEGADO, delegacion=cls.rural)
        cls.coordinador = crear(username='coord', password=PASSWORD, rol=Usuario.Rol.COORDINADOR)
        actividad = Actividad.objects.create(funcionario=cls.duena, delegacion=cls.centro)
        cls.evidencia = Evidencia.objects.create(actividad=actividad, archivo_foto=cls.RUTA)
        cls.ajuste = AjusteIncentivo.objects.create(
            motivo='m', funcionario=cls.duena, valor_porcentaje=5,
            respaldo='respaldos_ajustes/CEN/2026/11/carta.pdf',
        )

    def setUp(self):
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        for ruta in (self.RUTA, 'respaldos_ajustes/CEN/2026/11/carta.pdf', 'sin_dueno.txt'):
            destino = Path(self.media) / ruta
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_bytes(b'contenido')
        ajustes = override_settings(MEDIA_ROOT=self.media, MEDIA_X_ACCEL_PREFIX='')
        ajustes.enable()
        self.addCleanup(ajustes.disable)

    def _get(self, usuario, ruta=None):
        client = Client()
        if usuario:
            client.force_login(usuario)
        return client.get(f'/media/{ruta or self.RUTA}')

    def test_sin_sesion_redirige_al_login(self):
        respuesta = self._get(None)
        self.assertEqual(respuesta.status_code, 302)
        self.assertIn('/login/', respuesta['Location'])

    def test_acceso_segun_el_ambito_de_la_actividad(self):
        esperados = {
            self.duena: 200, self.delegado: 200, self.coordinador: 200,
            self.colega: 404, self.delegado_otro: 404,
        }
        for usuario, estado in esperados.items():
            with self.subTest(usuario=usuario.username):
                respuesta = self._get(usuario)
                self.assertEqual(respuesta.status_code, estado)
                if estado == 200:
                    self.assertEqual(b''.join(respuesta.streaming_content), b'contenido')
                    self.assertEqual(respuesta['X-Content-Type-Options'], 'nosniff')
                    self.assertIn('no-store', respuesta['Cache-Control'])

    def test_el_acceso_denegado_queda_en_la_auditoria(self):
        self._get(self.colega)
        self.assertTrue(
            RegistroAuditoria.objects.filter(accion='ACCESO_DENEGADO', funcionario=self.colega).exists()
        )

    def test_archivo_sin_registro_y_rutas_maliciosas_responden_404(self):
        for ruta in ('sin_dueno.txt', '../settings.py', 'evidencias/../../manage.py'):
            with self.subTest(ruta=ruta):
                self.assertEqual(self._get(self.coordinador, ruta).status_code, 404)

    def test_evidencia_vencida_por_retencion_no_se_entrega(self):
        Evidencia.todas.filter(pk=self.evidencia.pk).update(archivos_deshabilitados_en=timezone.now())
        self.assertEqual(self._get(self.duena).status_code, 404)

    def test_respaldo_de_ajuste(self):
        ruta = 'respaldos_ajustes/CEN/2026/11/carta.pdf'
        self.assertEqual(self._get(self.duena, ruta).status_code, 200)
        self.assertEqual(self._get(self.coordinador, ruta).status_code, 200)
        self.assertEqual(self._get(self.colega, ruta).status_code, 404)

    def test_en_produccion_nginx_entrega_el_archivo_con_x_accel_redirect(self):
        with override_settings(MEDIA_X_ACCEL_PREFIX='/media-protegida/'):
            respuesta = self._get(self.duena)
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta['X-Accel-Redirect'], f'/media-protegida/{self.RUTA}')
        self.assertEqual(respuesta.content, b'')
