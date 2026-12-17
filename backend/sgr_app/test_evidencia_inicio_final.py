"""Validación de evidencias ligada al compromiso: fotos de inicio y final.

Reglas:
- Solo se valida la evidencia de actividades con compromiso; sin él, la bandeja
  la muestra bloqueada.
- Las fotos cargadas antes de ligar el compromiso son de INICIO; las siguientes, de FINAL.
- El inicio se valida apenas se sube; la foto final vuelve a la bandeja al cargarse.
- Si llegan juntas, se deciden juntas; el compromiso solo se cierra con la FINAL aprobada.
"""
from io import BytesIO

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from PIL import Image
from django.utils import timezone
from rest_framework.test import APIClient

from sgr_app.models import (
    Actividad,
    CompromisoAgenda,
    Delegacion,
    Evidencia,
    RegistroAuditoria,
    Usuario,
)


def ligar_compromiso_con_par(actividad, responsable, **campos):
    """Liga un compromiso a la actividad y completa el par: las fotos ya cargadas
    quedan como INICIO y se agrega una FINAL pendiente. Devuelve (compromiso, final)."""
    compromiso = CompromisoAgenda.objects.create(
        solicitante='Vecino de prueba',
        delegacion=actividad.delegacion,
        responsable=responsable,
        creado_por=responsable,
        fecha_comprometida=actividad.fecha_actividad,
        actividad=actividad,
        estado=campos.pop('estado', CompromisoAgenda.Estado.PENDIENTE),
        **campos,
    )
    actividad.compromiso_agenda = compromiso
    actividad.save(update_fields=['compromiso_agenda'])
    actividad.marcar_evidencias_previas_como_inicio()
    final = Evidencia.objects.create(
        actividad=actividad,
        estado=Evidencia.Estado.PENDIENTE,
        momento=Evidencia.Momento.FINAL,
    )
    return compromiso, final


