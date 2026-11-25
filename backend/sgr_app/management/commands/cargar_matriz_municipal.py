"""Carga la estructura de la Matriz SGR municipal (presentación "Matriz SGR", diapositivas 5 a 19).

Crea, si no existen: áreas, cargos (con prefijo de códigos de evidencia), ítems y
ponderaciones por cargo para un período, catálogos del área social, tipos de
actividad con las funciones de las delegaciones, conceptos de ajuste y áreas de
apoyo. Se puede ejecutar varias veces: nunca sobrescribe ni borra lo existente.

Las metas son valores de referencia tomados de la planilla; el Administrador
debe ajustarlos a cada trimestre desde «Configurar ítems y ponderaciones».
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from sgr_app.models import (
    Area,
    AreaApoyo,
    Cargo,
    ConceptoAjuste,
    ItemMedicion,
    PeriodoMedicion,
    RegistroAuditoria,
    SubatencionSocial,
    TipoActividad,
    TipoAtencionSocial,
)
from sgr_app.periodos import get_periodo_trimestre_actual

AREAS = ('Gestión Territorial', 'DIDECO Social', 'Administración', 'Servicios a la Comunidad',
         'Planificación y Control', 'Seguridad')

# (cargo, área, prefijo, [(ítem, modo, meta, ponderador, unidad)])
# Metas y ponderadores de la matriz Excel del 3.er trimestre 2026 (hojas por cargo).
# «Emergencia»: en el Excel la meta es igual al avance (cualquier emergencia
# atendida cumple el ítem); aquí se representa con meta 1.
CARGOS = (
    ('Territorial OO.CC.', 'Gestión Territorial', 'ORC', [
        ('Atención de usuario teléfono y presencial', 'ACTIVIDADES', 60, 15, 'Atenciones'),
        ('Visitas, reuniones con organizaciones', 'ACTIVIDADES', 24, 15, 'Visitas'),
        ('Conformación de organizaciones', 'ACTIVIDADES', 1, 25, 'Organizaciones'),
        ('Gestión de talleres y actividades', 'ACTIVIDADES', 6, 15, 'Talleres'),
        ('Emergencia', 'ACTIVIDADES', 1, 5, 'Atenciones'),
        ('Soluciones al ingreso al tubo', 'PCT_REALIZADOS', 80, 25, '%'),
    ]),
    ('Gestor social', 'DIDECO Social', 'SOC', [
        ('Atención social a usuario presencial', 'ACTIVIDADES', 90, 20, 'Atenciones'),
        ('Visita social en terreno', 'ACTIVIDADES', 12, 20, 'Visitas'),
        ('Entrega informe', 'ACTIVIDADES', 40, 25, 'Informes'),
        ('Entrega beneficio', 'ACTIVIDADES', 8, 20, 'Beneficios'),
        ('Emergencia', 'ACTIVIDADES', 1, 5, 'Atenciones'),
        ('Soluciones de ingresos al tubo', 'PCT_REALIZADOS', 80, 10, '%'),
    ]),
    ('Apoyo administrativo', 'Administración', 'APA', [
        ('Atención de usuario teléfono y presencial', 'ACTIVIDADES', 240, 20, 'Atenciones'),
        ('Llamadas preventivas a usuarios', 'ACTIVIDADES', 90, 30, 'Llamadas'),
        ('Informe de inventarios', 'ACTIVIDADES', 1, 25, 'Informes'),
        ('Informe a comunicaciones', 'ACTIVIDADES', 12, 20, 'Informes'),
        ('Emergencia', 'ACTIVIDADES', 1, 5, 'Atenciones'),
    ]),
    ('Coordinador DISERCO', 'Servicios a la Comunidad', 'COS', [
        ('Informes del personal', 'ACTIVIDADES', 3, 10, 'Informes'),
        ('Informe de trabajo semanal', 'ACTIVIDADES', 12, 10, 'Informes'),
        ('Operativo de la delegación', 'ACTIVIDADES', 24, 15, 'Operativos'),
        ('Operativo DISERCO', 'ACTIVIDADES', 12, 10, 'Operativos'),
        ('Talleres', 'ACTIVIDADES', 12, 10, 'Talleres'),
        ('Terreno', 'ACTIVIDADES', 24, 10, 'Salidas'),
        ('Atención requerimiento usuario', 'ACTIVIDADES', 24, 15, 'Atenciones'),
        ('Emergencia', 'ACTIVIDADES', 1, 5, 'Atenciones'),
        ('Soluciones de ingresos al tubo', 'PCT_REALIZADOS', 80, 15, '%'),
    ]),
    # No aparece en la matriz Excel de esta delegación: se mantienen sus ítems.
    ('Supervisor DISERCO', 'Servicios a la Comunidad', 'SUP', [
        ('Operativos', 'ACTIVIDADES', 36, 30, 'Operativos'),
        ('Terreno', 'ACTIVIDADES', 24, 30, 'Salidas'),
        ('Atención requerimiento usuario', 'ACTIVIDADES', 24, 25, 'Atenciones'),
        ('Emergencia', 'ACTIVIDADES', 1, 15, 'Atenciones'),
    ]),
    # En el Excel los ponderadores suman 85 % (15/30/5/35): aquí se reparten
    # proporcionalmente para que sumen 100 % (ver Anexo B del checklist).
    ('Planificación y control', 'Planificación y Control', 'PYC', [
        ('Reunión semanal con el equipo', 'ACTIVIDADES', 12, 18, 'Reuniones'),
        ('Solución de problemas a usuarios particulares', 'ACTIVIDADES', 8, 35, 'Soluciones'),
        ('Emergencia', 'ACTIVIDADES', 1, 6, 'Atenciones'),
        ('Soluciones de ingresos al tubo', 'PCT_REALIZADOS', 80, 41, '%'),
    ]),
    # Descriptor de funciones (Gestor de Compras y Proyectos, funciones a-e). La
    # planilla no trae sus metas: son de referencia y se confirman con la municipalidad.
    ('Proyectos y compras', 'Administración', 'PRC', [
        ('Planificación Operativa Anual (POA) de la dirección', 'ACTIVIDADES', 1, 15, 'Planes'),
        ('Control del Plan Anual de Compras con el director', 'ACTIVIDADES', 3, 20, 'Controles'),
        ('Revisión de bases, términos de referencia y especificaciones técnicas', 'ACTIVIDADES', 6, 25, 'Revisiones'),
        ('Solicitudes u oficios de contratación tramitados', 'ACTIVIDADES', 12, 30, 'Solicitudes'),
        ('Propuesta de comisión evaluadora e inspector técnico', 'ACTIVIDADES', 4, 10, 'Propuestas'),
    ]),
    # Matriz Excel (hoja GES SEG): ítems del Gestor de Seguridad Ciudadana.
    ('Gestor de seguridad', 'Seguridad', 'SEG', [
        ('Formación de comités de seguridad', 'ACTIVIDADES', 36, 20, 'Comités'),
        ('Levantamiento de incivilidades', 'ACTIVIDADES', 40, 20, 'Levantamientos'),
        ('Gestión de mediación', 'ACTIVIDADES', 50, 10, 'Mediaciones'),
        ('Recuperación de espacios públicos', 'ACTIVIDADES', 50, 10, 'Espacios'),
        ('Infracciones varias', 'ACTIVIDADES', 45, 15, 'Infracciones'),
        ('Salidas a terreno', 'ACTIVIDADES', 45, 10, 'Salidas'),
        ('Soluciones de ingresos al tubo', 'PCT_REALIZADOS', 80, 15, '%'),
    ]),
)

# Descriptor de funciones de las delegaciones (2026): resumen de las funciones de
# cada cargo (se guarda como descripción si el cargo no tiene una) y permisos.
FUNCIONES_CARGO = {
    'Territorial OO.CC.': (
        'Organizaciones Comunitarias. Responsable del Registro de Organizaciones (OROC): formación, '
        'legalización y asesoría de juntas de vecinos y organizaciones funcionales (leyes 19.418 y '
        '20.500); vigencia o cierre de organizaciones inactivas; capacitación; levantamiento de '
        'necesidades en terreno; convocatorias y talleres; articulación con las áreas municipales.'
    ),
    'Gestor social': (
        'Gestor Social. Atención de casos (recepción y evaluación, diagnóstico, intervención y '
        'seguimiento, derivación, visitas en terreno), acciones comunitarias, coordinación con '
        'servicios municipales, gestión de recursos e informes y estadísticas.'
    ),
    'Apoyo administrativo': (
        'Apoyo Administrativo. Agenda y logística del delegado, transporte, auxiliares y aseo; '
        'atención de público y derivación; registro de atenciones en la matriz para llamar después '
        'de forma preventiva; inventario trimestral; entrega de materiales; solicitudes de la '
        'comunidad; informes mensuales del personal; agenda a Comunicaciones.'
    ),
    'Coordinador DISERCO': (
        'Coordinador de Servicios Comunitarios. Enlace con juntas de vecinos y organizaciones para '
        'operativos de limpieza y reparación de BNUP; atención técnica en terreno; operativos de '
        'desmalezado y recuperación de espacios; educación ambiental; cuadrillas de empleabilidad y '
        'de emergencia; denuncias ciudadanas por uso indebido del espacio público; informes de gestión.'
    ),
    'Planificación y control': (
        'Gestión y Planificación. Deriva y apoya los informes de la jefatura; diagnóstico de '
        'necesidades del sector; coordinación interna del personal; responsable del llenado de la '
        'matriz SGR e informa al delegado las fortalezas y debilidades de cada colaborador; '
        'reunión semanal; soluciones rápidas a problemas derivados desde Gabinete.'
    ),
    'Proyectos y compras': (
        'Gestor de Compras y Proyectos. Planificación Operativa Anual de la dirección; control del '
        'Plan Anual de Compras; revisión de bases y especificaciones técnicas; solicitudes u oficios '
        'de contratación; propuesta de comisión evaluadora e inspector técnico de contrato.'
    ),
}
CARGOS_VEN_EQUIPO = ('Planificación y control',)
CARGOS_GESTIONAN_ORGANIZACIONES = ('Territorial OO.CC.',)

# Tipo de atención -> subatenciones (diapositiva 8).
CATALOGO_SOCIAL = {
    'Informes sociales': ('Informe aporte económico', 'Informe aporte material', 'Informe institución'),
    'Gestión de subsidios': ('Exención pago aseo domiciliario', 'IPS', 'PGU', 'SAP', 'SUF'),
    'Derivación': ('Derivación a programa municipal', 'Derivación a institución externa'),
    'Otras gestiones sociales': ('Orientación social',),
    'Entrega emergencia': ('Acta de entrega',),
    'Otros': ('Otros',),
}

# Funciones de las delegaciones (contexto institucional, p. 4) y actividades de la matriz.
TIPOS_ACTIVIDAD_TERRITORIAL = (
    'Atención de usuario', 'Visita a organización', 'Taller o actividad comunitaria',
    'Conformación de directiva', 'Emergencia', 'Reporte de deterioro en vía o espacio público',
    'Recoger opinión vecinal', 'Coordinación de soluciones con direcciones municipales',
    'Derivación a dirección municipal', 'Envío de correos, invitaciones o convocatorias',
)

# Matriz Excel (hoja GES SEG): actividades del área de Seguridad.
TIPOS_ACTIVIDAD_SEGURIDAD = (
    'Formación de comité de seguridad', 'Levantamiento de incivilidades', 'Gestión de mediación',
    'Recuperación de espacio público', 'Infracción', 'Salida a terreno',
)

# Descriptor (Coordinador de Servicios Comunitarios): actividades propias del área.
TIPOS_ACTIVIDAD_SERVICIOS = (
    'Operativo de limpieza o desmalezado', 'Reparación o mejoramiento de BNUP',
    'Taller de educación ambiental', 'Supervisión de cuadrilla (empleabilidad o emergencia)',
    'Denuncia ciudadana por uso indebido del espacio público', 'Seguimiento de denuncia ciudadana',
    'Informe de gestión de cuadrillas', 'Atención técnica en terreno',
)

# Nuevo Requerimientos oct. 2026: gestiones previas que no dan punto (se registran
# como «otra gestión»); el punto se da cuando se realiza la acción.
TIPOS_SIN_PUNTAJE = (
    'Coordinación de soluciones con direcciones municipales',
    'Envío de correos, invitaciones o convocatorias',
)

AREAS_APOYO = ('DIDECO', 'Servicios a la Comunidad (DISERCO)', 'Seguridad Ciudadana', 'Tránsito y Transporte',
               'Dirección de Obras', 'Emergencias', 'Alumbrado Público', 'Aseo y Ornato',
               'Adulto mayor', 'Área mujeres')

# (nombre, naturaleza, valor sugerido %, máximo por período, exige respaldo, lo informa el delegado)
# Nuevo Requerimientos oct. 2026: las felicitaciones llevan respaldo formal y las informa el delegado.
CONCEPTOS = (
    ('Felicitación', 'POSITIVO', 10, 3, True, True),
    ('Reclamo', 'NEGATIVO', 20, None, False, False),
)


class Command(BaseCommand):
    help = 'Carga cargos, ítems, catálogos y conceptos de la Matriz SGR municipal (sin sobrescribir).'

    def add_arguments(self, parser):
        parser.add_argument('--periodo', type=int, help='ID del período al que se cargan los ítems (por defecto, el vigente).')
        parser.add_argument('--sin-items', action='store_true', help='No crea ítems de medición.')

    def handle(self, *args, **options):
        periodo = None
        if not options['sin_items']:
            if options.get('periodo'):
                periodo = PeriodoMedicion.objects.filter(pk=options['periodo']).first()
                if not periodo:
                    raise CommandError(f'No existe el período {options["periodo"]}.')
            else:
                periodo, _ = get_periodo_trimestre_actual()
                periodo = periodo if periodo and periodo.pk else None
            if periodo and periodo.cerrado:
                raise CommandError(f'El período {periodo.nombre} está cerrado; elige uno abierto.')
        resumen = {'areas': 0, 'cargos': 0, 'items': 0, 'tipos_atencion': 0, 'subatenciones': 0,
                   'tipos_actividad': 0, 'areas_apoyo': 0, 'conceptos': 0}
        with transaction.atomic():
            areas = {}
            for nombre in AREAS:
                areas[nombre], creada = Area.objects.get_or_create(nombre=nombre)
                resumen['areas'] += creada
            for nombre, area, prefijo, items in CARGOS:
                cargo, creado = Cargo.objects.get_or_create(
                    nombre=nombre, defaults={'area': areas[area], 'prefijo_codigo': prefijo},
                )
                resumen['cargos'] += creado
                cambios = []
                if not cargo.prefijo_codigo:
                    cargo.prefijo_codigo = prefijo
                    cambios.append('prefijo_codigo')
                if not (cargo.descripcion or '').strip() and nombre in FUNCIONES_CARGO:
                    cargo.descripcion = FUNCIONES_CARGO[nombre]
                    cambios.append('descripcion')
                if nombre in CARGOS_VEN_EQUIPO and not cargo.ve_equipo:
                    cargo.ve_equipo = True
                    cambios.append('ve_equipo')
                if nombre in CARGOS_GESTIONAN_ORGANIZACIONES and not cargo.gestiona_organizaciones:
                    cargo.gestiona_organizaciones = True
                    cambios.append('gestiona_organizaciones')
                if cambios:
                    cargo.save(update_fields=cambios)
                if periodo and items and not ItemMedicion.objects.filter(cargo=cargo, periodo=periodo).exists():
                    for nombre_item, modo, meta, ponderador, unidad in items:
                        item = ItemMedicion(
                            cargo=cargo, periodo=periodo, nombre_item=nombre_item, modo_calculo=modo,
                            meta_cuantitativa=meta, ponderador=ponderador, unidad_medida=unidad,
                            descripcion='Valor de referencia de la Matriz SGR municipal; ajustar al trimestre.',
                        )
                        item._validar_suma_ponderador = False
                        item.save()
                        resumen['items'] += 1
            social = areas['DIDECO Social']
            for tipo_nombre, subatenciones in CATALOGO_SOCIAL.items():
                tipo, creado = TipoAtencionSocial.objects.get_or_create(area=social, nombre=tipo_nombre)
                resumen['tipos_atencion'] += creado
                for sub in subatenciones:
                    resumen['subatenciones'] += SubatencionSocial.objects.get_or_create(tipo_atencion=tipo, nombre=sub)[1]
            territorial = areas['Gestión Territorial']
            for nombre in TIPOS_ACTIVIDAD_TERRITORIAL:
                resumen['tipos_actividad'] += TipoActividad.objects.get_or_create(
                    area=territorial, nombre=nombre,
                    defaults={'suma_puntaje': nombre not in TIPOS_SIN_PUNTAJE},
                )[1]
            servicios = areas['Servicios a la Comunidad']
            for nombre in TIPOS_ACTIVIDAD_SERVICIOS:
                resumen['tipos_actividad'] += TipoActividad.objects.get_or_create(
                    area=servicios, nombre=nombre,
                )[1]
            seguridad = areas['Seguridad']
            for nombre in TIPOS_ACTIVIDAD_SEGURIDAD:
                resumen['tipos_actividad'] += TipoActividad.objects.get_or_create(
                    area=seguridad, nombre=nombre,
                )[1]
            for nombre in AREAS_APOYO:
                resumen['areas_apoyo'] += AreaApoyo.objects.get_or_create(nombre=nombre)[1]
            for nombre, naturaleza, valor, maximo, respaldo, informa_delegado in CONCEPTOS:
                concepto, creado = ConceptoAjuste.objects.get_or_create(
                    nombre=nombre,
                    defaults={
                        'naturaleza': naturaleza, 'valor_por_defecto': valor, 'maximo_por_periodo': maximo,
                        'requiere_respaldo': respaldo, 'informa_delegado': informa_delegado,
                    },
                )
                resumen['conceptos'] += creado
                cambios = []
                if concepto.valor_por_defecto is None:
                    concepto.valor_por_defecto = valor
                    cambios.append('valor_por_defecto')
                if concepto.maximo_por_periodo is None and maximo:
                    concepto.maximo_por_periodo = maximo
                    cambios.append('maximo_por_periodo')
                if cambios:
                    concepto.save(update_fields=cambios)
            RegistroAuditoria.objects.create(
                evento='CREACION',
                accion='CARGAR_MATRIZ_MUNICIPAL',
                entidad='ConfiguracionMatriz',
                identificador=str(periodo.pk if periodo else 0),
                valor_nuevo={'periodo': periodo.nombre if periodo else None, **resumen},
            )
        destino = f' en el período {periodo.nombre}' if periodo else ''
        self.stdout.write(self.style.SUCCESS(
            'Matriz municipal cargada' + destino + ': '
            + ', '.join(f'{clave.replace("_", " ")} nuevos: {valor}' for clave, valor in resumen.items())
        ))
