"""Pruebas de seguridad de caja negra del SGR (Evaluación 4, Ingeniería de Software).

Se ejecutan contra el servidor en marcha (Gunicorn) como lo haría un atacante
externo o un usuario autenticado malintencionado. Cada caso se asocia a una
categoría del OWASP Top 10:2021 y a la dimensión de la tríada CID que protege.

Uso: python pruebas/seguridad_owasp.py http://127.0.0.1:8000 resultados.json
"""
import base64
import hashlib
import hmac
import io
import json
import re
import sys
import time
from datetime import date

import requests

BASE = sys.argv[1].rstrip('/') if len(sys.argv) > 1 else 'http://127.0.0.1:8000'
SALIDA = sys.argv[2] if len(sys.argv) > 2 else 'resultados_seguridad.json'
CLAVE = 'Prueba.Segura.2026!'
SECRETO_TOTP = 'JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP'
RESULTADOS = []


def totp(secreto=SECRETO_TOTP, desfase=0):
    key = base64.b32decode(secreto)
    contador = int(time.time()) // 30 + desfase
    digest = hmac.new(key, contador.to_bytes(8, 'big'), hashlib.sha1).digest()
    off = digest[-1] & 0x0F
    return f"{(int.from_bytes(digest[off:off + 4], 'big') & 0x7FFFFFFF) % 1_000_000:06d}"


def registrar(cid, nombre, owasp, dimension, esperado, obtenido, aprobado, detalle=''):
    RESULTADOS.append({
        'id': cid, 'nombre': nombre, 'owasp': owasp, 'cid': dimension,
        'esperado': esperado, 'obtenido': obtenido,
        'estado': 'Aprobada' if aprobado else 'Fallida', 'detalle': detalle,
    })
    print(f"[{'OK ' if aprobado else 'FALLA'}] {cid} {nombre}: {obtenido}")


def token(usuario, codigo=None):
    datos = {'username': usuario, 'password': CLAVE}
    if codigo:
        datos['codigo_2fa'] = codigo
    return requests.post(f'{BASE}/api/v1/auth/token/', json=datos, timeout=10)


def esperar_nueva_ventana_totp():
    """Evita usar el mismo código en dos casos distintos (ver SEG-10)."""
    restante = 30 - int(time.time()) % 30
    time.sleep(restante + 1)


def cabeceras(t):
    return {'Authorization': f'Bearer {t}'}


def login_web(usuario, codigo=None):
    s = requests.Session()
    r = s.get(f'{BASE}/login/', timeout=10)
    csrf = s.cookies.get('csrftoken')
    datos = {'username': usuario, 'password': CLAVE, 'csrfmiddlewaretoken': csrf}
    if codigo:
        datos['code_2fa'] = codigo
    r = s.post(f'{BASE}/login/', data=datos, headers={'Referer': f'{BASE}/login/'}, timeout=10)
    return s, r


# ---------------------------------------------------------------- preparación
tok = {}
tok['funcionario_centro'] = token('funcionario_centro').json()['access']
tok['funcionario_norte'] = token('funcionario_norte').json()['access']
tok['consulta'] = token('consulta').json().get('access')
tok['delegado_centro'] = token('delegado_centro', totp()).json()['access']
esperar_nueva_ventana_totp()
tok['admin'] = token('admin', totp()).json()['access']


def crear_actividad(t, texto='Revisión de luminaria en pasaje'):
    return requests.post(f'{BASE}/api/v1/actividades/', headers=cabeceras(t), json={
        'fecha_actividad': date.today().isoformat(), 'item_medicion': 54, 'tipo_actividad': 1,
        'actividad_solicitud': texto, 'accion_ejecutada': 'Se inspecciona el lugar',
        'direccion': 'Calle Prat 123, La Serena', 'contacto_nombre': 'Vecino de prueba',
        'contacto_telefono': '+56912345678',
    }, timeout=10)


