"""Menú lateral del SGR: grupos por funcionalidad, iguales para todos los perfiles.

Los grupos siguen el ciclo real del trabajo: ver qué hay pendiente (panel y alertas),
registrar en terreno (actividad y fotos), hacer seguimiento de lo que quedó comprometido
(compromisos, casos, cartas, regalos y consultas), consultar los registros de la comunidad,
validar, medir los resultados y, al final, administrar.
Cada perfil ve el mismo orden; solo cambia qué opciones aparecen (los permisos de
cada opción son los mismos que antes tenía base.html). Un grupo sin opciones
visibles no se muestra.
"""
from django.urls import reverse


# --- Reglas de "página actual" -------------------------------------------------------------
def _igual(*nombres):
    return lambda url_name: url_name in nombres


def _contiene(*fragmentos):
    return lambda url_name: any(fragmento in url_name for fragmento in fragmentos)


def _empieza(prefijo):
    return lambda url_name: url_name.startswith(prefijo)


_ACCIONES_MANTENEDOR = ('list', 'create', 'update', 'delete', 'reactivate', 'renew_access')


def _mant(nombre, *extra):
    """Listado y formularios de un mantenedor (p. ej., cargos_list, cargos_update)."""
    nombres = {f'mantenedor_{nombre}_{accion}' for accion in _ACCIONES_MANTENEDOR} | set(extra)
    return lambda url_name: url_name in nombres


# --- Permisos (idénticos a las condiciones que tenía la plantilla) --------------------------
def _siempre(u):
    return True


def _admin(u):
    return u.es_admin()


def _admin_o_coord(u):
    return u.es_admin() or u.es_coordinador


def _no_consulta(u):
    return not u.es_consulta


def _ve_territorio(u):
    return u.es_admin() or u.es_coordinador or u.esta_limitado_a_delegacion or u.es_consulta


def _ve_casos(u):
    return (not u.es_funcionario and not u.es_consulta) or u.es_funcionario_social


def _ve_organizaciones(u):
    from sgr_app.descriptor_views import puede_ver_organizaciones
    return puede_ver_organizaciones(u)


def _ve_informe_equipo(u):
    from sgr_app.descriptor_views import _ve_informe_equipo as ve
    return ve(u)


def _ve_cartas(u):
    from sgr_app.cartas_views import puede_usar_cartas
    return puede_usar_cartas(u)


def _ve_regalos(u):
    from sgr_app.regalos_views import puede_usar_regalos
    return puede_usar_regalos(u)


def _enlace(etiqueta, url, icono, activo, permiso=_siempre, insignia=None):
    return {'etiqueta': etiqueta, 'url': url, 'icono': icono, 'activo': activo,
            'permiso': permiso, 'insignia': insignia}


# Submenú de Mantenedores, en secciones con un título breve.
MANTENEDORES = [
    ('Estructura municipal', [
        _enlace('Delegaciones', 'mantenedor_delegaciones_list', 'bi-geo-alt', _mant('delegaciones')),
        _enlace('Áreas', 'mantenedor_areas_list', 'bi-diagram-3', _mant('areas')),
        _enlace('Cargos', 'mantenedor_cargos_list', 'bi-briefcase', _mant('cargos')),
        _enlace('Funcionarios', 'mantenedor_funcionarios_list', 'bi-people', _mant('funcionarios')),
        _enlace('Roles', 'mantenedor_roles_list', 'bi-shield-lock', _mant('roles')),
    ]),
    ('Medición', [
        _enlace('Períodos', 'mantenedor_periodos_list', 'bi-calendar3', _mant('periodos')),
        _enlace('Ítems', 'mantenedor_items_list', 'bi-list-check', _mant('items', 'mantenedor_ponderaciones_config')),
        _enlace('Metas por funcionario', 'mantenedor_metas_funcionario', 'bi-person-check',
                _igual('mantenedor_metas_funcionario')),
        _enlace('Conceptos de ajuste', 'mantenedor_conceptos_ajuste_list', 'bi-sliders',
                _mant('conceptos_ajuste'), _admin),
        _enlace('Reglas de alerta', 'mantenedor_reglas_alerta', 'bi-exclamation-diamond',
                _igual('mantenedor_reglas_alerta'), _admin),
    ]),
    ('Catálogos', [
        _enlace('Tipos de actividad', 'mantenedor_tipos_actividad_list', 'bi-list-task', _mant('tipos_actividad')),
        _enlace('Tipos de atención social', 'mantenedor_tipos_atencion_list', 'bi-heart-pulse',
                _mant('tipos_atencion')),
        _enlace('Subatenciones sociales', 'mantenedor_subatenciones_list', 'bi-diagram-2', _mant('subatenciones')),
        _enlace('Territorios y sectores', 'mantenedor_territorios_list', 'bi-map', _mant('territorios')),
        _enlace('Áreas de apoyo', 'mantenedor_areas_apoyo_list', 'bi-building', _mant('areas_apoyo')),
        _enlace('Solicitantes', 'mantenedor_solicitantes_list', 'bi-person-lines-fill',
                _mant('solicitantes')),
    ]),
]

