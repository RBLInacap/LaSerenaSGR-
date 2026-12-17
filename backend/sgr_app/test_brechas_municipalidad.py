"""Brechas detectadas al contrastar el código con lo que pide la municipalidad.

Cada prueba indica el ítem de CHECKLIST_REQUISITOS_SGR.md que verifica.
"""
import csv
import io
import socket
import threading
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.core import mail
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from openpyxl import load_workbook
from PIL import Image

from sgr_app.forms import CompromisoAgendaForm
from sgr_app.models import (
    Actividad,
    AjusteIncentivo,
    Area,
    AreaApoyo,
    AtencionSocial,
    Cargo,
    CasoSocial,
    CompromisoAgenda,
    ConceptoAjuste,
    ConsultaInterna,
    Delegacion,
    ElementoCatastro,
    Evidencia,
    ItemMedicion,
    ObservacionCompromiso,
    PeriodoMedicion,
    RegistroAuditoria,
    Solicitante,
    Territorio,
    TipoAtencionSocial,
    Usuario,
    calcular_cumplimiento_por_modo,
)
from sgr_app.services import antivirus
from sgr_app.services.calculos import calcular_dias_periodo, calcular_metricas_funcionario
from sgr_app.services.catalogos import opciones_territorio
from sgr_app.services.configuracion import snapshot_configuracion_periodo
from sgr_app.services.evidencias import validar_archivo_evidencia

PASSWORD = 'TestPassword123!'
PDF_VALIDO = b'%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n'


def _imagen(nombre='foto.jpg'):
    buffer = BytesIO()
    Image.new('RGB', (8, 8), color='green').save(buffer, format='JPEG')
    return SimpleUploadedFile(nombre, buffer.getvalue(), content_type='image/jpeg')


def _pdf(contenido=PDF_VALIDO, nombre='acta.pdf'):
    return SimpleUploadedFile(nombre, contenido, content_type='application/pdf')


class BrechasMunicipalidadTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.hoy = timezone.localdate()
        inicio_mes = ((cls.hoy.month - 1) // 3) * 3 + 1
        cls.inicio = date(cls.hoy.year, inicio_mes, 1)
        fin_mes = inicio_mes + 3
        cls.fin = (
            date(cls.hoy.year + 1, 1, 1) if fin_mes == 13 else date(cls.hoy.year, fin_mes, 1)
        ) - timedelta(days=1)
        cls.del_a = Delegacion.objects.create(nombre='Delegación Norte', codigo='NOR')
        cls.del_b = Delegacion.objects.create(nombre='Delegación Sur', codigo='SUR')
        cls.area = Area.objects.create(nombre='Territorial')
        cls.area_social = Area.objects.create(nombre='Social')
        cls.cargo = Cargo.objects.create(nombre='Gestor', area=cls.area, prefijo_codigo='ORC')
        cls.cargo_social = Cargo.objects.create(nombre='Gestor social', area=cls.area_social)
        cls.periodo = PeriodoMedicion.objects.create(
            nombre='Trimestre actual', fecha_inicio=cls.inicio, fecha_termino=cls.fin,
        )
        cls.item = ItemMedicion.objects.create(
            cargo=cls.cargo, periodo=cls.periodo, nombre_item='Atenciones',
            meta_cuantitativa=10, ponderador=70,
        )
        cls.item_pct = ItemMedicion.objects.create(
            cargo=cls.cargo, periodo=cls.periodo, nombre_item='Soluciones al ingreso al tubo',
            meta_cuantitativa=80, ponderador=30, modo_calculo='PCT_REALIZADOS',
        )
        cls.item_social = ItemMedicion.objects.create(
            cargo=cls.cargo_social, periodo=cls.periodo, nombre_item='Atención social',
            meta_cuantitativa=10, ponderador=100,
        )
        crear = Usuario.objects.create_user
        cls.admin = crear(username='b.admin', password=PASSWORD, rol=Usuario.Rol.ADMINISTRADOR)
        cls.coord = crear(username='b.coord', password=PASSWORD, rol=Usuario.Rol.COORDINADOR)
        cls.delegado = crear(username='b.delegado', password=PASSWORD, rol=Usuario.Rol.DELEGADO,
                             delegacion=cls.del_a)
        cls.delegado_b = crear(username='b.delegado.b', password=PASSWORD, rol=Usuario.Rol.DELEGADO,
                               delegacion=cls.del_b)
        cls.func = crear(username='b.func', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO,
                         delegacion=cls.del_a, cargo=cls.cargo, area_entidad=cls.area,
                         first_name='Ana', last_name='Responsable')
        cls.colega = crear(username='b.colega', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO,
                           delegacion=cls.del_a, cargo=cls.cargo, area_entidad=cls.area)
        cls.func_b = crear(username='b.func.b', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO,
                           delegacion=cls.del_b, cargo=cls.cargo, area_entidad=cls.area)
        cls.social = crear(username='b.social', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO,
                           delegacion=cls.del_a, cargo=cls.cargo_social, area_entidad=cls.area_social)
        cls.consulta = crear(username='b.consulta', password=PASSWORD, rol=Usuario.Rol.CONSULTA)
        TipoAtencionSocial.objects.create(area=cls.area_social, nombre='Orientación')

    def _c(self, usuario=None):
        cliente = Client()
        if usuario:
            cliente.force_login(usuario)
        return cliente

    def _compromiso(self, **extra):
        datos = dict(
            solicitante='Vecina', delegacion=self.del_a, responsable=self.func,
            creado_por=self.delegado, fecha_comprometida=self.fin, fecha_compromiso=self.fin,
            estado=CompromisoAgenda.Estado.PENDIENTE,
        )
        datos.update(extra)
        return CompromisoAgenda.objects.create(**datos)

    # --- AGE-09, AGE-18, COL-04: el responsable asignado gestiona y comenta ------
    def test_responsable_asignado_por_el_delegado_cambia_estado_y_comenta(self):
        compromiso = self._compromiso()
        cliente = self._c(self.func)
        respuesta = cliente.post(f'/tubo/{compromiso.pk}/cambiar-estado/',
                                 {'estado': 'EN_PROCESO', 'observacion': 'Lo tomo'})
        self.assertEqual(respuesta.status_code, 302)
        compromiso.refresh_from_db()
        self.assertEqual(compromiso.estado, CompromisoAgenda.Estado.EN_PROCESO)
        cliente.post(f'/tubo/{compromiso.pk}/comentarios/', {'comentario': 'Avance informado'})
        self.assertTrue(ObservacionCompromiso.objects.filter(compromiso=compromiso, texto='Avance informado').exists())

    def test_colega_comenta_pero_no_gestiona_y_otra_delegacion_no_accede(self):
        compromiso = self._compromiso()
        colega = self._c(self.colega)
        self.assertEqual(colega.post(f'/tubo/{compromiso.pk}/cambiar-estado/',
                                     {'estado': 'EN_PROCESO', 'observacion': 'x'}).status_code, 403)
        respuesta = colega.post(f'/tubo/{compromiso.pk}/comentarios/', {'comentario': '¿Te ayudo?'})
        self.assertRedirects(respuesta, f'/tubo/#compromiso-{compromiso.pk}', fetch_redirect_response=False)
        self.assertEqual(self._c(self.func_b).post(
            f'/tubo/{compromiso.pk}/comentarios/', {'comentario': 'x'}).status_code, 403)

    # --- AGE-10, SEG-13, CA-09: cambio automático auditado ----------------------
    def test_aprobar_evidencia_audita_el_cambio_automatico_del_compromiso(self):
        actividad = Actividad.objects.create(funcionario=self.func, delegacion=self.del_a,
                                             fecha_actividad=self.hoy, item_medicion=self.item)
        compromiso = self._compromiso(actividad=actividad)
        actividad.compromiso_agenda = compromiso
        actividad.save(update_fields=['compromiso_agenda'])
        evidencia = Evidencia.objects.create(actividad=actividad)  # INICIO
        Evidencia.objects.create(actividad=actividad)  # FINAL: sin ella no se cierra
        self._c(self.delegado).post(f'/verificacion/{evidencia.pk}/validar/', {'decision': 'APROBADA'})
        compromiso.refresh_from_db()
        self.assertEqual(compromiso.estado, CompromisoAgenda.Estado.REALIZADO)
        auditoria = RegistroAuditoria.objects.get(
            accion='CAMBIO_ESTADO_AUTOMATICO_COMPROMISO', identificador=str(compromiso.pk),
            valor_nuevo__estado='REALIZADO',
        )
        self.assertEqual(auditoria.usuario, self.delegado)
        self.assertTrue(compromiso.historial_observaciones.filter(texto__contains='automáticamente').exists())

    # --- ADM-33, AGE-24: ítems porcentuales con fórmula declarada ----------------
    def test_formulas_porcentuales(self):
        self.assertEqual(calcular_cumplimiento_por_modo('PCT_REALIZADOS', 100, 80), 125)
        self.assertEqual(calcular_cumplimiento_por_modo('PCT_PENDIENTES', 8, 10), 100)
        self.assertAlmostEqual(calcular_cumplimiento_por_modo('PCT_PENDIENTES', 20, 10), 50)
        self.assertEqual(calcular_cumplimiento_por_modo('PCT_REALIZADOS', 0, 80, hay_base=False), 0)

    def test_item_porcentual_usa_los_compromisos_del_tubo(self):
        for estado in ('REALIZADO', 'REALIZADO', 'PENDIENTE', 'EN_PROCESO'):
            self._compromiso(estado=estado)
        metricas = calcular_metricas_funcionario(self.func, self.periodo)
        detalle = next(i for i in metricas['items'] if i['item_id'] == self.item_pct.pk)
        self.assertEqual(detalle['avance_aprobado'], 50.0)
        self.assertEqual(detalle['cumplimiento_pct'], 62.5)
        self.assertEqual(detalle['aporte_ponderado'], 18.75)
        self.assertTrue(detalle['es_porcentual'])

    def test_item_porcentual_valida_meta_y_se_congela(self):
        with self.assertRaises(ValidationError):
            ItemMedicion(cargo=self.cargo_social, periodo=self.periodo, nombre_item='x',
                         meta_cuantitativa=120, ponderador=0, modo_calculo='PCT_PENDIENTES').save()
        item = ItemMedicion.objects.create(cargo=self.cargo_social, periodo=self.periodo, nombre_item='Legado',
                                           meta_cuantitativa=5, ponderador=0, medir_compromisos=True)
        self.assertEqual(item.modo_calculo, 'COMPROMISOS')
        modos = {i['nombre_item']: i['modo_calculo'] for i in snapshot_configuracion_periodo(self.periodo)['items']}
        self.assertEqual(modos['Soluciones al ingreso al tubo'], 'PCT_REALIZADOS')

    # --- TAB-13: días al cierre ---------------------------------------------------
    def test_dias_al_cierre(self):
        info = calcular_dias_periodo(self.periodo, self.hoy)
        self.assertEqual(info['dias_restantes'], info['dias_totales'] - info['dias_transcurridos'])

    # --- CAL-08: máximo de felicitaciones y valor sugerido -------------------------
    def test_maximo_de_felicitaciones_y_valor_sugerido(self):
        concepto = ConceptoAjuste.objects.create(nombre='Felicitación vecinal', naturaleza='POSITIVO',
                                                 valor_por_defecto=10, maximo_por_periodo=2)
        cliente = self._c(self.coord)
        for _ in range(3):
            cliente.post('/ajustes/', {'periodo': self.periodo.pk, 'funcionario': self.func.pk,
                                       'concepto': concepto.pk, 'motivo': 'Felicitación', 'valor_porcentaje': ''})
        ajustes = AjusteIncentivo.objects.filter(concepto=concepto, funcionario=self.func)
        self.assertEqual(ajustes.count(), 2)
        self.assertEqual(ajustes.first().valor_porcentaje, 10)
        self.assertEqual(cliente.get('/ajustes/', {'periodo': self.periodo.pk, 'naturaleza': 'NEGATIVO'}).status_code, 200)

    # --- ORG-05, ORG-06, ADM-40: catálogos administrables ---------------------------
    def test_territorios_por_delegacion_y_validacion_en_el_formulario(self):
        Territorio.objects.create(nombre='Sector Norte 1', delegacion=self.del_a)
        Territorio.objects.create(nombre='Sector Sur 1', delegacion=self.del_b)
        AreaApoyo.objects.create(nombre='Alumbrado')
        opciones = opciones_territorio(self.del_a.pk)
        self.assertIn('Sector Norte 1', opciones)
        self.assertNotIn('Sector Sur 1', opciones)
        form = CompromisoAgendaForm(data={
            'solicitante': 'Vecino', 'origen': 'EXT', 'territorio': 'Sector Sur 1', 'delegacion': self.del_a.pk,
            'responsable': self.func.pk, 'fecha_comprometida': self.fin.isoformat(), 'area_apoyo': 'Alumbrado',
            'descripcion': 'x', 'observacion': '',
        }, user=self.coord, periodo=self.periodo)
        self.assertFalse(form.is_valid())
        self.assertIn('territorio', form.errors)

    def test_mantenedores_de_territorios_y_areas_de_apoyo(self):
        cliente = self._c(self.admin)
        cliente.post('/mantenedores/areas-apoyo/crear/', {'nombre': 'Obras', 'descripcion': '', 'activo': 'on'})
        self.assertTrue(AreaApoyo.objects.filter(nombre='Obras').exists())
        cliente.post('/mantenedores/territorios/crear/', {'nombre': 'Villa Uno', 'delegacion': self.del_a.pk, 'activo': 'on'})
        respuesta = cliente.post('/mantenedores/territorios/crear/', {'nombre': 'villa uno', 'delegacion': self.del_a.pk, 'activo': 'on'})
        self.assertContains(respuesta, 'Ya existe un territorio')
        self.assertEqual(self._c(self.func).get('/mantenedores/territorios/').status_code, 403)

    # --- EVI-06: prefijo por cargo y carpeta por delegación --------------------------
    def test_codigo_con_prefijo_del_cargo_y_carpeta_por_delegacion(self):
        actividad = Actividad.objects.create(funcionario=self.func, delegacion=self.del_a, fecha_actividad=self.hoy)
        evidencia = Evidencia.objects.create(actividad=actividad, archivo_foto=_imagen())
        self.assertTrue(evidencia.codigo_verificador.startswith('ORC'))
        self.assertIn('evidencias/NOR/', evidencia.archivo_foto.name)
        with self.assertRaises(ValidationError):
            Cargo(nombre='X', prefijo_codigo='A').full_clean()

    # --- SOC-05, SOC-06: atención social medida y verificada ---------------------------
    def test_gestion_social_crea_actividad_evidencia_y_compromiso(self):
        if self.fin <= self.hoy:
            self.skipTest('El período termina hoy: no hay fechas futuras para el compromiso.')
        caso = CasoSocial.objects.create(codigo_caso='CASO-1', persona_anonimizada='Usuaria X', delegacion=self.del_a)
        tipo = TipoAtencionSocial.objects.get(nombre='Orientación')
        Territorio.objects.create(nombre='Sector Norte 2', delegacion=self.del_a)
        AreaApoyo.objects.get_or_create(nombre='DIDECO')
        respuesta = self._c(self.social).post('/casos-sociales/', {
            'action': 'registrar_atencion', 'caso_id': caso.pk, 'tipo_atencion_catalogo_id': tipo.pk,
            'detalle': 'Orientación PGU', 'resultado': 'Postulación', 'fecha_gestion': self.fin.isoformat(),
            'item_medicion_id': self.item_social.pk, 'requiere_visita': 'on', 'ingreso_tubo': 'on',
            'compromiso_fecha': self.fin.isoformat(), 'compromiso_territorio': 'Sector Norte 2',
            'compromiso_area_apoyo': 'DIDECO', 'fotos': [_imagen()],
            'contacto_telefono': '912345678',
        })
        self.assertRedirects(respuesta, '/casos-sociales/')
        atencion = AtencionSocial.objects.get(caso=caso)
        self.assertEqual(atencion.actividad.contacto_telefono, '+56912345678')
        self.assertTrue(atencion.requiere_visita)
        self.assertEqual(atencion.actividad.item_medicion, self.item_social)
        self.assertEqual(atencion.actividad.evidencias.count(), 1)
        self.assertEqual(atencion.estado_validacion, 'PENDIENTE')
        self.assertIsNotNone(atencion.actividad.compromiso_agenda)
        evidencia = atencion.actividad.evidencias.get()
        self.assertEqual(evidencia.momento, Evidencia.Momento.INICIO)
        # Regla inicio/final: el delegado valida cuando ya estÃ¡ la foto final.
        Evidencia.objects.create(actividad=atencion.actividad)
        self._c(self.delegado).post(f'/verificacion/{evidencia.pk}/validar/', {'decision': 'APROBADA'})
        metricas = calcular_metricas_funcionario(self.social, self.periodo)
        self.assertEqual(metricas['items'][0]['avance_aprobado'], 1)
        pagina = self._c(self.social).get('/casos-sociales/')
        self.assertEqual(pagina.context['estadisticas_sociales']['validadas'], 1)
        archivo = self._c(self.social).get('/casos-sociales/', {'formato': 'csv'})
        filas = list(csv.reader(io.StringIO(archivo.content.decode('utf-8-sig'))))
        self.assertEqual(filas[3][0], 'CASO-1')
        self.assertNotIn('Usuaria X', archivo.content.decode('utf-8-sig'))

    # --- EVI-07, EVI-12: PDF y antivirus ---------------------------------------------------
    def test_pdf_valido_se_acepta_y_se_guarda_como_documento(self):
        actividad = Actividad.objects.create(funcionario=self.func, delegacion=self.del_a, fecha_actividad=self.hoy)
        cliente = self._c(self.func)
        cliente.post(f'/personal/actividades/{actividad.pk}/evidencias/', {'fotos': [_pdf()]})
        evidencia = actividad.evidencias.get()
        self.assertTrue(evidencia.es_documento)
        self.assertTrue(evidencia.verificar_integridad())

    def test_pdf_con_contenido_activo_se_rechaza(self):
        with self.assertRaisesMessage(ValidationError, 'contenido activo'):
            validar_archivo_evidencia(_pdf(PDF_VALIDO.replace(b'/Catalog', b'/Catalog /OpenAction << /JavaScript (x) >>')))

    @override_settings(EVIDENCE_ANTIVIRUS='clamd')
    def test_antivirus_bloquea_y_alerta(self):
        with patch.object(antivirus, '_respuesta_instream', return_value='stream: Eicar-Test-Signature FOUND'):
            with self.assertRaisesMessage(ValidationError, 'antivirus'):
                validar_archivo_evidencia(_imagen())
        with patch.object(antivirus, '_respuesta_instream', return_value='stream: OK'):
            self.assertEqual(validar_archivo_evidencia(_imagen())['antivirus'], 'limpio')
        with patch.object(antivirus, '_respuesta_instream', side_effect=OSError('sin clamd')):
            with self.assertRaisesMessage(ValidationError, 'No fue posible verificar'):
                validar_archivo_evidencia(_imagen())

    def test_protocolo_instream_con_un_clamd_simulado(self):
        servidor = socket.socket()
        servidor.bind(('127.0.0.1', 0))
        servidor.listen(1)
        recibido = []

        def atender():
            conexion, _ = servidor.accept()
            datos = b''
            while not datos.endswith(b'\0\0\0\0'):
                datos += conexion.recv(65536)
            recibido.append(datos)
            conexion.sendall(b'stream: OK\0')
            conexion.close()

        hilo = threading.Thread(target=atender)
        hilo.start()
        with override_settings(CLAMD_SOCKET='', CLAMD_HOST='127.0.0.1', CLAMD_PORT=servidor.getsockname()[1]):
            self.assertEqual(antivirus._respuesta_instream(_imagen()), 'stream: OK')
        hilo.join(5)
        servidor.close()
        self.assertTrue(recibido[0].startswith(b'zINSTREAM\0'))

    # --- INF-05: exportaciones CSV y Excel ----------------------------------------------
    def test_exportaciones_en_excel(self):
        self._compromiso()
        cliente = self._c(self.coord)
        for ruta in ('/semaforo/', '/tubo/', '/informes/', f'/personal/?id={self.func.pk}'):
            respuesta = cliente.get(ruta + ('&' if '?' in ruta else '?') + 'formato=xlsx')
            self.assertEqual(respuesta.status_code, 200, ruta)
            self.assertIn('spreadsheetml', respuesta['Content-Type'])
            hoja = load_workbook(BytesIO(respuesta.content)).active
            self.assertTrue(str(hoja['A2'].value).startswith('Generado'))
        csv_tubo = cliente.get('/tubo/', {'formato': 'csv', 'periodo': 'todos'})
        self.assertIn('Vecina', csv_tubo.content.decode('utf-8-sig'))

    # --- AGE-08: calendario ----------------------------------------------------------------
    def test_calendario_muestra_los_compromisos_del_mes(self):
        compromiso = self._compromiso(descripcion='Poda en plaza')
        pagina = self._c(self.func).get('/tubo/calendario/', {'mes': f'{self.fin:%Y-%m}'})
        self.assertContains(pagina, 'Poda en plaza')
        self.assertContains(pagina, f'#{compromiso.pk}')
        self.assertNotContains(self._c(self.func_b).get('/tubo/calendario/', {'mes': f'{self.fin:%Y-%m}'}), 'Poda en plaza')

    # --- AGE-12: aviso al vecino --------------------------------------------------------------
    def test_aviso_al_vecino_por_correo_y_por_telefono(self):
        solicitante = Solicitante.objects.create(nombre='Vecina', correo='vecina@ejemplo.cl')
        actividad = Actividad.objects.create(funcionario=self.func, delegacion=self.del_a,
                                             fecha_actividad=self.hoy, solicitante=solicitante)
        compromiso = self._compromiso(actividad=actividad)
        cliente = self._c(self.func)
        cliente.post(f'/tubo/{compromiso.pk}/cambiar-estado/', {
            'estado': 'REPROGRAMADO', 'observacion': 'Falta material', 'avisar_vecino': 'on', 'medio_aviso': 'CORREO'})
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('Reprogramado', mail.outbox[0].body)
        cliente.post(f'/tubo/{compromiso.pk}/cambiar-estado/', {
            'estado': 'EN_PROCESO', 'observacion': 'Se retoma', 'avisar_vecino': 'on', 'medio_aviso': 'TELEFONO'})
        self.assertEqual(RegistroAuditoria.objects.filter(accion='AVISO_VECINO_COMPROMISO').count(), 2)
        self.assertTrue(compromiso.historial_observaciones.filter(texto__startswith='Aviso al vecino por llamada').exists())

    # --- COL-06: consultas entre delegaciones ----------------------------------------------------
    def test_consultas_entre_delegaciones(self):
        cliente = self._c(self.delegado)
        respuesta = cliente.post('/consultas/', {'asunto': 'Camión aljibe', 'destino': self.del_b.pk,
                                                 'referencia': 'Compromiso #1', 'mensaje': '¿Pueden prestarlo?'})
        consulta = ConsultaInterna.objects.get()
        self.assertRedirects(respuesta, f'/consultas/{consulta.pk}/')
        destino = self._c(self.delegado_b)
        self.assertEqual(destino.get('/dashboard/').context['consultas_pendientes'], 1)
        destino.post(f'/consultas/{consulta.pk}/', {'accion': 'responder', 'texto': 'Sí, el jueves'})
        destino.post(f'/consultas/{consulta.pk}/', {'accion': 'resolver'})
        consulta.refresh_from_db()
        self.assertEqual(consulta.estado, ConsultaInterna.Estado.RESUELTA)
        self.assertEqual(consulta.mensajes.count(), 2)
        self.assertEqual(self._c(self.func_b).get(f'/consultas/{consulta.pk}/').status_code, 200)
        self.assertEqual(self._c(self.colega).get(f'/consultas/{consulta.pk}/').status_code, 200)
        otra = Delegacion.objects.create(nombre='Delegación Este', codigo='EST')
        externo = Usuario.objects.create_user(username='b.externo', password=PASSWORD, rol='FUNCIONARIO', delegacion=otra)
        self.assertEqual(self._c(externo).get(f'/consultas/{consulta.pk}/').status_code, 404)
        self.assertEqual(self._c(self.consulta).get('/consultas/').status_code, 403)

    # --- CTX-01: catastro territorial ------------------------------------------------------------
    def test_catastro_por_delegacion_sin_borrado(self):
        cliente = self._c(self.delegado)
        cliente.post('/catastro/agregar/', {'tipo': 'RIESGO', 'nombre': 'Quebrada', 'delegacion': self.del_a.pk,
                                            'nivel_criticidad': 'ALTO', 'territorio': '', 'direccion': '', 'descripcion': ''})
        elemento = ElementoCatastro.objects.get()
        respuesta = cliente.post('/catastro/agregar/', {'tipo': 'RIESGO', 'nombre': 'Ajeno', 'delegacion': self.del_b.pk,
                                                        'nivel_criticidad': 'ALTO'})
        self.assertEqual(respuesta.status_code, 200)
        self.assertFalse(ElementoCatastro.objects.filter(nombre='Ajeno').exists())
        cliente.post(f'/catastro/{elemento.pk}/estado/')
        elemento.refresh_from_db()
        self.assertFalse(elemento.activo)
        self.assertEqual(self._c(self.delegado_b).post(f'/catastro/{elemento.pk}/estado/').status_code, 404)
        self.assertEqual(self._c(self.consulta).get('/catastro/').status_code, 200)
        self.assertEqual(self._c(self.consulta).post('/catastro/agregar/', {}).status_code, 403)

    # --- CTX-05: transparencia ------------------------------------------------------------------
    def test_transparencia_publica_sin_datos_personales(self):
        self.del_a.horario_atencion = 'Lunes a viernes 08:30-14:00'
        self.del_a.save()
        self._compromiso(estado='REALIZADO')
        pagina = self._c().get('/transparencia/')
        self.assertContains(pagina, 'Lunes a viernes 08:30-14:00')
        self.assertContains(pagina, 'Compromisos realizados')
        self.assertNotContains(pagina, 'Responsable')
        with override_settings(TRANSPARENCIA_PUBLICA=False):
            self.assertEqual(self._c().get('/transparencia/').status_code, 404)

    # --- ORG-04, ADM-14, ADM-20, SOC-07, CTX-06: carga de la matriz ----------------------------
    def test_carga_de_la_matriz_municipal_es_repetible(self):
        call_command('cargar_matriz_municipal', periodo=self.periodo.pk, stdout=io.StringIO())
        call_command('cargar_matriz_municipal', periodo=self.periodo.pk, stdout=io.StringIO())
        territorial = Cargo.objects.get(nombre='Territorial OO.CC.')
        self.assertEqual(territorial.prefijo_codigo, 'ORC')
        items = ItemMedicion.objects.filter(cargo=territorial, periodo=self.periodo)
        self.assertEqual(items.count(), 6)
        self.assertEqual(sum(i.ponderador for i in items), 100)
        self.assertEqual(items.get(nombre_item='Soluciones al ingreso al tubo').modo_calculo, 'PCT_REALIZADOS')
        self.assertTrue(ConceptoAjuste.objects.filter(nombre='Felicitación', maximo_por_periodo=3).exists())
        self.assertTrue(TipoAtencionSocial.objects.filter(nombre='Gestión de subsidios').exists())

    # --- PLA-01/02: diseño responsivo y RNF de geocodificación ----------------------------------
    def test_barra_lateral_solo_ocupa_espacio_en_escritorio(self):
        base = (Path(settings.BASE_DIR) / 'templates' / 'base.html').read_text(encoding='utf-8')
        bloque = base[base.index('.app-sidebar {'):base.index('.sgr-nav, .sgr-nav ul {')]
        self.assertIn('@media (min-width: 992px)', bloque)
        self.assertLess(bloque.index('@media (min-width: 992px)'), bloque.index('flex: 0 0 272px'))

    @override_settings(GEOCODIFICACION_URL='')
    def test_geocodificacion_desactivable(self):
        self.assertEqual(self._c(self.func).get('/api/geocodificar/', {'q': 'Prat 450'}).status_code, 503)