r_c = crear_actividad(tok['funcionario_centro'])
r_n = crear_actividad(tok['funcionario_norte'])
if r_c.status_code != 201 or r_n.status_code != 201:
    print('No se pudieron crear actividades de prueba:', r_c.status_code, r_c.text[:300], r_n.text[:300])
    sys.exit(1)
act_centro, act_norte = r_c.json()['id'], r_n.json()['id']

# ------------------------------------------------- A01 Pérdida de control de acceso
rutas = ['/dashboard/', '/auditoria/', '/mantenedores/funcionarios/', '/verificacion/']
codigos = {ruta: requests.get(BASE + ruta, allow_redirects=False, timeout=10).status_code for ruta in rutas}
api_anon = requests.get(f'{BASE}/api/v1/usuarios/', timeout=10).status_code
ok = all(c in (302, 401, 403) for c in codigos.values()) and api_anon == 401
registrar('SEG-01', 'Acceso anónimo a páginas y API protegidas', 'A01', 'Confidencialidad',
          'Páginas redirigen al login (302) y la API responde 401 sin token',
          f'Páginas: {codigos}; GET /api/v1/usuarios/ = {api_anon}', ok)

s_func, _ = login_web('funcionario_centro')
vert = {r: s_func.get(BASE + r, allow_redirects=False, timeout=10).status_code
        for r in ['/mantenedores/funcionarios/', '/auditoria/', '/incidentes/']}
post_user = requests.post(f'{BASE}/api/v1/usuarios/', headers=cabeceras(tok['funcionario_centro']),
                          json={'username': 'intruso', 'rol': 'ADMINISTRADOR'}, timeout=10).status_code
ok = all(c in (302, 403) for c in vert.values()) and post_user == 403
registrar('SEG-02', 'Escalamiento vertical de privilegios (funcionario a funciones de administrador)', 'A01',
          'Confidencialidad / Integridad',
          'Rutas de administración negadas (403 o redirección) y POST /api/v1/usuarios/ = 403',
          f'Web: {vert}; POST usuarios = {post_user}', ok)

h1 = requests.get(f'{BASE}/api/v1/actividades/{act_norte}/', headers=cabeceras(tok['funcionario_centro']), timeout=10).status_code
h2 = requests.get(f'{BASE}/api/v1/actividades/{act_norte}/', headers=cabeceras(tok['delegado_centro']), timeout=10).status_code
h3 = requests.patch(f'{BASE}/api/v1/actividades/{act_norte}/', headers=cabeceras(tok['funcionario_centro']),
                    json={'accion_ejecutada': 'alterado'}, timeout=10).status_code
listado = requests.get(f'{BASE}/api/v1/actividades/', headers=cabeceras(tok['funcionario_centro']), timeout=10).json()
ajenas = [a['id'] for a in listado if a['id'] == act_norte]
ok = h1 == 404 and h2 == 404 and h3 in (403, 404) and not ajenas
registrar('SEG-03', 'Acceso horizontal a registros de otra delegación (IDOR)', 'A01', 'Confidencialidad',
          'Leer o modificar una actividad ajena responde 404/403 y el listado no la incluye',
          f'GET funcionario={h1}, GET delegado otra delegación={h2}, PATCH={h3}, ajenas en listado={len(ajenas)}', ok)

if tok['consulta']:
    c1 = crear_actividad(tok['consulta']).status_code
    c2 = requests.delete(f'{BASE}/api/v1/actividades/{act_centro}/?motivo=x', headers=cabeceras(tok['consulta']), timeout=10).status_code
    ok = c1 == 403 and c2 in (403, 404)
    obt = f'POST={c1}, DELETE={c2}'
else:
    ok, obt = False, 'No se pudo obtener token para el usuario de consulta'
registrar('SEG-04', 'Usuario de consulta es de solo lectura', 'A01', 'Integridad',
          'POST y DELETE responden 403', obt, ok)

