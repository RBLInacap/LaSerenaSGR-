"""R3 (Actividad 5) y DEF-02: deja un correo único en cada cuenta.

Cuando varias cuentas comparten un correo (por ejemplo, las cuentas de prueba
que recibían los PIN en una sola bandeja), la primera cuenta conserva el correo
y las demás reciben un alias con `+`: `nombre+usuario@dominio`. Gmail y los
correos institucionales que lo usan entregan esos alias en la misma bandeja, así
que nadie deja de recibir sus mensajes.

Uso:
    python manage.py separar_correos_repetidos            # simulación: solo informa
    python manage.py separar_correos_repetidos --aplicar  # cambia y audita cada cuenta

Después, `verificar_coherencia` ya no informa `usuario.email_duplicado`.
"""

import re

from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Count
from django.db.models.functions import Lower

from sgr_app.models import RegistroAuditoria, Usuario


def _alias(correo, usuario, ocupados):
    local, _, dominio = correo.partition('@')
    base_local = local.split('+', 1)[0]
    etiqueta = re.sub(r'[^a-z0-9]+', '-', (usuario.username or str(usuario.pk)).lower()).strip('-') or str(usuario.pk)
    candidato = f'{base_local}+{etiqueta}@{dominio}'
    numero = 2
    while candidato.lower() in ocupados:
        candidato = f'{base_local}+{etiqueta}-{numero}@{dominio}'
        numero += 1
    return candidato


class Command(BaseCommand):
    help = 'Asigna un alias único a las cuentas que comparten correo (simulación por defecto).'

    def add_arguments(self, parser):
        parser.add_argument('--aplicar', action='store_true', help='Cambia los correos. Sin esta opción solo informa.')

    def handle(self, *args, **options):
        aplicar = options['aplicar']
        repetidos = (
            Usuario.objects.exclude(email='').annotate(correo=Lower('email'))
            .values('correo').annotate(n=Count('id')).filter(n__gt=1).values_list('correo', flat=True)
        )
        ocupados = {correo.lower() for correo in Usuario.objects.exclude(email='').values_list('email', flat=True)}
        cambios = []
        for correo in repetidos:
            cuentas = list(
                Usuario.objects.annotate(correo=Lower('email')).filter(correo=correo)
                .order_by('-is_superuser', 'pk')
            )
            for usuario in cuentas[1:]:
                nuevo = _alias(usuario.email, usuario, ocupados)
                ocupados.add(nuevo.lower())
                cambios.append((usuario, usuario.email, nuevo))

        modo = 'APLICADO' if aplicar else 'SIMULACIÓN (usa --aplicar para escribir)'
        self.stdout.write(f'Correos repetidos - {modo}')
        if not cambios:
            self.stdout.write(self.style.SUCCESS('No hay cuentas que compartan correo.'))
            return
        for usuario, anterior, nuevo in cambios:
            self.stdout.write(f'  {usuario.username}: {anterior} -> {nuevo}')
        if not aplicar:
            self.stdout.write(f'\n{len(cambios)} cuenta(s) cambiarían.')
            return
        with transaction.atomic():
            for usuario, anterior, nuevo in cambios:
                Usuario.objects.filter(pk=usuario.pk).update(email=nuevo)
                RegistroAuditoria.objects.create(
                    evento='MODIFICACION', accion='SEPARAR_CORREO_REPETIDO', entidad='Usuario',
                    identificador=str(usuario.pk), identificador_registro=str(usuario.pk),
                    valor_anterior={'email': anterior}, valor_nuevo={'email': nuevo},
                )
        self.stdout.write(self.style.SUCCESS(f'\n{len(cambios)} cuenta(s) actualizada(s) y auditada(s).'))
