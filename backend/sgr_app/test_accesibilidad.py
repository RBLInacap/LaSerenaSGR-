"""Accesibilidad (PLA-07, WCAG 2.1 nivel AA): regresiones detectables sin navegador.

La auditoría completa se hizo con axe-core en un navegador real (escritorio y celular), con teclado
y revisando la estructura que lee un lector de pantalla. Estas pruebas cuidan que las correcciones
no se pierdan: idioma, un único título principal, títulos sin saltos de nivel, textos alternativos,
campos con etiqueta, botones y ventanas con nombre, encabezados de tabla no vacíos, y contraste de
los colores de texto definidos en base.html.
"""
import re
from datetime import date, timedelta
from html.parser import HTMLParser
from pathlib import Path

from django.conf import settings
from django.test import Client, TestCase
from django.utils import timezone

from sgr_app.models import (
    Area,
    Cargo,
    CompromisoAgenda,
    ConsultaInterna,
    Delegacion,
    ElementoCatastro,
    IncidenteSeguridad,
    ItemMedicion,
    MensajeConsulta,
    PeriodoMedicion,
    Usuario,
)

PASSWORD = 'TestPassword123!'
CONTROLES_SIN_ETIQUETA = {'hidden', 'submit', 'button', 'reset', 'image'}


class _Revisor(HTMLParser):
    """Recorre el HTML y anota lo necesario para las reglas de accesibilidad."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lang = None
        self.titulos = []            # niveles de h1..h6 en orden
        self.ids = set()
        self.etiquetas_for = set()
        self.referencias = []        # ids citados por aria-labelledby
        self.controles = []          # (descripción, atributos, dentro_de_label)
        self.imagenes_sin_alt = []
        self.botones = []            # [atributos, texto acumulado]
        self.th = []                 # [texto acumulado, tiene_contenido_oculto]
        self.modales = []
        self._en_label = 0
        self._boton = None
        self._th = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get('id'):
            self.ids.add(a['id'])
        if a.get('aria-labelledby'):
            self.referencias.extend(a['aria-labelledby'].split())
        clases = (a.get('class') or '').split()
        if tag == 'html':
            self.lang = a.get('lang')
        elif re.fullmatch(r'h[1-6]', tag):
            self.titulos.append(int(tag[1]))
        elif tag == 'label':
            self._en_label += 1
            if a.get('for'):
                self.etiquetas_for.add(a['for'])
        elif tag == 'img' and 'alt' not in a:
            self.imagenes_sin_alt.append(a.get('src'))
        elif tag in ('input', 'select', 'textarea'):
            if tag != 'input' or (a.get('type') or 'text') not in CONTROLES_SIN_ETIQUETA:
                self.controles.append((f"<{tag} name={a.get('name')!r} id={a.get('id')!r}>", a, self._en_label > 0))
        elif tag == 'button':
            self._boton = [a, '']
            self.botones.append(self._boton)
        elif tag == 'th':
            self._th = ['', False]
            self.th.append(self._th)
        if 'modal' in clases and 'fade' in clases:
            self.modales.append(a)
        if self._th is not None and tag in ('span', 'i', 'abbr') and ('visually-hidden' in clases or a.get('aria-label')):
            self._th[1] = True

    def handle_endtag(self, tag):
        if tag == 'label' and self._en_label:
            self._en_label -= 1
        elif tag == 'button':
            self._boton = None
        elif tag == 'th':
            self._th = None

    def handle_data(self, data):
        if self._boton is not None:
            self._boton[1] += data
        if self._th is not None:
            self._th[0] += data


def _revisar(html):
    revisor = _Revisor()
    revisor.feed(html)
    problemas = []
    if revisor.lang != 'es':
        problemas.append(f'<html lang> es {revisor.lang!r}, se esperaba "es"')
    if revisor.titulos.count(1) != 1:
        problemas.append(f'debe haber exactamente un <h1> (hay {revisor.titulos.count(1)})')
    anterior = 0
    for nivel in revisor.titulos:
        if nivel > anterior + 1:
            problemas.append(f'salto de título h{anterior} → h{nivel} (secuencia {revisor.titulos})')
            break
        anterior = nivel
    for src in revisor.imagenes_sin_alt:
        problemas.append(f'imagen sin texto alternativo: {src}')
    for descripcion, a, dentro_label in revisor.controles:
        nombrado = (dentro_label or a.get('aria-label') or a.get('aria-labelledby') or a.get('title')
                    or (a.get('id') and a['id'] in revisor.etiquetas_for))
        if not nombrado:
            problemas.append(f'campo sin etiqueta: {descripcion}')
    for a, texto in revisor.botones:
        if not (texto.strip() or a.get('aria-label') or a.get('aria-labelledby') or a.get('title')):
            problemas.append(f"botón sin nombre: class={a.get('class')!r}")
    for texto, oculto in revisor.th:
        if not texto.strip() and not oculto:
            problemas.append('encabezado de tabla <th> vacío')
    for a in revisor.modales:
        if not (a.get('aria-labelledby') or a.get('aria-label')):
            problemas.append(f"ventana modal sin nombre: id={a.get('id')!r}")
    for referencia in revisor.referencias:
        if referencia not in revisor.ids:
            problemas.append(f'aria-labelledby apunta a un id inexistente: {referencia!r}')
    return problemas


def _luminancia(hexa):
    canales = [int(hexa.lstrip('#')[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lineal = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in canales]
    return 0.2126 * lineal[0] + 0.7152 * lineal[1] + 0.0722 * lineal[2]


def _contraste(a, b):
    claro, oscuro = sorted((_luminancia(a), _luminancia(b)), reverse=True)
    return (claro + 0.05) / (oscuro + 0.05)


class AccesibilidadTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        hoy = timezone.localdate()
        inicio = date(hoy.year, ((hoy.month - 1) // 3) * 3 + 1, 1)
        fin = (date(inicio.year + (inicio.month + 3 > 12), (inicio.month + 2) % 12 + 1, 1)) - timedelta(days=1)
        cls.delegacion = Delegacion.objects.create(nombre='Delegación Norte', codigo='NOR')
        otra = Delegacion.objects.create(nombre='Delegación Sur', codigo='SUR')
        area = Area.objects.create(nombre='Territorial')
        cargo = Cargo.objects.create(nombre='Gestor', area=area)
        periodo = PeriodoMedicion.objects.create(nombre='Trimestre actual', fecha_inicio=inicio, fecha_termino=fin)
        ItemMedicion.objects.create(cargo=cargo, periodo=periodo, nombre_item='Atenciones',
                                    meta_cuantitativa=10, ponderador=100)
        crear = Usuario.objects.create_user
        cls.admin = crear(username='a11y.admin', password=PASSWORD, rol=Usuario.Rol.ADMINISTRADOR)
        cls.coord = crear(username='a11y.coord', password=PASSWORD, rol=Usuario.Rol.COORDINADOR)
        cls.delegado = crear(username='a11y.delegado', password=PASSWORD, rol=Usuario.Rol.DELEGADO,
                             delegacion=cls.delegacion)
        cls.func = crear(username='a11y.func', password=PASSWORD, rol=Usuario.Rol.FUNCIONARIO,
                         delegacion=cls.delegacion, cargo=cargo, area_entidad=area,
                         first_name='Ana', last_name='Accesible')
        cls.consulta_rol = crear(username='a11y.consulta', password=PASSWORD, rol=Usuario.Rol.CONSULTA)
        cls.compromiso = CompromisoAgenda.objects.create(
            solicitante='Vecina', delegacion=cls.delegacion, responsable=cls.func, creado_por=cls.delegado,
            fecha_comprometida=fin, fecha_compromiso=fin, estado=CompromisoAgenda.Estado.PENDIENTE,
        )
        cls.consulta = ConsultaInterna.objects.create(asunto='Luminaria en el límite', autor=cls.func,
                                                      delegacion_origen=cls.delegacion, delegacion_destino=otra)
        MensajeConsulta.objects.create(consulta=cls.consulta, autor=cls.func, texto='¿Quién la atiende?')
        cls.elemento = ElementoCatastro.objects.create(
            tipo=ElementoCatastro._meta.get_field('tipo').choices[0][0], nombre='Plaza',
            delegacion=cls.delegacion,
        )
        cls.incidente = IncidenteSeguridad.objects.create(
            codigo='INC-PRUEBA-1', titulo='Acceso indebido', descripcion='Prueba',
            categoria=IncidenteSeguridad._meta.get_field('categoria').choices[0][0], registrado_por=cls.admin,
        )

    def _pantallas(self):
        return {
            None: ['/login/', '/password-reset/', '/transparencia/'],
            self.func: ['/dashboard/', '/personal/', '/personal/registrar-actividad/', '/terreno/', '/tubo/',
                        '/tubo/calendario/', '/consultas/', f'/consultas/{self.consulta.pk}/', '/mi-ficha/',
                        '/mi-cuenta/2fa/', '/alertas/', '/actividad-diaria/registrar-solicitante/'],
            self.delegado: ['/dashboard/', '/verificacion/?estado=TODOS', '/semaforo/', '/informes/', '/catastro/',
                            '/catastro/agregar/', f'/catastro/{self.elemento.pk}/modificar/',
                            f'/tubo/{self.compromiso.pk}/editar/'],
            self.coord: ['/dashboard/', '/semaforo/', '/ajustes/', '/auditoria/', '/informes/brechas-historicas/'],
            self.admin: ['/dashboard/', '/tubo/', '/mantenedores/periodos/', '/mantenedores/periodos/crear/',
                         '/mantenedores/funcionarios/', '/mantenedores/funcionarios/crear/',
                         '/mantenedores/territorios/', '/mantenedores/reglas-alerta/', '/mantenedores/delegaciones/',
                         '/mantenedores/cargos/', '/mantenedores/items/', '/mantenedores/conceptos-ajuste/',
                         '/mantenedores/roles/', '/mantenedores/areas-apoyo/', '/incidentes/',
                         '/incidentes/registrar/', f'/incidentes/{self.incidente.pk}/'],
            self.consulta_rol: ['/dashboard/'],
        }

    def test_pantallas_cumplen_reglas_basicas_de_accesibilidad(self):
        revisadas = 0
        for usuario, rutas in self._pantallas().items():
            cliente = Client()
            if usuario:
                cliente.force_login(usuario)
            for ruta in rutas:
                with self.subTest(usuario=getattr(usuario, 'username', 'anónimo'), ruta=ruta):
                    respuesta = cliente.get(ruta)
                    self.assertEqual(respuesta.status_code, 200)
                    self.assertEqual(_revisar(respuesta.content.decode('utf-8')), [])
                    revisadas += 1
        self.assertGreaterEqual(revisadas, 45)

    def test_revisor_detecta_los_errores_que_debe_vigilar(self):
        html = ('<html lang="en"><body><h1>A</h1><h3>B</h3><h1>C</h1><img src="x.png">'
                '<input name="q"><select name="s"></select><button class="btn-close"></button>'
                '<table><tr><th></th></tr></table><div class="modal fade" id="m"></div>'
                '<div aria-labelledby="fantasma"></div></body></html>')
        problemas = ' | '.join(_revisar(html))
        for esperado in ('lang', 'exactamente un <h1>', 'salto de título h1 → h3', 'imagen sin texto alternativo',
                         "campo sin etiqueta: <input name='q'", "campo sin etiqueta: <select name='s'",
                         'botón sin nombre', '<th> vacío', 'ventana modal sin nombre', 'id inexistente'):
            self.assertIn(esperado, problemas)
        correcto = ('<html lang="es"><body><h1>A</h1><h2>B</h2><img src="x.png" alt="">'
                    '<label for="q">Buscar</label><input id="q" name="q"><label>Estado <select name="s"></select></label>'
                    '<button aria-label="Cerrar"></button><table><tr><th><span class="visually-hidden">Acciones</span></th>'
                    '</tr></table><div class="modal fade" aria-labelledby="t"><h2 id="t">Título</h2></div></body></html>')
        self.assertEqual(_revisar(correcto), [])

    def test_colores_de_texto_cumplen_contraste_minimo(self):
        """WCAG 1.4.3: ≥ 4,5:1 para texto normal, sobre los fondos claros y oscuros del sistema."""
        base = (Path(settings.BASE_DIR) / 'templates' / 'base.html').read_text(encoding='utf-8')
        bloques = re.findall(r'\{([^{}]*--sgr-texto-secondary:\s*#[^{}]*)\}', base)
        self.assertEqual(len(bloques), 2, 'base.html debe definir tonos para superficies claras y oscuras')
        claros, oscuros = (dict(re.findall(r'--sgr-texto-(\w+):\s*(#[0-9a-fA-F]{6})', b)) for b in bloques)
        self.assertEqual(set(claros), {'secondary', 'warning', 'danger', 'success', 'primary', 'info'})
        self.assertEqual(set(claros), set(oscuros))
        fondos_claros = ['#FFFFFF', '#F8F9FA', '#F8FAFC', '#F4F6F9', '#E2E3E5', '#D1E7DD', '#F8D7DA', '#CFF4FC',
                         '#CFE2FF', '#FFF3CD', '#FEF3C7']
        fondos_oscuros = ['#B30000', '#800000', '#121316', '#343A40', '#1E2124', '#212529']
        for nombre in claros:
            for fondo in fondos_claros:
                with self.subTest(tono=nombre, superficie='clara', fondo=fondo):
                    self.assertGreaterEqual(_contraste(claros[nombre], fondo), 4.5)
            for fondo in fondos_oscuros:
                with self.subTest(tono=nombre, superficie='oscura', fondo=fondo):
                    self.assertGreaterEqual(_contraste(oscuros[nombre], fondo), 4.5)
        for clase in ('text-secondary', 'text-warning', 'text-danger', 'text-success', 'text-primary', 'text-info'):
            self.assertRegex(base, rf'\.{clase} \{{ color: var\(--sgr-texto-\w+\) !important; \}}')