ACTIVIDAD_DIARIA = [
    (None, [
        _enlace('Registrar actividad', 'web_registrar_actividad_diaria', 'bi-clipboard-plus',
                _igual('web_registrar_actividad_diaria', 'web_registrar_actividad_personal')),
        _enlace('Registrar solicitante', 'web_registrar_solicitante', 'bi-person-plus',
                _igual('web_registrar_solicitante')),
    ]),
]

# (clave, título del grupo, opciones). Una opción con 'secciones' es un submenú desplegable.
MENU_GRUPOS = [
    ('inicio', 'Inicio', [
        dict(_enlace('Panel', 'web_dashboard', 'bi-speedometer2', _igual('web_dashboard')), clave='panel'),
        # Lo urgente (vencidos, sin evidencia) se ve al empezar el día.
        dict(_enlace('Alertas operativas', 'web_alertas_operativas', 'bi-bell', _igual('web_alertas_operativas')),
             clave='alertas'),
    ]),
    ('terreno', 'Registro en terreno', [
        dict(_enlace('Actividad diaria', None, 'bi-journal-plus',
                     _igual('web_registrar_solicitante', 'web_registrar_actividad_diaria',
                            'web_registrar_actividad_personal'), _no_consulta),
             clave='actividad', secciones=ACTIVIDAD_DIARIA),
        dict(_enlace('Evidencias de terreno', 'web_terreno', 'bi-camera', _igual('web_terreno'), _no_consulta),
             clave='terreno'),
    ]),
    ('seguimiento', 'Seguimiento', [
        dict(_enlace('Tubo de trabajo', 'web_tubo', 'bi-kanban', _empieza('web_tubo')), clave='tubo'),
        dict(_enlace('Casos sociales', 'web_casos_sociales', 'bi-person-heart', _igual('web_casos_sociales'),
                     _ve_casos), clave='casos'),
        dict(_enlace('Cartas', 'web_cartas', 'bi-envelope-paper', _contiene('web_carta'), _ve_cartas),
             clave='cartas'),
        dict(_enlace('Regalos niños', 'web_regalos', 'bi-gift', _contiene('web_regalo'), _ve_regalos),
             clave='regalos'),
        dict(_enlace('Consultas', 'web_consultas', 'bi-chat-dots', _contiene('web_consulta'), _no_consulta,
                     insignia='consultas_pendientes'), clave='consultas'),
    ]),
    ('comunidad', 'Comunidad', [
        dict(_enlace('Organizaciones', 'web_organizaciones', 'bi-houses', _contiene('web_organizacion'),
                     _ve_organizaciones), clave='organizaciones'),
        dict(_enlace('Catastro territorial', 'web_catastro', 'bi-pin-map', _contiene('web_catastro'),
                     _ve_territorio), clave='catastro'),
    ]),
    ('revision', 'Revisión', [
        dict(_enlace('Validar evidencias', 'web_verificacion', 'bi-check2-circle', _igual('web_verificacion'),
                     lambda u: u.es_admin() or u.es_coordinador or u.puede_aprobar_evidencias),
             clave='verificacion'),
        dict(_enlace('Incentivos y penalizaciones', 'web_ajustes_incentivo', 'bi-award',
                     _contiene('ajustes_incentivo', 'ajuste_incentivo'),
                     lambda u: u.es_admin() or u.es_coordinador or u.es_delegado), clave='ajustes'),
    ]),
    ('resultados', 'Resultados', [
        # La ficha personal es el cumplimiento propio: va con los demás resultados.
        dict(_enlace('Ficha personal', 'web_personal', 'bi-person-check', _igual('web_personal')),
             clave='personal'),
        dict(_enlace('Semáforo al día', 'web_semaforo', None, _igual('web_semaforo'),
                     lambda u: not u.es_funcionario), clave='semaforo'),
        dict(_enlace('Fortalezas del equipo', 'web_informe_equipo', 'bi-clipboard-data',
                     _igual('web_informe_equipo'), _ve_informe_equipo), clave='equipo'),
        dict(_enlace('Informes', 'web_reportes', 'bi-file-earmark-bar-graph', _igual('web_reportes'),
                     _ve_territorio), clave='informes'),
    ]),
    ('administracion', 'Administración', [
        dict(_enlace('Mantenedores', None, 'bi-gear', _contiene('mantenedor_'), _admin_o_coord),
             clave='mantenedores', secciones=MANTENEDORES),
        dict(_enlace('Auditoría', 'web_auditoria', 'bi-shield-check', _igual('web_auditoria'), _admin_o_coord),
             clave='auditoria'),
        dict(_enlace('Incidentes', 'web_incidentes', 'bi-shield-exclamation', _empieza('web_incidente'),
                     _admin_o_coord), clave='incidentes'),
    ]),
]


