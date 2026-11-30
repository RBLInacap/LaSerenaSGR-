"""Asigna a cada funcionario las metas de su cargo para un trimestre.

Uso:
    python manage.py generar_asignaciones_meta --periodo 5            # simulación: solo informa
    python manage.py generar_asignaciones_meta --periodo 5 --aplicar  # crea y audita

Copia cada ítem activo del cargo (`ItemMedicion`) al catálogo de metas
(`CatalogoMeta`) y crea una asignación por funcionario activo
(`AsignacionMeta`) con la misma cantidad y ponderación. Después cada
asignación se puede ajustar de forma individual. Es idempotente: no duplica
lo que ya existe. No funciona sobre un período cerrado.
"""

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from sgr_app.models import PeriodoMedicion
from sgr_app.services.metas import generar_asignaciones_desde_cargo


class Command(BaseCommand):
    help = 'Asigna a cada funcionario las metas de su cargo en un trimestre (simulación por defecto).'

    def add_arguments(self, parser):
        parser.add_argument('--periodo', type=int, required=True, help='Id del período (trimestre).')
        parser.add_argument(
            '--aplicar', action='store_true',
            help='Crea las metas y asignaciones. Sin esta opción solo informa qué crearía.',
        )

    def handle(self, *args, **options):
        try:
            periodo = PeriodoMedicion.objects.get(pk=options['periodo'])
        except PeriodoMedicion.DoesNotExist as error:
            raise CommandError(f'No existe el período {options["periodo"]}.') from error

        aplicar = options['aplicar']
        try:
            resultado = generar_asignaciones_desde_cargo(periodo, aplicar=aplicar)
        except ValidationError as error:
            raise CommandError('; '.join(error.messages)) from error

        modo = 'APLICADO' if aplicar else 'SIMULACIÓN (usa --aplicar para escribir)'
        self.stdout.write(f'Asignación de metas por funcionario - {periodo} - {modo}\n')
        self.stdout.write(f'  Metas nuevas en el catálogo:  {resultado.metas_creadas}')
        self.stdout.write(f'  Asignaciones nuevas:          {resultado.asignaciones_creadas}')
        self.stdout.write(f'  Asignaciones que ya existían: {resultado.asignaciones_existentes}')
        for detalle in resultado.omitidas:
            self.stdout.write(self.style.WARNING(f'  Omitida: {detalle}'))
        self.stdout.write(self.style.SUCCESS('\nListo.'))
