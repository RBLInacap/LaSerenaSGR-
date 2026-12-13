"""Coherencia del modelo de datos.

Cubre el cálculo de avance de `ItemMedicion`. Sus métodos estuvieron por error
dentro de `VersionConfiguracionPeriodo`, y una meta asociada a un ítem que mide
compromisos fallaba con AttributeError al aprobar una evidencia.
"""
from datetime import date, timedelta

from django.test import TestCase
from django.utils import timezone

from sgr_app.models import (
    Actividad,
    Area,
    Cargo,
    CompromisoAgenda,
    Delegacion,
    Evidencia,
    ItemMedicion,
    MetaModel,
    PeriodoMedicion,
    Usuario,
    VersionConfiguracionPeriodo,
)


class AvanceItemMedicionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        hoy = timezone.localdate()
        cls.hoy = hoy
        cls.delegacion = Delegacion.objects.create(nombre='Delegación Modelo', codigo='DMOD')
        area = Area.objects.create(nombre='Área Modelo')
        cls.cargo = Cargo.objects.create(nombre='Cargo Modelo', area=area)
        cls.funcionario = Usuario.objects.create_user(
            username='funcionario.modelo',
            password='TestPassword123!',
            rol=Usuario.Rol.FUNCIONARIO,
            cargo=cls.cargo,
            delegacion=cls.delegacion,
        )
        cls.periodo = PeriodoMedicion.objects.create(
            nombre='Período Modelo',
            fecha_inicio=hoy - timedelta(days=10),
            fecha_termino=hoy + timedelta(days=10),
        )

    def _item(self, nombre, medir_compromisos):
        return ItemMedicion.objects.create(
            cargo=self.cargo,
            periodo=self.periodo,
            nombre_item=nombre,
            meta_cuantitativa=2,
            ponderador=50,
            medir_compromisos=medir_compromisos,
        )

    def _actividad_aprobada(self, item, fecha):
        actividad = Actividad.objects.create(
            funcionario=self.funcionario,
            delegacion=self.delegacion,
            item_medicion=item,
            fecha_actividad=fecha,
            actividad_solicitud='Solicitud de prueba',
            accion_ejecutada='Acción de prueba',
        )
        Evidencia.objects.create(actividad=actividad, estado=Evidencia.Estado.APROBADA)
        return actividad

    def test_los_metodos_de_avance_pertenecen_a_item_medicion(self):
        for metodo in ('calcular_avance', 'calcular_cumplimiento', 'calcular_ponderado',
                       'activarItem', 'desactivarItem', 'obtenerCantidadMetas'):
            with self.subTest(metodo=metodo):
                self.assertTrue(hasattr(ItemMedicion, metodo))
                self.assertFalse(hasattr(VersionConfiguracionPeriodo, metodo))

    def test_meta_de_item_que_mide_compromisos_calcula_sin_error(self):
        item = self._item('Ítem por compromisos', medir_compromisos=True)
        actividad = self._actividad_aprobada(item, self.hoy)
        CompromisoAgenda.objects.create(
            actividad=actividad,
            delegacion=self.delegacion,
            responsable=self.funcionario,
            solicitante='Vecino anonimizado',
            fecha_comprometida=self.hoy,
            estado=CompromisoAgenda.Estado.REALIZADO,
        )
        meta = MetaModel.objects.create(
            nombre='Meta por compromisos',
            valor_meta=2,
            ponderador=50,
            periodo=self.periodo,
            item=item,
            funcionario=self.funcionario,
            delegacion=self.delegacion,
        )

        self.assertEqual(item.calcular_avance(self.funcionario, self.delegacion), 1.0)
        self.assertEqual(meta.calcular_meta(), 50.0)

    def test_avance_por_actividades_solo_cuenta_las_del_periodo(self):
        item = self._item('Ítem por actividades', medir_compromisos=False)
        self._actividad_aprobada(item, self.hoy)
        self._actividad_aprobada(item, self.periodo.fecha_inicio - timedelta(days=1))

        self.assertEqual(item.calcular_avance(self.funcionario), 1.0)
        self.assertEqual(item.calcular_cumplimiento(self.funcionario), 50.0)
        self.assertEqual(item.calcular_ponderado(self.funcionario), 25.0)


