"""
URL configuration for sgr_backend project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.urls import path, include
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerSplitView
from django.conf import settings
from django.conf.urls.static import static
from django.contrib.auth.decorators import login_not_required, login_required
from sgr_app import (
    cartas_views, descriptor_views, dos_factores, gestion_territorial_views, regalos_views, incidentes_views, mantenedores, media_views, metas_views, salud_views, web_views,
)

urlpatterns = [
    path('health/', salud_views.health, name='health'),
    # Web Views (HTML + Bootstrap 5)
    path('', web_views.web_login, name='home'),
    path('login/', web_views.web_login, name='web_login'),
    path('logout/', web_views.web_logout, name='web_logout'),
    path('verificar-2fa/', web_views.web_verificar_2fa, name='web_verificar_2fa'),
    path(
        'crear-contrasena/',
        login_not_required(web_views.web_initial_password),
        name='web_initial_password',
    ),
    path('mantenedores/delegaciones/', mantenedores.DelegacionListView.as_view(), name='mantenedor_delegaciones_list'),
    path('mantenedores/delegaciones/crear/', mantenedores.DelegacionCreateView.as_view(), name='mantenedor_delegaciones_create'),
    path('mantenedores/delegaciones/<int:pk>/modificar/', mantenedores.DelegacionUpdateView.as_view(), name='mantenedor_delegaciones_update'),
    path('mantenedores/delegaciones/<int:pk>/desactivar/', mantenedores.DelegacionDeleteView.as_view(), name='mantenedor_delegaciones_delete'),
    path('mantenedores/delegaciones/<int:pk>/reactivar/', mantenedores.DelegacionReactivateView.as_view(), name='mantenedor_delegaciones_reactivate'),
    path('mantenedores/<slug:entity>/<int:pk>/reactivar/', mantenedores.ReactivateRecordView.as_view(), name='mantenedor_registro_reactivate'),
    path('mantenedores/cargos/', mantenedores.CargoListView.as_view(), name='mantenedor_cargos_list'),
    path('mantenedores/cargos/crear/', mantenedores.CargoCreateView.as_view(), name='mantenedor_cargos_create'),
    path('mantenedores/cargos/<int:pk>/modificar/', mantenedores.CargoUpdateView.as_view(), name='mantenedor_cargos_update'),
    path('mantenedores/cargos/<int:pk>/desactivar/', mantenedores.CargoDeleteView.as_view(), name='mantenedor_cargos_delete'),
    path('mantenedores/ponderaciones/', mantenedores.ConfigurarPonderacionesView.as_view(), name='mantenedor_ponderaciones_config'),
    path('mantenedores/metas-funcionario/', metas_views.MetasFuncionarioView.as_view(), name='mantenedor_metas_funcionario'),
    path('mantenedores/reglas-alerta/', mantenedores.ReglasAlertaView.as_view(), name='mantenedor_reglas_alerta'),
    path('mantenedores/items/', mantenedores.ItemListView.as_view(), name='mantenedor_items_list'),
    path('mantenedores/items/crear/', mantenedores.ItemCreateView.as_view(), name='mantenedor_items_create'),
    path('mantenedores/items/<int:pk>/modificar/', mantenedores.ItemUpdateView.as_view(), name='mantenedor_items_update'),
    path('mantenedores/items/<int:pk>/desactivar/', mantenedores.ItemDeleteView.as_view(), name='mantenedor_items_delete'),
    path('mantenedores/conceptos-ajuste/', mantenedores.ConceptoAjusteListView.as_view(), name='mantenedor_conceptos_ajuste_list'),
    path('mantenedores/conceptos-ajuste/crear/', mantenedores.ConceptoAjusteCreateView.as_view(), name='mantenedor_conceptos_ajuste_create'),
    path('mantenedores/conceptos-ajuste/<int:pk>/modificar/', mantenedores.ConceptoAjusteUpdateView.as_view(), name='mantenedor_conceptos_ajuste_update'),
    path('mantenedores/conceptos-ajuste/<int:pk>/desactivar/', mantenedores.ConceptoAjusteDeleteView.as_view(), name='mantenedor_conceptos_ajuste_delete'),
    path('mantenedores/periodos/', mantenedores.PeriodoListView.as_view(), name='mantenedor_periodos_list'),
    path('mantenedores/periodos/crear/', mantenedores.PeriodoCreateView.as_view(), name='mantenedor_periodos_create'),
    path('mantenedores/periodos/<int:pk>/modificar/', mantenedores.PeriodoUpdateView.as_view(), name='mantenedor_periodos_update'),
    path('mantenedores/periodos/<int:pk>/desactivar/', mantenedores.PeriodoDeleteView.as_view(), name='mantenedor_periodos_delete'),
    path('mantenedores/solicitantes/', mantenedores.SolicitanteListView.as_view(), name='mantenedor_solicitantes_list'),
    path('mantenedores/solicitantes/crear/', mantenedores.SolicitanteCreateView.as_view(), name='mantenedor_solicitantes_create'),
    path('mantenedores/solicitantes/<int:pk>/modificar/', mantenedores.SolicitanteUpdateView.as_view(), name='mantenedor_solicitantes_update'),
    path('mantenedores/solicitantes/<int:pk>/desactivar/', mantenedores.SolicitanteDeleteView.as_view(), name='mantenedor_solicitantes_delete'),
    path('mantenedores/funcionarios/', mantenedores.FuncionarioListView.as_view(), name='mantenedor_funcionarios_list'),
    path('mantenedores/funcionarios/crear/', mantenedores.FuncionarioCreateView.as_view(), name='mantenedor_funcionarios_create'),
    path(
        'mantenedores/funcionarios/<int:pk>/renovar-acceso/',
        mantenedores.FuncionarioRenewAccessView.as_view(),
        name='mantenedor_funcionarios_renew_access',
    ),
    path('mantenedores/funcionarios/<int:pk>/modificar/', mantenedores.FuncionarioUpdateView.as_view(), name='mantenedor_funcionarios_update'),
    path('mantenedores/funcionarios/<int:pk>/desactivar/', mantenedores.FuncionarioDeleteView.as_view(), name='mantenedor_funcionarios_delete'),
    path('mantenedores/roles/', mantenedores.RolListView.as_view(), name='mantenedor_roles_list'),
    path('mantenedores/roles/crear/', mantenedores.RolCreateView.as_view(), name='mantenedor_roles_create'),
    path('mantenedores/roles/<int:pk>/modificar/', mantenedores.RolUpdateView.as_view(), name='mantenedor_roles_update'),
    path('mantenedores/roles/<int:pk>/desactivar/', mantenedores.RolDeleteView.as_view(), name='mantenedor_roles_delete'),
    path('mantenedores/areas-apoyo/', mantenedores.AreaApoyoListView.as_view(), name='mantenedor_areas_apoyo_list'),
    path('mantenedores/areas-apoyo/crear/', mantenedores.AreaApoyoCreateView.as_view(), name='mantenedor_areas_apoyo_create'),
    path('mantenedores/areas-apoyo/<int:pk>/modificar/', mantenedores.AreaApoyoUpdateView.as_view(), name='mantenedor_areas_apoyo_update'),
    path('mantenedores/areas-apoyo/<int:pk>/desactivar/', mantenedores.AreaApoyoDeleteView.as_view(), name='mantenedor_areas_apoyo_delete'),
    path('mantenedores/territorios/', mantenedores.TerritorioListView.as_view(), name='mantenedor_territorios_list'),
    path('mantenedores/territorios/crear/', mantenedores.TerritorioCreateView.as_view(), name='mantenedor_territorios_create'),
    path('mantenedores/territorios/<int:pk>/modificar/', mantenedores.TerritorioUpdateView.as_view(), name='mantenedor_territorios_update'),
    path('mantenedores/territorios/<int:pk>/desactivar/', mantenedores.TerritorioDeleteView.as_view(), name='mantenedor_territorios_delete'),
    path('mantenedores/areas/', mantenedores.AreaListView.as_view(), name='mantenedor_areas_list'),
    path('mantenedores/areas/crear/', mantenedores.AreaCreateView.as_view(), name='mantenedor_areas_create'),
    path('mantenedores/areas/<int:pk>/modificar/', mantenedores.AreaUpdateView.as_view(), name='mantenedor_areas_update'),
    path('mantenedores/areas/<int:pk>/desactivar/', mantenedores.AreaDeleteView.as_view(), name='mantenedor_areas_delete'),
    path('mantenedores/tipos-actividad/', mantenedores.TipoActividadListView.as_view(), name='mantenedor_tipos_actividad_list'),
    path('mantenedores/tipos-actividad/crear/', mantenedores.TipoActividadCreateView.as_view(), name='mantenedor_tipos_actividad_create'),
    path('mantenedores/tipos-actividad/<int:pk>/modificar/', mantenedores.TipoActividadUpdateView.as_view(), name='mantenedor_tipos_actividad_update'),
    path('mantenedores/tipos-actividad/<int:pk>/desactivar/', mantenedores.TipoActividadDeleteView.as_view(), name='mantenedor_tipos_actividad_delete'),
    path('mantenedores/tipos-atencion-social/', mantenedores.TipoAtencionSocialListView.as_view(), name='mantenedor_tipos_atencion_list'),
    path('mantenedores/tipos-atencion-social/crear/', mantenedores.TipoAtencionSocialCreateView.as_view(), name='mantenedor_tipos_atencion_create'),
    path('mantenedores/tipos-atencion-social/<int:pk>/modificar/', mantenedores.TipoAtencionSocialUpdateView.as_view(), name='mantenedor_tipos_atencion_update'),
    path('mantenedores/tipos-atencion-social/<int:pk>/desactivar/', mantenedores.TipoAtencionSocialDeleteView.as_view(), name='mantenedor_tipos_atencion_delete'),
    path('mantenedores/subatenciones-sociales/', mantenedores.SubatencionSocialListView.as_view(), name='mantenedor_subatenciones_list'),
    path('mantenedores/subatenciones-sociales/crear/', mantenedores.SubatencionSocialCreateView.as_view(), name='mantenedor_subatenciones_create'),
    path('mantenedores/subatenciones-sociales/<int:pk>/modificar/', mantenedores.SubatencionSocialUpdateView.as_view(), name='mantenedor_subatenciones_update'),
    path('mantenedores/subatenciones-sociales/<int:pk>/desactivar/', mantenedores.SubatencionSocialDeleteView.as_view(), name='mantenedor_subatenciones_delete'),
    path('password-reset/', web_views.web_password_reset_request, name='password_reset'),
    path(
        'password-reset/done/',
        web_views.web_password_reset_done,
        name='password_reset_done',
    ),
    path(
        'password-reset/change/',
        web_views.web_password_reset_change,
        name='password_reset_change',
    ),
    path(
        'password-reset/complete/',
        web_views.web_password_reset_complete,
        name='password_reset_complete',
    ),
    path('dashboard/', web_views.web_dashboard, name='web_dashboard'),
    path('semaforo/', web_views.web_semaforo, name='web_semaforo'),
    path('alertas/', web_views.web_alertas_operativas, name='web_alertas_operativas'),
    path('alertas/revisar/', web_views.web_marcar_alerta_revisada, name='web_marcar_alerta_revisada'),
    path('informes/', web_views.web_reportes, name='web_reportes'),
    path('informes/brechas-historicas/', web_views.web_brechas_historicas, name='web_brechas_historicas'),
    path('ajustes/', web_views.web_ajustes_incentivo, name='web_ajustes_incentivo'),
    path(
        'ajustes/<int:ajuste_id>/decidir/',
        web_views.web_decidir_ajuste_incentivo,
        name='web_decidir_ajuste_incentivo',
    ),
    path('personal/', web_views.web_personal, name='web_personal'),
    path('mi-ficha/', web_views.web_mi_ficha, name='web_mi_ficha'),
    path('mi-cuenta/2fa/', dos_factores.configurar_2fa, name='web_configurar_2fa'),
    path('personal/registrar-actividad/', web_views.web_registrar_actividad_personal, name='web_registrar_actividad_personal'),
    path('actividad-diaria/registrar-solicitante/', web_views.web_registrar_solicitante, name='web_registrar_solicitante'),
    path('actividad-diaria/items/', web_views.web_items_medicion_funcionario, name='web_funcionario_items'),
    path('actividad-diaria/registrar-actividad/', web_views.web_registrar_actividad_personal, name='web_registrar_actividad_diaria'),
    path('personal/actividades/<int:actividad_id>/evidencias/', web_views.web_agregar_evidencia, name='web_agregar_evidencia'),
    path('personal/actividades/<int:actividad_id>/comentarios/', web_views.web_comentar_actividad, name='web_comentar_actividad'),
    path(
        'personal/actividades/<int:actividad_id>/anular/',
        web_views.web_anular_actividad,
        name='web_anular_actividad',
    ),
    path('verificacion/', web_views.web_verificacion, name='web_verificacion'),
    path('evidencias/', web_views.web_verificacion, name='web_evidencias'),
    path('verificacion/<int:evidencia_id>/validar/', web_views.web_validar_evidencia, name='web_validar_evidencia'),
    path('verificacion/<int:evidencia_id>/reabrir/', web_views.web_reabrir_validacion, name='web_reabrir_validacion'),
    path('tubo/', web_views.web_tubo, name='web_tubo'),
    path('tubo/calendario/', web_views.web_tubo_calendario, name='web_tubo_calendario'),
    path('tubo/<int:compromiso_id>/cambiar-estado/', web_views.web_cambiar_estado_compromiso, name='web_cambiar_estado_compromiso'),
    path('tubo/<int:compromiso_id>/comentarios/', web_views.web_comentar_compromiso, name='web_comentar_compromiso'),
    path('tubo/<int:compromiso_id>/editar/', web_views.CompromisoUpdateView.as_view(), name='web_editar_compromiso'),
    path('tubo/<int:compromiso_id>/anular/', web_views.web_anular_compromiso, name='web_anular_compromiso'),
    path('tubo/<int:compromiso_id>/reactivar/', web_views.web_reactivar_compromiso, name='web_reactivar_compromiso'),
    path('tubo/crear/', web_views.CompromisoCreateView.as_view(), name='web_crear_compromiso'),
    path('terreno/', web_views.web_terreno, name='web_terreno'),
    path('consultas/', gestion_territorial_views.consultas_lista, name='web_consultas'),
    path('consultas/<int:pk>/', gestion_territorial_views.consulta_detalle, name='web_consulta_detalle'),
    path('catastro/', gestion_territorial_views.catastro_lista, name='web_catastro'),
    path('catastro/agregar/', gestion_territorial_views.catastro_formulario, name='web_catastro_crear'),
    path('catastro/<int:pk>/modificar/', gestion_territorial_views.catastro_formulario, name='web_catastro_editar'),
    path('catastro/<int:pk>/estado/', gestion_territorial_views.catastro_cambiar_estado, name='web_catastro_estado'),
    path('transparencia/', gestion_territorial_views.transparencia_delegaciones, name='web_transparencia'),
    path('organizaciones/', descriptor_views.organizaciones_lista, name='web_organizaciones'),
    path('organizaciones/registrar/', descriptor_views.organizacion_formulario, name='web_organizacion_crear'),
    path('organizaciones/<int:pk>/modificar/', descriptor_views.organizacion_formulario, name='web_organizacion_editar'),
    path('organizaciones/<int:pk>/estado/', descriptor_views.organizacion_cambiar_estado, name='web_organizacion_estado'),
    path('organizaciones/<int:pk>/', descriptor_views.organizacion_detalle, name='web_organizacion_detalle'),
    path('organizaciones/<int:pk>/socios/agregar/', descriptor_views.organizacion_agregar_socio, name='web_organizacion_agregar_socio'),
    path('organizaciones/<int:pk>/socios/<int:membresia_id>/retirar/', descriptor_views.organizacion_retirar_socio, name='web_organizacion_retirar_socio'),
    path('organizaciones/<int:pk>/directiva/asignar/', descriptor_views.organizacion_asignar_cargo, name='web_organizacion_asignar_cargo'),
    path('organizaciones/<int:pk>/directiva/<int:dirigencia_id>/terminar/', descriptor_views.organizacion_terminar_cargo, name='web_organizacion_terminar_cargo'),
    path('equipo/fortalezas/', descriptor_views.informe_equipo, name='web_informe_equipo'),
    path('regalos/', regalos_views.regalos, name='web_regalos'),
    path('cartas/', cartas_views.cartas_lista, name='web_cartas'),
    path('cartas/registrar/', cartas_views.carta_formulario, name='web_carta_crear'),
    path('cartas/<int:pk>/', cartas_views.carta_formulario, name='web_carta_editar'),
    path('regalos/<int:pk>/estado/', regalos_views.regalo_cambiar_estado, name='web_regalo_estado'),
    path('casos-sociales/', web_views.web_casos_sociales, name='web_casos_sociales'),
    path('auditoria/', web_views.web_auditoria, name='web_auditoria'),
    # Ley 21.663: incidentes de ciberseguridad y su reporte al CSIRT Nacional.
    path('incidentes/', incidentes_views.incidentes_lista, name='web_incidentes'),
    path('incidentes/registrar/', incidentes_views.incidente_crear, name='web_incidente_crear'),
    path('incidentes/<int:pk>/', incidentes_views.incidente_detalle, name='web_incidente_detalle'),
    path('incidentes/<int:pk>/reporte/', incidentes_views.incidente_reporte, name='web_incidente_reporte'),
    path('api/geocodificar/', web_views.api_geocodificar_direccion, name='api_geocodificar'),

    # API REST
    # RNF-016: API versionada y documentada. /api/ se mantiene por compatibilidad.
    path('api/v1/schema/', SpectacularAPIView.as_view(), name='api_schema'),
    # Vista "split": el JS de Swagger va en un archivo aparte, compatible con la CSP sin 'unsafe-inline'.
    path('api/v1/docs/', SpectacularSwaggerSplitView.as_view(url_name='api_schema'), name='api_docs'),
    path('api/v1/', include(('sgr_app.urls', 'sgr_app'), namespace='v1')),
    path('api/', include('sgr_app.urls')),
]

handler404 = 'sgr_app.errores.manejar_404'
handler500 = 'sgr_app.errores.manejar_500'

if settings.DEBUG:
    static_patterns = static(settings.STATIC_URL, document_root=settings.STATICFILES_DIRS[0])
    for pattern in static_patterns:
        pattern.callback = login_not_required(pattern.callback)
    urlpatterns += static_patterns

# Brecha 8: archivos en disco (sin S3) solo con sesión y permiso sobre el registro,
# también en producción. Con S3 los entrega el bucket privado con URL firmada.
if settings.MEDIA_URL.startswith('/'):
    urlpatterns += [
        path(
            f'{settings.MEDIA_URL.strip("/")}/<path:ruta>',
            media_views.servir_archivo,
            name='servir_archivo',
        ),
    ]