class EvidenciaInicioFinalTests(TestCase):
    def setUp(self):
        self.hoy = timezone.localdate()
        self.delegacion = Delegacion.objects.create(nombre='Delegación Prueba', codigo='DPI')
        self.funcionario = Usuario.objects.create_user(
            username='funcionario.par',
            password='TestPassword123!',
            rol=Usuario.Rol.FUNCIONARIO,
            delegacion=self.delegacion,
        )
        self.delegado = Usuario.objects.create_user(
            username='delegado.par',
            password='TestPassword123!',
            rol=Usuario.Rol.DELEGADO,
            delegacion=self.delegacion,
        )
        self.actividad = Actividad.objects.create(
            funcionario=self.funcionario,
            delegacion=self.delegacion,
            fecha_actividad=self.hoy,
        )
        self.inicio = Evidencia.objects.create(
            actividad=self.actividad,
            estado=Evidencia.Estado.PENDIENTE,
        )

    def _validar(self, evidencia, decision=Evidencia.Estado.APROBADA, observacion=''):
        self.client.force_login(self.delegado)
        return self.client.post(
            f'/verificacion/{evidencia.pk}/validar/',
            {'decision': decision, 'observacion': observacion},
            follow=True,
        )

    def test_sin_compromiso_no_tiene_momento_y_no_se_puede_validar(self):
        self.assertIsNone(self.inicio.momento)
        respuesta = self._validar(self.inicio)

        self.inicio.refresh_from_db()
        self.assertEqual(self.inicio.estado, Evidencia.Estado.PENDIENTE)
        self.assertContains(respuesta, 'no tiene un compromiso asociado')
        self.assertFalse(RegistroAuditoria.objects.filter(accion='VALIDAR_EVIDENCIA').exists())

    def test_bandeja_muestra_bloqueada_la_evidencia_sin_compromiso(self):
        self.client.force_login(self.delegado)
        respuesta = self.client.get('/verificacion/')

        self.assertContains(respuesta, 'Sin compromiso asociado')
        self.assertContains(respuesta, Evidencia.MENSAJE_SIN_COMPROMISO)
        self.assertNotContains(respuesta, f'/verificacion/{self.inicio.pk}/validar/')

    def test_fotos_previas_quedan_como_inicio_y_las_siguientes_como_final(self):
        _, final = ligar_compromiso_con_par(self.actividad, self.funcionario)

        self.inicio.refresh_from_db()
        self.assertEqual(self.inicio.momento, Evidencia.Momento.INICIO)
        self.assertEqual(final.momento, Evidencia.Momento.FINAL)
        otra = Evidencia.objects.create(actividad=self.actividad)
        self.assertEqual(otra.momento, Evidencia.Momento.FINAL)

    def test_se_aprueba_el_inicio_y_la_final_vuelve_a_validacion(self):
        compromiso = CompromisoAgenda.objects.create(
            solicitante='Vecino',
            delegacion=self.delegacion,
            responsable=self.funcionario,
            creado_por=self.funcionario,
            fecha_comprometida=self.hoy,
            actividad=self.actividad,
        )
        self.client.force_login(self.delegado)
        self.assertContains(self.client.get('/verificacion/'), 'Aprobar inicio')

        # 1) Se aprueba solo el inicio: el compromiso sigue abierto y admite la foto final.
        self._validar(self.inicio)
        self.inicio.refresh_from_db()
        compromiso.refresh_from_db()
        self.actividad.refresh_from_db()
        self.assertEqual(self.inicio.estado, Evidencia.Estado.APROBADA)
        self.assertNotEqual(compromiso.estado, CompromisoAgenda.Estado.REALIZADO)
        self.assertFalse(self.actividad.cerrada_a_evidencias())
        todos = self.client.get('/verificacion/', {'estado': 'TODOS'})
        self.assertContains(todos, 'Inicio aprobado')
        self.assertContains(todos, 'Falta la foto final')
        self.assertEqual(self.client.get('/verificacion/').context['page_obj'].paginator.count, 0)

        # 2) Se sube la final: vuelve a la bandeja y solo se decide la final.
        final = Evidencia.objects.create(actividad=self.actividad)
        self.assertEqual(final.momento, Evidencia.Momento.FINAL)
        bandeja = self.client.get('/verificacion/')
        self.assertEqual(bandeja.context['page_obj'].paginator.count, 1)
        self.assertContains(bandeja, 'Aprobar final')
        self._validar(final)

        final.refresh_from_db()
        compromiso.refresh_from_db()
        self.assertEqual(final.estado, Evidencia.Estado.APROBADA)
        self.assertEqual(compromiso.estado, CompromisoAgenda.Estado.REALIZADO)
        self.assertTrue(self.actividad.cerrada_a_evidencias())
        self.assertEqual(
            RegistroAuditoria.objects.filter(accion='VALIDAR_EVIDENCIA').count(), 2,
        )

    def test_rechazar_la_final_no_toca_el_inicio_aprobado(self):
        compromiso, final = ligar_compromiso_con_par(self.actividad, self.funcionario)
        Evidencia.objects.filter(pk=self.inicio.pk).update(estado=Evidencia.Estado.APROBADA)

        self._validar(final, Evidencia.Estado.RECHAZADA, 'No corresponde al lugar.')

        self.inicio.refresh_from_db()
        final.refresh_from_db()
        self.assertEqual(self.inicio.estado, Evidencia.Estado.APROBADA)
        self.assertEqual(final.estado, Evidencia.Estado.RECHAZADA)
        self.assertFalse(self.actividad.cerrada_a_evidencias())
        nueva = Evidencia.objects.create(actividad=self.actividad)
        self.assertEqual(nueva.momento, Evidencia.Momento.FINAL)

    def test_aprobar_una_aprueba_el_par_y_cierra_el_compromiso(self):
        compromiso, final = ligar_compromiso_con_par(self.actividad, self.funcionario)

        self.client.force_login(self.delegado)
        bandeja = self.client.get('/verificacion/')
        self.assertContains(bandeja, 'Aprobar inicio y final')

        self._validar(self.inicio)

        self.inicio.refresh_from_db()
        final.refresh_from_db()
        compromiso.refresh_from_db()
        self.assertEqual(self.inicio.estado, Evidencia.Estado.APROBADA)
        self.assertEqual(final.estado, Evidencia.Estado.APROBADA)
        self.assertEqual(final.verificador, self.delegado)
        self.assertEqual(compromiso.estado, CompromisoAgenda.Estado.REALIZADO)
        self.assertEqual(
            RegistroAuditoria.objects.filter(accion='VALIDAR_EVIDENCIA').count(), 2,
        )

    def test_tres_fotos_de_inicio_y_tres_de_final_son_una_sola_tarjeta(self):
        Evidencia.objects.create(actividad=self.actividad)
        Evidencia.objects.create(actividad=self.actividad)
        compromiso, _ = ligar_compromiso_con_par(self.actividad, self.funcionario)
        for _ in range(2):
            Evidencia.objects.create(actividad=self.actividad, momento=Evidencia.Momento.FINAL)
        sin_compromiso = Actividad.objects.create(
            funcionario=self.funcionario, delegacion=self.delegacion, fecha_actividad=self.hoy,
        )
        Evidencia.objects.create(actividad=sin_compromiso)

        self.client.force_login(self.delegado)
        bandeja = self.client.get('/verificacion/')

        self.assertEqual(bandeja.context['page_obj'].paginator.count, 2)
        self.assertContains(bandeja, 'id="evidencia-', count=2)
        self.assertContains(bandeja, '3 fotos', count=2)
        self.assertContains(bandeja, 'Aprobar inicio y final', count=1)

        self._validar(self.inicio)

        self.assertEqual(
            self.actividad.evidencias.filter(estado=Evidencia.Estado.APROBADA).count(), 6,
        )
        compromiso.refresh_from_db()
        self.assertEqual(compromiso.estado, CompromisoAgenda.Estado.REALIZADO)
        self.assertEqual(self.client.get('/verificacion/').context['page_obj'].paginator.count, 1)

    def test_una_carga_de_varias_fotos_comparte_el_mismo_momento(self):
        """Tres fotos subidas juntas son todas INICIO o todas FINAL, nunca mezcladas."""
        from sgr_app.web_views import _guardar_fotos

        def imagen(nombre):
            buffer = BytesIO()
            Image.new('RGB', (16, 16), color='green').save(buffer, format='JPEG')
            return SimpleUploadedFile(nombre, buffer.getvalue(), content_type='image/jpeg')

        actividad = Actividad.objects.create(
            funcionario=self.funcionario, delegacion=self.delegacion, fecha_actividad=self.hoy,
        )
        CompromisoAgenda.objects.create(
            solicitante='Vecino', delegacion=self.delegacion, responsable=self.funcionario,
            creado_por=self.funcionario, fecha_comprometida=self.hoy, actividad=actividad,
        )

        primera = _guardar_fotos(actividad, [imagen(f'a{i}.jpg') for i in range(3)], self.funcionario)
        segunda = _guardar_fotos(actividad, [imagen(f'b{i}.jpg') for i in range(3)], self.funcionario)

        self.assertEqual({ev.momento for ev in primera}, {Evidencia.Momento.INICIO})
        self.assertEqual({ev.momento for ev in segunda}, {Evidencia.Momento.FINAL})

    def test_pestana_validadas_muestra_el_caso_con_sus_fotos(self):
        compromiso, final = ligar_compromiso_con_par(self.actividad, self.funcionario)
        self._validar(self.inicio)

        validadas = self.client.get('/verificacion/', {'estado': 'APROBADA'})

        pestanas = {p['estado']: p['total'] for p in validadas.context['pestanas']}
        self.assertEqual(pestanas['APROBADA'], 1)
        self.assertEqual(pestanas['PENDIENTE'], 0)
        self.assertContains(validadas, 'Validadas')
        self.assertContains(validadas, 'aria-current="page"')
        self.assertContains(validadas, f'Compromiso #{compromiso.pk}')
        self.assertContains(validadas, self.inicio.codigo_verificador)
        self.assertContains(validadas, final.codigo_verificador)
        # Un estado desconocido vuelve a "Por validar".
        self.assertEqual(
            self.client.get('/verificacion/', {'estado': 'X'}).context['estado_filtro'], 'PENDIENTE',
        )

    def test_pedir_correccion_devuelve_el_par(self):
        compromiso, final = ligar_compromiso_con_par(self.actividad, self.funcionario)

        self._validar(final, Evidencia.Estado.CORRECCION, 'La foto final está borrosa.')

        self.inicio.refresh_from_db()
        final.refresh_from_db()
        compromiso.refresh_from_db()
        self.assertEqual(self.inicio.estado, Evidencia.Estado.CORRECCION)
        self.assertEqual(final.estado, Evidencia.Estado.CORRECCION)
        self.assertNotEqual(compromiso.estado, CompromisoAgenda.Estado.REALIZADO)

    def test_no_se_marca_realizado_sin_foto_final_aprobada(self):
        compromiso = CompromisoAgenda.objects.create(
            solicitante='Vecino',
            delegacion=self.delegacion,
            responsable=self.funcionario,
            creado_por=self.funcionario,
            fecha_comprometida=self.hoy,
            actividad=self.actividad,
            estado=CompromisoAgenda.Estado.EN_PROCESO,
        )
        self.actividad.marcar_evidencias_previas_como_inicio()
        Evidencia.objects.filter(pk=self.inicio.pk).update(estado=Evidencia.Estado.APROBADA)

        with self.assertRaisesMessage(ValidationError, 'sube la foto FINAL'):
            compromiso.registrar_transicion(
                CompromisoAgenda.Estado.REALIZADO, self.funcionario, 'Trabajo listo',
            )

    def test_api_aplica_la_misma_regla(self):
        api = APIClient()
        api.force_authenticate(self.delegado)
        url = f'/api/v1/evidencias/{self.inicio.pk}/validar/'

        sin_compromiso = api.post(url, {'decision': Evidencia.Estado.APROBADA}, format='json')
        self.assertEqual(sin_compromiso.status_code, 400)
        self.assertIn('compromiso', sin_compromiso.json())

        _, final = ligar_compromiso_con_par(self.actividad, self.funcionario)
        con_par = api.post(url, {'decision': Evidencia.Estado.APROBADA}, format='json')
        self.assertEqual(con_par.status_code, 200, con_par.content)
        self.assertEqual(con_par.json()['momento'], Evidencia.Momento.INICIO)
        final.refresh_from_db()
        self.assertEqual(final.estado, Evidencia.Estado.APROBADA)