me = requests.get(f'{BASE}/api/v1/usuarios/', headers=cabeceras(tok['funcionario_centro']), timeout=10).json()
mi_id = me[0]['id'] if isinstance(me, list) and me else None
m1 = requests.patch(f'{BASE}/api/v1/usuarios/{mi_id}/', headers=cabeceras(tok['funcionario_centro']),
                    json={'rol': 'ADMINISTRADOR', 'is_superuser': True}, timeout=10)
yo = requests.get(f'{BASE}/api/v1/usuarios/', headers=cabeceras(tok['funcionario_centro']), timeout=10).json()[0]
ok = m1.status_code in (403, 400) and yo.get('rol') == 'FUNCIONARIO'
registrar('SEG-05', 'Asignación masiva: funcionario intenta cambiar su propio rol', 'A01 / A04', 'Integridad',
          'PATCH rechazado y el rol sigue siendo FUNCIONARIO',
          f'PATCH={m1.status_code}; rol después={yo.get("rol")}', ok)

# ------------------------------------------------------------- A03 Inyección
payloads = ["' OR '1'='1", "admin'--", '" OR 1=1 --', "1; DROP TABLE sgr_app_actividad;--"]
res_login = [token(p).status_code for p in payloads]
res_filtros = []
for p in payloads:
    r = requests.get(f'{BASE}/api/v1/actividades/', headers=cabeceras(tok['funcionario_centro']),
                     params={'search': p, 'delegacion': p, 'fecha_desde': p}, timeout=10)
    res_filtros.append(r.status_code)
sigue = requests.get(f'{BASE}/api/v1/actividades/{act_centro}/', headers=cabeceras(tok['admin']), timeout=10).status_code
ok = all(c in (400, 401) for c in res_login) and all(c in (200, 400) for c in res_filtros) and sigue == 200
registrar('SEG-06', 'Inyección SQL en login y filtros de la API', 'A03', 'Confidencialidad / Integridad',
          'Login rechaza (401/400), filtros no producen error 500 ni datos ajenos, la tabla sigue intacta',
          f'Login: {res_login}; filtros: {res_filtros}; actividad sigue disponible: {sigue}', ok)

xss = '<script>alert("xss")</script><img src=x onerror=alert(1)>'
rx = crear_actividad(tok['funcionario_centro'], texto=xss)
s_admin, _ = login_web('admin', None)
# admin requiere 2FA: se completa en la verificación
esperar_nueva_ventana_totp()
csrf = s_admin.cookies.get('csrftoken')
s_admin.post(f'{BASE}/verificar-2fa/', data={'code': totp(), 'csrfmiddlewaretoken': csrf},
             headers={'Referer': f'{BASE}/login/'}, timeout=10)
html = ''
for ruta in ['/dashboard/', '/personal/', '/mi-ficha/']:
    html += s_func.get(BASE + ruta, timeout=20).text
for ruta in ['/verificacion/', '/informes/']:
    html += s_admin.get(BASE + ruta, timeout=20).text
crudo = '<script>alert("xss")</script>' in html or '<img src=x onerror' in html
escapado = '&lt;script&gt;' in html
ok = rx.status_code == 201 and not crudo and escapado
registrar('SEG-07', 'XSS almacenado en la descripción de una actividad', 'A03', 'Integridad / Confidencialidad',
          'El texto se guarda pero se muestra escapado (&lt;script&gt;), nunca como etiqueta ejecutable',
          f'Alta={rx.status_code}; etiqueta sin escapar en HTML={crudo}; aparece escapada={escapado}', ok)

# ---------------------------------------- A07 Fallas de identificación y autenticación
fallidos = [requests.post(f'{BASE}/api/v1/auth/token/', json={'username': 'funcionario_norte', 'password': 'mala'},
                          timeout=10).status_code for _ in range(6)]