class UnificarColumnasDuplicadasTests(TestCase):
    """Fase 2 de docs/COLUMNAS_DUPLICADAS.md, con las columnas que se conservan tras la fase 3."""

    @classmethod
    def setUpTestData(cls):
        cls.hoy = timezone.localdate()
        cls.delegacion = Delegacion.objects.create(nombre='Delegación Fase 2', codigo='DF2')
        cls.funcionario = Usuario.objects.create_user(
            username='funcionario.fase2', password='TestPassword123!', delegacion=cls.delegacion,
        )
        cls.periodo = PeriodoMedicion.objects.create(
            nombre='Período Fase 2',
            fecha_inicio=cls.hoy - timedelta(days=5),
            fecha_termino=cls.hoy + timedelta(days=5),
        )
        cls.item = ItemMedicion.objects.create(
            cargo=Cargo.objects.create(nombre='Cargo Fase 2'), periodo=cls.periodo,
            nombre_item='Ítem Fase 2', meta_cuantitativa=1, ponderador=100,
        )

    def setUp(self):
        # Datos anteriores a la fase 1: se fuerzan divergencias saltándose save().
        self.actividad = Actividad.objects.create(
            funcionario=self.funcionario, delegacion=self.delegacion, item_medicion=self.item,
        )
        Actividad.objects.filter(pk=self.actividad.pk).update(item=None)
        self.evidencia = Evidencia.objects.create(actividad=self.actividad)
        Evidencia.todas.filter(pk=self.evidencia.pk).update(
            archivo='evidencias/2026/01/antigua.jpg',
            archivo_foto='',
        )

    def _ejecutar(self, *args):
        from io import StringIO

        from django.core.management import call_command

        salida = StringIO()
        call_command('unificar_columnas_duplicadas', *args, stdout=salida)
        return salida.getvalue()

    def test_simulacion_no_modifica_nada(self):
        from sgr_app.models import RegistroAuditoria

        salida = self._ejecutar()

        self.assertIn('SIMULACIÓN', salida)
        self.actividad.refresh_from_db()
        self.assertIsNone(self.actividad.item_id)
        self.assertFalse(
            RegistroAuditoria.objects.filter(accion='UNIFICAR_COLUMNA_DUPLICADA').exists()
        )

    def test_aplicar_unifica_a_favor_de_la_vigente_y_audita(self):
        from sgr_app.models import RegistroAuditoria

        self._ejecutar('--aplicar')

        self.actividad.refresh_from_db()
        self.assertEqual(self.actividad.item_id, self.item.pk)
        evidencia = Evidencia.todas.get(pk=self.evidencia.pk)
        self.assertEqual(evidencia.archivo_foto.name, 'evidencias/2026/01/antigua.jpg')
        self.assertEqual(evidencia.archivo.name, 'evidencias/2026/01/antigua.jpg')

        auditoria = RegistroAuditoria.objects.get(
            accion='UNIFICAR_COLUMNA_DUPLICADA', entidad='Actividad',
            identificador=str(self.actividad.pk),
        )
        self.assertEqual(auditoria.valor_nuevo['item'], str(self.item.pk))
        self.assertEqual(
            RegistroAuditoria.objects.filter(accion='UNIFICAR_COLUMNA_DUPLICADA').count(), 2,
        )

    def test_es_idempotente(self):
        from sgr_app.models import RegistroAuditoria

        self._ejecutar('--aplicar')
        salida = self._ejecutar('--aplicar')

        self.assertIn('Total: 0 registro(s)', salida)
        self.assertEqual(
            RegistroAuditoria.objects.filter(accion='UNIFICAR_COLUMNA_DUPLICADA').count(), 2,
        )


