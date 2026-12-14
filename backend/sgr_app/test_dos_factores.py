"""Pruebas de activación y obligatoriedad de la verificación en dos pasos (RNF-004)."""

import base64
import hashlib
import hmac
from unittest.mock import patch

from django.test import Client, TestCase, override_settings

from sgr_app.dos_factores import CLAVE_SESION, requiere_2fa_obligatorio
from sgr_app.models import RegistroAuditoria, Usuario

PASSWORD = 'TestPassword123!'
AHORA = 1_800_000_000  # instante fijo para que el código sea determinista


def totp(secreto, instante=AHORA):
    clave = base64.b32decode(secreto.upper() + '=' * (-len(secreto) % 8), casefold=True)
    digest = hmac.new(clave, (instante // 30).to_bytes(8, 'big'), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    return f'{(int.from_bytes(digest[offset:offset + 4], "big") & 0x7FFFFFFF) % 1_000_000:06d}'


@patch('sgr_app.web_views.time.time', return_value=AHORA)
class ActivacionDosFactoresTests(TestCase):
    def setUp(self):
        self.user = Usuario.objects.create_user(username='dosf.test', password=PASSWORD)
        self.client = Client()
        self.client.force_login(self.user)

    def test_muestra_qr_y_clave_manual(self, _t):
        response = self.client.get('/mi-cuenta/2fa/')
        self.assertContains(response, 'data:image/svg+xml;base64,')
        self.assertIn(CLAVE_SESION, self.client.session)

    def test_activa_con_codigo_correcto_y_audita(self, _t):
        self.client.get('/mi-cuenta/2fa/')
        secreto = self.client.session[CLAVE_SESION]

        response = self.client.post('/mi-cuenta/2fa/', {'accion': 'activar', 'codigo': totp(secreto)})

        self.assertRedirects(response, '/mi-ficha/', fetch_redirect_response=False)
        self.user.refresh_from_db()
        self.assertTrue(self.user.requires_2fa)
        self.assertEqual(self.user.totp_secret, secreto)
        self.assertTrue(RegistroAuditoria.objects.filter(accion='ACTIVAR_2FA').exists())

    def test_no_activa_con_codigo_incorrecto(self, _t):
        self.client.get('/mi-cuenta/2fa/')
        self.client.post('/mi-cuenta/2fa/', {'accion': 'activar', 'codigo': '000000'})
        self.user.refresh_from_db()
        self.assertFalse(self.user.requires_2fa)

    def test_login_posterior_pide_el_codigo(self, _t):
        self.client.get('/mi-cuenta/2fa/')
        secreto = self.client.session[CLAVE_SESION]
        self.client.post('/mi-cuenta/2fa/', {'accion': 'activar', 'codigo': totp(secreto)})

        nuevo = Client()
        response = nuevo.post('/login/', {'username': 'dosf.test', 'password': PASSWORD})
        self.assertTrue(response.context['show_2fa'])
        # DEF-14: el código usado para activar ya está consumido; se usa el del paso siguiente.
        with patch('sgr_app.web_views.time.time', return_value=AHORA + 30):
            response = nuevo.post('/verificar-2fa/', {'code': totp(secreto, AHORA + 30)})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(nuevo.session['_auth_user_id'], str(self.user.pk))

    def test_codigo_de_activacion_no_sirve_para_iniciar_sesion(self, _t):
        """DEF-14: el código con que se activó la 2FA queda consumido."""
        self.client.get('/mi-cuenta/2fa/')
        secreto = self.client.session[CLAVE_SESION]
        codigo = totp(secreto)
        self.client.post('/mi-cuenta/2fa/', {'accion': 'activar', 'codigo': codigo})

        nuevo = Client()
        nuevo.post('/login/', {'username': 'dosf.test', 'password': PASSWORD})
        nuevo.post('/verificar-2fa/', {'code': codigo})
        self.assertNotIn('_auth_user_id', nuevo.session)

    def test_desactivar_requiere_codigo_valido(self, _t):
        self.user.totp_secret = 'GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ'
        self.user.requires_2fa = True
        self.user.save()

        self.client.post('/mi-cuenta/2fa/', {'accion': 'desactivar', 'codigo': '000000'})
        self.user.refresh_from_db()
        self.assertTrue(self.user.requires_2fa)

        self.client.post('/mi-cuenta/2fa/', {'accion': 'desactivar', 'codigo': totp(self.user.totp_secret)})
        self.user.refresh_from_db()
        self.assertFalse(self.user.requires_2fa)
        self.assertIsNone(self.user.totp_secret)


@override_settings(TWO_FACTOR_REQUIRED_ROLES=['ADMINISTRADOR', 'COORDINADOR'])
class ObligatoriedadDosFactoresTests(TestCase):
    def setUp(self):
        self.admin = Usuario.objects.create_superuser(
            username='admin.dosf', email='admin.dosf@example.com', password=PASSWORD,
            rol=Usuario.Rol.ADMINISTRADOR,
        )
        self.funcionario = Usuario.objects.create_user(
            username='func.dosf', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO,
        )

    def test_rol_obligado_es_redirigido_a_activar(self):
        client = Client()
        client.force_login(self.admin)
        response = client.get('/dashboard/')
        self.assertRedirects(response, '/mi-cuenta/2fa/', fetch_redirect_response=False)

    def test_api_responde_403_hasta_activar(self):
        client = Client()
        client.force_login(self.admin)
        self.assertEqual(client.get('/api/actividades/').status_code, 403)

    def test_puede_cerrar_sesion_y_ver_la_pantalla_de_activacion(self):
        client = Client()
        client.force_login(self.admin)
        self.assertEqual(client.get('/mi-cuenta/2fa/').status_code, 200)
        self.assertEqual(client.post('/logout/').status_code, 302)

    def test_rol_no_obligado_navega_normalmente(self):
        self.assertFalse(requiere_2fa_obligatorio(self.funcionario))
        client = Client()
        client.force_login(self.funcionario)
        self.assertEqual(client.get('/personal/').status_code, 200)

    def test_con_2fa_activa_no_se_redirige_y_no_puede_desactivarla(self):
        self.admin.requires_2fa = True
        self.admin.totp_secret = 'GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ'
        self.admin.save()
        client = Client()
        client.force_login(self.admin)

        self.assertEqual(client.get('/dashboard/').status_code, 200)
        with patch('sgr_app.web_views.time.time', return_value=AHORA):
            client.post('/mi-cuenta/2fa/', {'accion': 'desactivar', 'codigo': totp(self.admin.totp_secret)})
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.requires_2fa)


@patch('sgr_app.web_views.time.time', return_value=AHORA)
class RepeticionCodigoTOTPTests(TestCase):
    """DEF-14 (Evaluación 4): un código TOTP se acepta una sola vez (NIST SP 800-63B §5.1.4.2)."""

    SECRETO = 'GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ'

    def setUp(self):
        self.user = Usuario.objects.create_user(username='replay.test', password=PASSWORD)
        Usuario.objects.filter(pk=self.user.pk).update(totp_secret=self.SECRETO, requires_2fa=True)

    def _login(self, codigo):
        cliente = Client()
        cliente.post('/login/', {'username': 'replay.test', 'password': PASSWORD})
        cliente.post('/verificar-2fa/', {'code': codigo})
        return '_auth_user_id' in cliente.session

    def test_mismo_codigo_no_inicia_dos_sesiones_web(self, _t):
        codigo = totp(self.SECRETO)
        self.assertTrue(self._login(codigo))
        self.assertFalse(self._login(codigo))

    def test_mismo_codigo_no_entrega_dos_tokens_jwt(self, _t):
        datos = {'username': 'replay.test', 'password': PASSWORD, 'codigo_2fa': totp(self.SECRETO)}
        self.assertEqual(Client().post('/api/v1/auth/token/', datos, content_type='application/json').status_code, 200)
        segundo = Client().post('/api/v1/auth/token/', datos, content_type='application/json')
        self.assertEqual(segundo.status_code, 401)
        self.assertEqual(segundo.json()['code'], 'codigo_2fa_invalido')

    def test_codigo_de_un_paso_anterior_al_usado_se_rechaza(self, _t):
        # Se usa el código del paso actual; luego el del paso anterior, aún dentro de la ventana ±1.
        self.assertTrue(self._login(totp(self.SECRETO, AHORA)))
        self.assertFalse(self._login(totp(self.SECRETO, AHORA - 30)))

    def test_codigo_del_paso_siguiente_se_acepta(self, _t):
        self.assertTrue(self._login(totp(self.SECRETO, AHORA)))
        with patch('sgr_app.web_views.time.time', return_value=AHORA + 30):
            self.assertTrue(self._login(totp(self.SECRETO, AHORA + 30)))


@patch('sgr_app.web_views.time.time', return_value=AHORA)
class SecretoTOTPCifradoTests(TestCase):
    """Observación 9.7 (Evaluación 4, OWASP A02): el secreto 2FA se guarda cifrado en la base."""

    SECRETO = 'GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ'

    def setUp(self):
        self.user = Usuario.objects.create_user(username='cifrado.test', password=PASSWORD)
        self.user.totp_secret = self.SECRETO
        self.user.requires_2fa = True
        self.user.save(update_fields=['totp_secret', 'requires_2fa'])

    def _valor_en_la_base(self):
        from django.db import connection

        tabla = connection.ops.quote_name(Usuario._meta.db_table)
        with connection.cursor() as cursor:
            cursor.execute(f'SELECT totp_secret FROM {tabla} WHERE id = %s', [self.user.pk])
            return cursor.fetchone()[0]

    def _login(self, codigo):
        cliente = Client()
        cliente.post('/login/', {'username': 'cifrado.test', 'password': PASSWORD})
        cliente.post('/verificar-2fa/', {'code': codigo})
        return '_auth_user_id' in cliente.session

    def test_la_base_no_guarda_el_secreto_en_claro(self, _t):
        guardado = self._valor_en_la_base()
        self.assertNotIn(self.SECRETO, guardado)
        self.assertTrue(guardado.startswith('gAAAAA'))

    def test_el_codigo_lo_lee_descifrado_y_el_login_funciona(self, _t):
        self.assertEqual(Usuario.objects.get(pk=self.user.pk).totp_secret, self.SECRETO)
        self.assertTrue(self._login(totp(self.SECRETO)))

    def test_un_secreto_antiguo_en_texto_plano_sigue_funcionando(self, _t):
        from django.db import connection

        tabla = connection.ops.quote_name(Usuario._meta.db_table)
        with connection.cursor() as cursor:
            cursor.execute(f'UPDATE {tabla} SET totp_secret = %s WHERE id = %s', [self.SECRETO, self.user.pk])
        self.assertTrue(self._login(totp(self.SECRETO)))

    def test_con_otra_clave_no_se_descifra_y_no_se_acepta_ningun_codigo(self, _t):
        with override_settings(TOTP_ENCRYPTION_KEY='otra-clave-distinta'):
            self.assertIsNone(Usuario.objects.get(pk=self.user.pk).totp_secret)
            self.assertFalse(self._login(totp(self.SECRETO)))

    def test_la_migracion_cifra_los_secretos_existentes(self, _t):
        import importlib

        from django.apps import apps
        from django.db import connection

        migracion = importlib.import_module('sgr_app.migrations.0075_totp_secret_cifrado')
        tabla = connection.ops.quote_name(Usuario._meta.db_table)
        with connection.cursor() as cursor:
            cursor.execute(f'UPDATE {tabla} SET totp_secret = %s WHERE id = %s', [self.SECRETO, self.user.pk])
        migracion.cifrar_existentes(apps, None)
        self.assertTrue(self._valor_en_la_base().startswith('gAAAAA'))
        self.assertEqual(Usuario.objects.get(pk=self.user.pk).totp_secret, self.SECRETO)


@patch('sgr_app.web_views.time.time', return_value=AHORA)
class CodigoDosFactoresPorCorreoTests(TestCase):
    """Envío del código 2FA por correo como alternativa a la aplicación autenticadora."""

    SECRETO = 'GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ'

    def setUp(self):
        from django.core import mail

        self.outbox = mail.outbox
        self.user = Usuario.objects.create_user(
            username='correo.2fa', email='correo.2fa@sim.cl', password=PASSWORD,
        )
        Usuario.objects.filter(pk=self.user.pk).update(totp_secret=self.SECRETO, requires_2fa=True)

    def _codigo_del_correo(self):
        import re

        self.assertEqual(len(self.outbox), 1)
        self.assertEqual(self.outbox[0].to, ['correo.2fa@sim.cl'])
        return re.search(r'\b(\d{6})\b', self.outbox[0].body).group(1)

    def test_contrasena_correcta_envia_el_codigo_vigente_por_correo(self, _t):
        respuesta = Client().post('/login/', {'username': 'correo.2fa', 'password': PASSWORD})
        self.assertTrue(respuesta.context['show_2fa'])
        self.assertEqual(self._codigo_del_correo(), totp(self.SECRETO))

    def test_contrasena_incorrecta_no_envia_correo(self, _t):
        Client().post('/login/', {'username': 'correo.2fa', 'password': 'Incorrecta123!'})
        self.assertEqual(len(self.outbox), 0)

    def test_el_codigo_del_correo_inicia_sesion_una_sola_vez(self, _t):
        """DEF-14 sigue vigente: el código enviado por correo se consume al usarlo."""
        cliente = Client()
        cliente.post('/login/', {'username': 'correo.2fa', 'password': PASSWORD})
        codigo = self._codigo_del_correo()
        cliente.post('/verificar-2fa/', {'code': codigo})
        self.assertEqual(cliente.session['_auth_user_id'], str(self.user.pk))

        otro = Client()
        otro.post('/login/', {'username': 'correo.2fa', 'password': PASSWORD})
        otro.post('/verificar-2fa/', {'code': codigo})
        self.assertNotIn('_auth_user_id', otro.session)

    def test_la_sesion_vuelve_a_su_duracion_normal_tras_el_2fa(self, _t):
        from django.conf import settings

        cliente = Client()
        cliente.post('/login/', {'username': 'correo.2fa', 'password': PASSWORD})
        self.assertEqual(cliente.session.get_expiry_age(), 300)
        cliente.post('/verificar-2fa/', {'code': totp(self.SECRETO)})
        self.assertEqual(cliente.session.get_expiry_age(), settings.SESSION_COOKIE_AGE)

    def test_cuenta_sin_correo_sigue_pidiendo_el_codigo_de_la_aplicacion(self, _t):
        Usuario.objects.filter(pk=self.user.pk).update(email='')
        respuesta = Client().post('/login/', {'username': 'correo.2fa', 'password': PASSWORD})
        self.assertTrue(respuesta.context['show_2fa'])
        self.assertEqual(len(self.outbox), 0)

    def test_si_falla_el_servidor_de_correo_el_acceso_no_se_cae(self, _t):
        with patch('sgr_app.web_views.send_mail', side_effect=OSError('SMTP no responde')):
            respuesta = Client().post('/login/', {'username': 'correo.2fa', 'password': PASSWORD})
        self.assertEqual(respuesta.status_code, 200)
        self.assertTrue(respuesta.context['show_2fa'])

    def test_api_sin_codigo_lo_envia_por_correo_y_pide_codigo_2fa(self, _t):
        datos = {'username': 'correo.2fa', 'password': PASSWORD}
        respuesta = Client().post('/api/v1/auth/token/', datos, content_type='application/json')
        self.assertEqual(respuesta.status_code, 401)
        self.assertEqual(respuesta.json()['code'], 'requiere_2fa')
        datos['codigo_2fa'] = self._codigo_del_correo()
        self.assertEqual(Client().post('/api/v1/auth/token/', datos, content_type='application/json').status_code, 200)