class ReabrirValidacionTests(TestCase):
    """Coordinación y Administración pueden deshacer una validación ya decidida."""

    def setUp(self):
        self.hoy = timezone.localdate()
        self.delegacion = Delegacion.objects.create(nombre='Delegación Reapertura', codigo='DRA')
        self.funcionario = Usuario.objects.create_user(
            username='funcionario.reabrir',
            password='TestPassword123!',
            rol=Usuario.Rol.FUNCIONARIO,
            delegacion=self.delegacion,
        )
        self.delegado = Usuario.objects.create_user(
            username='delegado.reabrir',
            password='TestPassword123!',
            rol=Usuario.Rol.DELEGADO,
            delegacion=self.delegacion,
        )
        self.coordinador = Usuario.objects.create_user(
            username='coordinador.reabrir',
            password='TestPassword123!',
            rol=Usuario.Rol.COORDINADOR,
        )
        self.actividad = Actividad.objects.create(
            funcionario=self.funcionario,
            delegacion=self.delegacion,
            fecha_actividad=self.hoy,
        )
        self.inicio = Evidencia.objects.create(actividad=self.actividad)
        self.compromiso, self.final = ligar_compromiso_con_par(
            self.actividad, self.funcionario, estado=CompromisoAgenda.Estado.EN_PROCESO,
        )
        # El delegado aprueba inicio y final: el compromiso queda Realizado.
        self.client.force_login(self.delegado)
        self.client.post(
            f'/verificacion/{self.inicio.pk}/validar/',
            {'decision': Evidencia.Estado.APROBADA},
        )
        self.compromiso.refresh_from_db()
        self.assertEqual(self.compromiso.estado, CompromisoAgenda.Estado.REALIZADO)

    def _reabrir(self, usuario, evidencia, motivo='La foto final no muestra el trabajo terminado.', **datos):
        self.client.force_login(usuario)
        return self.client.post(
            f'/verificacion/{evidencia.pk}/reabrir/',
            {'motivo': motivo, **datos},
            follow=True,
        )

    def _estados(self):
        self.inicio.refresh_from_db()
        self.final.refresh_from_db()
        self.compromiso.refresh_from_db()
        return self.inicio.estado, self.final.estado, self.compromiso.estado

    def test_coordinador_reabre_solo_la_final_y_el_compromiso_vuelve_a_en_proceso(self):
        respuesta = self._reabrir(self.coordinador, self.final, alcance=Evidencia.Momento.FINAL)

        self.assertEqual(self._estados(), (
            Evidencia.Estado.APROBADA,
            Evidencia.Estado.CORRECCION,
            CompromisoAgenda.Estado.EN_PROCESO,
        ))
        self.assertIsNone(self.compromiso.fecha_realizacion)
        self.assertEqual(self.final.observacion_rechazo, 'La foto final no muestra el trabajo terminado.')
        self.assertContains(respuesta, 'Validación reabierta')
        self.assertContains(respuesta, f'compromiso #{self.compromiso.pk} pasó de Realizado')
        auditoria = RegistroAuditoria.objects.get(accion='REABRIR_VALIDACION_EVIDENCIA')
        self.assertEqual(auditoria.usuario, self.coordinador)
        self.assertEqual(auditoria.identificador_registro, str(self.final.pk))
        self.assertEqual(auditoria.valor_anterior['estado'], Evidencia.Estado.APROBADA)
        self.assertEqual(auditoria.valor_nuevo['motivo'], 'La foto final no muestra el trabajo terminado.')
        self.assertTrue(RegistroAuditoria.objects.filter(
            accion='CAMBIO_ESTADO_AUTOMATICO_COMPROMISO',
            identificador_registro=str(self.compromiso.pk),
        ).exists())
        # La actividad vuelve a aceptar fotos para corregir la final.
        self.assertFalse(self.actividad.cerrada_a_evidencias())

    def test_reabrir_inicio_y_final(self):
        self._reabrir(self.coordinador, self.inicio, alcance='AMBOS')

        self.assertEqual(self._estados(), (
            Evidencia.Estado.CORRECCION,
            Evidencia.Estado.CORRECCION,
            CompromisoAgenda.Estado.EN_PROCESO,
        ))
        self.assertEqual(
            RegistroAuditoria.objects.filter(accion='REABRIR_VALIDACION_EVIDENCIA').count(), 2,
        )

    def test_delegado_y_funcionario_no_pueden_reabrir(self):
        for usuario in (self.delegado, self.funcionario):
            respuesta = self._reabrir(usuario, self.final, alcance=Evidencia.Momento.FINAL)
            self.assertContains(respuesta, 'Solo Coordinación y Administración')

        self.assertEqual(self._estados(), (
            Evidencia.Estado.APROBADA,
            Evidencia.Estado.APROBADA,
            CompromisoAgenda.Estado.REALIZADO,
        ))
        self.assertFalse(RegistroAuditoria.objects.filter(accion='REABRIR_VALIDACION_EVIDENCIA').exists())

    def test_el_motivo_es_obligatorio(self):
        respuesta = self._reabrir(self.coordinador, self.final, motivo='   ', alcance=Evidencia.Momento.FINAL)

        self.assertContains(respuesta, 'Indica el motivo para reabrir la validación.')
        self.assertEqual(self._estados()[1], Evidencia.Estado.APROBADA)

    def test_no_se_reabre_en_un_periodo_cerrado(self):
        from sgr_app.models import Cargo, ItemMedicion, PeriodoMedicion

        periodo = PeriodoMedicion.objects.create(
            nombre='Período cerrado',
            fecha_inicio=self.hoy.replace(day=1),
            fecha_termino=self.hoy,
        )
        item = ItemMedicion.objects.create(
            cargo=Cargo.objects.create(nombre='Cargo reapertura'),
            periodo=periodo,
            nombre_item='Ítem reapertura',
            meta_cuantitativa=10,
            ponderador=100,
        )
        Actividad.objects.filter(pk=self.actividad.pk).update(item=item)
        PeriodoMedicion.objects.filter(pk=periodo.pk).update(cerrado=True)

        respuesta = self._reabrir(self.coordinador, self.final, alcance=Evidencia.Momento.FINAL)

        self.assertContains(respuesta, 'está cerrado')
        self.assertEqual(self._estados()[1], Evidencia.Estado.APROBADA)

    def test_boton_solo_visible_para_coordinacion(self):
        url_reabrir = f'/verificacion/{self.inicio.pk}/reabrir/'

        self.client.force_login(self.coordinador)
        respuesta = self.client.get('/verificacion/?estado=APROBADA')
        self.assertContains(respuesta, 'Reabrir validación')
        self.assertContains(respuesta, url_reabrir)
        self.assertContains(respuesta, 'Inicio y final')

        self.client.force_login(self.delegado)
        respuesta = self.client.get('/verificacion/?estado=APROBADA')
        self.assertNotContains(respuesta, 'Reabrir validación')
        self.assertNotContains(respuesta, url_reabrir)
