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
CARGOS = (
    ('Territorial OO.CC.', 'Gestión Territorial', 'ORC', [
        ('Atención de usuario teléfono y presencial', 'ACTIVIDADES', 45, 10, 'Atenciones'),
        ('Visitas, reuniones con organizaciones', 'ACTIVIDADES', 24, 15, 'Visitas'),
        ('Conformación de directivas definitiva', 'ACTIVIDADES', 2, 25, 'Directivas'),
        ('Gestión de talleres y actividades', 'ACTIVIDADES', 24, 15, 'Talleres'),
        ('Emergencia', 'ACTIVIDADES', 8, 5, 'Atenciones'),
        ('Soluciones al ingreso al tubo', 'PCT_REALIZADOS', 80, 30, '%'),
    ]),
    ('Gestor social', 'DIDECO Social', 'SOC', [
        ('Atención social a usuario presencial', 'ACTIVIDADES', 72, 30, 'Atenciones'),
        ('Visita social en terreno', 'ACTIVIDADES', 10, 25, 'Visitas'),
        ('Entrega informe', 'ACTIVIDADES', 24, 20, 'Informes'),
        ('Entrega beneficio', 'ACTIVIDADES', 6, 15, 'Beneficios'),
        ('Emergencia', 'ACTIVIDADES', 4, 10, 'Atenciones'),
    ]),
    ('Apoyo administrativo', 'Administración', 'APA', [
        ('Atención de usuario teléfono y presencial', 'ACTIVIDADES', 240, 30, 'Atenciones'),
        ('Llamadas preventivas a usuarios', 'ACTIVIDADES', 90, 25, 'Llamadas'),
        ('Informe de inventarios', 'ACTIVIDADES', 1, 15, 'Informes'),
        ('Informe a comunicaciones', 'ACTIVIDADES', 12, 20, 'Informes'),
        ('Emergencia', 'ACTIVIDADES', 4, 10, 'Atenciones'),
    ]),
    ('Coordinador DISERCO', 'Servicios a la Comunidad', 'COS', [
        ('Informes', 'ACTIVIDADES', 15, 15, 'Informes'),
        ('Operativos', 'ACTIVIDADES', 36, 25, 'Operativos'),
        ('Talleres', 'ACTIVIDADES', 12, 20, 'Talleres'),
        ('Terreno', 'ACTIVIDADES', 24, 20, 'Salidas'),
        ('Atención requerimiento usuario', 'ACTIVIDADES', 24, 20, 'Atenciones'),
    ]),
    ('Supervisor DISERCO', 'Servicios a la Comunidad', 'SUP', [
        ('Operativos', 'ACTIVIDADES', 36, 30, 'Operativos'),
        ('Terreno', 'ACTIVIDADES', 24, 30, 'Salidas'),
        ('Atención requerimiento usuario', 'ACTIVIDADES', 24, 25, 'Atenciones'),
        ('Emergencia', 'ACTIVIDADES', 4, 15, 'Atenciones'),
    ]),
    ('Planificación y control', 'Planificación y Control', 'PYC', [
        ('Reunión semanal con el equipo', 'ACTIVIDADES', 12, 20, 'Reuniones'),
        ('Solución de problemas a usuarios particulares', 'ACTIVIDADES', 8, 20, 'Soluciones'),
        ('Soluciones de ingresos al tubo', 'PCT_REALIZADOS', 80, 30, '%'),
        ('Pendientes en tubo menor a 10%', 'PCT_PENDIENTES', 10, 30, '%'),
    ]),
    # La planilla no muestra sus ítems: se crean los cargos y el Administrador
    # define las metas (punto a confirmar con la municipalidad).
    ('Proyectos y compras', 'Administración', 'PRC', []),
    ('Gestor de seguridad', 'Seguridad', 'SEG', []),
)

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
    'Derivación a dirección municipal',
)

AREAS_APOYO = ('DIDECO', 'Servicios a la Comunidad (DISERCO)', 'Seguridad Ciudadana', 'Tránsito y Transporte',
               'Dirección de Obras', 'Emergencias', 'Alumbrado Público', 'Aseo y Ornato',
               'Adulto mayor', 'Área mujeres')

# (nombre, naturaleza, valor sugerido %, máximo por período)
CONCEPTOS = (
    ('Felicitación', 'POSITIVO', 10, 3),
    ('Reclamo', 'NEGATIVO', 20, None),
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
                if not cargo.prefijo_codigo:
                    cargo.prefijo_codigo = prefijo
                    cargo.save(update_fields=['prefijo_codigo'])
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
                resumen['tipos_actividad'] += TipoActividad.objects.get_or_create(area=territorial, nombre=nombre)[1]
            for nombre in AREAS_APOYO:
                resumen['areas_apoyo'] += AreaApoyo.objects.get_or_create(nombre=nombre)[1]
            for nombre, naturaleza, valor, maximo in CONCEPTOS:
                concepto, creado = ConceptoAjuste.objects.get_or_create(
                    nombre=nombre,
                    defaults={'naturaleza': naturaleza, 'valor_por_defecto': valor, 'maximo_por_periodo': maximo},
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