correcta = token('funcionario_norte').status_code
ok = correcta in (401, 429) and 429 in fallidos + [correcta]
registrar('SEG-08', 'Bloqueo por fuerza bruta (5 intentos fallidos)', 'A07', 'Confidencialidad',
          'Tras 5 fallos la cuenta queda bloqueada temporalmente, incluso con la contraseña correcta (429)',
          f'Intentos fallidos: {fallidos}; contraseña correcta después = {correcta}', ok)

sin = token('coordinador')
mal = token('coordinador', '000000')
ok = sin.status_code == 401 and mal.status_code == 401
registrar('SEG-09', 'Verificación en dos pasos obligatoria para roles privilegiados', 'A07', 'Confidencialidad',
          'Sin código o con código incorrecto el token se niega (401)',
          f'Sin código={sin.status_code} ({sin.json().get("code", "")}); código incorrecto={mal.status_code}', ok)

esperar_nueva_ventana_totp()
codigo = totp()
primero = token('coordinador', codigo).status_code
segundo = token('coordinador', codigo).status_code
ok = primero == 200 and segundo == 401
registrar('SEG-10', 'Reutilización del mismo código TOTP (ataque de repetición)', 'A07', 'Confidencialidad',
          'El primer uso del código se acepta (200) y el segundo uso del mismo código se rechaza (401)',
          f'Primer uso={primero}; segundo uso del mismo código={segundo}', ok,
          'NIST SP 800-63B §5.1.4.2: un OTP basado en tiempo se acepta una sola vez en su ventana de validez')

partes = tok['funcionario_centro'].split('.')
carga = json.loads(base64.urlsafe_b64decode(partes[1] + '=' * (-len(partes[1]) % 4)))
carga['user_id'] = str(1)
nueva = base64.urlsafe_b64encode(json.dumps(carga).encode()).decode().rstrip('=')
alterado = f'{partes[0]}.{nueva}.{partes[2]}'
cab_none = base64.urlsafe_b64encode(b'{"alg":"none","typ":"JWT"}').decode().rstrip('=')
sin_firma = f'{cab_none}.{nueva}.'
j1 = requests.get(f'{BASE}/api/v1/usuarios/', headers=cabeceras(alterado), timeout=10).status_code
j2 = requests.get(f'{BASE}/api/v1/usuarios/', headers=cabeceras(sin_firma), timeout=10).status_code
par = token('funcionario_centro').json()
requests.post(f'{BASE}/api/v1/auth/token/logout/', headers=cabeceras(par['access']), json={'refresh': par['refresh']}, timeout=10)
j3 = requests.post(f'{BASE}/api/v1/auth/token/refresh/', json={'refresh': par['refresh']}, timeout=10).status_code
ok = j1 == 401 and j2 == 401 and j3 == 401
registrar('SEG-11', 'Manipulación de tokens JWT (firma alterada, alg=none y refresh revocado)', 'A02 / A07',
          'Confidencialidad / Integridad',
          'Los tres intentos responden 401',
          f'Payload alterado={j1}; alg=none={j2}; refresh tras logout={j3}', ok)

# ------------------------------------------------- A05 Configuración de seguridad
r = requests.get(f'{BASE}/login/', timeout=10)
h = r.headers
req = {
    'Content-Security-Policy': 'frame-ancestors' in h.get('Content-Security-Policy', ''),
    'X-Frame-Options': h.get('X-Frame-Options') == 'DENY',
    'X-Content-Type-Options': h.get('X-Content-Type-Options') == 'nosniff',
    'Referrer-Policy': bool(h.get('Referrer-Policy')),
}
s_tmp, _ = login_web('funcionario_centro')
cookie = [c for c in s_tmp.cookies if c.name == 'sessionid']
httponly = bool(cookie) and cookie[0].has_nonstandard_attr('HttpOnly')
no_existe = requests.get(f'{BASE}/ruta-que-no-existe-xyz/', timeout=10)
sin_traza = 'Traceback' not in no_existe.text and 'DEBUG = True' not in no_existe.text
ok = all(req.values()) and httponly and sin_traza
registrar('SEG-12', 'Cabeceras de seguridad, cookie de sesión y páginas de error', 'A05', 'Confidencialidad',
          'CSP, X-Frame-Options DENY, nosniff y Referrer-Policy presentes; cookie de sesión HttpOnly; 404 sin traza',
          f'Cabeceras: {req}; sessionid HttpOnly={httponly}; 404 sin traza={sin_traza}', ok)