def etiqueta_panel(usuario):
    if usuario.es_consulta:
        return 'Panel de Consulta'
    if usuario.es_funcionario:
        return 'Panel Funcionario'
    if usuario.esta_limitado_a_delegacion:
        return 'Panel Delegado'
    if usuario.is_superuser or usuario.es_admin():
        return 'Panel Administrador'
    return 'Panel Coordinador'


def _resolver(enlace, usuario, url_name, contadores):
    return {
        'etiqueta': enlace['etiqueta'],
        'url': reverse(enlace['url']),
        'icono': enlace['icono'],
        'activo': bool(url_name) and enlace['activo'](url_name),
        'insignia': contadores.get(enlace['insignia']) if enlace['insignia'] else None,
    }


def construir_menu(usuario, url_name, contadores=None):
    """Grupos visibles para el usuario, con la página actual marcada."""
    if not getattr(usuario, 'is_authenticated', False):
        return []
    contadores = contadores or {}
    url_name = url_name or ''
    grupos = []
    for clave_grupo, titulo, opciones in MENU_GRUPOS:
        visibles = []
        for opcion in opciones:
            if not opcion['permiso'](usuario):
                continue
            if opcion.get('secciones'):
                secciones = []
                for titulo_seccion, enlaces in opcion['secciones']:
                    hijos = [_resolver(e, usuario, url_name, contadores) for e in enlaces if e['permiso'](usuario)]
                    if hijos:
                        secciones.append({'titulo': titulo_seccion, 'enlaces': hijos})
                item = {
                    'clave': opcion['clave'],
                    'etiqueta': opcion['etiqueta'],
                    'icono': opcion['icono'],
                    'secciones': secciones,
                    # Abierto si la página actual es una de sus opciones o un formulario propio.
                    'activo': bool(url_name) and opcion['activo'](url_name),
                }
            else:
                item = dict(_resolver(opcion, usuario, url_name, contadores), clave=opcion['clave'])
                if opcion['clave'] == 'panel':
                    item['etiqueta'] = etiqueta_panel(usuario)
            visibles.append(item)
        if visibles:
            grupos.append({'clave': clave_grupo, 'titulo': titulo, 'opciones': visibles})
    return grupos