class MetasSegunEspecificacionTests(TestCase):
    """CU-10/CU-11 (metas y funciones por cargo), CU-12 (períodos) y CU-08 (reabrir)."""

    @classmethod
    def setUpTestData(cls):
        cls.delegacion = Delegacion.objects.create(nombre='Delegación Metas', codigo='DMET')
        crear = Usuario.objects.create_user
        cls.admin = crear(username='admin.metas', password='TestPassword123!',
                          rol=Usuario.Rol.ADMINISTRADOR)
        cls.coordinador = crear(username='coordinador.metas', password='TestPassword123!',
                                rol=Usuario.Rol.COORDINADOR)
        cls.delegado = crear(username='delegado.metas', password='TestPassword123!',
                             rol=Usuario.Rol.DELEGADO, delegacion=cls.delegacion)
        cls.funcionario = crear(username='funcionario.metas', password='TestPassword123!',
                                rol=Usuario.Rol.FUNCIONARIO, delegacion=cls.delegacion)

    def _estado_http(self, usuario, url):
        self.client.force_login(usuario)
        return self.client.get(url).status_code

    def test_coordinador_y_administrador_configuran_metas_y_periodos(self):
        from django.urls import reverse

        for nombre_url in ('mantenedor_ponderaciones_config', 'mantenedor_periodos_create'):
            url = reverse(nombre_url)
            with self.subTest(url=nombre_url):
                self.assertEqual(self._estado_http(self.admin, url), 200)
                self.assertEqual(self._estado_http(self.coordinador, url), 200)
                self.assertEqual(self._estado_http(self.delegado, url), 403)
                self.assertEqual(self._estado_http(self.funcionario, url), 403)

    def test_solo_el_administrador_reabre_un_periodo_cerrado(self):
        from django.forms.models import model_to_dict

        from sgr_app.forms import MantenedorPeriodoForm

        hoy = timezone.localdate()
        periodo = PeriodoMedicion.objects.create(
            nombre='Período a reabrir',
            fecha_inicio=hoy - timedelta(days=5),
            fecha_termino=hoy + timedelta(days=5),
        )
        periodo.cerrar_periodo()
        datos = {
            campo: valor
            for campo, valor in model_to_dict(periodo, fields=MantenedorPeriodoForm.Meta.fields).items()
            if valor is not None
        }
        datos.update(cerrado=False, motivo_reapertura='Corrección de datos autorizada')

        formulario_coordinador = MantenedorPeriodoForm(
            data=datos, instance=periodo, user=self.coordinador,
        )
        self.assertFalse(formulario_coordinador.is_valid())
        self.assertIn('cerrado', formulario_coordinador.errors)

        formulario_admin = MantenedorPeriodoForm(data=datos, instance=periodo, user=self.admin)
        self.assertTrue(formulario_admin.is_valid(), formulario_admin.errors)


class RelacionesSinBorradoEnCascadaTests(TestCase):
    """Normativa: ninguna relación del SGR puede borrar registros en cadena."""

    def test_ninguna_clave_foranea_usa_cascade(self):
        from django.apps import apps
        from django.db import models

        en_cascada = [
            f'{modelo.__name__}.{campo.name}'
            for modelo in apps.get_app_config('sgr_app').get_models()
            for campo in modelo._meta.get_fields()
            if isinstance(campo, models.ForeignKey)
            and campo.remote_field.on_delete is models.CASCADE
        ]
        self.assertEqual(
            en_cascada, [],
            'Usa PROTECT (o SET_NULL) en vez de CASCADE: por normativa nada se elimina.',
        )

    def test_borrar_una_delegacion_con_actividades_se_rechaza(self):
        from django.db.models import ProtectedError

        delegacion = Delegacion.objects.create(nombre='Delegación Protegida', codigo='DPRO')
        funcionario = Usuario.objects.create_user(
            username='funcionario.protegido',
            password='TestPassword123!',
            delegacion=delegacion,
        )
        Actividad.objects.create(funcionario=funcionario, delegacion=delegacion)

        with self.assertRaises(ProtectedError):
            delegacion.delete()
        self.assertTrue(Actividad.objects.filter(delegacion=delegacion).exists())