r_csrf = s_tmp.post(f'{BASE}/logout/', data={}, headers={'Referer': f'{BASE}/'}, allow_redirects=False, timeout=10)
ok = r_csrf.status_code == 403
registrar('SEG-13', 'Petición POST sin token CSRF', 'A01', 'Integridad',
          'El servidor rechaza el formulario (403)', f'POST /logout/ sin token = {r_csrf.status_code}', ok)

# ----------------------------------------- A08 / A04 Carga de archivos (evidencias)
from PIL import Image


def contar_evidencias(actividad):
    r = requests.get(f'{BASE}/api/v1/evidencias/', headers=cabeceras(tok['admin']), params={'actividad': actividad}, timeout=10)
    return sum(1 for e in r.json() if e.get('actividad') == actividad)


def subir_web(nombre, contenido, tipo):
    csrf = s_func.cookies.get('csrftoken')
    r = s_func.post(f'{BASE}/personal/actividades/{act_up}/evidencias/', data={'csrfmiddlewaretoken': csrf},
                    files={'fotos': (nombre, contenido, tipo)}, headers={'Referer': f'{BASE}/personal/'}, timeout=30)
    return r


act_up = crear_actividad(tok['funcionario_centro'], 'Actividad para prueba de carga de archivos').json()['id']
buf = io.BytesIO(); Image.new('RGB', (64, 64), (200, 30, 30)).save(buf, 'JPEG')
import os
grande = io.BytesIO(); Image.frombytes('RGB', (1400, 1300), os.urandom(1400 * 1300 * 3)).save(grande, 'PNG')
grande_bytes = grande.getvalue()
TAM_GRANDE = round(len(grande_bytes) / 1048576, 1)
falsos = {
    'php_como_jpg': ('shell.jpg', b'<?php system($_GET["c"]); ?>', 'image/jpeg'),
    'html_como_png': ('x.png', b'<html><script>alert(1)</script></html>', 'image/png'),
    'exe_como_jpg': ('foto.jpg', b'MZ\x90\x00' + b'\x00' * 200, 'image/jpeg'),
    'imagen_grande': ('grande.png', grande_bytes, 'image/png'),
}
antes = contar_evidencias(act_up)
for k, (n, c, t) in falsos.items():
    subir_web(n, c, t)
tras_maliciosos = contar_evidencias(act_up)
subir_web('valida.jpg', buf.getvalue(), 'image/jpeg')
tras_valida = contar_evidencias(act_up)
ok = tras_maliciosos == antes and tras_valida == antes + 1
registrar('SEG-14', 'Carga de archivos maliciosos o sobredimensionados como evidencia', 'A04 / A08', 'Integridad / Disponibilidad',
          f'Los 4 archivos inválidos (PHP, HTML, ejecutable y PNG real de {TAM_GRANDE} MiB, sobre el límite de 5 MiB) se rechazan; una foto JPEG válida sí se guarda',
          f'Evidencias antes={antes}; tras 4 archivos inválidos={tras_maliciosos}; tras foto válida={tras_valida}', ok)

# ---------------------------------------------- A02 Exposición de datos sensibles
lista = requests.get(f'{BASE}/api/v1/usuarios/', headers=cabeceras(tok['delegado_centro']), timeout=10).json()
campos = set().union(*[set(u.keys()) for u in lista]) if isinstance(lista, list) and lista else set()
sensibles = campos & {'password', 'totp_secret', 'email', 'telefono', 'rut_anonimizado'}
act = requests.get(f'{BASE}/api/v1/actividades/{act_centro}/', headers=cabeceras(tok['delegado_centro']), timeout=10).json()
ok = not sensibles and 'contacto_telefono' not in act
registrar('SEG-15', 'Datos personales y secretos ocultos a perfiles no administradores', 'A02', 'Confidencialidad',
          'La API no entrega contraseña, secreto 2FA, correo, teléfono ni RUN a un Delegado',
          f'Campos sensibles visibles: {sorted(sensibles) or "ninguno"}; teléfono del vecino visible: {"contacto_telefono" in act}', ok,
          'Ley 19.628 / Ley 21.719 sobre protección de datos personales')

# --------------------------------------------- Integridad: sin borrado físico
d1 = requests.delete(f'{BASE}/api/v1/actividades/{act_centro}/', headers=cabeceras(tok['admin']), timeout=10).status_code
d2 = requests.delete(f'{BASE}/api/v1/actividades/{act_centro}/', headers=cabeceras(tok['admin']),
                     params={'motivo': 'Prueba de anulación SEG-16'}, timeout=10).status_code
despues = requests.get(f'{BASE}/api/v1/actividades/{act_centro}/', headers=cabeceras(tok['admin']), timeout=10)
ok = d1 == 400 and d2 == 200 and despues.status_code == 200 and despues.json().get('anulada') is True
registrar('SEG-16', 'Eliminación vía API es lógica y exige motivo', 'A04', 'Integridad',
          'Sin motivo responde 400; con motivo la actividad queda anulada (no se borra) y sigue consultable',
          f'Sin motivo={d1}; con motivo={d2}; consulta posterior={despues.status_code}, anulada={despues.json().get("anulada")}', ok)

# --------------------------------------------- A09 Registro y monitoreo
ok_aud = None
s_adm2 = s_admin
pag = s_adm2.get(f'{BASE}/incidentes/', timeout=20).text
ok_aud = 'Bloqueo por intentos fallidos' in pag
registrar('SEG-17', 'Eventos de seguridad quedan en la auditoría', 'A09', 'Integridad / Disponibilidad',
          'El bloqueo de SEG-08 queda como evento de seguridad visible en /incidentes/',
          f'Eventos de intentos fallidos visibles en la auditoría: {ok_aud}', bool(ok_aud))

# --------------------------------------------- A10 SSRF (geocodificación)
g = s_tmp.get(f'{BASE}/api/geocodificar/', params={'lat': 'http://169.254.169.254/', 'lng': '0'}, timeout=10).status_code
g2 = s_tmp.get(f'{BASE}/api/geocodificar/', params={'lat': 'nan', 'lng': 'inf'}, timeout=10).status_code
ok = g == 400 and g2 == 400
registrar('SEG-18', 'Falsificación de peticiones del lado del servidor (SSRF) en geocodificación', 'A10', 'Confidencialidad',
          'Parámetros que no son coordenadas válidas se rechazan (400) sin consultar otra URL',
          f'lat=URL interna → {g}; lat=nan,lng=inf → {g2}', ok)

# --------------------------------------------- Enumeración de usuarios
e1 = requests.post(f'{BASE}/api/v1/auth/token/', json={'username': 'funcionario_centro', 'password': 'x'}, timeout=10).json()
e2 = requests.post(f'{BASE}/api/v1/auth/token/', json={'username': 'no_existe_zz', 'password': 'x'}, timeout=10).json()
ok = e1.get('detail') == e2.get('detail')
registrar('SEG-19', 'Enumeración de cuentas por mensajes de error distintos', 'A07', 'Confidencialidad',
          'Usuario existente e inexistente reciben el mismo mensaje',
          f'Existe: "{e1.get("detail")}"; no existe: "{e2.get("detail")}"', ok)

with open(SALIDA, 'w', encoding='utf-8') as f:
    json.dump(RESULTADOS, f, ensure_ascii=False, indent=2)
print(f"\n{sum(r['estado'] == 'Aprobada' for r in RESULTADOS)}/{len(RESULTADOS)} casos aprobados")