class CorreccionesSimulacionTests(TestCase):
    """Hallazgos de la simulación de navegación en MariaDB (19/11/2026)."""

    @classmethod
    def setUpTestData(cls):
        cls.area = Area.objects.create(nombre='Área Edición')
        cls.cargo = Cargo.objects.create(nombre='Cargo Edición', area=cls.area)
        cls.delegacion = Delegacion.objects.create(nombre='Delegación Edición', codigo='DEDI')
        cls.admin = Usuario.objects.create_user(
            username='admin.edicion', password='TestPassword123!', rol=Usuario.Rol.ADMINISTRADOR,
        )
        cls.funcionario = Usuario.objects.create_user(
            username='editado@sim.cl', email='editado@sim.cl', password='TestPassword123!',
            first_name='Elena', last_name='Díaz Rojas', rut_anonimizado='12.345.678-5',
            rol=Usuario.Rol.FUNCIONARIO, area_entidad=cls.area, cargo=cls.cargo,
            delegacion=cls.delegacion,
        )

    def _datos_como_navegador(self, url):
        """Envía el formulario tal como lo muestra la página (sin tocar nada)."""
        from html.parser import HTMLParser

        class Lector(HTMLParser):
            def __init__(self):
                super().__init__()
                self.datos, self._select = {}, None

            def handle_starttag(self, tag, attrs):
                a = dict(attrs)
                if tag == 'input' and a.get('name') and a.get('type') not in ('submit', 'checkbox', 'file'):
                    self.datos.setdefault(a['name'], a.get('value', ''))
                elif tag == 'input' and a.get('type') == 'checkbox' and 'checked' in a:
                    self.datos[a['name']] = a.get('value', 'on')
                elif tag == 'select':
                    self._select = a.get('name')
                elif tag == 'option' and self._select and 'selected' in a:
                    self.datos[self._select] = a.get('value', '')

            def handle_endtag(self, tag):
                if tag == 'select':
                    self._select = None

        lector = Lector()
        lector.feed(self.client.get(url).content.decode())
        return lector.datos

    def test_editar_funcionario_conserva_area_cargo_y_delegacion(self):
        self.client.force_login(self.admin)
        url = f'/mantenedores/funcionarios/{self.funcionario.pk}/modificar/'
        datos = self._datos_como_navegador(url)
        self.assertEqual(datos.get('area_entidad'), str(self.area.pk))
        self.assertEqual(datos.get('cargo'), str(self.cargo.pk))
        self.assertEqual(datos.get('delegacion'), str(self.delegacion.pk))

        respuesta = self.client.post(url, datos)

        self.assertEqual(respuesta.status_code, 302)
        self.funcionario.refresh_from_db()
        self.assertEqual(self.funcionario.cargo_id, self.cargo.pk)
        self.assertEqual(self.funcionario.delegacion_id, self.delegacion.pk)

    def test_editar_funcionario_con_cargo_desactivado_no_lo_pierde(self):
        Cargo.objects.filter(pk=self.cargo.pk).update(activo=False)
        self.client.force_login(self.admin)
        url = f'/mantenedores/funcionarios/{self.funcionario.pk}/modificar/'

        respuesta = self.client.post(url, self._datos_como_navegador(url))

        self.assertEqual(respuesta.status_code, 302)
        self.funcionario.refresh_from_db()
        self.assertEqual(self.funcionario.cargo_id, self.cargo.pk)

    def test_campos_de_fecha_usan_formato_iso_del_navegador(self):
        from sgr_app.forms import MantenedorPeriodoForm

        periodo = PeriodoMedicion.objects.create(
            nombre='Período ISO', fecha_inicio=date(2026, 10, 1), fecha_termino=date(2026, 12, 31),
        )
        html = str(MantenedorPeriodoForm(instance=periodo)['fecha_inicio'])
        self.assertIn('type="date"', html)
        self.assertIn('value="2026-10-01"', html)

    def _crear_trimestre_en_curso(self, hoy, nombre):
        inicio = hoy.replace(month=(hoy.month - 1) // 3 * 3 + 1, day=1)
        if inicio == hoy:
            inicio = hoy - timedelta(days=1)
        # DEF-12 (Evaluación 4): el término es el último día del trimestre. Antes era
        # hoy + 30 días, que en diciembre cae en el año siguiente y la regla de
        # "mismo año" rechazaba el período, así que la prueba fallaba según la fecha.
        mes_final = (inicio.month - 1) // 3 * 3 + 3
        termino = date(inicio.year + (mes_final == 12), mes_final % 12 + 1, 1) - timedelta(days=1)
        return self.client.post('/mantenedores/periodos/crear/', {
            'nombre': nombre, 'anio': str(inicio.year),
            'trimestre': str((inicio.month - 1) // 3 + 1),
            'fecha_inicio': inicio.isoformat(), 'fecha_termino': termino.isoformat(),
            'dias_computables': '1', 'umbral_semaforo_verde': '100', 'umbral_semaforo_ambar': '60',
            'umbral_colectivo': '80', 'tope_cumplimiento': '150', 'estado': 'on',
        })

    def test_se_crea_el_trimestre_en_curso_aunque_ya_haya_comenzado(self):
        self.client.force_login(self.admin)
        respuesta = self._crear_trimestre_en_curso(timezone.localdate(), 'Trimestre en curso')
        self.assertEqual(respuesta.status_code, 302)
        self.assertTrue(PeriodoMedicion.objects.filter(nombre='Trimestre en curso').exists())

    def test_trimestre_en_curso_no_depende_de_la_fecha_de_ejecucion(self):
        """DEF-12: la prueba debe pasar cualquier día del año, también en diciembre."""
        from unittest import mock

        self.client.force_login(self.admin)
        for i, dia in enumerate((date(2026, 12, 13), date(2026, 12, 31), date(2027, 1, 2), date(2027, 3, 31))):
            with self.subTest(dia=dia), mock.patch('django.utils.timezone.localdate', return_value=dia):
                respuesta = self._crear_trimestre_en_curso(dia, f'Trimestre simulado {i}')
                self.assertEqual(respuesta.status_code, 302)


class CodigoRecuperacionUnicoTests(TestCase):
    """Un solo código vigente por usuario, garantizado por la base (también en MariaDB)."""

    @classmethod
    def setUpTestData(cls):
        cls.usuario = Usuario.objects.create_user(username='codigo@sim.cl', password='TestPassword123!')

    def _codigo(self):
        from sgr_app.models import PasswordResetCode

        return PasswordResetCode.objects.create(
            user=self.usuario, code_hash='x', expires_at=timezone.now() + timedelta(minutes=10),
        )

    def test_la_base_rechaza_dos_codigos_vigentes_del_mismo_usuario(self):
        from django.db import IntegrityError, transaction

        self._codigo()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self._codigo()

    def test_al_invalidar_se_puede_emitir_otro_y_se_conserva_el_historial(self):
        from sgr_app.models import PasswordResetCode

        anterior = self._codigo()
        anterior.invalidar('REEMPLAZADO')
        self._codigo()
        self.assertEqual(PasswordResetCode.todos.filter(user=self.usuario).count(), 2)
        self.assertEqual(PasswordResetCode.objects.filter(user=self.usuario).count(), 1)


class UsuarioConsultaTests(TestCase):
    """CU-38: solo lectura de datos operativos, pero gestiona su propia cuenta."""

    @classmethod
    def setUpTestData(cls):
        cls.delegacion = Delegacion.objects.create(nombre='Delegación Consulta', codigo='DCON')
        cls.consulta = Usuario.objects.create_user(
            username='consulta.cuenta@sim.cl', email='consulta.cuenta@sim.cl', password='Clave.Inicial.2026',
            first_name='Camilo', last_name='Torres Paz', rol=Usuario.Rol.CONSULTA,
        )
        cls.funcionario = Usuario.objects.create_user(
            username='func.consulta@sim.cl', password='Clave.Inicial.2026', first_name='Felipe',
            rol=Usuario.Rol.FUNCIONARIO, delegacion=cls.delegacion,
        )
        cls.actividad = Actividad.objects.create(
            funcionario=cls.funcionario, delegacion=cls.delegacion,
            actividad_solicitud='Actividad sin compromiso',
        )

    def test_consulta_cambia_sus_datos_y_su_contrasena_en_mi_ficha(self):
        self.client.force_login(self.consulta)
        respuesta = self.client.post('/mi-ficha/', {
            'first_name': 'Camilo', 'last_name': 'Torres Paz', 'email': 'consulta.cuenta@sim.cl',
            'email_confirmacion': 'consulta.cuenta@sim.cl', 'telefono': '+56 9 7777 8888',
            'password_actual': 'Clave.Inicial.2026', 'password_nueva': 'Clave.Nueva.Segura.2026',
            'password_confirmacion': 'Clave.Nueva.Segura.2026',
        })
        self.assertEqual(respuesta.status_code, 302)
        self.consulta.refresh_from_db()
        self.assertEqual(self.consulta.telefono, '+56977778888')
        self.assertTrue(self.consulta.check_password('Clave.Nueva.Segura.2026'))

    def test_consulta_sigue_sin_poder_escribir_datos_operativos(self):
        self.client.force_login(self.consulta)
        respuesta = self.client.post('/tubo/crear/', {'solicitante': 'X'})
        self.assertEqual(respuesta.status_code, 403)

    def test_consulta_no_ve_el_boton_asignar_compromiso(self):
        enlace = f'/tubo/crear/?actividad_id={self.actividad.pk}'
        self.client.force_login(self.funcionario)
        self.assertContains(self.client.get('/personal/'), enlace)
        self.client.force_login(self.consulta)
        respuesta = self.client.get(f'/personal/?id={self.funcionario.pk}')
        self.assertEqual(respuesta.status_code, 200)
        self.assertNotContains(respuesta, enlace)
        self.assertContains(respuesta, 'Sin compromiso')  # la fila sí se muestra


class AjusteObservacionDecisionTests(TestCase):
    """CU-20: la observación de la decisión no altera el motivo original."""

    @classmethod
    def setUpTestData(cls):
        from sgr_app.models import ConceptoAjuste

        cls.funcionario = Usuario.objects.create_user(username='aj.func@sim.cl', password='x')
        cls.coordinador = Usuario.objects.create_user(username='aj.coord@sim.cl', password='x',
                                                      rol=Usuario.Rol.COORDINADOR)
        cls.admin = Usuario.objects.create_user(username='aj.admin@sim.cl', password='x',
                                                rol=Usuario.Rol.ADMINISTRADOR)
        cls.concepto = ConceptoAjuste.objects.create(nombre='Reclamo prueba', naturaleza='NEGATIVO')

    def _ajuste(self, motivo='Reclamo por atraso'):
        from sgr_app.models import AjusteIncentivo

        return AjusteIncentivo.objects.create(funcionario=self.funcionario, concepto=self.concepto,
                                              motivo=motivo, valor_porcentaje=3, registrado_por=self.coordinador)

    def test_rechazo_guarda_la_observacion_aparte(self):
        ajuste = self._ajuste()
        ajuste.rechazarAjuste(self.admin, 'Reclamo no acreditado')
        ajuste.refresh_from_db()
        self.assertEqual(ajuste.motivo, 'Reclamo por atraso')
        self.assertEqual(ajuste.observacion_decision, 'Reclamo no acreditado')

    def test_aprobacion_conserva_la_observacion_escrita(self):
        self.client.force_login(self.admin)
        ajuste = self._ajuste()
        self.client.post(f'/ajustes/{ajuste.pk}/decidir/', {'decision': 'APROBAR',
                                                            'observacion': 'Acreditado con acta'})
        ajuste.refresh_from_db()
        self.assertEqual(ajuste.estado, 'APROBADO')
        self.assertEqual(ajuste.motivo, 'Reclamo por atraso')
        self.assertEqual(ajuste.observacion_decision, 'Acreditado con acta')

    def test_migracion_separa_motivos_antiguos_y_audita(self):
        import importlib

        from django.apps import apps

        from sgr_app.models import AjusteIncentivo, RegistroAuditoria

        migracion = importlib.import_module('sgr_app.migrations.0049_ajuste_observacion_decision')
        ajuste = self._ajuste()
        AjusteIncentivo.objects.filter(pk=ajuste.pk).update(
            motivo='Reclamo por atraso\n[RECHAZADO]: Reclamo no acreditado')
        migracion.separar(apps, None)
        ajuste.refresh_from_db()
        self.assertEqual(ajuste.motivo, 'Reclamo por atraso')
        self.assertEqual(ajuste.observacion_decision, 'Reclamo no acreditado')
        auditoria = RegistroAuditoria.objects.get(accion='SEPARAR_OBSERVACION_AJUSTE')
        self.assertIn('[RECHAZADO]', auditoria.valor_anterior['motivo'])


class ConciliacionTareasTrasRestaurarTests(TestCase):
    def test_cierra_el_respaldo_en_curso_y_registra_la_restauracion(self):
        from datetime import datetime, timezone as dt_timezone
        from pathlib import Path

        from sgr_app.management.commands.restaurar_base_datos import _conciliar_tareas
        from sgr_app.models import EjecucionTarea

        momento = datetime(2026, 11, 19, 19, 30, 5, tzinfo=dt_timezone.utc)
        respaldo = EjecucionTarea.objects.create(nombre='respaldar_base_datos', inicio=momento)
        otra = EjecucionTarea.objects.create(nombre='purgar_evidencias_vencidas', inicio=momento)

        _conciliar_tareas(Path('sgr-respaldo-20261119-193005.sql.gz'), 1.5)

        respaldo.refresh_from_db()
        otra.refresh_from_db()
        self.assertTrue(respaldo.exito)
        self.assertIsNotNone(respaldo.fin)
        self.assertFalse(otra.exito)
        self.assertIn('Interrumpida', otra.detalle)
        self.assertFalse(EjecucionTarea.objects.filter(exito__isnull=True).exists())
        self.assertTrue(EjecucionTarea.objects.filter(nombre='restaurar_base_datos', exito=True).exists())
