"""
Módulo de Modelos de Datos - Matriz SGR (Ilustre Municipalidad de La Serena)
=============================================================================
Este módulo define la estructura de datos relacional y los métodos del modelo
de dominio y diagrama de clases UML (según especificación 'AjustesModelos.docx'
y 'MÉTODOS DIAGRAMA DE CLASES.docx' de Soledad Valdebenito) para la gestión
operativa, medición de cumplimiento territorial, evidencias fotográficas, casos
sociales, incentivos y registro inmutable de auditoría.

Soporta nomenclatura dual (snake_case y camelCase) para alineación 100% con los
diagramas de clases y el estándar PEP-8 de Django.
"""

import logging
import secrets
import string
import time
from datetime import date, timedelta
from decimal import Decimal
from django.db import IntegrityError, connections, models, router, transaction
from django.db.models import Exists, ExpressionWrapper, F, OuterRef, Q
from django.db.utils import OperationalError
from django.contrib.auth.models import AbstractUser, UserManager
from django.utils import timezone
from django.core.exceptions import ValidationError
from sgr_app.cifrado import SecretoCifradoField
from sgr_app.validators import (
    normalizar_telefono_chileno,
    normalize_chilean_phone,
    normalize_chilean_rut,
    validate_chilean_phone,
    validate_chilean_rut,
)
from sgr_app.services.evidencias import metadatos_archivo_evidencia


# =============================================================================
# COLUMNAS DUPLICADAS HEREDADAS
# =============================================================================
# Algunas tablas guardan el mismo dato en dos columnas (una vigente y una
# heredada). Mientras se unifican, el propio modelo las mantiene iguales al
# guardar, sin importar si el cambio viene de la web, la API, la shell o un
# comando. Ver docs/COLUMNAS_DUPLICADAS.md.

def _vacio(valor):
    return valor is None or (isinstance(valor, str) and not valor.strip())


def alias_heredado(vigente):
    """Brecha 5 (fase 3): nombre de una columna heredada que ya se eliminó.

    Se conserva para no romper código, importaciones ni la API que usan el nombre
    antiguo. Al leer devuelve la columna vigente. Al asignar aplica la misma regla
    que la sincronización anterior: el valor solo completa la vigente si está
    vacía (antes, un valor escrito solo en la heredada se reemplazaba al guardar).
    """
    def leer(self):
        return getattr(self, vigente)

    def asignar(self, valor):
        if _vacio(getattr(self, vigente)) and not _vacio(valor):
            setattr(self, vigente, valor)

    return property(leer, asignar)


def alias_solo_lectura(vigente):
    """Brecha 5 (fase 3): alias de lectura de una columna heredada eliminada."""
    return property(lambda self: getattr(self, vigente))


def sincronizar_columnas_duplicadas(instancia, pares, kwargs_save):
    """Copia cada columna vigente sobre su duplicada heredada antes de guardar.

    `pares` es una lista de (campo_vigente, campo_duplicado, rellenar_vigente):
    - Si la vigente tiene valor, la duplicada pasa a tener ese mismo valor.
    - Si la vigente está vacía y la duplicada no, y `rellenar_vigente` es True,
      la vigente se completa con la duplicada (no se pierde nada).

    Si una duplicada que tenía otro valor se sobrescribe, ese valor se devuelve
    para dejarlo en la auditoría (normativa: ningún dato se pierde). Agrega los
    campos modificados a `update_fields` para que también se guarden.
    """
    modificados, sobrescritos = set(), {}
    for vigente, duplicado, rellenar_vigente in pares:
        attr_vigente = instancia._meta.get_field(vigente).attname
        attr_duplicado = instancia._meta.get_field(duplicado).attname
        valor_vigente = getattr(instancia, attr_vigente)
        valor_duplicado = getattr(instancia, attr_duplicado)
        if _vacio(valor_vigente):
            if rellenar_vigente and not _vacio(valor_duplicado):
                setattr(instancia, attr_vigente, valor_duplicado)
                modificados.add(vigente)
            continue
        if valor_duplicado != valor_vigente:
            if not _vacio(valor_duplicado) and not instancia._state.adding:
                sobrescritos[duplicado] = str(valor_duplicado)
            setattr(instancia, attr_duplicado, valor_vigente)
            modificados.add(duplicado)

    update_fields = kwargs_save.get('update_fields')
    if update_fields is not None and modificados:
        kwargs_save['update_fields'] = set(update_fields) | modificados
    return sobrescritos


def auditar_columnas_sobrescritas(instancia, sobrescritos):
    """Deja en la auditoría los valores de columnas duplicadas que se reemplazaron."""
    if not sobrescritos:
        return
    from sgr_app.services.contexto import usuario_actual

    usuario = usuario_actual()
    RegistroAuditoria.objects.create(
        usuario=usuario,
        funcionario=usuario,
        evento='MODIFICACION',
        accion='SINCRONIZAR_COLUMNA_DUPLICADA',
        entidad=type(instancia).__name__,
        identificador=str(instancia.pk),
        identificador_registro=str(instancia.pk),
        valor_anterior=sobrescritos,
        valor_nuevo={
            campo: str(getattr(instancia, instancia._meta.get_field(campo).attname))
            for campo in sobrescritos
        },
    )


def check_estado(tabla, valores, campo='estado'):
    """Brecha 7: restricción CHECK que limita una columna de estado a su lista cerrada.

    La lista se repite a propósito junto a los `choices` del modelo (Meta no ve
    las clases internas); `test_restricciones_bd` verifica que ambas coincidan.
    """
    return models.CheckConstraint(
        condition=models.Q(**{f'{campo}__in': list(valores)}),
        name=f'{tabla}_{campo}_valido',
    )


def generar_codigo_evidencia(prefijo="SGR"):
    """
    Genera un código alfanumérico único para evidencias (Regla RN-010 y Criterio CA-05).
    Excluye caracteres ambiguos ('O', 'I', '0', '1') para facilitar lectura en terreno.
    Formato: [PREFIJO][6_ALFANUMERICOS] (ej: CIA9X7B2).
    """
    chars = string.ascii_uppercase.replace('O', '').replace('I', '') + string.digits.replace('0', '').replace('1', '')
    aleatorio = ''.join(secrets.choice(chars) for _ in range(6))
    return f"{prefijo}{aleatorio}"


def generar_codigo_cargo():
    chars = (
        string.ascii_uppercase.replace('O', '').replace('I', '')
        + string.digits.replace('0', '').replace('1', '')
    )
    aleatorio = ''.join(secrets.choice(chars) for _ in range(8))
    return f'CAR-{aleatorio}'


PERMISOS_ROL = (
    ('ACCESO_ADMINISTRADOR', 'Acceso de administrador'),
    ('GESTIONAR_COORDINACION', 'Gestionar coordinación'),
    ('GESTIONAR_DELEGACION', 'Gestionar delegación'),
    ('CREAR_META', 'Crear metas'),
    ('APROBAR_EVIDENCIA', 'Aprobar evidencias'),
    ('REGISTRAR_ACTIVIDAD', 'Registrar actividades'),
    ('VER_DASHBOARD', 'Ver paneles'),
)

PERMISOS_PREDETERMINADOS_POR_ROL = {
    # Actores de la especificación de casos de uso (CU-01 a CU-38).
    'COORDINADOR': (
        'CREAR_META',
        'APROBAR_EVIDENCIA',
        'VER_DASHBOARD',
        'GESTIONAR_COORDINACION',
    ),
    'DELEGADO': (
        'CREAR_META',
        'APROBAR_EVIDENCIA',
        'VER_DASHBOARD',
        'GESTIONAR_DELEGACION',
    ),
    'FUNCIONARIO': ('REGISTRAR_ACTIVIDAD', 'VER_DASHBOARD'),
    # CU-38: perfil de solo lectura de tableros e informes de su ámbito.
    'CONSULTA': ('VER_DASHBOARD',),
}


# =============================================================================
# 7. CLASE ROL
# =============================================================================
class Permiso(models.Model):
    """Brecha 3: catálogo de permisos. Antes eran texto libre en una lista JSON del rol;
    ahora la base de datos impide asignar un permiso que no existe."""
    codigo = models.CharField(max_length=40, unique=True, verbose_name='Código')
    descripcion = models.CharField(max_length=150, verbose_name='Descripción')
    activo = models.BooleanField(default=True, verbose_name='Vigente')

    class Meta:
        ordering = ['codigo']
        verbose_name = 'Permiso'
        verbose_name_plural = 'Permisos'

    def __str__(self):
        return self.descripcion or self.codigo


class RolPermiso(models.Model):
    """Brecha 3: permisos de cada rol, una fila por par (rol, permiso).

    Sin borrado físico: quitar un permiso marca la fila como no vigente con su
    fecha; volver a darlo la reactiva.
    """
    rol = models.ForeignKey('Rol', on_delete=models.PROTECT, related_name='asignaciones_permiso')
    permiso = models.ForeignKey(Permiso, on_delete=models.PROTECT, related_name='asignaciones_rol')
    vigente = models.BooleanField(default=True)
    asignado_en = models.DateTimeField(default=timezone.now)
    revocado_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'Permiso de rol'
        verbose_name_plural = 'Permisos de roles'
        constraints = [
            models.UniqueConstraint(fields=['rol', 'permiso'], name='uniq_rol_permiso'),
        ]

    def __str__(self):
        return f'{self.rol} → {self.permiso.codigo}'


class Rol(models.Model):
    """
    Entidad de Roles y Privilegios en el modelo de dominio UML (Clase Rol).
    """
    nombre_rol = models.CharField(max_length=50, unique=True, verbose_name="Nombre del Rol")
    descripcion = models.TextField(blank=True, null=True, verbose_name="Descripción de Permisos")
    estado = models.BooleanField(default=True, verbose_name="Estado Activo")

    class Meta:
        verbose_name = "Rol"
        verbose_name_plural = "Roles"

    def __str__(self):
        return self.nombre_rol

    # Brecha 3: los permisos viven en RolPermiso. `permisos` mantiene la interfaz
    # anterior (lista de códigos) para formularios, API y auditoría: al asignarla,
    # las filas se sincronizan cuando se guarda el rol.
    @property
    def permisos(self):
        pendientes = getattr(self, '_permisos_pendientes', None)
        if pendientes is not None:
            return list(pendientes)
        if not self.pk:
            return []
        precargadas = getattr(self, '_prefetched_objects_cache', {}).get('asignaciones_permiso')
        if precargadas is not None:
            return sorted(
                a.permiso.codigo for a in precargadas if a.vigente and a.permiso.activo
            )
        return list(
            self.asignaciones_permiso.filter(vigente=True, permiso__activo=True)
            .order_by('permiso__codigo')
            .values_list('permiso__codigo', flat=True)
        )

    @permisos.setter
    def permisos(self, codigos):
        self._permisos_pendientes = sorted({
            str(codigo).strip().upper() for codigo in (codigos or ()) if str(codigo).strip()
        })

    def _validar_permisos_pendientes(self):
        pendientes = getattr(self, '_permisos_pendientes', None)
        if not pendientes:
            return {}
        existentes = {
            permiso.codigo: permiso
            for permiso in Permiso.objects.filter(codigo__in=pendientes, activo=True)
        }
        desconocidos = [codigo for codigo in pendientes if codigo not in existentes]
        if desconocidos:
            raise ValidationError({
                'permisos': f'Permiso inexistente o no vigente: {", ".join(desconocidos)}.',
            })
        return existentes

    def save(self, *args, **kwargs):
        pendientes = getattr(self, '_permisos_pendientes', None)
        permisos = self._validar_permisos_pendientes()
        with transaction.atomic():
            super().save(*args, **kwargs)
            if pendientes is not None:
                self._sincronizar_permisos(pendientes, permisos)
        self._permisos_pendientes = None

    def _sincronizar_permisos(self, codigos, permisos):
        ahora = timezone.now()
        self.asignaciones_permiso.filter(vigente=True).exclude(
            permiso__codigo__in=codigos,
        ).update(vigente=False, revocado_en=ahora)
        for codigo in codigos:
            asignacion, creada = RolPermiso.objects.get_or_create(
                rol=self, permiso=permisos[codigo], defaults={'asignado_en': ahora},
            )
            if not creada and not asignacion.vigente:
                asignacion.vigente = True
                asignacion.asignado_en = ahora
                asignacion.revocado_en = None
                asignacion.save(update_fields=['vigente', 'asignado_en', 'revocado_en'])

    @property
    def permisos_efectivos(self):
        if self.nombre_rol.upper() == 'ADMINISTRADOR':
            return tuple(codigo for codigo, _ in PERMISOS_ROL)
        return tuple(sorted(
            set(PERMISOS_PREDETERMINADOS_POR_ROL.get(self.nombre_rol.upper(), ()))
            | set(self.permisos)
        ))

    @property
    def nombre(self):
        return self.nombre_rol

    @nombre.setter
    def nombre(self, val):
        self.nombre_rol = val

    def obtenerCantidadUsuarios(self) -> int:
        """Retorna la cantidad total de funcionarios activos asociados a este rol."""
        if hasattr(self, 'usuarios'):
            return self.usuarios.filter(is_active=True).distinct().count()
        return Usuario.objects.filter(
            rol=self.nombre_rol.upper(),
            is_active=True,
        ).count()

    def tienePermiso(self, codigo_permiso: str) -> bool:
        """Evalúa si el rol posee determinado permiso para autorizar una acción."""
        if not self.estado:
            return False
        nombre_rol = self.nombre_rol.upper()
        if nombre_rol == "ADMINISTRADOR":
            return True
        codigo_permiso = codigo_permiso.upper()
        if codigo_permiso in PERMISOS_PREDETERMINADOS_POR_ROL.get(nombre_rol, ()):
            return True
        return codigo_permiso in self.permisos


# =============================================================================
# 10. CLASE AREA
# =============================================================================
class Area(models.Model):
    """
    Área funcional municipal en el modelo de dominio UML (Clase Area).
    """
    nombre = models.CharField(max_length=100, unique=True)
    descripcion = models.TextField(blank=True, null=True)
    estado = models.BooleanField(default=True)

    class Meta:
        verbose_name = "Área"
        verbose_name_plural = "Áreas"

    def __str__(self):
        return self.nombre

    def obtenerCantidadFuncionarios(self) -> int:
        """Retorna la cantidad de funcionarios activos asociados al área."""
        return self.usuarios_area.filter(is_active=True).count() if hasattr(self, 'usuarios_area') else 0

    def calcularCumplimientoArea(self) -> float:
        """Calcula el porcentaje de avance promedio de las metas de todos los funcionarios pertenecientes a esta área."""
        funcionarios = self.usuarios_area.filter(is_active=True) if hasattr(self, 'usuarios_area') else []
        if not funcionarios:
            return 0.0
        total_avance = 0.0
        conteo_metas = 0
        for f in funcionarios:
            metas = f.metas.all() if hasattr(f, 'metas') else []
            for m in metas:
                total_avance += m.calcular_meta() if hasattr(m, 'calcular_meta') else 0.0
                conteo_metas += 1
        if conteo_metas == 0:
            return 0.0
        return round(total_avance / conteo_metas, 2)

    def activarArea(self) -> bool:
        """Activa el área funcional."""
        self.estado = True
        self.save(update_fields=['estado'])
        return True

    def desactivarArea(self) -> bool:
        """Desactiva el área sin borrar registros históricos."""
        self.estado = False
        self.save(update_fields=['estado'])
        return True


# =============================================================================
# 8. CLASE DELEGACION
# =============================================================================
class Delegacion(models.Model):
    """
    Representa una de las 6 delegaciones municipales territoriales de La Serena (RF-003).
    (Las Compañías, La Antena-La Florida, Centro, Avenida del Mar, Rural, La Pampa).
    """
    nombre = models.CharField(max_length=100, unique=True, verbose_name="Nombre Delegación")
    codigo = models.CharField(max_length=10, unique=True)
    direccion = models.CharField(max_length=255, blank=True, null=True, verbose_name="Dirección Física")
    telefono = models.CharField(max_length=50, blank=True, null=True)
    email = models.EmailField(blank=True, null=True)
    activo = models.BooleanField(default=True, verbose_name="Estado Activo")
    ambito = models.CharField(max_length=100, default="Urbano", verbose_name="Ámbito Territorio")
    # Contexto institucional (p. 7): publicar horarios y contactos de cada delegación.
    horario_atencion = models.CharField(
        max_length=200, blank=True, default='', verbose_name='Horario de atención',
        help_text='Ej.: Lunes a jueves 08:30-17:30, viernes 08:30-16:30.',
    )
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Delegación"
        verbose_name_plural = "Delegaciones"
        ordering = ['nombre']

    def __str__(self):
        return f"{self.nombre} ({self.codigo})"

    @property
    def estado(self):
        return self.activo

    @estado.setter
    def estado(self, val):
        self.activo = val

    def activar_delegacion(self) -> bool:
        self.activo = True
        self.save(update_fields=['activo'])
        return True

    activarDelegacion = activar_delegacion

    def desactivar_delegacion(self) -> bool:
        self.activo = False
        self.save(update_fields=['activo'])
        return True

    desactivarDelegacion = desactivar_delegacion

    def calcularCumplimientoGlobal(self) -> float:
        """Calcula el porcentaje de cumplimiento promediando el avance de todas las metas asociadas."""
        metas = self.metas.all() if hasattr(self, 'metas') and self.metas.exists() else []
        if not metas:
            from sgr_app.services.calculos import calcular_resumen_delegacion
            periodo = PeriodoMedicion.objects.filter(cerrado=False).first() or PeriodoMedicion.objects.first()
            if periodo:
                return calcular_resumen_delegacion(self, periodo).get('promedio_ponderado_pct', 0.0)
            return 0.0
        total_avance = sum(m.calcular_meta() for m in metas)
        return round(total_avance / len(metas), 2)

    def obtenerResumenSemaforo(self) -> dict:
        """Clasifica las metas de la delegación en niveles de semáforo (Verde, Amarillo, Rojo)."""
        metas = self.metas.all() if hasattr(self, 'metas') and self.metas.exists() else []
        resumen = {"VERDE": 0, "AMARILLO": 0, "ROJO": 0, "TOTAL": 0}
        if not metas:
            from sgr_app.services.calculos import calcular_resumen_delegacion
            periodo = PeriodoMedicion.objects.filter(cerrado=False).first() or PeriodoMedicion.objects.first()
            if periodo:
                sem = calcular_resumen_delegacion(self, periodo).get('semaforo_delegacion', 'ROJO')
                if sem == 'AMBAR':
                    sem = 'AMARILLO'
                resumen[sem] = 1
                resumen["TOTAL"] = 1
            return resumen
        # RNF-015: umbrales configurados en el período de cada meta.
        from sgr_app.services.calculos import calcular_dias_periodo, determinar_color_semaforo
        dias_por_periodo = {}
        for meta in metas:
            if meta.periodo_id not in dias_por_periodo:
                dias_por_periodo[meta.periodo_id] = calcular_dias_periodo(meta.periodo)
            dias = dias_por_periodo[meta.periodo_id]
            color = determinar_color_semaforo(
                meta.calcular_meta(),
                dias['meta_esperada_pct'],
                umbral_verde=dias['umbral_verde_ratio'],
                umbral_ambar=dias['umbral_ambar_ratio'],
            )
            resumen['AMARILLO' if color == 'AMBAR' else color] += 1
        resumen["TOTAL"] = len(metas)
        return resumen


# =============================================================================
# 9. CLASE CARGO
# =============================================================================
class Cargo(models.Model):
    codigo = models.CharField(
        max_length=12,
        unique=True,
        default=generar_codigo_cargo,
        editable=False,
        verbose_name='Código',
    )
    nombre = models.CharField(max_length=100, unique=True)
    descripcion = models.TextField(blank=True, null=True)
    activo = models.BooleanField(default=True)
    area = models.ForeignKey(
        Area,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='cargos',
        verbose_name="Área",
    )
    # Matriz municipal: los códigos verificadores llevan el prefijo del puesto
    # (ORC, COM, SOC…). Vacío = se usa el código de la delegación.
    prefijo_codigo = models.CharField(
        max_length=6,
        blank=True,
        default='',
        verbose_name='Prefijo de códigos de evidencia',
        help_text='2 a 6 letras o números (p. ej. ORC, COM, SOC). Vacío = código de la delegación.',
    )
    # Descriptor de funciones de las delegaciones (2026).
    ve_equipo = models.BooleanField(
        default=False,
        verbose_name='Ve el informe de su equipo',
        help_text='Gestión y Planificación: informa al delegado las fortalezas y debilidades '
                  'de cada colaborador en la matriz.',
    )
    gestiona_organizaciones = models.BooleanField(
        default=False,
        verbose_name='Gestiona el registro de organizaciones',
        help_text='Organizaciones Comunitarias: responsable del registro de organizaciones (OROC).',
    )

    class Meta:
        verbose_name = "Cargo"
        verbose_name_plural = "Cargos"

    def clean(self):
        super().clean()
        self.prefijo_codigo = (self.prefijo_codigo or '').strip().upper()
        if self.prefijo_codigo and not (
            2 <= len(self.prefijo_codigo) <= 6 and self.prefijo_codigo.isalnum()
        ):
            raise ValidationError({
                'prefijo_codigo': 'El prefijo debe tener entre 2 y 6 letras o números.',
            })

    def __str__(self):
        return self.nombre

    @property
    def estado(self):
        return self.activo

    @estado.setter
    def estado(self, val):
        self.activo = val

    @property
    def nombreCargo(self):
        return self.nombre

    def obtenerCantidadFuncionarios(self) -> int:
        """Retorna la cantidad total de funcionarios activos asociados a este cargo."""
        return self.usuarios.filter(is_active=True).count()

    def activarCargo(self) -> bool:
        """Activa el puesto laboral en el sistema."""
        self.activo = True
        self.save(update_fields=['activo'])
        return True

    def desactivarCargo(self) -> bool:
        """Desactiva el puesto laboral sin eliminar su historial."""
        self.activo = False
        self.save(update_fields=['activo'])
        return True


# =============================================================================
# 5. CLASE FUNCIONARIO / USUARIO
# =============================================================================
class UsuarioManager(UserManager):
    def create_superuser(self, username, email=None, password=None, **extra_fields):
        extra_fields.setdefault('rol', 'ADMINISTRADOR')
        return super().create_superuser(
            username,
            email=email,
            password=password,
            **extra_fields,
        )


class Usuario(AbstractUser):
    """
    Usuario institucional municipal con control de roles (RBAC) y soporte 2FA (RF-001, RF-002, RNF-008).
    Roles = actores humanos de la especificación de casos de uso:
    Administrador (CU-01..09), Coordinador (CU-10..20), Delegado (CU-21..27),
    Funcionario (CU-28..37) y Usuario de consulta (CU-38).
    """
    class Rol(models.TextChoices):
        ADMINISTRADOR = 'ADMINISTRADOR', 'Administrador'
        COORDINADOR = 'COORDINADOR', 'Coordinador'
        DELEGADO = 'DELEGADO', 'Delegado'
        FUNCIONARIO = 'FUNCIONARIO', 'Funcionario'
        CONSULTA = 'CONSULTA', 'Usuario de consulta'

    rol = models.CharField(max_length=20, choices=Rol.choices, default=Rol.FUNCIONARIO)
    roles = models.ManyToManyField(
        'Rol',
        blank=True,
        related_name='usuarios',
        verbose_name='Roles adicionales',
    )
    area_entidad = models.ForeignKey(Area, on_delete=models.SET_NULL, null=True, blank=True, related_name='usuarios_area')
    cargo = models.ForeignKey(Cargo, on_delete=models.SET_NULL, null=True, blank=True, related_name='usuarios')
    delegacion = models.ForeignKey(Delegacion, on_delete=models.SET_NULL, null=True, blank=True, related_name='usuarios')
    telefono = models.CharField(max_length=30, blank=True, null=True, validators=[validate_chilean_phone])
    rut_anonimizado = models.CharField(max_length=20, blank=True, null=True, validators=[validate_chilean_rut])
    # Observación 9.7 (Evaluación 4, OWASP A02): el secreto se guarda cifrado (sgr_app/cifrado.py).
    totp_secret = SecretoCifradoField(max_length=255, blank=True, null=True, help_text="Secreto 2FA, cifrado en la base")
    requires_2fa = models.BooleanField(default=False)
    is_2fa_verified = models.BooleanField(default=False)
    # DEF-14 (Evaluación 4): paso de 30 s del último código TOTP aceptado. Un código
    # solo se acepta una vez (NIST SP 800-63B §5.1.4.2), así no sirve repetirlo.
    totp_ultimo_paso = models.PositiveBigIntegerField(null=True, blank=True, editable=False)
    must_change_password = models.BooleanField(default=False)
    initial_login_expires_at = models.DateTimeField(null=True, blank=True)
    objects = UsuarioManager()

    class Meta:
        verbose_name = "Usuario"
        verbose_name_plural = "Usuarios"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(rol__in=[
                    'ADMINISTRADOR',
                    'COORDINADOR',
                    'DELEGADO',
                    'FUNCIONARIO',
                    'CONSULTA',
                ]),
                name='usuario_rol_valido',
            ),
        ]

    def __str__(self):
        return f"{self.get_full_name() or self.username} [{self.get_rol_display()}]"

    @property
    def estado(self):
        return self.is_active

    @estado.setter
    def estado(self, val):
        self.is_active = val

    @property
    def run(self):
        return self.rut_anonimizado

    @run.setter
    def run(self, val):
        self.rut_anonimizado = val

    @property
    def correo(self):
        return self.email

    @correo.setter
    def correo(self, val):
        self.email = val

    @property
    def nombre(self):
        return self.first_name

    @nombre.setter
    def nombre(self, val):
        self.first_name = val

    @property
    def apellido(self):
        return self.last_name

    @apellido.setter
    def apellido(self, val):
        self.last_name = val

    @property
    def apellidoPaterno(self):
        return self.last_name

    def tiene_permiso(self, codigo_permiso: str) -> bool:
        """Comprueba permisos concedidos por el rol principal o cualquier rol adicional."""
        codigo_permiso = codigo_permiso.upper()
        if self.is_superuser or self.rol == self.Rol.ADMINISTRADOR:
            return True
        if codigo_permiso in PERMISOS_PREDETERMINADOS_POR_ROL.get(self.rol, ()):
            return True
        if not self.pk:
            return False
        permisos = self._permisos_de_roles()
        return '*' in permisos or codigo_permiso in permisos

    def _permisos_de_roles(self):
        """Permisos que dan los roles adicionales vigentes ('*' = administrador).

        Se calcula una vez por instancia (1 o 2 consultas): una pantalla puede
        revisar permisos miles de veces por petición. Cambiar los roles del
        usuario (m2m_changed) o sus permisos (RolPermiso) invalida este cálculo.
        """
        if getattr(self, '_cache_permisos_roles', None) is None:
            roles = list(self.roles.filter(estado=True).values_list('pk', 'nombre_rol'))
            permisos = set()
            for _, nombre in roles:
                nombre = nombre.upper()
                if nombre == 'ADMINISTRADOR':
                    permisos.add('*')
                permisos.update(PERMISOS_PREDETERMINADOS_POR_ROL.get(nombre, ()))
            if roles:
                permisos.update(
                    RolPermiso.objects.filter(
                        rol_id__in=[pk for pk, _ in roles], vigente=True, permiso__activo=True,
                    ).values_list('permiso__codigo', flat=True)
                )
            self._cache_permisos_roles = permisos
        return self._cache_permisos_roles

    def refresh_from_db(self, *args, **kwargs):
        self._cache_permisos_roles = None
        super().refresh_from_db(*args, **kwargs)

    def es_admin(self) -> bool:
        """Verifica si el funcionario cuenta con privilegios administrativos."""
        return self.tiene_permiso('ACCESO_ADMINISTRADOR')

    @property
    def es_delegado(self) -> bool:
        """Actor Delegado (CU-21 a CU-27): gestión limitada a su delegación."""
        return self.rol == self.Rol.DELEGADO

    @property
    def es_coordinador(self) -> bool:
        """Actor Coordinador (CU-10 a CU-20): gestión de toda la comuna."""
        return (
            self.tiene_permiso('GESTIONAR_COORDINACION')
            and not self.es_delegado
        )

    @property
    def es_consulta(self) -> bool:
        """CU-38: usuario de solo lectura (tableros e informes de su ámbito)."""
        return self.rol == self.Rol.CONSULTA and not self.is_superuser

    @property
    def es_funcionario_social(self) -> bool:
        """CU-28 (HU-03): Funcionario de un área con tipos de atención social activos."""
        return bool(
            self.es_funcionario
            and self.area_entidad_id
            and TipoAtencionSocial.objects.filter(
                area_id=self.area_entidad_id,
                activo=True,
            ).exists()
        )

    @property
    def es_funcionario(self) -> bool:
        """Actor Funcionario (CU-28 a CU-37): solo sus propios registros."""
        return (
            self.rol == self.Rol.FUNCIONARIO
            and not self.es_admin()
            and not self.es_coordinador
            and not self.esta_limitado_a_delegacion
        )

    def es_coordinador_o_delegado(self) -> bool:
        """Determina si el funcionario tiene perfil de supervisión territorial."""
        return (
            self.es_delegado
            or self.tiene_permiso('GESTIONAR_COORDINACION')
            or self.tiene_permiso('GESTIONAR_DELEGACION')
        )

    @property
    def esta_limitado_a_delegacion(self) -> bool:
        if self.rol == self.Rol.CONSULTA:
            return bool(self.delegacion_id)
        return self.es_delegado or (
            self.tiene_permiso('GESTIONAR_DELEGACION')
            and not self.tiene_permiso('GESTIONAR_COORDINACION')
            and not self.es_admin()
        )

    @property
    def puede_aprobar_evidencias(self) -> bool:
        return self.tiene_permiso('APROBAR_EVIDENCIA')

    @property
    def puede_reabrir_validaciones(self) -> bool:
        """Solo Coordinación y Administración deshacen una validación ya decidida
        (el delegado no reabre lo que él mismo aprobó)."""
        return self.is_active and (self.es_admin() or self.es_coordinador)

    def puede_aprobar_ajustes(self) -> bool:
        """Consulta si el rol asociado al funcionario permite aprobar ajustes de incentivo."""
        return self.es_admin() or self.es_coordinador

    def validarRun(self) -> bool:
        if not self.rut_anonimizado:
            return False
        try:
            validate_chilean_rut(self.rut_anonimizado)
            return True
        except ValidationError:
            return False

    def save(self, *args, **kwargs):
        if self.rol not in self.Rol.values:
            raise ValidationError({'rol': 'Selecciona un rol institucional válido.'})
        if self.rol == self.Rol.DELEGADO and not self.delegacion_id:
            raise ValidationError({
                'delegacion': 'El rol Delegado requiere una delegación asignada.',
            })
        if self.rut_anonimizado:
            validate_chilean_rut(self.rut_anonimizado)
            self.rut_anonimizado = normalize_chilean_rut(self.rut_anonimizado)
        if self.telefono:
            self.telefono = normalize_chilean_phone(self.telefono)
        super().save(*args, **kwargs)

    def registrar_actividad(self, fecha_solicitud=None, solicitud_problema="", accion="", item=None, solicitante=None):
        """Crea y asocia una nueva actividad transaccional al funcionario."""
        if not fecha_solicitud:
            fecha_solicitud = timezone.localdate()
        actividad = Actividad.objects.create(
            funcionario=self,
            delegacion=self.delegacion or Delegacion.objects.first(),
            fecha_actividad=fecha_solicitud,
            actividad_solicitud=solicitud_problema or "Actividad en terreno",
            accion_ejecutada=accion or "Gestión realizada",
            item=item,
            item_medicion=item,
            solicitante=solicitante if isinstance(solicitante, Solicitante) else None,
            contacto_nombre=str(solicitante) if solicitante else ""
        )
        return actividad

    registrarActividad = registrar_actividad

    def activar_usuario(self) -> bool:
        """Activa la cuenta del usuario en el sistema."""
        self.is_active = True
        self.save(update_fields=['is_active'])
        return True

    activarUsuario = activar_usuario

    def desactivar_usuario(self) -> bool:
        """Desactiva la cuenta del usuario sin eliminar historial de auditoría ni evidencias (Baja lógica)."""
        self.is_active = False
        self.save(update_fields=['is_active'])
        return True

    desactivarUsuario = desactivar_usuario

    def asignar_rol(self, nuevo_rol: str) -> bool:
        """Asigna un nuevo rol de sistema al usuario."""
        if nuevo_rol in Usuario.Rol.values:
            self.rol = nuevo_rol
            self.save(update_fields=['rol'])
            return True
        return False

    asignarRol = asignar_rol

    def asignar_delegacion(self, nueva_delegacion) -> bool:
        """Asigna o transfiere al usuario a una delegación municipal."""
        self.delegacion = nueva_delegacion
        self.save(update_fields=['delegacion'])
        return True

    asignarDelegacion = asignar_delegacion

    def validar_acceso(self) -> bool:
        """Verifica si el usuario está activo y no bloqueado."""
        return self.is_active

    validarAcceso = validar_acceso

    def obtenerCumplimientoGeneral(self) -> float:
        """Calcula el porcentaje de cumplimiento promediando el avance de sus metas asociadas."""
        metas = self.metas.all() if hasattr(self, 'metas') and self.metas.exists() else []
        if not metas:
            from sgr_app.services.calculos import calcular_metricas_funcionario
            periodo = PeriodoMedicion.objects.filter(cerrado=False).first() or PeriodoMedicion.objects.first()
            if periodo:
                return calcular_metricas_funcionario(self, periodo).get('total_ponderado_pct', 0.0)
            return 0.0
        total_porcentaje = sum(meta.calcular_meta() for meta in metas)
        return round(total_porcentaje / len(metas), 2)

    def ver_dashboard_personal(self) -> dict:
        """Devuelve las métricas clave del funcionario para su panel inicial."""
        actividades_mes = self.actividades.filter(
            fecha_registro__month=timezone.now().month
        ).count()
        return {
            "funcionario": f"{self.first_name} {self.last_name}",
            "actividades_realizadas_mes": actividades_mes,
            "cumplimiento_general": self.obtenerCumplimientoGeneral(),
            "estado_cuenta": "ACTIVO" if self.is_active else "INACTIVO"
        }

    verDashboardPersonal = ver_dashboard_personal


class CodigoRecuperacionVigenteManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(invalidado_en__isnull=True)


class PasswordResetCode(models.Model):
    # Por normativa los códigos no se borran: al usarse o reemplazarse se invalidan
    # y quedan como historial (`todos`). `objects` entrega solo el código vigente.
    user = models.ForeignKey(
        Usuario,
        on_delete=models.PROTECT,
        related_name='codigos_recuperacion',
    )
    code_hash = models.CharField(max_length=256)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    verified_at = models.DateTimeField(null=True, blank=True)
    invalidado_en = models.DateTimeField(null=True, blank=True)
    motivo_invalidacion = models.CharField(max_length=20, blank=True, default='')
    # Un solo código vigente por usuario, garantizado por la base de datos en
    # cualquier motor. Vale el id del usuario mientras el código está vigente y
    # NULL al invalidarse; el índice único admite varios NULL (el historial).
    # Reemplaza a una UniqueConstraint condicional, que MariaDB/MySQL no crean.
    vigente_de_usuario = models.GeneratedField(
        expression=models.Case(
            models.When(invalidado_en__isnull=True, then=models.F('user_id')),
            default=None,
            output_field=models.BigIntegerField(),
        ),
        output_field=models.BigIntegerField(null=True),
        db_persist=True,
        unique=True,
    )

    objects = CodigoRecuperacionVigenteManager()
    todos = models.Manager()

    class Meta:
        verbose_name = 'Código de recuperación de contraseña'
        verbose_name_plural = 'Códigos de recuperación de contraseña'
        base_manager_name = 'todos'

    def invalidar(self, motivo):
        self.invalidado_en = timezone.now()
        self.motivo_invalidacion = motivo
        self.save(update_fields=['invalidado_en', 'motivo_invalidacion'])


class EjecucionTarea(models.Model):
    """Historial de tareas automáticas: respaldo, purga, monitoreo (RNF-018)."""
    nombre = models.CharField(max_length=80, db_index=True)
    inicio = models.DateTimeField(default=timezone.now)
    fin = models.DateTimeField(null=True, blank=True)
    exito = models.BooleanField(null=True)
    detalle = models.TextField(blank=True, default='')

    class Meta:
        ordering = ['-inicio']
        verbose_name = 'Ejecución de tarea'
        verbose_name_plural = 'Ejecuciones de tareas'

    def __str__(self):
        estado = 'en curso' if self.exito is None else ('OK' if self.exito else 'FALLÓ')
        return f'{self.nombre} {self.inicio:%Y-%m-%d %H:%M} {estado}'


class Indisponibilidad(models.Model):
    """Periodo en que el sistema no estuvo disponible (RNF-001)."""

    class Tipo(models.TextChoices):
        CAIDA = 'CAIDA', 'Caída detectada por el monitor'
        SIN_MONITOREO = 'SIN_MONITOREO', 'Servidor apagado o monitor detenido'
        MANTENIMIENTO = 'MANTENIMIENTO', 'Mantenimiento planificado'

    inicio = models.DateTimeField()
    fin = models.DateTimeField()
    tipo = models.CharField(max_length=20, choices=Tipo.choices, default=Tipo.CAIDA)
    causa = models.TextField(blank=True, default='')
    registrado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-inicio']
        verbose_name = 'Indisponibilidad'
        verbose_name_plural = 'Indisponibilidades'

    @property
    def duracion(self):
        return self.fin - self.inicio


class BloqueoAcceso(models.Model):
    """
    Contador de intentos fallidos de autenticación (OWASP A07).

    La clave es un hash SHA-256 del ámbito (usuario+IP, IP o 2FA), por lo que
    no se almacenan nombres de usuario ni direcciones IP en texto plano.
    """
    clave = models.CharField(max_length=64, unique=True)
    intentos_fallidos = models.PositiveIntegerField(default=0)
    primer_fallo = models.DateTimeField(default=timezone.now)
    bloqueado_hasta = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'Bloqueo de acceso'
        verbose_name_plural = 'Bloqueos de acceso'


# =============================================================================
# 4. CLASE SOLICITANTE
# =============================================================================
class Solicitante(models.Model):
    """
    Persona o entidad requirente de intervenciones en terreno (Clase Solicitante).
    """
    TIPO_SOLICITANTE_CHOICES = [
        ('VECINO', 'Vecino / Particular'),
        ('DIRIGENTE', 'Dirigente Social'),
        ('INSTITUCION', 'Junta de Vecinos / Organización'),
        ('INTERNO', 'Unidad Interna Municipal'),
        # Nuevo Requerimientos oct. 2026: lo que pide el delegado es «otra gestión» y no suma.
        ('DELEGADO', 'Delegado municipal (otra gestión, no suma puntaje)'),
    ]

    run = models.CharField(max_length=20, unique=True, null=True, blank=True, validators=[validate_chilean_rut])
    nombre = models.CharField(max_length=100, verbose_name="Nombre")
    apellido = models.CharField(max_length=100, default='', verbose_name="Apellido")
    apellido_paterno = models.CharField(max_length=100, blank=True, default='', verbose_name="Apellido Paterno")
    apellido_materno = models.CharField(max_length=100, blank=True, default='', verbose_name="Apellido Materno")
    tipo_solicitante = models.CharField(max_length=30, choices=TIPO_SOLICITANTE_CHOICES, default='VECINO', verbose_name="Tipo de Solicitante")
    telefono = models.CharField(max_length=15, blank=True, null=True, validators=[validate_chilean_phone], verbose_name="Teléfono de Contacto")
    correo = models.EmailField(blank=True, null=True, verbose_name="Correo Electrónico")
    direccion = models.CharField(max_length=255, blank=True, null=True)
    estado = models.BooleanField(default=True, verbose_name="Activo")
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Solicitante"
        verbose_name_plural = "Solicitantes"

    def __str__(self):
        return f"{self.nombre} {self.apellido}".strip() or f"Solicitante #{self.id}"

    @property
    def tipoSolicitante(self):
        return self.tipo_solicitante

    @tipoSolicitante.setter
    def tipoSolicitante(self, val):
        self.tipo_solicitante = val

    def validarRun(self) -> bool:
        if not self.run:
            return False
        try:
            validate_chilean_rut(self.run)
            return True
        except ValidationError:
            return False

    def save(self, *args, **kwargs):
        if self.run:
            validate_chilean_rut(self.run)
            self.run = normalize_chilean_rut(self.run)
        if self.telefono:
            self.telefono = normalize_chilean_phone(self.telefono)
        super().save(*args, **kwargs)

    def obtener_historial(self):
        """Devuelve todas las actividades vinculadas a este solicitante."""
        if hasattr(self, 'actividades') and self.actividades.exists():
            return self.actividades.all().order_by('-fecha_actividad')
        return Actividad.objects.filter(contacto_nombre__icontains=self.nombre).order_by('-fecha_registro')

    obtenerHistorial = obtener_historial

    def crear_contacto(self):
        self.save()

    crearContacto = crear_contacto

    def modificar_contacto(self, **kwargs):
        for key, value in kwargs.items():
            setattr(self, key, value)
        self.save()

    modificarContacto = modificar_contacto

    def eliminar_contacto(self):
        """Baja lógica: por normativa el solicitante no se borra, se desactiva."""
        self.estado = False
        self.save(update_fields=['estado'])

    eliminarContacto = eliminar_contacto


# =============================================================================
# 13. CLASE PERIODO / PERIODOMEDICION
# =============================================================================
class PeriodoMedicion(models.Model):
    """
    Período trimestral de evaluación con cálculo automático de días computables (RF-006, RN-007).
    """
    nombre = models.CharField(max_length=100, unique=True, help_text="Ej: Trimestre 3 - 2026")
    anio = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="Año")
    trimestre = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        choices=[(1, '1'), (2, '2'), (3, '3'), (4, '4')],
        verbose_name="Trimestre",
    )
    fecha_inicio = models.DateField(default=date(2026, 7, 1), verbose_name='Fecha de Inicio')
    fecha_termino = models.DateField(default=date(2026, 9, 30), verbose_name='Fecha de Término')
    dias_computables = models.IntegerField(default=92, verbose_name='Días Computables')
    cerrado = models.BooleanField(default=False, verbose_name='Período Cerrado')
    estado = models.BooleanField(default=True, verbose_name="Activo")
    umbral_semaforo_verde = models.FloatField(
        default=100.0,
        verbose_name='Semáforo verde: avance del objetivo (%)',
        help_text='Avance mínimo respecto a la meta proporcional esperada para clasificar en verde.',
    )
    umbral_semaforo_ambar = models.FloatField(
        default=60.0,
        verbose_name='Semáforo ámbar: avance del objetivo (%)',
        help_text='Avance mínimo respecto a la meta proporcional esperada para clasificar en ámbar.',
    )
    umbral_colectivo = models.FloatField(default=80.0, help_text="Umbral mínimo colectivo (%)")
    # Nuevo Requerimientos oct. 2026: cumplido el 120 % de un ítem, el puntaje no sube más.
    tope_cumplimiento = models.FloatField(default=120.0, verbose_name='Tope Cumplimiento (%)')
    # Nuevo Requerimientos oct. 2026: el ingreso diario no puede superar 7 actividades.
    max_actividades_diarias = models.PositiveSmallIntegerField(
        default=7,
        verbose_name='Máximo de actividades por día',
        help_text='Actividades que un funcionario puede ingresar con una misma fecha. 0 = sin límite.',
    )
    version_de_parametro = models.CharField(max_length=50, default="1.0", verbose_name='Versión de Parámetro')
    version_cierre = models.CharField(max_length=50, blank=True, default='')
    cerrado_en = models.DateTimeField(null=True, blank=True)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Período"
        verbose_name_plural = "Períodos"
        ordering = ['-fecha_inicio']

    def clean(self):
        if self.fecha_termino and self.fecha_inicio and self.fecha_termino < self.fecha_inicio:
            raise ValidationError("La fecha de término no puede ser anterior a la fecha de inicio.")
        if self.umbral_semaforo_ambar < 0 or self.umbral_semaforo_verde < 0:
            raise ValidationError("Los umbrales del semáforo no pueden ser negativos.")
        if self.umbral_semaforo_ambar >= self.umbral_semaforo_verde:
            raise ValidationError("El umbral ámbar debe ser menor que el umbral verde.")
        if self.tope_cumplimiento <= 0 or self.umbral_colectivo < 0:
            raise ValidationError("El tope debe ser positivo y el umbral colectivo no puede ser negativo.")

    # Brecha 5: `umbral_verde`/`umbral_ambar` se eliminaron (migración 0068).
    umbral_verde = alias_solo_lectura('umbral_semaforo_verde')
    umbral_ambar = alias_solo_lectura('umbral_semaforo_ambar')

    def save(self, *args, **kwargs):
        original = None
        if self.pk and not self._state.adding:
            original = type(self).objects.filter(pk=self.pk).first()
            if original and original.cerrado:
                parameter_fields = (
                    'nombre',
                    'anio',
                    'trimestre',
                    'fecha_inicio',
                    'fecha_termino',
                    'dias_computables',
                    'umbral_semaforo_verde',
                    'umbral_semaforo_ambar',
                    'umbral_colectivo',
                    'tope_cumplimiento',
                    'max_actividades_diarias',
                    'version_de_parametro',
                )
                if any(
                    getattr(original, field) != getattr(self, field)
                    for field in parameter_fields
                ):
                    raise ValidationError(
                        'No se pueden modificar los parámetros de un período cerrado.'
                    )
        recien_cerrado = bool(self.cerrado and (not original or not original.cerrado))
        if recien_cerrado:
            self.version_cierre = self.version_de_parametro
            self.cerrado_en = timezone.now()
        elif not self.cerrado:
            self.version_cierre = ''
            self.cerrado_en = None
        if self.fecha_inicio and self.fecha_termino:
            self.dias_computables = max((self.fecha_termino - self.fecha_inicio).days + 1, 1)
            self.anio = self.fecha_inicio.year
            self.trimestre = (self.fecha_inicio.month - 1) // 3 + 1
        self.clean()
        update_fields = kwargs.get('update_fields')
        if update_fields:
            kwargs['update_fields'] = set(update_fields) | {
                'version_cierre',
                'cerrado_en',
            }
        super().save(*args, **kwargs)
        if recien_cerrado:
            # RF-038: congela la configuración con la que se cierra el período.
            from sgr_app.services.configuracion import asegurar_version_cierre

            asegurar_version_cierre(self)

    def __str__(self):
        return f"{self.nombre} ({self.fecha_inicio} al {self.fecha_termino})"

    # Aliases de Atributos UML / Snake_case
    @property
    def inicio_periodo(self):
        return self.fecha_inicio

    @inicio_periodo.setter
    def inicio_periodo(self, val):
        self.fecha_inicio = val

    @property
    def termino_periodo(self):
        return self.fecha_termino

    @termino_periodo.setter
    def termino_periodo(self, val):
        self.fecha_termino = val

    @property
    def inicioPeriodo(self):
        return self.fecha_inicio

    @property
    def terminoPeriodo(self):
        return self.fecha_termino

    @property
    def diasComputables(self):
        return self.dias_computables

    @property
    def umbralVerde(self):
        return self.umbral_semaforo_verde

    @property
    def umbralAmbar(self):
        return self.umbral_semaforo_ambar

    @property
    def topeCumplimiento(self):
        return self.tope_cumplimiento

    @property
    def versionDeParametro(self):
        return self.version_de_parametro

    # Métodos UML / Snake_case
    def vigencia_fecha(self, fecha: date = None) -> bool:
        """Verifica si la fecha actual está dentro del rango del período."""
        if fecha is None:
            fecha = timezone.now().date()
        return self.fecha_inicio <= fecha <= self.fecha_termino

    vigenciaFecha = vigencia_fecha

    def estaActivo(self) -> bool:
        return not self.cerrado and self.vigencia_fecha()

    def calcular_dias_transcurridos(self) -> int:
        """Calcula cuántos días computables han transcurrido a la fecha de hoy."""
        hoy = timezone.now().date()
        if hoy < self.fecha_inicio:
            return 0
        if hoy > self.fecha_termino:
            return self.dias_computables
        return (hoy - self.fecha_inicio).days + 1

    calcularDiasTranscurridos = calcular_dias_transcurridos

    def calcular_meta_esperada_al_dia(self, valorMeta: float = None) -> float:
        """RN-007 / RF-026: Calcula el % acumulado esperado según los días transcurridos."""
        if self.dias_computables == 0:
            return 0.0
        dias_pasados = self.calcular_dias_transcurridos()
        porcentaje = (dias_pasados / self.dias_computables) * 100.0
        pct_esperado = min(porcentaje, 100.0)
        if valorMeta is not None:
            return round((valorMeta * pct_esperado) / 100.0, 2)
        return round(pct_esperado, 2)

    calcularMetaEsperadaAlDia = calcular_meta_esperada_al_dia

    def evaluar_cumplimiento(self, porcentaje_avance: float) -> str:
        """RN-008 / RF-027: Evalúa el porcentaje respecto al esperado y asigna el color."""
        meta_esperada = self.calcular_meta_esperada_al_dia()
        if meta_esperada <= 0:
            return 'VERDE' if porcentaje_avance >= 0 else 'ROJO'

        porcentaje_evaluado = (porcentaje_avance / meta_esperada) * 100.0

        if porcentaje_evaluado >= self.umbral_semaforo_verde:
            return 'VERDE'
        elif porcentaje_evaluado >= self.umbral_semaforo_ambar:
            return 'AMBAR'
        else:
            return 'ROJO'

    def evaluarCumplimiento(self, porcentaje: float) -> str:
        res = self.evaluar_cumplimiento(porcentaje)
        return "AMARILLO" if res == "AMBAR" else res

    def cerrar_periodo(self) -> bool:
        """RN-013: Bloquea el período impidiendo futuras modificaciones."""
        self.cerrado = True
        self.save(update_fields=['cerrado'])
        return True

    cerrarPeriodo = cerrar_periodo

    def reabrir_periodo(self) -> bool:
        """RN-013: Reabre un período cerrado bajo autorización y auditoría."""
        self.cerrado = False
        self.save(update_fields=['cerrado'])
        return True

    reabrirPeriodo = reabrir_periodo

    def calcular_meta_al_dia(self, fecha_corte=None) -> float:
        """RN-007: Calcula el porcentaje de avance esperado a la fecha de corte."""
        from sgr_app.services.calculos import calcular_dias_periodo
        return calcular_dias_periodo(self, fecha_corte)['meta_esperada_pct']

    calcularMetaAlDia = calcular_meta_al_dia

    def es_fecha_valida(self, fecha) -> bool:
        """Verifica si una fecha se encuentra dentro de los límites del período."""
        return self.fecha_inicio <= fecha <= self.fecha_termino

    esFechaValida = es_fecha_valida


# =============================================================================
# CATÁLOGO DE SERVICIOS
# =============================================================================
class CatalogoServicio(models.Model):
    codigo = models.CharField(max_length=30, unique=True)
    nombre = models.CharField(max_length=150)
    area = models.CharField(max_length=100, blank=True, null=True)
    area_ref = models.ForeignKey(
        Area,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='servicios',
    )
    activo = models.BooleanField(default=True)

    class Meta:
        verbose_name = "Catálogo de Servicio"
        verbose_name_plural = "Catálogo de Servicios"

    def __str__(self):
        return f"[{self.codigo}] {self.nombre}"


class TipoActividad(models.Model):
    area = models.ForeignKey(Area, on_delete=models.PROTECT, related_name='tipos_actividad')
    nombre = models.CharField(max_length=100)
    descripcion = models.TextField(blank=True, default='')
    activo = models.BooleanField(default=True)
    # Nuevo Requerimientos oct. 2026: las gestiones previas (correos, coordinaciones,
    # invitaciones) no dan punto; el punto se da cuando se realiza la acción.
    suma_puntaje = models.BooleanField(
        default=True,
        verbose_name='Suma puntaje',
        help_text='Desmarcar en gestiones previas (correos, coordinaciones, invitaciones): '
                  'se registran como «otra gestión» y no suman a la matriz.',
    )

    class Meta:
        ordering = ['area__nombre', 'nombre']
        unique_together = ('area', 'nombre')
        verbose_name = 'Tipo de actividad'
        verbose_name_plural = 'Tipos de actividad'

    def __str__(self):
        return f'{self.nombre} ({self.area.nombre})'


class TipoAtencionSocial(models.Model):
    area = models.ForeignKey(Area, on_delete=models.PROTECT, related_name='tipos_atencion_social')
    nombre = models.CharField(max_length=100)
    descripcion = models.TextField(blank=True, default='')
    activo = models.BooleanField(default=True)

    class Meta:
        ordering = ['area__nombre', 'nombre']
        unique_together = ('area', 'nombre')
        verbose_name = 'Tipo de atención social'
        verbose_name_plural = 'Tipos de atención social'

    def __str__(self):
        return f'{self.nombre} ({self.area.nombre})'


class SubatencionSocial(models.Model):
    tipo_atencion = models.ForeignKey(
        TipoAtencionSocial,
        on_delete=models.PROTECT,
        related_name='subatenciones',
    )
    nombre = models.CharField(max_length=100)
    descripcion = models.TextField(blank=True, default='')
    activo = models.BooleanField(default=True)

    class Meta:
        ordering = ['tipo_atencion__area__nombre', 'tipo_atencion__nombre', 'nombre']
        unique_together = ('tipo_atencion', 'nombre')
        verbose_name = 'Subatención social'
        verbose_name_plural = 'Subatenciones sociales'

    def __str__(self):
        return f'{self.nombre} ({self.tipo_atencion})'


# =============================================================================
# CATÁLOGOS DE LA AGENDA COLECTIVA (RF-017, RNF-015)
# =============================================================================
class AreaApoyo(models.Model):
    """Unidad o área municipal a la que se derivan los compromisos (DIDECO, Tránsito…).

    Los compromisos guardan una copia del nombre, por lo que modificar o
    desactivar un área no altera el historial.
    """
    nombre = models.CharField(max_length=150, unique=True, verbose_name='Nombre')
    descripcion = models.TextField(blank=True, default='', verbose_name='Descripción')
    activo = models.BooleanField(default=True, verbose_name='Vigente')

    class Meta:
        ordering = ['nombre']
        verbose_name = 'Área de apoyo'
        verbose_name_plural = 'Áreas de apoyo'

    def __str__(self):
        return self.nombre

    @property
    def resumen_mantenedor(self):
        return self.descripcion or '—'


class Territorio(models.Model):
    """Sector o territorio de una delegación. Sin delegación, aplica a toda la comuna."""
    nombre = models.CharField(max_length=150, verbose_name='Nombre')
    delegacion = models.ForeignKey(
        Delegacion,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='territorios',
        verbose_name='Delegación',
        help_text='Vacío = territorio disponible para toda la comuna.',
    )
    activo = models.BooleanField(default=True, verbose_name='Vigente')

    class Meta:
        ordering = ['delegacion__nombre', 'nombre']
        verbose_name = 'Territorio'
        verbose_name_plural = 'Territorios'
        unique_together = ('delegacion', 'nombre')

    def __str__(self):
        return self.nombre

    @property
    def resumen_mantenedor(self):
        return self.delegacion.nombre if self.delegacion_id else 'Toda la comuna'

    def clean(self):
        super().clean()
        self.nombre = (self.nombre or '').strip()
        if not self.nombre:
            raise ValidationError({'nombre': 'El nombre del territorio es obligatorio.'})
        repetidos = type(self).objects.filter(
            nombre__iexact=self.nombre,
            delegacion_id=self.delegacion_id,
        )
        if self.pk:
            repetidos = repetidos.exclude(pk=self.pk)
        if repetidos.exists():
            raise ValidationError({'nombre': 'Ya existe un territorio con ese nombre en la delegación.'})


# =============================================================================
# 11. CLASE ITEM / ITEMMEDICION
# =============================================================================
MODOS_PORCENTUALES = ('PCT_REALIZADOS', 'PCT_PENDIENTES')


def calcular_cumplimiento_por_modo(modo, avance, meta, hay_base=True):
    """
    RN-002 / RN-004: % de cumplimiento de un ítem según su forma de cálculo.

    - Cantidades (actividades o compromisos): avance / meta x 100.
    - % de compromisos realizados: % realizado / meta % x 100 (100 % de 80 % = 125 %).
    - % de compromisos pendientes (menos es mejor): 100 % si el porcentaje de
      pendientes no supera la meta máxima; si la supera, meta / pendientes x 100.
    Un ítem porcentual sin compromisos en el período no tiene base y cumple 0 %.
    """
    if not meta or meta <= 0:
        return 0.0
    if modo in MODOS_PORCENTUALES and not hay_base:
        return 0.0
    if modo == 'PCT_PENDIENTES':
        if avance <= meta:
            return 100.0
        return meta / avance * 100.0
    return avance / meta * 100.0


def formula_cumplimiento_por_modo(modo):
    """Texto de la fórmula que se muestra en la ficha (RN-002: fórmula declarada)."""
    return {
        'COMPROMISOS': 'compromisos realizados con evidencia aprobada / meta x 100',
        'PCT_REALIZADOS': '(% de compromisos realizados / meta %) x 100',
        'PCT_PENDIENTES': '100 % si % pendientes <= meta; si no, meta / % pendientes x 100',
    }.get(modo, 'actividades con evidencia aprobada / meta x 100')


class ItemMedicion(models.Model):
    """
    Entidad que representa las prestaciones o bienes medibles (Clase Item).
    """
    class ModoCalculo(models.TextChoices):
        ACTIVIDADES = 'ACTIVIDADES', 'Cantidad de actividades con evidencia aprobada'
        COMPROMISOS = 'COMPROMISOS', 'Cantidad de compromisos realizados con evidencia aprobada'
        PCT_REALIZADOS = 'PCT_REALIZADOS', '% de compromisos del tubo realizados'
        PCT_PENDIENTES = 'PCT_PENDIENTES', '% de compromisos pendientes en el tubo (menos es mejor)'

    TIPO_UNIDAD_CHOICES = [
        ('UNIDAD', 'Unidades'),
        ('ATENCION', 'Atenciones'),
        ('OPERATIVO', 'Operativos'),
        ('PORCENTAJE', 'Porcentaje'),
        ('HORA', 'Horas'),
    ]

    cargo = models.ForeignKey(Cargo, on_delete=models.PROTECT, related_name='items_medicion')
    periodo = models.ForeignKey(PeriodoMedicion, on_delete=models.PROTECT, related_name='items_medicion')
    nombre_item = models.CharField(max_length=150, verbose_name="Nombre del Ítem")
    descripcion = models.TextField(blank=True, null=True, verbose_name="Descripción de la Prestación")
    tipo_unidad = models.CharField(max_length=20, choices=TIPO_UNIDAD_CHOICES, default='UNIDAD', verbose_name="Unidad de Medida")
    meta_cuantitativa = models.FloatField(default=1.0, help_text="Meta esperada en el período (>0)")
    ponderador = models.FloatField(default=25.0, help_text="Porcentaje de peso ponderado (0 a 100)")
    unidad_medida = models.CharField(max_length=50, default="Actividades")
    medir_compromisos = models.BooleanField(
        default=False,
        verbose_name='Incluir compromisos validados en el avance',
    )
    # RN-002: forma de cálculo declarada. `medir_compromisos` se conserva por
    # compatibilidad y queda sincronizado con el modo COMPROMISOS.
    modo_calculo = models.CharField(
        max_length=20,
        choices=ModoCalculo.choices,
        default=ModoCalculo.ACTIVIDADES,
        verbose_name='Forma de cálculo del avance',
    )
    activo = models.BooleanField(default=True)

    class Meta:
        verbose_name = "Ítem"
        verbose_name_plural = "Ítems"
        unique_together = ('cargo', 'periodo', 'nombre_item')

    @property
    def es_porcentual(self):
        return self.modo_calculo in MODOS_PORCENTUALES

    def _sincronizar_modo_calculo(self):
        # Datos y código heredados marcan solo `medir_compromisos`.
        if self.medir_compromisos and self.modo_calculo == self.ModoCalculo.ACTIVIDADES:
            self.modo_calculo = self.ModoCalculo.COMPROMISOS
        self.medir_compromisos = self.modo_calculo == self.ModoCalculo.COMPROMISOS
        if self.es_porcentual:
            self.tipo_unidad = 'PORCENTAJE'
            self.unidad_medida = '%'

    def clean(self):
        self._sincronizar_modo_calculo()
        if self.periodo_id and self.periodo.cerrado:
            raise ValidationError(
                'No se pueden crear ni modificar ítems de un período cerrado.'
            )
        if self.meta_cuantitativa <= 0:
            raise ValidationError("La meta del ítem debe ser estrictamente mayor que cero.")
        if self.es_porcentual and self.meta_cuantitativa > 100:
            raise ValidationError({
                'meta_cuantitativa': 'En un ítem porcentual la meta es un porcentaje entre 0 y 100.',
            })
        if not (0 <= self.ponderador <= 100):
            raise ValidationError("El ponderador debe estar entre 0% y 100%.")
        if (
            self.activo
            and self.cargo_id
            and self.periodo_id
            and getattr(self, '_validar_suma_ponderador', True)
        ):
            ponderadores_existentes = ItemMedicion.objects.filter(
                cargo_id=self.cargo_id,
                periodo_id=self.periodo_id,
                activo=True,
            )
            if self.pk:
                ponderadores_existentes = ponderadores_existentes.exclude(pk=self.pk)
            ponderador_total = (
                ponderadores_existentes.aggregate(total=models.Sum('ponderador'))['total']
                or 0
            )
            if ponderador_total + self.ponderador > 100:
                raise ValidationError({
                    'ponderador': 'La suma de los ponderadores activos para el cargo y período no puede superar 100%.',
                })

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.nombre_item} ({self.cargo.nombre} - {self.ponderador}%)"

    @property
    def nombre(self):
        return self.nombre_item

    @property
    def tipoUnidad(self):
        return self.tipo_unidad

    @property
    def estado(self):
        return self.activo

    @estado.setter
    def estado(self, val):
        self.activo = val

    def obtenerCantidadMetas(self) -> int:
        return self.metas_rel.filter(vigencia=True).count() if hasattr(self, 'metas_rel') else 0

    def activarItem(self) -> bool:
        self.activo = True
        self.save(update_fields=['activo'])
        return True

    def desactivarItem(self) -> bool:
        self.activo = False
        self.save(update_fields=['activo'])
        return True

    def calcular_avance(self, funcionario=None, delegacion=None) -> float:
        """RN-003: Cuenta las unidades validadas según el tipo de medición del ítem.

        En los ítems porcentuales devuelve el porcentaje de compromisos del período
        (realizados o pendientes) del funcionario o la delegación.
        """
        from sgr_app.models import Actividad, Evidencia
        if self.es_porcentual:
            compromisos = CompromisoAgenda.objects.filter(
                fecha_comprometida__range=(self.periodo.fecha_inicio, self.periodo.fecha_termino),
            )
            if funcionario:
                compromisos = compromisos.filter(responsable=funcionario)
            if delegacion:
                compromisos = compromisos.filter(delegacion=delegacion)
            total = compromisos.count()
            if not total:
                return 0.0
            if self.modo_calculo == self.ModoCalculo.PCT_REALIZADOS:
                parte = compromisos.filter(estado=CompromisoAgenda.Estado.REALIZADO).count()
            else:
                parte = compromisos.filter(estado__in=CompromisoAgenda.ESTADOS_PENDIENTES).count()
            return round(parte / total * 100.0, 2)
        if self.medir_compromisos:
            compromisos = CompromisoAgenda.objects.filter(
                actividad__item_medicion=self,
                actividad__anulada=False,
                actividad__fecha_actividad__range=(
                    self.periodo.fecha_inicio,
                    self.periodo.fecha_termino,
                ),
                fecha_comprometida__range=(
                    self.periodo.fecha_inicio,
                    self.periodo.fecha_termino,
                ),
                estado__in=(
                    CompromisoAgenda.Estado.REALIZADO,
                ),
                actividad__evidencias__estado=Evidencia.Estado.APROBADA,
            ).exclude(
                actividad__evidencias__estado__in=(
                    Evidencia.Estado.PENDIENTE,
                    Evidencia.Estado.RECHAZADA,
                    Evidencia.Estado.CORRECCION,
                )
            )
            if funcionario:
                compromisos = compromisos.filter(responsable=funcionario)
            if delegacion:
                compromisos = compromisos.filter(delegacion=delegacion)
            return float(compromisos.distinct().count())
        qs = Actividad.objects.filter(
            item_medicion=self,
            anulada=False,
            fecha_actividad__range=(
                self.periodo.fecha_inicio,
                self.periodo.fecha_termino,
            ),
            evidencias__estado=Evidencia.Estado.APROBADA,
        )
        if funcionario:
            qs = qs.filter(funcionario=funcionario)
        if delegacion:
            qs = qs.filter(delegacion=delegacion)
        return float(qs.distinct().count())

    calcularAvance = calcular_avance

    def calcular_cumplimiento(self, funcionario=None) -> float:
        """RN-004: % de cumplimiento según la fórmula declarada del ítem (RN-002)."""
        if self.meta_cuantitativa <= 0:
            return 0.0
        avance = self.calcular_avance(funcionario)
        hay_base = True
        if self.es_porcentual:
            compromisos = CompromisoAgenda.objects.filter(
                fecha_comprometida__range=(self.periodo.fecha_inicio, self.periodo.fecha_termino),
            )
            if funcionario:
                compromisos = compromisos.filter(responsable=funcionario)
            hay_base = compromisos.exists()
        return round(
            calcular_cumplimiento_por_modo(
                self.modo_calculo, avance, self.meta_cuantitativa, hay_base,
            ),
            2,
        )

    calcularCumplimiento = calcular_cumplimiento

    def calcular_ponderado(self, funcionario=None) -> float:
        """RN-005: Cumplimiento ponderado = (% cumplimiento * ponderador) / 100."""
        c = self.calcular_cumplimiento(funcionario)
        return round((c * float(self.ponderador)) / 100.0, 2)

    calcularPonderado = calcular_ponderado


class CatalogoMeta(models.Model):
    """Catálogo de metas: qué se mide y cómo, sin cantidades ni ponderaciones.

    Separa la definición de la meta de su asignación. La misma meta del
    catálogo se asigna a muchos funcionarios en muchos trimestres
    (`AsignacionMeta`), cada uno con su cantidad y su ponderación. No se borra:
    se desactiva.
    """

    codigo = models.CharField(max_length=20, unique=True, verbose_name='Código')
    nombre = models.CharField(max_length=150, verbose_name='Nombre de la meta')
    descripcion = models.TextField(blank=True, default='', verbose_name='Descripción')
    unidad_medida = models.CharField(max_length=50, default='Actividades', verbose_name='Unidad de medida')
    modo_calculo = models.CharField(
        max_length=20,
        choices=ItemMedicion.ModoCalculo.choices,
        default=ItemMedicion.ModoCalculo.ACTIVIDADES,
        verbose_name='Forma de cálculo del avance',
    )
    area = models.ForeignKey(
        Area, on_delete=models.PROTECT, null=True, blank=True,
        related_name='catalogo_metas', verbose_name='Área',
    )
    activo = models.BooleanField(default=True)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['codigo']
        verbose_name = 'Meta del catálogo'
        verbose_name_plural = 'Catálogo de metas'

    def __str__(self):
        return f'{self.codigo} - {self.nombre}'

    @property
    def es_porcentual(self):
        return self.modo_calculo in MODOS_PORCENTUALES

    def clean(self):
        self.codigo = (self.codigo or '').strip().upper()
        self.nombre = (self.nombre or '').strip()
        if not self.codigo:
            raise ValidationError({'codigo': 'Indica el código de la meta.'})
        if not self.nombre:
            raise ValidationError({'nombre': 'Indica el nombre de la meta.'})
        if self.es_porcentual:
            self.unidad_medida = '%'

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)


class AsignacionMeta(models.Model):
    """Meta asignada a un funcionario en un trimestre, con cantidad y ponderación propias.

    Dos funcionarios del mismo cargo pueden tener cantidades o ponderaciones
    distintas en el mismo trimestre. El cargo sirve como plantilla: el comando
    `generar_asignaciones_meta` copia los ítems del cargo (`ItemMedicion`) a
    cada funcionario y guarda en `item_origen` de qué ítem salió la asignación.

    Reglas: una sola asignación por funcionario, trimestre y meta; cantidad
    mayor que cero; ponderación entre 0 y 100, y la suma de las ponderaciones
    activas de un funcionario en un trimestre no puede superar el 100 %. No se
    borra: se desactiva.
    """

    funcionario = models.ForeignKey(
        Usuario, on_delete=models.PROTECT, related_name='asignaciones_meta', verbose_name='Funcionario',
    )
    periodo = models.ForeignKey(
        PeriodoMedicion, on_delete=models.PROTECT, related_name='asignaciones_meta', verbose_name='Trimestre',
    )
    meta = models.ForeignKey(
        CatalogoMeta, on_delete=models.PROTECT, related_name='asignaciones', verbose_name='Meta',
    )
    cantidad = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='Cantidad comprometida')
    ponderacion = models.DecimalField(max_digits=5, decimal_places=2, verbose_name='Ponderación (%)')
    item_origen = models.ForeignKey(
        ItemMedicion, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='asignaciones', verbose_name='Ítem del cargo de origen',
    )
    activo = models.BooleanField(default=True)
    # False: la asignación sigue al cargo (se actualiza cuando cambian sus ítems).
    # True: se ajustó para este funcionario y el cálculo usa su cantidad,
    # ponderación y vigencia propias (pantalla "Metas por funcionario").
    personalizada = models.BooleanField(default=False, verbose_name='Ajustada para el funcionario')
    asignado_por = models.ForeignKey(
        Usuario, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='asignaciones_meta_realizadas', verbose_name='Asignado por',
    )
    asignado_en = models.DateTimeField(default=timezone.now, verbose_name='Asignado el')
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['periodo', 'funcionario', 'meta']
        verbose_name = 'Asignación de meta'
        verbose_name_plural = 'Asignaciones de metas'
        constraints = [
            models.UniqueConstraint(
                fields=['funcionario', 'periodo', 'meta'], name='uniq_asignacion_meta_funcionario',
            ),
            models.CheckConstraint(condition=models.Q(cantidad__gt=0), name='asignacion_meta_cantidad_positiva'),
            models.CheckConstraint(
                condition=models.Q(ponderacion__gte=0, ponderacion__lte=100),
                name='asignacion_meta_ponderacion_rango',
            ),
        ]
        indexes = [
            models.Index(fields=['periodo', 'funcionario'], name='asig_meta_periodo_func_idx'),
        ]

    def __str__(self):
        return f'{self.funcionario} - {self.meta.nombre} ({self.periodo}): {self.cantidad} / {self.ponderacion}%'

    @classmethod
    def ponderacion_total(cls, funcionario, periodo, excluir_pk=None):
        """Suma de las ponderaciones activas de un funcionario en un trimestre."""
        asignaciones = cls.objects.filter(funcionario=funcionario, periodo=periodo, activo=True)
        if excluir_pk:
            asignaciones = asignaciones.exclude(pk=excluir_pk)
        return asignaciones.aggregate(total=models.Sum('ponderacion'))['total'] or Decimal('0')

    def clean(self):
        # Acepta int o float desde formularios y scripts; se guarda como Decimal.
        for campo in ('cantidad', 'ponderacion'):
            valor = getattr(self, campo)
            if valor is not None and not isinstance(valor, Decimal):
                setattr(self, campo, Decimal(str(valor)))
        errores = {}
        if self.cantidad is not None and self.cantidad <= 0:
            errores['cantidad'] = 'La cantidad comprometida debe ser mayor que cero.'
        if self.ponderacion is not None and not (0 <= self.ponderacion <= 100):
            errores['ponderacion'] = 'La ponderación debe estar entre 0 % y 100 %.'
        if self.meta_id:
            if self.activo and not self.meta.activo:
                errores['meta'] = 'La meta está desactivada en el catálogo.'
            if self.meta.es_porcentual and self.cantidad is not None and self.cantidad > 100:
                errores['cantidad'] = 'En una meta porcentual la cantidad es un porcentaje entre 0 y 100.'
        if self.periodo_id and self.periodo.cerrado:
            errores['periodo'] = 'No se pueden asignar ni modificar metas de un período cerrado.'
        if self.funcionario_id and self.activo and not self.funcionario.is_active:
            errores['funcionario'] = 'No se pueden asignar metas a un funcionario desactivado.'
        if errores:
            raise ValidationError(errores)
        if self.activo and self.funcionario_id and self.periodo_id and self.ponderacion is not None:
            total = type(self).ponderacion_total(self.funcionario_id, self.periodo_id, excluir_pk=self.pk)
            if total + self.ponderacion > 100:
                raise ValidationError({
                    'ponderacion': (
                        'La suma de las ponderaciones activas del funcionario en el trimestre '
                        f'no puede superar 100 % (ya suma {total} %).'
                    ),
                })

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)

    def item_de_referencia(self):
        """Ítem del cargo con que se cuentan las actividades de esta meta."""
        if self.item_origen_id:
            return self.item_origen
        if not self.funcionario.cargo_id:
            return None
        return ItemMedicion.objects.filter(
            cargo_id=self.funcionario.cargo_id, periodo_id=self.periodo_id, nombre_item=self.meta.nombre,
        ).first()

    def calcular_avance(self) -> float:
        """Avance del funcionario en esta meta, con las mismas reglas de `ItemMedicion`."""
        item = self.item_de_referencia()
        if item is None:
            return 0.0
        return item.calcular_avance(funcionario=self.funcionario)

    def calcular_cumplimiento(self) -> float:
        """% de cumplimiento contra la cantidad propia del funcionario (no la del cargo)."""
        cantidad = float(self.cantidad or 0)
        if cantidad <= 0:
            return 0.0
        avance = self.calcular_avance()
        hay_base = True
        if self.meta.es_porcentual:
            hay_base = CompromisoAgenda.objects.filter(
                responsable=self.funcionario,
                fecha_comprometida__range=(self.periodo.fecha_inicio, self.periodo.fecha_termino),
            ).exists()
        return round(calcular_cumplimiento_por_modo(self.meta.modo_calculo, avance, cantidad, hay_base), 2)

    def calcular_ponderado(self) -> float:
        """Cumplimiento ponderado = (% cumplimiento * ponderación propia) / 100."""
        return round((self.calcular_cumplimiento() * float(self.ponderacion)) / 100.0, 2)


class VersionConfiguracionPeriodoQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError('Las versiones de configuración son inmutables.')

    def delete(self):
        raise ValidationError('Las versiones de configuración no se pueden eliminar.')


class VersionConfiguracionPeriodo(models.Model):
    periodo = models.ForeignKey(
        PeriodoMedicion,
        on_delete=models.PROTECT,
        related_name='versiones_configuracion',
    )
    version = models.CharField(max_length=50)
    configuracion = models.JSONField()
    creado_por = models.ForeignKey(
        'Usuario',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='versiones_configuracion_periodo',
    )
    creado_en = models.DateTimeField(auto_now_add=True)
    objects = VersionConfiguracionPeriodoQuerySet.as_manager()

    class Meta:
        ordering = ['periodo_id', 'creado_en']
        constraints = [
            models.UniqueConstraint(
                fields=('periodo', 'version'),
                name='uniq_period_config_version',
            ),
        ]

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError('Las versiones de configuración son inmutables.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('Las versiones de configuración no se pueden eliminar.')


# =============================================================================
# 1. CLASE ACTIVIDAD
# =============================================================================
class Actividad(models.Model):
    """
    Entidad transaccional central que registra las ejecuciones concretas (Clase Actividad).
    """
    fecha_registro = models.DateTimeField(auto_now_add=True, help_text="Fecha y hora generada por el servidor")
    fecha_actividad = models.DateField(default=timezone.localdate, verbose_name="Fecha de Ejecución")
    codigo_registro = models.CharField(
        max_length=30,
        unique=True,
        editable=False,
        blank=True,
        verbose_name="Código de Actividad",
    )
    anulada = models.BooleanField(default=False, verbose_name="Actividad Anulada")
    anulada_en = models.DateTimeField(null=True, blank=True)
    anulada_por = models.ForeignKey(
        'Usuario',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='actividades_anuladas',
    )
    motivo_anulacion = models.TextField(blank=True, default='')
    funcionario = models.ForeignKey(Usuario, on_delete=models.PROTECT, related_name='actividades', verbose_name="Funcionario Ejecutor")
    delegacion = models.ForeignKey(Delegacion, on_delete=models.PROTECT, related_name='actividades')
    item = models.ForeignKey(ItemMedicion, on_delete=models.SET_NULL, null=True, blank=True, related_name='actividades', verbose_name="Ítem Catálogo")
    item_medicion = models.ForeignKey(ItemMedicion, on_delete=models.SET_NULL, null=True, blank=True, related_name='actividades_legacy')
    catalogo_servicio = models.ForeignKey(CatalogoServicio, on_delete=models.SET_NULL, null=True, blank=True, related_name='actividades')
    catalogo_servicio_nombre = models.CharField(max_length=150, blank=True, default='')
    catalogo_servicio_area = models.CharField(max_length=100, blank=True, default='')
    tipo_actividad = models.ForeignKey(
        TipoActividad,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='actividades',
    )
    tipo_actividad_nombre = models.CharField(max_length=100, blank=True, default='')
    tipo_actividad_area = models.CharField(max_length=100, blank=True, default='')
    solicitante = models.ForeignKey(Solicitante, on_delete=models.SET_NULL, null=True, blank=True, related_name='actividades', verbose_name="Solicitante / Beneficiario")

    actividad_solicitud = models.CharField(max_length=255, blank=True, default='', help_text="Problema atendido o solicitud")
    accion_ejecutada = models.TextField(blank=True, default='', help_text="Acción desarrollada")
    direccion = models.CharField(max_length=255, blank=True, null=True, help_text="Dirección o sector de la intervención")
    contacto_nombre = models.CharField(max_length=150, blank=True, null=True, help_text="Nombre de referencia anonimizado")
    contacto_telefono = models.CharField(max_length=50, blank=True, null=True, validators=[validate_chilean_phone], help_text="Teléfono anonimizado")

    latitud = models.FloatField(blank=True, null=True)
    longitud = models.FloatField(blank=True, null=True)

    compromiso_agenda = models.ForeignKey('CompromisoAgenda', on_delete=models.SET_NULL, null=True, blank=True, related_name='actividades_derivadas')
    # Descriptor (Apoyo Administrativo): el registro de atenciones sirve para llamar
    # después de forma preventiva; la llamada queda ligada a la atención original.
    actividad_origen = models.ForeignKey(
        'self',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='seguimientos',
        verbose_name='Atención de origen',
        help_text='Atención que origina esta llamada o seguimiento preventivo.',
    )

    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    # Brecha 5: `solicitud_problema` y `accion` se eliminaron (migración 0068).
    solicitud_problema = alias_heredado('actividad_solicitud')
    accion = alias_heredado('accion_ejecutada')

    @property
    def compromiso_vinculado(self):
        """Compromiso vigente ligado a la actividad (derivado o de origen); None si no tiene."""
        if self.compromiso_agenda_id and not self.compromiso_agenda.anulado:
            return self.compromiso_agenda
        # `compromisos` usa el manager de vigentes: excluye los anulados.
        return next(iter(self.compromisos.all()), None)

    MENSAJE_CERRADA_A_EVIDENCIAS = 'La actividad está cerrada porque ya tiene una evidencia aprobada.'

    def cerrada_a_evidencias(self):
        """Una evidencia aprobada cierra la actividad, salvo que tenga un compromiso
        vigente que aún espera su foto FINAL aprobada (el inicio se valida antes)."""
        aprobadas = Evidencia.objects.filter(actividad=self, estado=Evidencia.Estado.APROBADA)
        if not aprobadas.exists():
            return False
        # Una corrección pendiente (p. ej. una validación reabierta) admite fotos nuevas.
        if Evidencia.objects.filter(actividad=self, estado=Evidencia.Estado.CORRECCION).exists():
            return False
        if self.compromiso_vinculado is None:
            return True
        return aprobadas.filter(momento=Evidencia.Momento.FINAL).exists()

    @staticmethod
    def anotar_cierre_evidencias(queryset):
        """Agrega `tiene_evidencia_aprobada` y `cerrada_a_evidencias` (misma regla que el método)."""
        aprobadas = Evidencia.objects.filter(
            actividad_id=OuterRef('pk'),
            estado=Evidencia.Estado.APROBADA,
        )
        compromiso_vigente = CompromisoAgenda.objects.filter(
            Q(actividad_id=OuterRef('pk')) | Q(actividades_derivadas=OuterRef('pk')),
        )
        return queryset.annotate(
            tiene_evidencia_aprobada=Exists(aprobadas),
            cerrada_a_evidencias=ExpressionWrapper(
                Q(Exists(aprobadas))
                & ~Q(Exists(Evidencia.objects.filter(
                    actividad_id=OuterRef('pk'),
                    estado=Evidencia.Estado.CORRECCION,
                )))
                & (
                    ~Q(Exists(compromiso_vigente))
                    | Q(Exists(aprobadas.filter(momento=Evidencia.Momento.FINAL)))
                ),
                output_field=models.BooleanField(),
            ),
        )

    def marcar_evidencias_previas_como_inicio(self):
        """Al ligar un compromiso, las fotos ya cargadas muestran el estado inicial."""
        return self.evidencias.filter(momento__isnull=True).update(
            momento=Evidencia.Momento.INICIO,
        )

    # (vigente, duplicada heredada, ¿completar la vigente si está vacía?).
    # `item` se conserva: guarda datos propios de cargas antiguas y no completa
    # al vigente porque cambiaría los indicadores.
    COLUMNAS_DUPLICADAS = (
        ('item_medicion', 'item', False),
    )

    class Meta:
        verbose_name = "Actividad"
        verbose_name_plural = "Actividades"
        ordering = ['-fecha_registro']
        # Brecha 4: búsquedas frecuentes (ficha personal, informes por delegación).
        indexes = [
            models.Index(fields=['funcionario', 'fecha_actividad'], name='act_funcionario_fecha_idx'),
            models.Index(fields=['delegacion', 'fecha_actividad'], name='act_delegacion_fecha_idx'),
        ]

    def __str__(self):
        return f"Actividad #{self.id} - {self.funcionario.username} ({self.fecha_actividad})"

    def save(self, *args, **kwargs):
        if self._state.adding and not self.codigo_registro:
            prefijo = (
                self.delegacion.codigo
                if self.delegacion_id
                else "SGR"
            )
            self.codigo_registro = f'{prefijo}{secrets.token_hex(8).upper()}'
        if self.pk and not self._state.adding:
            codigo_guardado = type(self).objects.filter(
                pk=self.pk,
            ).values_list('codigo_registro', flat=True).first()
            if codigo_guardado != self.codigo_registro:
                raise ValidationError(
                    {'codigo_registro': 'El código de actividad es inmutable.'}
                )
        if self.contacto_telefono:
            self.contacto_telefono = normalize_chilean_phone(self.contacto_telefono)
        if self._state.adding and self.catalogo_servicio_id:
            if not self.catalogo_servicio_nombre or not self.catalogo_servicio_area:
                servicio = self.catalogo_servicio
                if not self.catalogo_servicio_nombre:
                    self.catalogo_servicio_nombre = servicio.nombre
                if not self.catalogo_servicio_area:
                    self.catalogo_servicio_area = servicio.area or ''
        if self._state.adding and self.tipo_actividad_id:
            if (
                self.funcionario.area_entidad_id
                and self.tipo_actividad.area_id
                != self.funcionario.area_entidad_id
            ):
                raise ValidationError({
                    'tipo_actividad': (
                        'El tipo de actividad debe pertenecer al área del funcionario.'
                    )
                })
            self.tipo_actividad_nombre = self.tipo_actividad.nombre
            self.tipo_actividad_area = self.tipo_actividad.area.nombre
        sobrescritos = sincronizar_columnas_duplicadas(self, self.COLUMNAS_DUPLICADAS, kwargs)
        database_alias = kwargs.get('using')
        if database_alias is None and len(args) > 2:
            database_alias = args[2]
        connection = connections[
            database_alias or router.db_for_write(type(self), instance=self)
        ]
        for attempt in range(6):
            try:
                if connection.in_atomic_block:
                    with transaction.atomic(using=connection.alias):
                        super().save(*args, **kwargs)
                else:
                    super().save(*args, **kwargs)
                break
            except OperationalError as exc:
                message = str(exc).lower()
                sqlite_lock = connection.vendor == 'sqlite' and (
                    'database table is locked' in message
                    or 'database is locked' in message
                )
                if not sqlite_lock or attempt == 5:
                    raise
                time.sleep(0.02 * (2 ** attempt))
        auditar_columnas_sobrescritas(self, sobrescritos)

    def anular(self, usuario, motivo):
        motivo = (motivo or '').strip()
        if not motivo:
            raise ValidationError({'motivo_anulacion': 'Indica el motivo de la anulación.'})
        if self.anulada:
            raise ValidationError({'anulada': 'La actividad ya está anulada.'})
        self.anulada = True
        self.anulada_en = timezone.now()
        self.anulada_por = usuario
        self.motivo_anulacion = motivo
        self.save(update_fields=[
            'anulada',
            'anulada_en',
            'anulada_por',
            'motivo_anulacion',
            'actualizado_en',
        ])

    @property
    def fechaActividad(self):
        return self.fecha_actividad

    @property
    def motivos_sin_puntaje(self):
        """Nuevo Requerimientos oct. 2026: por qué la actividad no suma (vacío si suma)."""
        from sgr_app.services.reglas_matriz import motivos_sin_puntaje

        return motivos_sin_puntaje(self)

    @property
    def solicitudProblema(self):
        return self.actividad_solicitud

    def asociar_solicitante(self, solicitante_obj):
        """Asignar formalmente el vecino, institución o beneficiario."""
        if isinstance(solicitante_obj, Solicitante):
            self.solicitante = solicitante_obj
            self.contacto_nombre = str(solicitante_obj)
        else:
            self.contacto_nombre = str(solicitante_obj)
        self.save()

    asociarSolicitante = asociar_solicitante

    def generar_compromiso(self, datos_compromiso=None, **kwargs):
        """Crear un compromiso de seguimiento derivado de esta actividad."""
        datos = {}
        if isinstance(datos_compromiso, dict):
            datos.update(datos_compromiso)
        datos.update(kwargs)

        origen = datos.get('origen', self.contacto_nombre or 'Solicitante')
        territorio = datos.get('territorio', self.delegacion.nombre)
        fecha_comp = datos.get('fecha_compromiso', datos.get('fecha_comprometida', timezone.localdate()))
        area_apoyo = datos.get('area_apoyo', 'Operaciones')
        obs = datos.get('observacion', datos.get('observaciones', ''))

        deleg = self.delegacion
        if hasattr(territorio, 'pk'):
            deleg = territorio

        comp = CompromisoAgenda.objects.create(
            actividad=self,
            solicitante=str(origen),
            origen=str(origen),
            territorio=str(territorio) if not hasattr(territorio, 'nombre') else territorio.nombre,
            delegacion=deleg,
            responsable=self.funcionario,
            fecha_comprometida=fecha_comp,
            area_apoyo=area_apoyo,
            estado='PENDIENTE',
            observacion=obs,
            creado_por=self.funcionario
        )
        self.compromiso_agenda = comp
        self.save(update_fields=['compromiso_agenda'])
        return comp

    def generarCompromiso(self, origen, territorio, fecha_compromiso, area_apoyo, observacion=""):
        return self.generar_compromiso(
            origen=origen, territorio=territorio, fecha_compromiso=fecha_compromiso,
            area_apoyo=area_apoyo, observacion=observacion
        )

    def adjuntar_evidencia(self, archivo_file, descripcion=""):
        """Cargar y vincular un archivo de respaldo a la clase Evidencia."""
        es_archivo = hasattr(archivo_file, 'read')
        metadatos = (
            metadatos_archivo_evidencia(archivo_file, self.funcionario)
            if es_archivo else None
        )
        evidencia, created = Evidencia.objects.get_or_create(
            actividad=self,
            defaults={
                'archivo': archivo_file if es_archivo else None,
                'archivo_foto': archivo_file if es_archivo else None,
                'url_foto_simulada': archivo_file if isinstance(archivo_file, str) else '',
                'observacion': descripcion,
                'estado': Evidencia.Estado.PENDIENTE,
                'subido_por': self.funcionario if es_archivo else None,
                'metadatos': metadatos,
            }
        )
        if not created:
            if es_archivo:
                evidencia.archivo = archivo_file
                evidencia.archivo_foto = archivo_file
                evidencia.subido_por = self.funcionario
                evidencia.metadatos = metadatos
            elif isinstance(archivo_file, str):
                evidencia.url_foto_simulada = archivo_file
            evidencia.observacion = descripcion
            evidencia.save()
        return evidencia

    @property
    def evidencia(self):
        # RNF-002: usa las evidencias precargadas (prefetch_related) si existen,
        # para no lanzar una consulta por cada actividad de un listado.
        precargadas = getattr(self, '_prefetched_objects_cache', {}).get('evidencias')
        if precargadas is not None:
            return min(precargadas, key=lambda evidencia: evidencia.pk, default=None)
        return self.evidencias.order_by('pk').first()

    adjuntarEvidencia = adjuntar_evidencia


# =============================================================================
# 2. CLASE COMPROMISO / COMPROMISOAGENDA
# =============================================================================
class CompromisoVigenteManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(anulado=False)


class CompromisoAgenda(models.Model):
    """
    Entidad de seguimiento operativo asociada a una actividad (Clase Compromiso).
    """
    class Estado(models.TextChoices):
        # COMPLETADO y CUMPLIDO eran sinónimos de REALIZADO; la migración 0045
        # los convirtió (con auditoría). La especificación usa "realizado".
        INGRESADO = 'INGRESADO', 'Ingresado'
        PENDIENTE = 'PENDIENTE', 'Pendiente'
        EN_PROCESO = 'EN_PROCESO', 'En Proceso'
        VENCIDO = 'VENCIDO', 'Vencido'
        REPROGRAMADO = 'REPROGRAMADO', 'Reprogramado'
        REALIZADO = 'REALIZADO', 'Realizado'

    # Compromisos que aún no se empiezan a resolver ("pendientes en tubo" de la
    # matriz municipal): ingresados, pendientes o reprogramados.
    ESTADOS_PENDIENTES = ('INGRESADO', 'PENDIENTE', 'REPROGRAMADO')

    origen = models.CharField(max_length=100, default='Vecino', verbose_name="Origen del Compromiso")
    solicitante = models.CharField(max_length=150, help_text="Nombre anonimizado de vecino u organización")
    territorio = models.CharField(max_length=150, default='La Serena', verbose_name="Territorio / Sector")
    delegacion = models.ForeignKey(Delegacion, on_delete=models.PROTECT, related_name='compromisos')
    responsable = models.ForeignKey(Usuario, on_delete=models.PROTECT, related_name='compromisos_asignados')
    fecha_registro = models.DateTimeField(auto_now_add=True)
    fecha_comprometida = models.DateField(default=timezone.localdate)
    area_apoyo = models.CharField(max_length=150, default='Operaciones', verbose_name="Área / Unidad de Apoyo")
    # Brecha 6: claves foráneas a los catálogos. Los textos `territorio`,
    # `area_apoyo` y `solicitante` se conservan como histórico (el nombre que
    # tenía el catálogo al registrar), y el vínculo se resuelve al guardar.
    territorio_catalogo = models.ForeignKey(
        Territorio, on_delete=models.PROTECT, null=True, blank=True,
        related_name='compromisos', verbose_name='Territorio (catálogo)',
    )
    area_apoyo_catalogo = models.ForeignKey(
        AreaApoyo, on_delete=models.PROTECT, null=True, blank=True,
        related_name='compromisos', verbose_name='Área de apoyo (catálogo)',
    )
    solicitante_registrado = models.ForeignKey(
        Solicitante, on_delete=models.PROTECT, null=True, blank=True,
        related_name='compromisos', verbose_name='Solicitante (registro)',
    )
    descripcion = models.TextField(blank=True, default='')
    estado = models.CharField(max_length=30, choices=Estado.choices, default=Estado.PENDIENTE, verbose_name="Estado")
    observacion = models.TextField(blank=True, null=True, verbose_name="Observaciones / Avances")
    actividad = models.ForeignKey(Actividad, on_delete=models.PROTECT, null=True, blank=True, related_name='compromisos', verbose_name="Actividad Origen")
    creado_por = models.ForeignKey(Usuario, on_delete=models.SET_NULL, null=True, related_name='compromisos_creados')
    actualizado_en = models.DateTimeField(auto_now=True)
    fecha_realizacion = models.DateTimeField(null=True, blank=True)
    # Baja lógica: por normativa los compromisos no se eliminan, se anulan con motivo.
    anulado = models.BooleanField(default=False, verbose_name="Compromiso Anulado")
    anulado_en = models.DateTimeField(null=True, blank=True)
    anulado_por = models.ForeignKey(
        Usuario,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='compromisos_anulados',
    )
    motivo_anulacion = models.TextField(blank=True, default='')

    # `objects` solo entrega compromisos vigentes (tableros, alertas, indicadores);
    # `todos` incluye los anulados para historial y auditoría.
    objects = CompromisoVigenteManager()
    todos = models.Manager()

    # Brecha 5: `fecha_compromiso` y `observaciones` se eliminaron (migración 0068).
    observaciones = alias_heredado('observacion')

    @property
    def fecha_compromiso(self):
        return self.fecha_comprometida

    @fecha_compromiso.setter
    def fecha_compromiso(self, valor):
        # Misma regla que antes: el nombre heredado solo fija la fecha de un alta
        # que no indicó `fecha_comprometida` (que por defecto es hoy).
        if (
            valor
            and self._state.adding
            and self.fecha_comprometida == timezone.localdate()
        ):
            self.fecha_comprometida = valor

    class Meta:
        verbose_name = "Compromiso"
        verbose_name_plural = "Compromisos"
        ordering = ['fecha_comprometida']
        base_manager_name = 'todos'
        # Brecha 4: tablero y alertas por estado y fecha; tubo de cada responsable.
        indexes = [
            models.Index(fields=['estado', 'fecha_comprometida'], name='comp_estado_fecha_idx'),
            models.Index(fields=['responsable', 'estado'], name='comp_responsable_estado_idx'),
        ]
        # Brecha 7: el estado también se valida en la base de datos.
        constraints = [
            check_estado('compromisoagenda', [
                'INGRESADO', 'PENDIENTE', 'EN_PROCESO', 'VENCIDO', 'REPROGRAMADO', 'REALIZADO',
            ]),
        ]

    def save(self, *args, **kwargs):
        self._vincular_catalogos(kwargs)
        super().save(*args, **kwargs)
        update_fields = kwargs.get('update_fields')
        if self.actividad_id and not self.anulado and (
            update_fields is None or 'actividad' in update_fields
        ):
            # Fotos cargadas antes de ligar el compromiso = estado inicial (INICIO).
            self.actividad.marcar_evidencias_previas_como_inicio()

    # ------------------------------------------------------------------
    # Brecha 6: vínculo con Territorio, AreaApoyo y Solicitante
    # ------------------------------------------------------------------
    def _buscar_territorio(self, nombre):
        coincidencias = Territorio.objects.filter(nombre__iexact=nombre)
        propio = (
            coincidencias.filter(Q(delegacion_id=self.delegacion_id) | Q(delegacion__isnull=True))
            .order_by(F('delegacion_id').asc(nulls_last=True), 'pk')
            .first()
        )
        if propio:
            return propio
        # Algunos formularios ofrecen territorios de cualquier delegación: solo
        # se vincula si el nombre no es ambiguo.
        otros = list(coincidencias[:2])
        return otros[0] if len(otros) == 1 else None

    @staticmethod
    def _buscar_area_apoyo(nombre):
        return AreaApoyo.objects.filter(nombre__iexact=nombre).order_by('pk').first()

    def _vincular_catalogos(self, kwargs):
        """Resuelve las claves foráneas desde los textos sin reescribir el histórico.

        - Con vínculo y sin texto: el texto se completa con el nombre del catálogo.
        - Si el texto no cambió, el vínculo se conserva aunque el catálogo se haya
          renombrado después (el texto es la foto del momento del registro).
        - Si el texto cambió, el vínculo se vuelve a resolver por nombre.
        """
        update_fields = kwargs.get('update_fields')

        def toca(*campos):
            return update_fields is None or any(campo in update_fields for campo in campos)

        anterior = None
        if self.pk and not self._state.adding and toca('territorio', 'area_apoyo'):
            anterior = type(self).todos.filter(pk=self.pk).values('territorio', 'area_apoyo').first()

        modificados = set()
        pares = (
            ('territorio', 'territorio_catalogo', self._buscar_territorio),
            ('area_apoyo', 'area_apoyo_catalogo', self._buscar_area_apoyo),
        )
        for campo_texto, campo_fk, buscar in pares:
            if not toca(campo_texto, campo_fk):
                continue
            texto = (getattr(self, campo_texto) or '').strip()
            vinculado = getattr(self, campo_fk) if getattr(self, f'{campo_fk}_id') else None
            if vinculado and not texto:
                setattr(self, campo_texto, vinculado.nombre)
                modificados.add(campo_texto)
                continue
            texto_cambio = anterior is None or anterior[campo_texto] != getattr(self, campo_texto)
            if vinculado and (not texto_cambio or vinculado.nombre.lower() == texto.lower()):
                continue
            nuevo = buscar(texto) if texto else None
            if (nuevo.pk if nuevo else None) != (vinculado.pk if vinculado else None):
                setattr(self, campo_fk, nuevo)
                modificados.add(campo_fk)

        if not self.solicitante_registrado_id and self.actividad_id and toca('actividad', 'solicitante_registrado'):
            solicitante_id = (
                Actividad.objects.filter(pk=self.actividad_id).values_list('solicitante_id', flat=True).first()
            )
            if solicitante_id:
                self.solicitante_registrado_id = solicitante_id
                modificados.add('solicitante_registrado')

        if update_fields is not None and modificados:
            kwargs['update_fields'] = set(update_fields) | modificados

    def anular(self, usuario, motivo):
        motivo = (motivo or '').strip()
        if not motivo:
            raise ValidationError({'motivo_anulacion': 'Indica el motivo de la anulación.'})
        if self.anulado:
            raise ValidationError({'anulado': 'El compromiso ya está anulado.'})
        self.anulado = True
        self.anulado_en = timezone.now()
        self.anulado_por = usuario
        self.motivo_anulacion = motivo
        self.save(update_fields=[
            'anulado',
            'anulado_en',
            'anulado_por',
            'motivo_anulacion',
            'actualizado_en',
        ])

    def reactivar(self):
        """Revierte una anulación. Los datos de la anulación quedan en la auditoría."""
        if not self.anulado:
            raise ValidationError({'anulado': 'El compromiso no está anulado.'})
        self.anulado = False
        self.anulado_en = None
        self.anulado_por = None
        self.motivo_anulacion = ''
        self.save(update_fields=[
            'anulado',
            'anulado_en',
            'anulado_por',
            'motivo_anulacion',
            'actualizado_en',
        ])

    def __str__(self):
        return f"Compromiso #{self.id} - {self.territorio} ({self.estado})"

    @property
    def estado_tablero(self):
        evidencias = self.actividad.evidencias.all() if self.actividad_id else Evidencia.objects.none()
        if evidencias.exists() and not evidencias.exclude(estado=Evidencia.Estado.APROBADA).exists():
            return self.Estado.REALIZADO
        fecha_limite = self.fecha_comprometida
        if fecha_limite < timezone.localdate() and self.estado != self.Estado.REALIZADO:
            return self.Estado.VENCIDO
        if self.estado == self.Estado.REPROGRAMADO:
            return self.Estado.REPROGRAMADO
        # DEF-11: las evidencias solo adelantan a "En proceso" un compromiso recién
        # ingresado; un estado asignado a mano (p. ej. Pendiente) se respeta.
        if self.estado == self.Estado.INGRESADO and evidencias.exists():
            return self.Estado.EN_PROCESO
        return self.estado

    @property
    def realizado_fuera_de_plazo(self):
        fecha_limite = self.fecha_comprometida
        return bool(
            self.fecha_realizacion
            and fecha_limite
            and self.fecha_realizacion.date() > fecha_limite
        )

    def puede_transicionar_a(self, nuevo_estado):
        transiciones = {
            self.Estado.INGRESADO: {
                self.Estado.PENDIENTE,
                self.Estado.EN_PROCESO,
                self.Estado.REPROGRAMADO,
            },
            self.Estado.PENDIENTE: {
                self.Estado.EN_PROCESO,
                self.Estado.REPROGRAMADO,
                self.Estado.REALIZADO,
            },
            self.Estado.EN_PROCESO: {
                self.Estado.PENDIENTE,
                self.Estado.REPROGRAMADO,
                self.Estado.REALIZADO,
            },
            self.Estado.REPROGRAMADO: {
                self.Estado.PENDIENTE,
                self.Estado.EN_PROCESO,
                self.Estado.REALIZADO,
            },
            self.Estado.REALIZADO: {self.Estado.EN_PROCESO},
        }
        return nuevo_estado == self.estado or nuevo_estado in transiciones.get(
            self.estado,
            set(),
        )

    def registrar_transicion(self, nuevo_estado, autor, observacion):
        observacion = (observacion or '').strip()
        if not observacion:
            raise ValidationError({
                'observacion': 'Explica el cambio de estado en la observación.'
            })
        if not self.puede_transicionar_a(nuevo_estado):
            raise ValidationError({
                'estado': f'No se permite cambiar de {self.estado} a {nuevo_estado}.'
            })
        if nuevo_estado == self.Estado.REALIZADO:
            if not self.actividad_id:
                raise ValidationError({'estado': 'El compromiso no tiene una actividad asociada. Edítalo para asociarle una actividad y adjunta la evidencia; podrá marcarse como realizado cuando el Delegado la apruebe.'})
            evidencias = (
                self.actividad.evidencias.all()
                if self.actividad_id
                else Evidencia.objects.none()
            )
            if not evidencias.exists() or evidencias.exclude(
                estado=Evidencia.Estado.APROBADA,
            ).exists():
                raise ValidationError({
                    'estado': (
                        'Para marcar el compromiso como realizado, todas sus evidencias '
                        'deben estar aprobadas.'
                    )
                })
            if not evidencias.filter(momento=Evidencia.Momento.FINAL).exists():
                raise ValidationError({
                    'estado': (
                        'Para marcar el compromiso como realizado, sube la foto FINAL '
                        '(trabajo terminado) y espera que el delegado apruebe el inicio y el final.'
                    )
                })

        estado_anterior = self.estado
        ahora = timezone.now()
        self.estado = nuevo_estado
        self.fecha_realizacion = (
            self.fecha_realizacion or ahora
            if nuevo_estado == self.Estado.REALIZADO
            else None
        )
        self.observacion = observacion
        self.save(update_fields=[
            'estado',
            'fecha_realizacion',
            'observacion',
            'actualizado_en',
        ])
        ObservacionCompromiso.objects.create(
            compromiso=self,
            autor=autor,
            texto=observacion,
        )
        return estado_anterior

    def sincronizar_estado_evidencias(self):
        evidencias = self.actividad.evidencias.all() if self.actividad_id else Evidencia.objects.none()
        # Se cierra solo con todo aprobado e incluida la foto FINAL (trabajo terminado).
        completado = (
            evidencias.exists()
            and not evidencias.exclude(estado=Evidencia.Estado.APROBADA).exists()
            and evidencias.filter(momento=Evidencia.Momento.FINAL).exists()
        )
        estado_anterior = self.estado
        fecha_realizacion_anterior = self.fecha_realizacion
        self.estado = self.Estado.REALIZADO if completado else self.Estado.EN_PROCESO
        if completado and not self.fecha_realizacion:
            self.fecha_realizacion = (
                evidencias.order_by('-fecha_validacion')
                .values_list('fecha_validacion', flat=True)
                .first()
                or timezone.now()
            )
        elif not completado:
            self.fecha_realizacion = None
        self.save(update_fields=[
            'estado',
            'fecha_realizacion',
            'actualizado_en',
        ])
        if self.estado != estado_anterior:
            self._registrar_cambio_automatico(
                estado_anterior,
                fecha_realizacion_anterior,
                evidencias,
            )

    def _registrar_cambio_automatico(self, estado_anterior, fecha_realizacion_anterior, evidencias):
        """RF-018 / RF-036: el cambio de estado que provoca la revisión de evidencias
        queda en el historial del compromiso y en la auditoría, igual que uno manual."""
        from sgr_app.services.contexto import usuario_actual

        usuario = usuario_actual()
        etiquetas = dict(self.Estado.choices)
        codigos = list(evidencias.order_by('pk').values_list('codigo_verificador', flat=True)[:5])
        texto = (
            f'Estado actualizado automáticamente de {etiquetas.get(estado_anterior, estado_anterior)} '
            f'a {etiquetas.get(self.estado, self.estado)} por la revisión de sus evidencias'
            + (f' ({", ".join(codigos)}).' if codigos else '.')
        )
        ObservacionCompromiso.objects.create(compromiso=self, autor=usuario, texto=texto)
        RegistroAuditoria.objects.create(
            usuario=usuario,
            funcionario=usuario,
            evento='MODIFICACION',
            accion='CAMBIO_ESTADO_AUTOMATICO_COMPROMISO',
            entidad='CompromisoAgenda',
            identificador=str(self.pk),
            identificador_registro=str(self.pk),
            valor_anterior={
                'estado': estado_anterior,
                'fecha_realizacion': (
                    fecha_realizacion_anterior.isoformat() if fecha_realizacion_anterior else None
                ),
            },
            valor_nuevo={
                'estado': self.estado,
                'fecha_realizacion': self.fecha_realizacion.isoformat() if self.fecha_realizacion else None,
                'origen': 'revision_de_evidencias',
                'evidencias': codigos,
            },
        )

    @property
    def fechaCompromiso(self):
        return self.fecha_comprometida

    @fechaCompromiso.setter
    def fechaCompromiso(self, val):
        self.fecha_comprometida = val

    @property
    def areaApoyo(self):
        return self.area_apoyo

    @areaApoyo.setter
    def areaApoyo(self, val):
        self.area_apoyo = val

    @property
    def montoEjecutado(self):
        return 1.0 if self.estado == self.Estado.REALIZADO else 0.0

    def actualizar_estado(self, nuevo_estado: str, observacion_nueva=""):
        """Modificar la fase del compromiso y registrar observación."""
        self.estado = nuevo_estado
        if observacion_nueva:
            self.observacion = f"{self.observacion or ''}\n[{date.today()}]: {observacion_nueva}"
        self.save()

    actualizarEstado = actualizar_estado

    def fecha_vencida(self) -> bool:
        """Evalúa si la fecha límite ya sobrepasó hoy sin haber sido cumplido."""
        if self.estado == self.Estado.REALIZADO:
            return False
        return self.fecha_comprometida < date.today()

    fechaVencida = fecha_vencida

    def calcularDiasAtraso(self) -> int:
        if self.fecha_vencida():
            diferencia = date.today() - self.fecha_comprometida
            return diferencia.days
        return 0

    def reprogramarFecha(self, nueva_fecha: date, motivo: str):
        fecha_anterior = self.fecha_comprometida
        self.fecha_comprometida = nueva_fecha
        self.estado = self.Estado.REPROGRAMADO
        nota = f"\n[Reprogramado el {date.today()}]: Fecha anterior ({fecha_anterior}) -> Nueva fecha ({nueva_fecha}). Motivo: {motivo}"
        self.observacion = (self.observacion or "") + nota
        self.save()

    def marcarCompletado(self):
        """Método del diagrama de clases: deja el compromiso como realizado."""
        self.estado = self.Estado.REALIZADO
        self.save()


class ObservacionCompromiso(models.Model):
    compromiso = models.ForeignKey(
        CompromisoAgenda,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='historial_observaciones',
    )
    autor = models.ForeignKey(
        Usuario,
        on_delete=models.SET_NULL,
        null=True,
        related_name='observaciones_compromisos',
    )
    texto = models.TextField()
    creada_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['creada_en', 'pk']
        verbose_name = 'Observación de compromiso'
        verbose_name_plural = 'Observaciones de compromisos'

    def __str__(self):
        return f"Observación del compromiso #{self.compromiso_id or 'eliminado'}"


class ComentarioActividad(models.Model):
    actividad = models.ForeignKey(
        Actividad,
        on_delete=models.PROTECT,
        related_name='comentarios',
    )
    autor = models.ForeignKey(
        Usuario,
        on_delete=models.PROTECT,
        related_name='comentarios_actividades',
    )
    texto = models.TextField()
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['creado_en', 'pk']

    def clean(self):
        self.texto = (self.texto or '').strip()
        if not self.texto:
            raise ValidationError({'texto': 'El comentario no puede estar vacío.'})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)


# =============================================================================
# 3. CLASE EVIDENCIA
# =============================================================================
class EvidenciaVigenteManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(reemplazada_en__isnull=True)


def ruta_archivo_evidencia(instance, filename):
    """Matriz municipal: una carpeta de verificadores por delegación (y por mes)."""
    actividad = getattr(instance, 'actividad', None)
    delegacion = getattr(actividad, 'delegacion', None) if actividad else None
    carpeta = (getattr(delegacion, 'codigo', '') or 'SGR').strip().upper() or 'SGR'
    carpeta = ''.join(c for c in carpeta if c.isalnum()) or 'SGR'
    hoy = timezone.localdate()
    return f'evidencias/{carpeta}/{hoy:%Y}/{hoy:%m}/{filename}'


def ruta_respaldo_ajuste(instance, filename):
    """Respaldos formales de felicitaciones y reclamos, por delegación y mes."""
    funcionario = getattr(instance, 'funcionario', None)
    delegacion = getattr(funcionario, 'delegacion', None) if funcionario else None
    carpeta = ''.join(c for c in (getattr(delegacion, 'codigo', '') or 'SGR').upper() if c.isalnum()) or 'SGR'
    hoy = timezone.localdate()
    return f'respaldos_ajustes/{carpeta}/{hoy:%Y}/{hoy:%m}/{filename}'


def prefijo_codigo_evidencia(actividad):
    """Prefijo del código verificador: el del cargo del funcionario o el de la delegación."""
    if not actividad:
        return 'SGR'
    cargo = getattr(actividad.funcionario, 'cargo', None) if actividad.funcionario_id else None
    if cargo and cargo.prefijo_codigo:
        return cargo.prefijo_codigo
    return actividad.delegacion.codigo if actividad.delegacion_id else 'SGR'


class Evidencia(models.Model):
    """
    Entidad que almacena los medios de prueba y archivos adjuntos (Clase Evidencia).
    """
    class Estado(models.TextChoices):
        PENDIENTE = 'PENDIENTE', 'Pendiente de Validación'
        APROBADA = 'APROBADA', 'Aprobada'
        RECHAZADA = 'RECHAZADA', 'Rechazada'
        CORRECCION = 'CORRECCION', 'Requiere Corrección'

    class Momento(models.TextChoices):
        """Fotos de una actividad con compromiso: antes (INICIO) y después (FINAL) del trabajo."""
        INICIO = 'INICIO', 'Inicio'
        FINAL = 'FINAL', 'Final'

    actividad = models.ForeignKey(Actividad, on_delete=models.PROTECT, related_name='evidencias', verbose_name="Actividad Asociada")
    # Vacío en actividades sin compromiso y en evidencias anteriores a esta regla.
    momento = models.CharField(
        max_length=10,
        choices=Momento.choices,
        null=True,
        blank=True,
        verbose_name='Momento respecto del compromiso',
    )
    codigo_verificador = models.CharField(max_length=30, unique=True, editable=False, db_index=True)
    archivo = models.FileField(upload_to=ruta_archivo_evidencia, blank=True, null=True, verbose_name="Archivo Adjunto")
    # Una evidencia = una fotografía con su propio código verificador (CU de
    # registro: "adjunta hasta tres fotos… les asigna código verificador").
    # Las columnas archivo_foto_2/_3 y url_foto_simulada_2/_3 se separaron en
    # evidencias propias en la migración 0047.
    archivo_foto = models.ImageField(upload_to=ruta_archivo_evidencia, blank=True, null=True)
    url_foto_simulada = models.URLField(max_length=500, blank=True, null=True)
    metadatos = models.JSONField(blank=True, null=True, verbose_name="Metadatos (GPS, formato, peso)")
    subido_por = models.ForeignKey(
        Usuario,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='evidencias_subidas',
    )
    # Retención (RNF-017): al vencer, los archivos se deshabilitan; nunca se borran.
    archivos_deshabilitados_en = models.DateTimeField(null=True, blank=True)
    estado = models.CharField(max_length=20, choices=Estado.choices, default=Estado.PENDIENTE, verbose_name="Estado de Validación")
    observacion = models.TextField(blank=True, null=True, verbose_name="Observacion")
    observacion_rechazo = models.TextField(blank=True, null=True)
    hash_sha256 = models.CharField(max_length=64, blank=True, null=True)
    verificador = models.ForeignKey(Usuario, on_delete=models.SET_NULL, null=True, blank=True, related_name='evidencias_validadas')
    fecha_validacion = models.DateTimeField(null=True, blank=True)
    fecha_subida = models.DateTimeField(auto_now_add=True)
    # Reemplazo: por normativa la foto anterior no se borra; queda en el historial
    # (`todas`) y deja de contar en la revisión y el avance (`objects`).
    reemplazada_en = models.DateTimeField(null=True, blank=True)
    reemplazada_por = models.ForeignKey(
        Usuario,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='evidencias_reemplazadas',
    )

    objects = EvidenciaVigenteManager()
    todas = models.Manager()

    class Meta:
        base_manager_name = 'todas'
        verbose_name = "Evidencia"
        verbose_name_plural = "Evidencias"
        # Brecha 4: bandeja de validación (pendientes por fecha de carga).
        indexes = [
            models.Index(fields=['estado', 'fecha_subida'], name='evid_estado_fecha_idx'),
        ]
        constraints = [
            check_estado('evidencia', ['PENDIENTE', 'APROBADA', 'RECHAZADA', 'CORRECCION']),
        ]

    @property
    def get_foto_url(self):
        if self.archivos_deshabilitados_en:
            return '/static/img/evidencia_terreno_placeholder.svg'
        # Primero la columna vigente; `archivo` solo existe en cargas antiguas.
        for foto in (self.archivo_foto, self.archivo):
            if foto:
                try:
                    return foto.url
                except Exception:
                    pass
        if self.url_foto_simulada:
            return self.url_foto_simulada
        return '/static/img/evidencia_terreno_placeholder.svg'

    CAMPOS_ARCHIVO = ('archivo_foto',)

    @property
    def es_documento(self):
        """RF-012: evidencia en PDF (acta, informe) en vez de fotografía."""
        if self.archivo_foto or not self.archivo:
            return False
        formato = next((m.get('formato') for m in self._metadatos_archivos() if m.get('formato')), '')
        return formato == 'PDF' or (self.archivo.name or '').lower().endswith('.pdf')

    def _archivos_vigentes(self):
        """Archivo principal de la evidencia: la foto o, si es un documento, el PDF."""
        if self.archivo_foto:
            return [self.archivo_foto]
        if self.es_documento:
            return [self.archivo]
        return []

    def reemplazar(self, usuario):
        """Retira la evidencia de la revisión sin borrarla (queda en el historial)."""
        self.reemplazada_en = timezone.now()
        self.reemplazada_por = usuario
        self.save(update_fields=['reemplazada_en', 'reemplazada_por'])

    MENSAJE_AUTOVALIDACION = (
        'No puedes validar evidencias de tus propias actividades ni las que subiste tú: '
        'debe revisarlas otra persona (segregación de funciones, RN-009).'
    )

    MENSAJE_SIN_COMPROMISO = (
        'Esta actividad no tiene un compromiso asociado: asócialo para poder validar su evidencia.'
    )

    @classmethod
    def momento_sugerido(cls, actividad):
        """Sin compromiso no hay momento; con compromiso, la primera foto es INICIO y las siguientes FINAL."""
        if not actividad or not actividad.compromiso_vinculado:
            return None
        tiene_inicio = cls.objects.filter(
            actividad=actividad,
            momento=cls.Momento.INICIO,
        ).exclude(estado=cls.Estado.RECHAZADA).exists()
        return cls.Momento.FINAL if tiene_inicio else cls.Momento.INICIO

    def motivo_bloqueo_validacion(self):
        """Por qué no se puede validar todavía (None = se puede).

        Solo se validan actividades con compromiso. El inicio se valida apenas se
        sube; la foto final vuelve a la bandeja cuando se carga y cierra el compromiso.
        """
        if not self.actividad.compromiso_vinculado:
            return self.MENSAJE_SIN_COMPROMISO
        return None

    MENSAJE_NADA_QUE_REABRIR = 'No hay fotos aprobadas o rechazadas que reabrir.'

    def evidencias_a_reabrir(self, alcance=None):
        """Fotos cuya decisión se deshace al reabrir la validación.

        En un caso con compromiso se reabre el momento elegido (INICIO, FINAL o
        AMBOS; por defecto el de esta foto): sus aprobadas o, si no tiene, sus
        rechazadas. Una evidencia suelta se reabre sola.
        """
        resueltas = (self.Estado.APROBADA, self.Estado.RECHAZADA)
        if not self.momento:
            return [self] if self.estado in resueltas else []
        if alcance == 'AMBOS':
            momentos = (self.Momento.INICIO, self.Momento.FINAL)
        else:
            momentos = (alcance or self.momento,)
        evidencias = []
        for momento in momentos:
            fotos = list(
                self.actividad.evidencias.filter(momento=momento, estado__in=resueltas).order_by('pk')
            )
            aprobadas = [foto for foto in fotos if foto.estado == self.Estado.APROBADA]
            evidencias.extend(aprobadas or fotos)
        return evidencias

    def motivo_bloqueo_reapertura(self):
        """Por qué no se puede reabrir la validación (None = se puede)."""
        actividad = self.actividad
        if actividad.anulada:
            return 'La actividad está anulada: su validación no se puede reabrir.'
        item = actividad.item or actividad.item_medicion
        if item and item.periodo_id and item.periodo.cerrado:
            return (
                f'El período {item.periodo} está cerrado: su avance ya se calculó '
                'y la validación no se puede reabrir.'
            )
        return None

    def evidencias_del_par(self):
        """Otras fotos pendientes del mismo caso: se deciden junto con esta
        (todo el inicio, todo el final, o ambos si llegaron a la vez)."""
        return self.actividad.evidencias.filter(
            momento__in=(self.Momento.INICIO, self.Momento.FINAL),
            estado__in=(self.Estado.PENDIENTE, self.Estado.CORRECCION),
        ).exclude(pk=self.pk)

    def es_autovalidacion(self, usuario):
        """RNF-005: nadie valida evidencias de su propia actividad o que subió él mismo."""
        return bool(usuario and usuario.pk) and (
            self.actividad.funcionario_id == usuario.pk or self.subido_por_id == usuario.pk
        )

    def _metadatos_archivos(self):
        """Lista de metadatos por archivo (admite ambos formatos guardados)."""
        metadatos = self.metadatos or {}
        if isinstance(metadatos, dict) and isinstance(metadatos.get('archivos'), list):
            return [m for m in metadatos['archivos'] if isinstance(m, dict)]
        if isinstance(metadatos, dict) and metadatos.get('sha256'):
            return [metadatos]
        return []

    def _hash_registrado(self):
        for metadato in self._metadatos_archivos():
            if metadato.get('sha256'):
                return metadato['sha256']
        return None

    def calcular_sha256(self) -> str:
        """RN-010: SHA-256 del contenido real de la fotografía principal."""
        from sgr_app.services.evidencias import sha256_archivo

        for archivo in self._archivos_vigentes():
            with archivo.open('rb') as contenido:
                return sha256_archivo(contenido)
        return None

    def verificar_integridad(self):
        """
        Compara el SHA-256 actual de cada archivo con el registrado al subirlo.

        Devuelve True si coinciden, False si alguno fue alterado y None si la
        evidencia no tiene hashes registrados (cargas anteriores a este control).
        """
        from sgr_app.services.evidencias import sha256_archivo

        esperados = [m.get('sha256') for m in self._metadatos_archivos() if m.get('sha256')]
        if not esperados:
            return None
        actuales = []
        for archivo in self._archivos_vigentes():
            with archivo.open('rb') as contenido:
                actuales.append(sha256_archivo(contenido))
        return sorted(actuales) == sorted(esperados)

    calcularSha256 = calcular_sha256

    def generar_codigo_verificador(self) -> str:
        """RN-010: Genera código único institucional EVI-AAAA-MM-XXXX."""
        import uuid
        code = f"EVI-2026-{uuid.uuid4().hex[:6].upper()}"
        self.codigo_verificador = code
        return code

    generarCodigoVerificador = generar_codigo_verificador

    # Brecha 5: `fecha_evidencia` se eliminó (migración 0068); era el día local de
    # `fecha_subida`.
    @property
    def fecha_evidencia(self):
        return timezone.localdate(self.fecha_subida) if self.fecha_subida else timezone.localdate()

    fechaEvidencia = fecha_evidencia

    @property
    def estadoValidacion(self):
        return "VALIDADA" if self.estado else ("RECHAZADA" if self.observacion else "EN_REVISION")

    def cargar_archivo(self, archivo_subido, metadatos_dict=None, subido_por=None):
        if hasattr(archivo_subido, 'read'):
            metadatos_dict = metadatos_archivo_evidencia(
                archivo_subido,
                subido_por or self.actividad.funcionario,
            )
            self.subido_por = subido_por or self.actividad.funcionario
        # `archivo_foto` es la columna vigente; `archivo` solo conserva cargas antiguas.
        if hasattr(archivo_subido, 'read'):
            self.archivo_foto = archivo_subido
        elif isinstance(archivo_subido, str):
            self.url_foto_simulada = archivo_subido
        if metadatos_dict:
            self.metadatos = metadatos_dict
        self.save()

    cargarArchivo = cargar_archivo

    def solicitar_validacion(self):
        self.estado = self.Estado.PENDIENTE
        self.observacion_rechazo = None
        self.save()

    solicitarValidacion = solicitar_validacion

    def validar_evidencia(self, aprobada: bool = True, motivo_rechazo=""):
        self.estado = self.Estado.APROBADA if aprobada else self.Estado.RECHAZADA
        if not aprobada:
            self.observacion_rechazo = motivo_rechazo
            self.observacion = motivo_rechazo
        else:
            self.observacion_rechazo = None
        self.fecha_validacion = timezone.now()
        self.save()

    def validarEvidencia(self, observacion: str = ""):
        self.validar_evidencia(aprobada=True, motivo_rechazo=observacion)

    def rechazarEvidencia(self, observacion: str):
        self.validar_evidencia(aprobada=False, motivo_rechazo=observacion)

    def save(self, *args, **kwargs):
        if isinstance(self.estado, bool):
            self.estado = self.Estado.APROBADA if self.estado else (self.Estado.RECHAZADA if self.observacion else self.Estado.PENDIENTE)

        if self._state.adding and not self.momento and self.actividad_id:
            self.momento = self.momento_sugerido(self.actividad)

        # El hash proviene del contenido saneado del archivo al subirlo.
        hash_registrado = self._hash_registrado()
        if hash_registrado:
            self.hash_sha256 = hash_registrado
            if kwargs.get('update_fields') is not None:
                kwargs['update_fields'] = set(kwargs['update_fields']) | {'hash_sha256'}

        if not self.codigo_verificador:
            prefijo = prefijo_codigo_evidencia(self.actividad if self.actividad_id else None)
            codigos_intentados = set()
            for _ in range(5):
                codigo = generar_codigo_evidencia(prefijo)
                if codigo in codigos_intentados:
                    continue
                codigos_intentados.add(codigo)
                self.codigo_verificador = codigo
                try:
                    with transaction.atomic():
                        super().save(*args, **kwargs)
                    break
                except IntegrityError:
                    if not type(self)._base_manager.filter(
                        codigo_verificador=codigo,
                    ).exists():
                        raise
            else:
                raise ValidationError(
                    'No fue posible asignar un código único a la evidencia después de varios intentos.'
                )
        else:
            if self.pk and not self._state.adding:
                codigo_guardado = type(self)._base_manager.filter(
                    pk=self.pk,
                ).values_list('codigo_verificador', flat=True).first()
                if codigo_guardado != self.codigo_verificador:
                    raise ValidationError(
                        {'codigo_verificador': 'El código verificador es inmutable.'}
                    )
            super().save(*args, **kwargs)
        # Cualquiera de los dos vínculos (derivado o de origen) mantiene el estado al día.
        compromiso = self.actividad.compromiso_vinculado if self.actividad_id else None
        if compromiso:
            compromiso.sincronizar_estado_evidencias()

    def __str__(self):
        estado_str = "Aprobada" if self.estado else "Pendiente/Rechazada"
        return f"Evidencia #{self.id} - Actividad #{self.actividad.id} ({estado_str})"


# =============================================================================
# 12. CLASE META / METAMODEL
# =============================================================================
class MetaModel(models.Model):
    """
    Entidad de Meta en el modelo de dominio UML (Clase Meta).

    CONGELADA (histórico): según la especificación (CU-10), "la meta se guarda
    por ítem, cargo y período (campo meta_cuantitativa del ítem)". La aplicación
    ya no crea ni recalcula metas ni indicadores; la tabla y sus registros se
    conservan (normativa: nada se elimina) y los métodos del diagrama de clases
    siguen disponibles para consulta.
    """
    TIPO_CHOICES = [
        ('CUANTITATIVO', 'Cuantitativo'),
        ('PORCENTUAL', 'Porcentual'),
    ]

    nombre = models.CharField(max_length=150, verbose_name='Nombre de la Meta')
    tipo_meta = models.CharField(max_length=20, choices=TIPO_CHOICES, default='CUANTITATIVO')
    valor_meta = models.FloatField(default=1.0, verbose_name='Valor Objetivo / Meta')
    unidad = models.CharField(max_length=50, default='Atenciones', verbose_name='Unidad de Medida')
    ponderador = models.FloatField(default=25.0, verbose_name='Ponderación (%)')
    vigencia = models.BooleanField(default=True, verbose_name='Vigencia')
    periodo = models.ForeignKey(PeriodoMedicion, on_delete=models.PROTECT, related_name='metas', verbose_name='Período')
    item = models.ForeignKey(ItemMedicion, on_delete=models.PROTECT, related_name='metas_rel', null=True, blank=True)
    funcionario = models.ForeignKey(Usuario, on_delete=models.PROTECT, related_name='metas', null=True, blank=True)
    delegacion = models.ForeignKey(Delegacion, on_delete=models.PROTECT, related_name='metas', null=True, blank=True)
    trimestre = models.PositiveSmallIntegerField(default=3)
    anio = models.PositiveIntegerField(default=2026)

    class Meta:
        verbose_name = 'Meta'
        verbose_name_plural = 'Metas'

    def __str__(self):
        return f"{self.nombre} ({self.periodo})"

    @property
    def valorMeta(self):
        return self.valor_meta

    @valorMeta.setter
    def valorMeta(self, val):
        self.valor_meta = val

    @property
    def tipoMeta(self):
        return self.tipo_meta

    @property
    def meta_esperada_al_dia(self) -> float:
        """RF-026 / RN-007: Calcula el objetivo esperado según días transcurridos."""
        porcentaje_esperado = self.periodo.calcular_meta_esperada_al_dia()
        return round((self.valor_meta * porcentaje_esperado) / 100.0, 2)

    metaEsperadaAlDia = meta_esperada_al_dia

    @property
    def cumplimiento_ponderado(self) -> float:
        """RN-005: Multiplica el % de cumplimiento por el ponderador de la meta."""
        porcentaje_cumplimiento = self.calcular_meta()
        factor = self.ponderador / 100.0 if self.ponderador > 1.0 else self.ponderador
        return round(porcentaje_cumplimiento * factor, 2)

    cumplimientoPonderado = cumplimiento_ponderado

    def calcular_meta(self) -> float:
        """Calcula el acumulado de avances a través de los indicadores asociados o actividades."""
        if self.valor_meta <= 0:
            return 0.0
        if hasattr(self, 'indicadores') and self.indicadores.exists():
            total_avanzado = sum(ind.avance for ind in self.indicadores.all())
        elif self.item_id and self.item.medir_compromisos:
            total_avanzado = self.item.calcular_avance(
                self.funcionario,
                self.delegacion,
            )
        else:
            actividades = Actividad.objects.filter(
                anulada=False,
                fecha_actividad__gte=self.periodo.fecha_inicio,
                fecha_actividad__lte=self.periodo.fecha_termino,
                evidencias__estado=Evidencia.Estado.APROBADA,
            )
            if self.item_id:
                actividades = actividades.filter(item_medicion_id=self.item_id)
            if self.funcionario_id:
                actividades = actividades.filter(funcionario_id=self.funcionario_id)
            if self.delegacion_id:
                actividades = actividades.filter(delegacion_id=self.delegacion_id)
            total_avanzado = actividades.distinct().count()
        return round((total_avanzado / self.valor_meta) * 100.0, 2)

    calcularMeta = calcular_meta

    def validar_ponderacion(self) -> bool:
        """RN-001: Valida que las metas del período no excedan el 100%."""
        metas_periodo = MetaModel.objects.filter(periodo=self.periodo, vigencia=True)
        if self.pk:
            metas_periodo = metas_periodo.exclude(pk=self.pk)
        suma_ponderadores = sum(m.ponderador for m in metas_periodo) + self.ponderador
        return suma_ponderadores <= 100.0

    validarPonderacion = validar_ponderacion

    def obtenerEstadoSemaforo(self) -> str:
        avance = self.calcular_meta()
        esperado = self.periodo.calcular_meta_esperada_al_dia()
        if esperado <= 0 or avance >= esperado * self.periodo.umbral_semaforo_verde / 100:
            return 'VERDE'
        if avance >= esperado * self.periodo.umbral_semaforo_ambar / 100:
            return 'AMARILLO'
        return 'ROJO'

    def calcularDesvio(self) -> float:
        if hasattr(self, 'indicadores') and self.indicadores.exists():
            total_avanzado = sum(ind.avance for ind in self.indicadores.all())
        else:
            total_avanzado = 0.0
        return round(total_avanzado - self.meta_esperada_al_dia, 2)

    def clean(self):
        if self.periodo_id and self.periodo.cerrado:
            raise ValidationError(
                'No se pueden crear ni modificar metas de un período cerrado.'
            )
        if self.valor_meta is not None and self.valor_meta <= 0:
            raise ValidationError("RN-002: El valor objetivo de la meta debe ser mayor que cero.")
        if self.ponderador is not None and self.ponderador <= 0:
            raise ValidationError("RN-001: El ponderador debe ser mayor que cero.")
        if (
            self.vigencia
            and self.periodo_id
            and self.ponderador is not None
            and not self.validar_ponderacion()
        ):
            raise ValidationError({
                'ponderador': 'La suma de las ponderaciones vigentes del período no puede superar 100%.',
            })

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)


Meta = MetaModel


# =============================================================================
# 14. CLASE INDICADOR
# =============================================================================
class Indicador(models.Model):
    """
    Entidad Indicador del modelo de dominio UML (Clase Indicador).
    """
    avance = models.FloatField(default=0.0, verbose_name='Avance Registrado')
    cumplimiento = models.FloatField(default=0.0, verbose_name='Porcentaje de Cumplimiento (%)')
    ponderacion = models.FloatField(default=0.0, verbose_name='Ponderación (%)')
    semaforo = models.CharField(max_length=20, default='ROJO', verbose_name='Estado Semáforo')
    fecha_calculo = models.DateField(default=timezone.now, verbose_name='Fecha de Cálculo')
    meta = models.ForeignKey(MetaModel, on_delete=models.PROTECT, null=True, blank=True, related_name='indicadores', verbose_name='Meta')
    periodo = models.ForeignKey(PeriodoMedicion, on_delete=models.PROTECT, null=True, blank=True)

    class Meta:
        verbose_name = 'Indicador'
        verbose_name_plural = 'Indicadores'

    def __str__(self):
        return f"Indicador {self.id} - Ponderación: {self.ponderacion}% - Semáforo: {self.semaforo}"

    @property
    def fechaCalculo(self):
        return self.fecha_calculo

    def calcular_semaforo(self) -> str:
        """RN-008: Evalúa el cumplimiento respecto al esperado y asigna el color."""
        periodo = self.meta.periodo if self.meta else self.periodo
        if not periodo:
            self.semaforo = 'ROJO'
            return self.semaforo
        esperado = periodo.calcular_meta_esperada_al_dia()
        if esperado == 0:
            self.semaforo = 'VERDE'
            return self.semaforo
        porcentaje_relativo = (self.cumplimiento / esperado) * 100.0
        if porcentaje_relativo >= periodo.umbral_semaforo_verde:
            self.semaforo = 'VERDE'
        elif porcentaje_relativo >= periodo.umbral_semaforo_ambar:
            self.semaforo = 'AMBAR'
        else:
            self.semaforo = 'ROJO'
        return self.semaforo

    def calcularSemaforo(self) -> str:
        res = self.calcular_semaforo()
        return "AMARILLO" if res == "AMBAR" else res

    def actualizarAvance(self, nuevoAvance: float) -> bool:
        self.avance = nuevoAvance
        if self.meta and self.meta.valor_meta > 0:
            porcentaje = (self.avance / self.meta.valor_meta) * 100.0
            self.cumplimiento = round(porcentaje, 2)
        else:
            self.cumplimiento = 0.0
        self.calcular_semaforo()
        self.fecha_calculo = timezone.now().date()
        self.save(update_fields=['avance', 'cumplimiento', 'semaforo', 'fecha_calculo'])
        return True

    def clean(self):
        if self.ponderacion is not None and self.ponderacion < 0:
            raise ValidationError("La ponderación del indicador no puede ser negativa.")
        periodo = self.meta.periodo if self.meta_id else self.periodo
        if periodo and periodo.cerrado:
            raise ValidationError("RN-013: No se pueden alterar indicadores asociados a un período cerrado.")

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)


# =============================================================================
# 15. CLASE AJUSTE INCENTIVO
# =============================================================================
class ConceptoAjuste(models.Model):
    class Naturaleza(models.TextChoices):
        POSITIVO = 'POSITIVO', 'Positivo'
        NEGATIVO = 'NEGATIVO', 'Negativo'

    nombre = models.CharField(max_length=100, unique=True)
    naturaleza = models.CharField(max_length=10, choices=Naturaleza.choices)
    # RN-011: valores parametrizables (la matriz usa felicitaciones de +10 %,
    # máximo 3, y reclamos de -20 % o -30 %); nada queda fijo en el código.
    valor_por_defecto = models.FloatField(
        null=True,
        blank=True,
        verbose_name='Valor sugerido (%)',
        help_text='Porcentaje que se propone al registrar el ajuste; se puede cambiar en cada registro.',
    )
    maximo_por_periodo = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        verbose_name='Máximo por funcionario y período',
        help_text='Vacío = sin límite. Ej.: felicitaciones, máximo 3 por trimestre.',
    )
    # Nuevo Requerimientos oct. 2026 (felicitaciones): respaldo formal, recibidas por
    # el delegado o en la delegación, e informadas por el delegado.
    requiere_respaldo = models.BooleanField(
        default=False,
        verbose_name='Exige respaldo formal',
        help_text='Pide adjuntar el respaldo (carta, correo, acta) e indicar que se recibió '
                  'por el delegado o en la delegación.',
    )
    informa_delegado = models.BooleanField(
        default=False,
        verbose_name='Lo informa el delegado',
        help_text='Solo el delegado de la delegación del funcionario (o el Administrador) lo registra.',
    )
    activo = models.BooleanField(default=True)

    class Meta:
        ordering = ['nombre']
        verbose_name = 'Concepto de ajuste'
        verbose_name_plural = 'Conceptos de ajuste'

    def __str__(self):
        return self.nombre


class AjusteIncentivo(models.Model):
    """
    Entidad AjusteIncentivo del modelo de dominio UML (Clase AjusteIncentivo).
    """
    TIPO_CHOICES = [
        ('INCENTIVO', 'Incentivo / Felicitación'),
        ('PENALIZACION', 'Penalización / Reclamo'),
        ('BONIFICACION', 'Bonificación'),
        ('DESCUENTO', 'Descuento'),
    ]

    tipo = models.CharField(max_length=100, blank=True, default='', verbose_name='Tipo de Ajuste')
    concepto = models.ForeignKey(
        ConceptoAjuste,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='ajustes',
    )
    motivo = models.TextField(verbose_name='Motivo del Ajuste')
    valor_porcentaje = models.FloatField(default=0.0, verbose_name='Porcentaje de Ajuste (%)')
    fecha_registro = models.DateTimeField(default=timezone.now, verbose_name='Fecha de Registro')
    funcionario = models.ForeignKey(Usuario, on_delete=models.PROTECT, related_name='ajustes', verbose_name='Funcionario Evaluado')
    registrado_por = models.ForeignKey(
        Usuario,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='ajustes_registrados',
        verbose_name='Responsable del Registro',
    )
    periodo = models.ForeignKey(PeriodoMedicion, on_delete=models.PROTECT, null=True, blank=True, related_name='ajustes', verbose_name='Período Evaluativo')

    # Brecha 7: lista cerrada. Los estados heredados APLICADO, INCENTIVO y
    # PENALIZACION significaban "aprobado"; la migración 0065 los convirtió.
    class Estado(models.TextChoices):
        PENDIENTE = 'PENDIENTE', 'Pendiente'
        APROBADO = 'APROBADO', 'Aprobado'
        RECHAZADO = 'RECHAZADO', 'Rechazado'

    estado = models.CharField(max_length=20, choices=Estado.choices, default=Estado.PENDIENTE)
    aprobado_por = models.ForeignKey(Usuario, on_delete=models.SET_NULL, null=True, blank=True, related_name='ajustes_aprobados')
    fecha_aprobacion = models.DateTimeField(null=True, blank=True)
    # Observación de quien aprueba o rechaza (CU-20). Antes se pegaba al final
    # del motivo; ahora el motivo original queda intacto (migración 0049).
    observacion_decision = models.TextField(blank=True, default='', verbose_name='Observación de la decisión')

    # Nuevo Requerimientos oct. 2026: una felicitación vale solo si el usuario la
    # entrega al delegado o en la delegación, con respaldo formal. La que llega
    # al funcionario por mensaje no es válida.
    class CanalRecepcion(models.TextChoices):
        DELEGADO = 'DELEGADO', 'Recibida directamente por el delegado'
        DELEGACION = 'DELEGACION', 'Ingresada formalmente en la delegación (carta, libro, oficina de partes)'

    canal_recepcion = models.CharField(
        max_length=12,
        choices=CanalRecepcion.choices,
        blank=True,
        default='',
        verbose_name='Cómo se recibió',
    )
    respaldo = models.FileField(
        upload_to=ruta_respaldo_ajuste,
        blank=True,
        null=True,
        verbose_name='Respaldo formal',
    )

    class Meta:
        verbose_name = 'Ajuste de Incentivo / Penalización'
        verbose_name_plural = 'Ajustes de Incentivos / Penalizaciones'
        constraints = [
            check_estado('ajusteincentivo', ['PENDIENTE', 'APROBADO', 'RECHAZADO']),
        ]

    def __str__(self):
        return f"{self.tipo} ({self.valor_porcentaje}%) - Funcionario: {self.funcionario}"

    def get_tipo_display(self):
        if self.concepto_id:
            return self.concepto.nombre
        return dict(self.TIPO_CHOICES).get(self.tipo, self.tipo)

    @property
    def es_negativo(self):
        if self.concepto_id:
            return self.concepto.naturaleza == ConceptoAjuste.Naturaleza.NEGATIVO
        return self.tipo in {'PENALIZACION', 'DESCUENTO'}

    def _validar_reglas_concepto(self):
        """Reglas de felicitaciones del Nuevo Requerimientos (octubre 2026)."""
        concepto = self.concepto
        errores = {}
        if concepto.requiere_respaldo:
            if not self.respaldo:
                errores['respaldo'] = (
                    f'«{concepto.nombre}» exige adjuntar el respaldo formal '
                    '(carta, correo o acta recibida en la delegación).'
                )
            if self.canal_recepcion not in self.CanalRecepcion.values:
                errores['canal_recepcion'] = (
                    'Indica cómo se recibió: solo valen las entregadas al delegado o '
                    'ingresadas en la delegación (no las enviadas al funcionario por mensaje).'
                )
        if concepto.informa_delegado:
            registra = self.registrado_por if self.registrado_por_id else None
            funcionario = self.funcionario if self.funcionario_id else None
            es_admin = bool(registra and (registra.is_superuser or registra.es_admin()))
            es_su_delegado = bool(
                registra
                and funcionario
                and registra.es_delegado
                and registra.delegacion_id
                and registra.delegacion_id == funcionario.delegacion_id
            )
            if not (es_admin or es_su_delegado):
                errores['concepto'] = (
                    f'«{concepto.nombre}» la informa el delegado de la delegación del funcionario.'
                )
        if errores:
            raise ValidationError(errores)

    # Nombres del diagrama de clases (UML); las columnas usan snake_case.
    @property
    def aprobadoPor(self):
        return self.aprobado_por

    @aprobadoPor.setter
    def aprobadoPor(self, val):
        self.aprobado_por = val

    @property
    def fechaAprobacion(self):
        return self.fecha_aprobacion

    @fechaAprobacion.setter
    def fechaAprobacion(self, val):
        self.fecha_aprobacion = val

    @property
    def valorPorcentaje(self):
        return self.valor_porcentaje

    @valorPorcentaje.setter
    def valorPorcentaje(self, val):
        self.valor_porcentaje = val

    @property
    def fechaRegistro(self):
        return self.fecha_registro

    def aplicar_ajuste(self, cumplimiento_base: float = None) -> float:
        """RN-011 / RF-025: Calcula e impacta la variación porcentual."""
        impacto = abs(self.valor_porcentaje)
        if self.es_negativo:
            impacto = -impacto
        if cumplimiento_base is not None:
            if self.estado != self.Estado.APROBADO:
                return round(cumplimiento_base, 2)
            resultado = max(0.0, cumplimiento_base + impacto)
            if self.periodo and hasattr(self.periodo, 'tope_cumplimiento'):
                resultado = min(resultado, self.periodo.tope_cumplimiento)
            return round(resultado, 2)
        return impacto

    aplicarAjuste = aplicar_ajuste

    def aprobarAjuste(self, funcionarioAprobador, observacion: str = '') -> bool:
        if self.estado != "PENDIENTE":
            return False
        if self.periodo and self.periodo.cerrado:
            raise ValidationError("No se pueden aprobar ajustes de un período cerrado.")
        if not funcionarioAprobador.puede_aprobar_ajustes():
            raise PermissionError("El funcionario no cuenta con el rol o los permisos requeridos.")
        if self.funcionario_id == funcionarioAprobador.id:
            raise ValueError("Un funcionario no puede auto-aprobar su propio ajuste de incentivo.")
        if self.registrado_por_id and self.registrado_por_id == funcionarioAprobador.id:
            # CU-20: segregación de funciones (maker-checker).
            raise ValueError("Quien registró el ajuste no puede aprobarlo; debe decidirlo otra persona.")
        self.estado = "APROBADO"
        self.aprobado_por = funcionarioAprobador
        self.fecha_aprobacion = timezone.now()
        self.observacion_decision = (observacion or '').strip()
        self.save(update_fields=['estado', 'aprobado_por', 'fecha_aprobacion', 'observacion_decision'])
        return True

    def rechazarAjuste(self, funcionarioAprobador, motivoRechazo: str = None) -> bool:
        if self.estado != "PENDIENTE":
            return False
        if self.periodo and self.periodo.cerrado:
            raise ValidationError("No se pueden rechazar ajustes de un período cerrado.")
        if not funcionarioAprobador.puede_aprobar_ajustes():
            raise PermissionError("El funcionario no cuenta con los permisos requeridos para rechazar ajustes.")
        if self.funcionario_id == funcionarioAprobador.id:
            raise ValueError("Un funcionario no puede rechazar o evaluar su propio ajuste de incentivo.")
        if self.registrado_por_id and self.registrado_por_id == funcionarioAprobador.id:
            # CU-20: segregación de funciones (maker-checker).
            raise ValueError("Quien registró el ajuste no puede rechazarlo; debe decidirlo otra persona.")
        self.estado = "RECHAZADO"
        self.aprobado_por = funcionarioAprobador
        self.fecha_aprobacion = timezone.now()
        self.observacion_decision = (motivoRechazo or '').strip()
        self.save(update_fields=['estado', 'aprobado_por', 'fecha_aprobacion', 'observacion_decision'])
        return True

    def clean(self):
        if self.periodo and self.periodo.cerrado:
            raise ValidationError("RN-013: No se pueden registrar o modificar ajustes dentro de un período cerrado.")
        if self.valor_porcentaje is not None and self.valor_porcentaje <= 0:
            raise ValidationError("El valor del porcentaje de ajuste debe ser un valor mayor a cero.")
        if not (self.motivo or '').strip():
            raise ValidationError({'motivo': 'El motivo del ajuste es obligatorio.'})
        if self.concepto_id:
            self.tipo = self.concepto.nombre
        elif self.tipo:
            concepto = ConceptoAjuste.objects.filter(
                nombre__iexact=self.get_tipo_display(),
                activo=True,
            ).first()
            if concepto:
                self.concepto = concepto
        if self.concepto_id and self._state.adding:
            self._validar_reglas_concepto()
        maximo = self.concepto.maximo_por_periodo if self.concepto_id else None
        if maximo and self.funcionario_id and self.periodo_id:
            registrados = AjusteIncentivo.objects.filter(
                funcionario_id=self.funcionario_id,
                periodo_id=self.periodo_id,
                concepto_id=self.concepto_id,
            ).exclude(estado='RECHAZADO')
            if self.pk:
                registrados = registrados.exclude(pk=self.pk)
            if registrados.count() >= maximo:
                raise ValidationError({
                    'concepto': (
                        f'Este funcionario ya tiene {maximo} ajuste(s) de «{self.concepto.nombre}» '
                        'en el período, que es el máximo permitido.'
                    ),
                })


# =============================================================================
# AUSENCIAS (Nuevo Requerimientos oct. 2026)
# =============================================================================
class AusenciaFuncionario(models.Model):
    """
    Días libres, vacaciones, días administrativos y licencias.

    Los ingresa el delegado en la pestaña del semáforo para ajustar las metas:
    los días de ausencia se descuentan de los días del período del funcionario.
    No se borran: se anulan con motivo.
    """

    class Tipo(models.TextChoices):
        DIA_LIBRE = 'DIA_LIBRE', 'Día libre'
        VACACIONES = 'VACACIONES', 'Vacaciones'
        ADMINISTRATIVO = 'ADMINISTRATIVO', 'Día administrativo'
        LICENCIA = 'LICENCIA', 'Licencia médica'
        # Matriz Excel (hoja SEMÁFORO): también descuenta emergencias y compensatorios.
        EMERGENCIA = 'EMERGENCIA', 'Emergencia'
        COMPENSATORIO = 'COMPENSATORIO', 'Día compensatorio'

    funcionario = models.ForeignKey(
        Usuario, on_delete=models.PROTECT, related_name='ausencias', verbose_name='Funcionario',
    )
    tipo = models.CharField(max_length=20, choices=Tipo.choices, verbose_name='Tipo de ausencia')
    fecha_inicio = models.DateField(verbose_name='Desde')
    fecha_termino = models.DateField(verbose_name='Hasta')
    observacion = models.CharField(max_length=255, blank=True, default='', verbose_name='Observación')
    registrado_por = models.ForeignKey(
        Usuario, on_delete=models.PROTECT, related_name='ausencias_registradas',
    )
    registrado_en = models.DateTimeField(auto_now_add=True)
    anulada = models.BooleanField(default=False)
    anulada_por = models.ForeignKey(
        Usuario, on_delete=models.SET_NULL, null=True, blank=True, related_name='ausencias_anuladas',
    )
    anulada_en = models.DateTimeField(null=True, blank=True)
    motivo_anulacion = models.TextField(blank=True, default='')

    class Meta:
        verbose_name = 'Ausencia de funcionario'
        verbose_name_plural = 'Ausencias de funcionarios'
        ordering = ['-fecha_inicio', '-pk']

    def __str__(self):
        return f'{self.get_tipo_display()} de {self.funcionario} ({self.fecha_inicio:%d/%m/%Y} - {self.fecha_termino:%d/%m/%Y})'

    @property
    def dias(self):
        return (self.fecha_termino - self.fecha_inicio).days + 1

    def clean(self):
        super().clean()
        if self.fecha_inicio and self.fecha_termino and self.fecha_termino < self.fecha_inicio:
            raise ValidationError({'fecha_termino': 'La fecha de término no puede ser anterior al inicio.'})
        if not (self.fecha_inicio and self.fecha_termino and self.funcionario_id):
            return
        if PeriodoMedicion.objects.filter(
            cerrado=True,
            fecha_inicio__lte=self.fecha_termino,
            fecha_termino__gte=self.fecha_inicio,
        ).exists():
            raise ValidationError(
                'La ausencia cae en un período cerrado: sus metas ya no se pueden ajustar.'
            )
        traslapes = type(self).objects.filter(
            funcionario_id=self.funcionario_id,
            anulada=False,
            fecha_inicio__lte=self.fecha_termino,
            fecha_termino__gte=self.fecha_inicio,
        )
        if self.pk:
            traslapes = traslapes.exclude(pk=self.pk)
        if traslapes.exists():
            raise ValidationError('El funcionario ya tiene una ausencia registrada en esas fechas.')

    def anular(self, usuario, motivo):
        motivo = (motivo or '').strip()
        if not motivo:
            raise ValidationError({'motivo_anulacion': 'Indica el motivo de la anulación.'})
        if self.anulada:
            raise ValidationError('La ausencia ya está anulada.')
        if PeriodoMedicion.objects.filter(
            cerrado=True,
            fecha_inicio__lte=self.fecha_termino,
            fecha_termino__gte=self.fecha_inicio,
        ).exists():
            raise ValidationError('La ausencia cae en un período cerrado y no se puede anular.')
        self.anulada = True
        self.anulada_por = usuario
        self.anulada_en = timezone.now()
        self.motivo_anulacion = motivo
        self.save(update_fields=['anulada', 'anulada_por', 'anulada_en', 'motivo_anulacion'])


# =============================================================================
# CASOS SOCIALES
# =============================================================================
class CasoSocial(models.Model):
    codigo_caso = models.CharField(max_length=30, unique=True)
    persona_anonimizada = models.CharField(max_length=150)
    persona_clave = models.CharField(
        max_length=450,
        unique=True,
        null=True,
        blank=True,
        editable=False,
    )
    delegacion = models.ForeignKey(Delegacion, on_delete=models.PROTECT, related_name='casos_sociales')
    fecha_apertura = models.DateField(default=timezone.localdate)
    cerrado = models.BooleanField(default=False)
    # Matriz Excel (hojas G SOC): fecha de entrega del informe social, para medir
    # los tiempos de respuesta entre ingreso, visita, informe y beneficio.
    fecha_entrega_informe = models.DateField(null=True, blank=True, verbose_name='Entrega del informe social')

    def clean(self):
        super().clean()
        self.codigo_caso = (self.codigo_caso or '').strip()
        self.persona_anonimizada = (self.persona_anonimizada or '').strip()
        if not self.codigo_caso:
            raise ValidationError({'codigo_caso': 'El código del caso es obligatorio.'})
        if not self.persona_anonimizada:
            raise ValidationError({'persona_anonimizada': 'La identificación anonimizada es obligatoria.'})
        existente = None
        if self.pk:
            existente = type(self).objects.filter(pk=self.pk).values(
                'persona_anonimizada',
                'persona_clave',
            ).first()
        if (
            existente
            and existente['persona_anonimizada'].strip().casefold()
            == self.persona_anonimizada.casefold()
        ):
            self.persona_clave = existente['persona_clave']
        else:
            self.persona_clave = self.persona_anonimizada.casefold()
            duplicados = type(self).objects.filter(
                persona_anonimizada__iexact=self.persona_anonimizada,
            )
            if self.pk:
                duplicados = duplicados.exclude(pk=self.pk)
            if duplicados.exists():
                raise ValidationError({
                    'persona_anonimizada': (
                        'Ya existe un caso para esta identificación principal.'
                    )
                })
        if not self.delegacion_id:
            raise ValidationError({'delegacion': 'Selecciona una delegación válida.'})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def registrar_atencion(
        self,
        funcionario,
        tipo_atencion: str,
        detalle: str,
        resultado: str,
        fecha_gestion,
        tipo_atencion_catalogo=None,
        subatencion_catalogo=None,
        actividad=None,
        requiere_visita=False,
    ):
        """RN-012: Registra una de las hasta 3 gestiones para este caso social.

        `actividad` es la actividad medible y verificable que respalda la gestión
        (código, evidencias, validación y aporte al ítem del gestor social).
        """
        with transaction.atomic():
            caso = type(self).objects.select_for_update().get(pk=self.pk)
            if caso.cerrado:
                raise ValueError("No se pueden registrar gestiones en un caso cerrado.")
            etapa_actual = (
                caso.atenciones.order_by('-etapa')
                .values_list('etapa', flat=True)
                .first()
                or 0
            ) + 1
            if etapa_actual > 3:
                raise ValueError(
                    "Un caso social no puede registrar más de 3 gestiones asociadas (RN-012)."
                )
            fecha_por_etapa = {
                1: {'fecha_visita_programada': fecha_gestion},
                2: {'fecha_visita': fecha_gestion},
                3: {'fecha_entrega_beneficio': fecha_gestion},
            }
            return AtencionSocial.objects.create(
                caso=caso,
                etapa=etapa_actual,
                funcionario=funcionario,
                tipo_atencion=(
                    tipo_atencion_catalogo.nombre
                    if tipo_atencion_catalogo
                    else tipo_atencion
                ),
                tipo_atencion_catalogo=tipo_atencion_catalogo,
                subatencion_catalogo=subatencion_catalogo,
                detalle=detalle,
                resultado=resultado,
                actividad=actividad,
                requiere_visita=bool(requiere_visita),
                **fecha_por_etapa[etapa_actual],
            )

    registrarAtencion = registrar_atencion

    def _fecha_etapa(self, etapa, campo):
        atencion = next((a for a in self.atenciones.all() if a.etapa == etapa), None)
        return getattr(atencion, campo, None) if atencion else None

    @property
    def tiempos_respuesta(self):
        """
        Días entre cada hito del caso (columnas DIF de las hojas G SOC del Excel):
        ingreso → visita programada → visita → informe → beneficio, y el total.
        """
        ingreso = self.fecha_apertura
        programada = self._fecha_etapa(1, 'fecha_visita_programada')
        visita = self._fecha_etapa(2, 'fecha_visita')
        informe = self.fecha_entrega_informe
        beneficio = self._fecha_etapa(3, 'fecha_entrega_beneficio')

        def dias(desde, hasta):
            return (hasta - desde).days if desde and hasta else None

        return [
            {'clave': 'ingreso_programada', 'nombre': 'Ingreso → visita programada', 'dias': dias(ingreso, programada)},
            {'clave': 'programada_visita', 'nombre': 'Visita programada → realizada', 'dias': dias(programada, visita)},
            {'clave': 'visita_informe', 'nombre': 'Visita → informe', 'dias': dias(visita, informe)},
            {'clave': 'informe_beneficio', 'nombre': 'Informe → beneficio', 'dias': dias(informe, beneficio)},
            {'clave': 'ingreso_beneficio', 'nombre': 'Ingreso → beneficio (total)', 'dias': dias(ingreso, beneficio)},
        ]

    def cambiar_estado(self, cerrar: bool) -> bool:
        self.cerrado = cerrar
        self.save(update_fields=['cerrado'])
        return True

    cambiarEstado = cambiar_estado

    class Meta:
        verbose_name = 'Caso Social'
        verbose_name_plural = 'Casos Sociales'

    def __str__(self):
        return f"Caso Social {self.codigo_caso} - {self.persona_anonimizada}"


class DevolucionInformeSocial(models.Model):
    """
    Devolución (reingreso) del informe social para corregirlo. La matriz Excel
    registra hasta 3 devoluciones por caso e informa las de 1.ª y 2.ª vez.
    """

    MAXIMO_POR_CASO = 3

    caso = models.ForeignKey(CasoSocial, on_delete=models.PROTECT, related_name='devoluciones_informe')
    numero = models.PositiveSmallIntegerField(verbose_name='N° de devolución')
    fecha = models.DateField(default=timezone.localdate, verbose_name='Fecha de devolución')
    motivo = models.TextField(verbose_name='Motivo')
    registrado_por = models.ForeignKey(Usuario, on_delete=models.PROTECT, related_name='devoluciones_informe')
    registrado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['caso', 'numero']
        verbose_name = 'Devolución de informe social'
        verbose_name_plural = 'Devoluciones de informes sociales'
        constraints = [
            models.UniqueConstraint(fields=['caso', 'numero'], name='uniq_devolucion_informe_numero'),
        ]

    def __str__(self):
        return f'Devolución {self.numero} del caso {self.caso.codigo_caso}'


class AtencionSocial(models.Model):
    ETAPAS = (
        (1, 'Primera Gestión / Diagnóstico'),
        (2, 'Segunda Gestión / Seguimiento'),
        (3, 'Tercera Gestión / Cierre o Derivación'),
    )
    caso = models.ForeignKey(CasoSocial, on_delete=models.PROTECT, related_name='atenciones')
    etapa = models.PositiveSmallIntegerField(choices=ETAPAS)
    fecha = models.DateField(default=timezone.localdate)
    fecha_visita_programada = models.DateField(null=True, blank=True)
    fecha_visita = models.DateField(null=True, blank=True)
    fecha_entrega_beneficio = models.DateField(null=True, blank=True)
    tipo_atencion = models.CharField(max_length=100)
    tipo_atencion_catalogo = models.ForeignKey(
        TipoAtencionSocial,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='atenciones',
    )
    tipo_atencion_area = models.CharField(max_length=100, blank=True, default='')
    subatencion = models.CharField(max_length=100, blank=True, default='')
    subatencion_catalogo = models.ForeignKey(
        SubatencionSocial,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='atenciones',
    )
    detalle = models.TextField()
    resultado = models.CharField(max_length=150)
    funcionario = models.ForeignKey(Usuario, on_delete=models.PROTECT)
    # Matriz del área social (diapositiva 8): cada gestión se respalda con una
    # actividad que tiene código, evidencias, validación y aporte a las metas.
    actividad = models.OneToOneField(
        Actividad,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='atencion_social',
        verbose_name='Actividad medida',
    )
    requiere_visita = models.BooleanField(default=False, verbose_name='Requiere visita')

    @property
    def estado_validacion(self):
        """Estado de la verificación de la gestión según las evidencias de su actividad."""
        if not self.actividad_id:
            return 'SIN_ACTIVIDAD'
        estados = set(self.actividad.evidencias.values_list('estado', flat=True))
        if not estados:
            return 'SIN_EVIDENCIA'
        if Evidencia.Estado.APROBADA in estados:
            return Evidencia.Estado.APROBADA
        if Evidencia.Estado.PENDIENTE in estados:
            return Evidencia.Estado.PENDIENTE
        if Evidencia.Estado.CORRECCION in estados:
            return Evidencia.Estado.CORRECCION
        return Evidencia.Estado.RECHAZADA

    def clean(self):
        super().clean()
        for field_name, label in (
            ('tipo_atencion', 'El tipo de atención'),
            ('detalle', 'El detalle'),
            ('resultado', 'El resultado'),
        ):
            value = (getattr(self, field_name) or '').strip()
            if not value:
                raise ValidationError({field_name: f'{label} es obligatorio.'})
            setattr(self, field_name, value)
        if not self.caso_id:
            raise ValidationError({'caso': 'Selecciona un caso social válido.'})
        if not self.funcionario_id:
            raise ValidationError({'funcionario': 'Selecciona un funcionario válido.'})
        if (
            self._state.adding
            and self.tipo_atencion_catalogo_id
            and self.funcionario.area_entidad_id
            and self.tipo_atencion_catalogo.area_id
            != self.funcionario.area_entidad_id
            # Si el área del funcionario no tiene tipos propios, se ofrecen todos
            # los vigentes (services.catalogos.tipos_atencion_social).
            and TipoAtencionSocial.objects.filter(
                activo=True, area__estado=True, area_id=self.funcionario.area_entidad_id,
            ).exists()
        ):
            raise ValidationError({
                'tipo_atencion_catalogo': (
                    'El tipo de atención debe pertenecer al área del funcionario.'
                )
            })
        if self.subatencion_catalogo_id and not self.tipo_atencion_catalogo_id:
            raise ValidationError({
                'tipo_atencion_catalogo': (
                    'Selecciona el tipo de atención asociado a la subatención.'
                )
            })
        if (
            self.subatencion_catalogo_id
            and self.subatencion_catalogo.tipo_atencion_id
            != self.tipo_atencion_catalogo_id
        ):
            raise ValidationError({
                'subatencion_catalogo': (
                    'La subatención debe pertenecer al tipo de atención seleccionado.'
                )
            })
        fecha_por_etapa = {
            1: ('fecha_visita_programada', 'La fecha programada de visita'),
            2: ('fecha_visita', 'La fecha de visita realizada'),
            3: ('fecha_entrega_beneficio', 'La fecha de entrega del beneficio'),
        }
        campo_fecha, etiqueta_fecha = fecha_por_etapa.get(
            self.etapa,
            (None, None),
        )
        if not campo_fecha:
            raise ValidationError({'etapa': 'Selecciona una etapa válida.'})
        fecha_gestion = getattr(self, campo_fecha)
        if not fecha_gestion:
            raise ValidationError({
                campo_fecha: f'{etiqueta_fecha} es obligatoria para esta gestión.'
            })
        if self.etapa == 1 and fecha_gestion < timezone.localdate():
            raise ValidationError({
                campo_fecha: 'La fecha programada de visita no puede ser anterior a hoy.'
            })
        if self.etapa in (2, 3) and fecha_gestion > timezone.localdate():
            raise ValidationError({
                campo_fecha: 'La fecha de una gestión realizada no puede ser futura.'
            })

    def save(self, *args, **kwargs):
        if self._state.adding and self.tipo_atencion_catalogo_id:
            self.tipo_atencion = self.tipo_atencion_catalogo.nombre
            self.tipo_atencion_area = self.tipo_atencion_catalogo.area.nombre
        if self._state.adding and self.subatencion_catalogo_id:
            self.subatencion = self.subatencion_catalogo.nombre
        self.full_clean()
        super().save(*args, **kwargs)

    class Meta:
        unique_together = ('caso', 'etapa')
        ordering = ['caso', 'etapa']
        verbose_name = 'Atención Social'
        verbose_name_plural = 'Atenciones Sociales'

    def __str__(self):
        return f"{self.caso.codigo_caso} - Etapa {self.etapa}"


# =============================================================================
# 6. CLASE AUDITORIA / REGISTROAUDITORIA
# =============================================================================
def _registrar_intento_alteracion_auditoria(operacion, identificadores):
    """HU-30 / CU-18: el intento de alterar la auditoría se deniega y queda registrado.

    Se escribe en el log de seguridad y como evento de auditoría. Si el intento
    ocurre dentro de una transacción que luego se revierte, el log se conserva.
    """
    from sgr_app.services.contexto import usuario_actual

    usuario = usuario_actual()
    identificadores = [str(identificador) for identificador in identificadores][:20]
    logging.getLogger('sgr.security').warning(
        'Intento de alterar la auditoría: operacion=%s registros=%s usuario=%r',
        operacion, identificadores, getattr(usuario, 'username', None),
    )
    try:
        RegistroAuditoria(
            usuario=usuario,
            funcionario=usuario,
            evento='INTENTO_ALTERACION',
            accion='INTENTO_ALTERAR_AUDITORIA',
            entidad='RegistroAuditoria',
            identificador=(identificadores[0] if identificadores else '0')[:50],
            identificador_registro=(identificadores[0] if identificadores else '0')[:50],
            valor_anterior=None,
            valor_nuevo={'operacion': operacion, 'registros': identificadores},
        ).save()
    except Exception:
        logging.getLogger('sgr.security').exception('No se pudo registrar el intento de alteración.')
    from sgr_app.services.eventos_seguridad import registrar_evento

    registrar_evento(
        'INTENTO_ALTERAR_AUDITORIA',
        f'Intento de {operacion} sobre {len(identificadores)} registro(s) de auditoría '
        f'(ids {", ".join(identificadores[:5])}) por {getattr(usuario, "username", None) or "un proceso sin usuario"}.',
        usuario=usuario, agrupar_por=operacion,
    )


class RegistroAuditoriaQuerySet(models.QuerySet):
    def update(self, **kwargs):
        _registrar_intento_alteracion_auditoria('UPDATE', self.values_list('pk', flat=True))
        raise ValidationError('Los registros de auditoría son inmutables.')

    def delete(self):
        _registrar_intento_alteracion_auditoria('DELETE', self.values_list('pk', flat=True))
        raise ValidationError('Los registros de auditoría no se pueden eliminar.')


class RegistroAuditoria(models.Model):
    """
    Entidad del sistema encargada de registrar la trazabilidad histórica (Clase Auditoria).
    """
    EVENTO_CHOICES = [
        ('CREACION', 'Creación de Registro'),
        ('MODIFICACION', 'Modificación de Datos'),
        ('ELIMINACION', 'Eliminación de Registro'),
        ('LOGIN', 'Inicio de Sesión'),
        ('APROBACION', 'Aprobación / Validación'),
    ]

    evento = models.CharField(max_length=50, default='CREACION', verbose_name="Tipo de Evento")
    accion = models.CharField(max_length=50, default='CREACION')
    fecha_auditoria = models.DateTimeField(default=timezone.now, blank=True, verbose_name="Fecha y Hora de Auditoría")
    fecha = models.DateTimeField(auto_now_add=True)
    entidad = models.CharField(max_length=100, verbose_name="Entidad / Tabla Afectada")
    identificador = models.CharField(max_length=50, default='0', verbose_name="Identificador del Registro (ID)")
    identificador_registro = models.CharField(max_length=50, default='0')
    valor_anterior = models.JSONField(blank=True, null=True, verbose_name="Valores Anteriores (JSON)")
    valor_nuevo = models.JSONField(blank=True, null=True, verbose_name="Valores Nuevos (JSON)")
    funcionario = models.ForeignKey(Usuario, on_delete=models.PROTECT, null=True, blank=True, related_name='auditorias', verbose_name="Funcionario Responsable")
    usuario = models.ForeignKey(Usuario, on_delete=models.PROTECT, null=True, blank=True, related_name='auditorias_legacy')
    ip_origen = models.GenericIPAddressField(null=True, blank=True)
    objects = RegistroAuditoriaQuerySet.as_manager()

    class Meta:
        verbose_name = 'Auditoría'
        verbose_name_plural = 'Auditorías'
        ordering = ['-fecha_auditoria']

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            _registrar_intento_alteracion_auditoria('UPDATE', [self.pk])
            raise ValidationError('Los registros de auditoría son inmutables.')
        self._normalizar_campos_obligatorios()
        super().save(*args, **kwargs)

    def _normalizar_campos_obligatorios(self):
        """
        RNF-008: unifica los campos duplicados heredados (usuario/funcionario,
        identificador/identificador_registro, evento/accion) y exige los datos
        mínimos de cada evento.
        """
        if self.funcionario_id and not self.usuario_id:
            self.usuario_id = self.funcionario_id
        elif self.usuario_id and not self.funcionario_id:
            self.funcionario_id = self.usuario_id
        if self.identificador in ('', '0', None) and self.identificador_registro not in ('', '0', None):
            self.identificador = self.identificador_registro
        elif self.identificador_registro in ('', '0', None) and self.identificador not in ('', '0', None):
            self.identificador_registro = self.identificador
        if not (self.accion or '').strip():
            self.accion = self.evento
        if not (self.entidad or '').strip() or not (self.accion or '').strip():
            raise ValidationError('Todo evento de auditoría debe indicar la acción y la entidad afectada.')
        if not self.funcionario_id:
            # Eventos de procesos automáticos (comandos programados) no tienen
            # usuario; quedan identificados como "Sistema" y se registran en el log.
            logging.getLogger('sgr.security').info(
                'Evento de auditoría sin usuario (sistema): accion=%s entidad=%s',
                self.accion, self.entidad,
            )

    def delete(self, *args, **kwargs):
        _registrar_intento_alteracion_auditoria('DELETE', [self.pk])
        raise ValidationError('Los registros de auditoría no se pueden eliminar.')

    def __str__(self):
        func_nom = self.funcionario.get_full_name() if self.funcionario else (self.usuario.username if self.usuario else "Sistema")
        return f"Auditoría #{self.id} - {self.evento} en {self.entidad} por {func_nom}"

    @classmethod
    def registrar_auditoria(cls, funcionario_obj, evento, entidad, identificador, valor_anterior=None, valor_nuevo=None):
        return cls.objects.create(
            funcionario=funcionario_obj if isinstance(funcionario_obj, Usuario) else None,
            usuario=funcionario_obj if isinstance(funcionario_obj, Usuario) else None,
            evento=evento,
            accion=evento,
            entidad=entidad,
            identificador=str(identificador),
            identificador_registro=str(identificador),
            valor_anterior=valor_anterior,
            valor_nuevo=valor_nuevo
        )

    @classmethod
    def registrarAuditoria(cls, evento: str, entidad: str, identificador: str, valor_anterior: dict = None, valor_nuevo: dict = None, funcionario=None):
        return cls.registrar_auditoria(funcionario, evento, entidad, identificador, valor_anterior, valor_nuevo)

    @classmethod
    def consultarHistorial(cls, entidad: str, identificador: str):
        return cls.objects.filter(
            entidad__iexact=entidad,
            identificador=str(identificador)
        ).order_by('-fecha_auditoria')


# =============================================================================
# ALIASES OFICIALES PARA EQUIVALENCIA TOTAL 1:1 CON LOS MODELOS DE SOLEDAD
# =============================================================================
Funcionario = Usuario
Compromiso = CompromisoAgenda
Periodo = PeriodoMedicion
Item = ItemMedicion
MetaModel = Meta
Auditoria = RegistroAuditoria


# =============================================================================
# REGLAS Y SEGUIMIENTO DE ALERTAS OPERATIVAS (HU-31, CU-07 y CU-37)
# =============================================================================
class ReglaAlerta(models.Model):
    """Versión de una regla de alerta (CU-07).

    Por normativa no se edita ni se borra: cada cambio crea una versión nueva con
    su vigencia; la vigente es la última con `vigente_desde` <= ahora.
    """

    class Tipo(models.TextChoices):
        VENCIMIENTO = 'VENCIMIENTO', 'Vencimiento de compromisos'
        PLAZO_PROXIMO = 'PLAZO_PROXIMO', 'Plazo próximo'
        EVIDENCIA_PENDIENTE = 'EVIDENCIA_PENDIENTE', 'Evidencias pendientes'
        RENDIMIENTO_BAJO = 'RENDIMIENTO_BAJO', 'Rendimiento bajo'
        INACTIVIDAD = 'INACTIVIDAD', 'Inactividad'
        REGISTRO_SOLO_PUNTAJE = 'REGISTRO_SOLO_PUNTAJE', 'Registro solo para cumplir'

    DESTINATARIOS = (
        ('FUNCIONARIO', 'Funcionario'),
        ('DELEGADO', 'Delegado'),
        ('COORDINADOR', 'Coordinador'),
        ('ADMINISTRADOR', 'Administrador'),
    )

    tipo = models.CharField(max_length=30, choices=Tipo.choices, db_index=True)
    activa = models.BooleanField(default=True)
    umbral = models.FloatField(null=True, blank=True)
    destinatarios = models.JSONField(default=list)
    vigente_desde = models.DateTimeField(default=timezone.now)
    creada_por = models.ForeignKey(
        Usuario, on_delete=models.PROTECT, null=True, blank=True, related_name='reglas_alerta',
    )
    creada_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['tipo', '-vigente_desde', '-pk']
        verbose_name = 'Regla de alerta'
        verbose_name_plural = 'Reglas de alerta'

    def save(self, *args, **kwargs):
        if self.pk and not self._state.adding:
            raise ValidationError('Las reglas de alerta no se modifican: registra una nueva versión.')
        super().save(*args, **kwargs)


class AlertaGenerada(models.Model):
    """Alerta ya generada y la regla con que se generó (CU-07).

    "Un cambio de regla no altera las alertas ya generadas": mientras su condición
    siga abierta, la alerta se evalúa con la regla guardada aquí y no con la
    vigente. Las situaciones nuevas usan la regla vigente. No se edita ni se borra.
    """

    clave = models.CharField(max_length=200, unique=True)
    tipo = models.CharField(max_length=30, db_index=True)
    regla = models.ForeignKey(
        ReglaAlerta, on_delete=models.PROTECT, null=True, blank=True, related_name='alertas_generadas',
        help_text='Versión de la regla usada; vacía si se usaron los valores por defecto.',
    )
    regla_activa = models.BooleanField(default=True)
    regla_umbral = models.FloatField(null=True, blank=True)
    regla_destinatarios = models.JSONField(default=list)
    generada_en = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = 'Alerta generada'
        verbose_name_plural = 'Alertas generadas'

    def save(self, *args, **kwargs):
        if self.pk and not self._state.adding:
            raise ValidationError('Una alerta generada no se modifica.')
        super().save(*args, **kwargs)


class AlertaRevisada(models.Model):
    """Marca de revisión de una alerta (CU-37). La alerta original no se elimina."""

    clave = models.CharField(max_length=200, unique=True)
    tipo = models.CharField(max_length=30)
    revisada_por = models.ForeignKey(Usuario, on_delete=models.PROTECT, related_name='alertas_revisadas')
    revisada_en = models.DateTimeField(default=timezone.now)
    comentario = models.CharField(max_length=500, blank=True, default='')

    class Meta:
        verbose_name = 'Alerta revisada'
        verbose_name_plural = 'Alertas revisadas'


# =============================================================================
# DATOS HISTÓRICOS IMPORTADOS DESDE PLANILLAS EXCEL
# =============================================================================
# Se cargan con `python manage.py importar_excel_jjvv`. Cada registro guarda la
# hoja y la fila de origen, de modo que una nueva importación actualiza el mismo
# registro en vez de duplicarlo. Por normativa no se eliminan.
class OrganizacionComunitaria(models.Model):
    """Organización comunitaria (JJVV, clubes, comités) del registro municipal.

    Nuevo Requerimientos oct. 2026 y descriptor de funciones: se distinguen las
    organizaciones territoriales (juntas de vecinos) de las funcionales, y se
    lleva su vigencia o cierre (leyes 19.418 y 20.500). No se borran.
    """

    class Tipo(models.TextChoices):
        JUNTA_VECINOS = 'JUNTA_VECINOS', 'Junta de vecinos (territorial)'
        ADULTO_MAYOR = 'ADULTO_MAYOR', 'Club de adulto mayor'
        DEPORTIVA = 'DEPORTIVA', 'Organización deportiva'
        CENTRO_MADRES = 'CENTRO_MADRES', 'Centro de madres'
        CENTRO_CULTURAL = 'CENTRO_CULTURAL', 'Centro cultural'
        AGRUPACION_JUVENIL = 'AGRUPACION_JUVENIL', 'Agrupación juvenil'
        COMITE = 'COMITE', 'Comité de vecinos, de allegados o de seguridad'
        OTRA_FUNCIONAL = 'OTRA_FUNCIONAL', 'Otra organización funcional'

    class Estado(models.TextChoices):
        VIGENTE = 'VIGENTE', 'Vigente'
        INACTIVA = 'INACTIVA', 'Inactiva'
        CERRADA = 'CERRADA', 'Cerrada'

    nombre = models.CharField(max_length=255, verbose_name="Organización")
    tipo = models.CharField(
        max_length=20, choices=Tipo.choices, default=Tipo.JUNTA_VECINOS, verbose_name='Tipo de organización',
    )
    estado = models.CharField(
        max_length=10, choices=Estado.choices, default=Estado.VIGENTE, verbose_name='Estado',
    )
    motivo_estado = models.TextField(blank=True, default='', verbose_name='Motivo del último cambio de estado')
    estado_actualizado_en = models.DateTimeField(null=True, blank=True)
    vigencia_directiva_hasta = models.DateField(
        null=True, blank=True, verbose_name='Directiva vigente hasta',
    )
    domicilio_legal = models.CharField(max_length=255, blank=True, default='')
    territorio = models.CharField(max_length=50, blank=True, default='', verbose_name="Territorio / Delegación (planilla)")
    delegacion = models.ForeignKey(
        Delegacion, on_delete=models.PROTECT, null=True, blank=True,
        related_name='organizaciones_comunitarias',
    )
    socios_activos = models.PositiveIntegerField(null=True, blank=True)
    fecha_constitucion = models.DateField(null=True, blank=True)
    numero_registro_pj = models.CharField(max_length=30, blank=True, default='', verbose_name="N° Registro P.J.")
    fecha_inscripcion_registro = models.DateField(null=True, blank=True)
    registro_dir = models.CharField(max_length=30, blank=True, default='', verbose_name="Reg. Dir. N°")
    fila_origen = models.PositiveIntegerField(
        unique=True, null=True, blank=True,
        help_text="Fila de la planilla JJVV de la que proviene (vacío si se registró en el sistema).",
    )
    observacion_importacion = models.TextField(
        blank=True, default='',
        help_text="Valores de la planilla que no se pudieron convertir a número o fecha.",
    )
    importado_en = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Organización comunitaria"
        verbose_name_plural = "Organizaciones comunitarias"
        ordering = ['nombre']
        constraints = [
            check_estado('organizacioncomunitaria', ['VIGENTE', 'INACTIVA', 'CERRADA']),
        ]

    def __str__(self):
        return self.nombre

    @property
    def es_funcional(self):
        return self.tipo != self.Tipo.JUNTA_VECINOS

    @property
    def directiva_vencida(self):
        return bool(self.vigencia_directiva_hasta and self.vigencia_directiva_hasta < timezone.localdate())

    def socios_registrados(self):
        """Personas con membresía activa (el campo `socios_activos` es el número declarado)."""
        return Persona.objects.filter(
            membresias__organizacion=self, membresias__estado=MembresiaOrganizacion.Estado.ACTIVO,
        ).distinct()

    def directiva_vigente(self, fecha=None):
        """Dirigencias vigentes en la fecha indicada (hoy si no se indica)."""
        fecha = fecha or timezone.localdate()
        return DirigenciaOrganizacion.objects.filter(
            membresia__organizacion=self,
            estado=DirigenciaOrganizacion.Estado.VIGENTE,
            fecha_inicio__lte=fecha,
            fecha_termino__gte=fecha,
        ).select_related('membresia__persona', 'cargo_directivo').order_by('cargo_directivo__orden')

    @staticmethod
    def inferir_tipo(nombre):
        """Tipo probable según el nombre de la planilla (se puede corregir después)."""
        texto = (nombre or '').upper()
        reglas = (
            (('JUNTA DE VECINOS', 'JUNTA VECINAL', 'JJVV', 'J.V.'), 'JUNTA_VECINOS'),
            (('ADULTO MAYOR', 'ADULTOS MAYORES', 'TERCERA EDAD'), 'ADULTO_MAYOR'),
            (('DEPORTIV', 'FUTBOL', 'FÚTBOL'), 'DEPORTIVA'),
            (('CENTRO DE MADRES', 'CEMA'), 'CENTRO_MADRES'),
            (('CULTURAL', 'FOLCL', 'FOLKL'), 'CENTRO_CULTURAL'),
            (('JUVENIL', 'JOVENES', 'JÓVENES'), 'AGRUPACION_JUVENIL'),
            (('COMITE', 'COMITÉ'), 'COMITE'),
        )
        for claves, tipo in reglas:
            if any(clave in texto for clave in claves):
                return tipo
        return 'JUNTA_VECINOS'


class Persona(models.Model):
    """Vecino o vecina que participa en una organización comunitaria.

    Se registra una sola vez (RUT único) y puede ser socio de varias
    organizaciones. Sus datos son personales: solo se usan para la gestión
    territorial. No se borra.
    """

    rut = models.CharField(max_length=12, unique=True, verbose_name='RUT')
    nombre = models.CharField(max_length=150, verbose_name='Nombre completo')
    telefono = models.CharField(max_length=16, blank=True, default='', verbose_name='Teléfono')
    email = models.EmailField(blank=True, default='', verbose_name='Correo electrónico')
    direccion = models.CharField(max_length=255, blank=True, default='', verbose_name='Dirección')
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['nombre']
        verbose_name = 'Persona'
        verbose_name_plural = 'Personas'

    def __str__(self):
        return f'{self.nombre} ({self.rut})'

    def clean(self):
        self.rut = normalize_chilean_rut(self.rut)
        self.nombre = ' '.join((self.nombre or '').split())
        if not self.nombre:
            raise ValidationError({'nombre': 'Indica el nombre de la persona.'})
        self.telefono = normalizar_telefono_chileno(self.telefono)
        self.email = (self.email or '').strip().lower()

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)


class MembresiaOrganizacion(models.Model):
    """Una persona es socia de una organización comunitaria desde una fecha.

    Reglas: una sola membresía activa por persona y organización (se garantiza
    con `clave_vigente`, única en la base de datos porque MariaDB no admite
    únicos condicionales), la fecha de salida no puede ser anterior a la de
    ingreso y no se agregan socios a una organización cerrada. Al retirarse,
    la membresía queda con estado RETIRADO y fecha de salida: no se borra.
    """

    class Estado(models.TextChoices):
        ACTIVO = 'ACTIVO', 'Activo'
        RETIRADO = 'RETIRADO', 'Retirado'

    persona = models.ForeignKey(
        Persona, on_delete=models.PROTECT, related_name='membresias', verbose_name='Persona',
    )
    organizacion = models.ForeignKey(
        OrganizacionComunitaria, on_delete=models.PROTECT, related_name='membresias', verbose_name='Organización',
    )
    fecha_ingreso = models.DateField(default=timezone.localdate, verbose_name='Fecha de ingreso')
    fecha_salida = models.DateField(null=True, blank=True, verbose_name='Fecha de salida')
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.ACTIVO)
    # «persona-organización» mientras la membresía está activa; NULL al retirarse.
    clave_vigente = models.CharField(max_length=40, unique=True, null=True, blank=True, editable=False)
    registrado_por = models.ForeignKey(
        Usuario, on_delete=models.SET_NULL, null=True, blank=True, related_name='membresias_registradas',
    )
    registrado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['organizacion', 'persona']
        verbose_name = 'Membresía en organización'
        verbose_name_plural = 'Membresías en organizaciones'
        constraints = [
            models.UniqueConstraint(
                fields=['persona', 'organizacion', 'fecha_ingreso'], name='uniq_membresia_persona_org_ingreso',
            ),
            models.CheckConstraint(
                condition=models.Q(fecha_salida__isnull=True) | models.Q(fecha_salida__gte=models.F('fecha_ingreso')),
                name='membresia_fechas_validas',
            ),
            models.CheckConstraint(condition=models.Q(estado__in=['ACTIVO', 'RETIRADO']), name='membresia_estado_valido'),
        ]

    def __str__(self):
        return f'{self.persona.nombre} en {self.organizacion} ({self.get_estado_display()})'

    @property
    def activa(self):
        return self.estado == self.Estado.ACTIVO

    def clean(self):
        if self.fecha_salida and self.fecha_ingreso and self.fecha_salida < self.fecha_ingreso:
            raise ValidationError({'fecha_salida': 'La fecha de salida no puede ser anterior a la de ingreso.'})
        if self.activa and self.fecha_salida:
            raise ValidationError({'fecha_salida': 'Una membresía activa no tiene fecha de salida.'})
        if not self.activa and not self.fecha_salida:
            raise ValidationError({'fecha_salida': 'Indica la fecha de salida del socio.'})
        if (
            self._state.adding
            and self.organizacion_id
            and self.organizacion.estado == OrganizacionComunitaria.Estado.CERRADA
        ):
            raise ValidationError({'organizacion': 'No se pueden agregar socios a una organización cerrada.'})
        self.clave_vigente = f'{self.persona_id}-{self.organizacion_id}' if self.activa else None
        if self.activa:
            otra = type(self).objects.filter(clave_vigente=self.clave_vigente).exclude(pk=self.pk)
            if otra.exists():
                raise ValidationError('La persona ya es socia activa de esta organización.')

    def save(self, *args, **kwargs):
        self.clean()
        if kwargs.get('update_fields') is not None:
            kwargs['update_fields'] = set(kwargs['update_fields']) | {'clave_vigente'}
        super().save(*args, **kwargs)

    def retirar(self, fecha=None, usuario=None):
        """Retira al socio y termina sus cargos directivos vigentes en esa fecha."""
        fecha = fecha or timezone.localdate()
        with transaction.atomic():
            for dirigencia in self.dirigencias.filter(estado=DirigenciaOrganizacion.Estado.VIGENTE):
                dirigencia.terminar(fecha=fecha, motivo='Retiro del socio de la organización')
            anterior = {'estado': self.estado, 'fecha_salida': None}
            self.estado = self.Estado.RETIRADO
            self.fecha_salida = fecha
            self.save()
            RegistroAuditoria.registrar_auditoria(
                usuario, 'RETIRAR_SOCIO', 'MembresiaOrganizacion', self.pk,
                valor_anterior=anterior, valor_nuevo={'estado': self.estado, 'fecha_salida': fecha.isoformat()},
            )


class CargoDirectivo(models.Model):
    """Cargo de la directiva de una organización: presidente, secretario, tesorero, etc."""

    nombre = models.CharField(max_length=50, unique=True)
    orden = models.PositiveSmallIntegerField(default=0)
    unico_por_organizacion = models.BooleanField(
        default=True,
        verbose_name='Una sola persona por organización',
        help_text='Desmarcar para cargos que pueden ocupar varias personas a la vez (p. ej., director).',
    )
    activo = models.BooleanField(default=True)

    class Meta:
        ordering = ['orden', 'nombre']
        verbose_name = 'Cargo directivo'
        verbose_name_plural = 'Cargos directivos'

    def __str__(self):
        return self.nombre


class DirigenciaOrganizacion(models.Model):
    """Un socio ocupa un cargo de la directiva de su organización entre dos fechas.

    Como apunta a la membresía, solo un socio puede ser dirigente de su
    organización. Reglas: el período de la directiva termina después de
    empezar; un cargo único (presidente, secretario, tesorero) lo ocupa una sola
    persona a la vez en cada organización, y una persona ocupa un solo cargo a
    la vez. Al terminar, queda con estado TERMINADA: no se borra.
    """

    class Estado(models.TextChoices):
        VIGENTE = 'VIGENTE', 'Vigente'
        TERMINADA = 'TERMINADA', 'Terminada'

    membresia = models.ForeignKey(
        MembresiaOrganizacion, on_delete=models.PROTECT, related_name='dirigencias', verbose_name='Socio',
    )
    cargo_directivo = models.ForeignKey(
        CargoDirectivo, on_delete=models.PROTECT, related_name='dirigencias', verbose_name='Cargo directivo',
    )
    fecha_inicio = models.DateField(verbose_name='Inicio del período')
    fecha_termino = models.DateField(verbose_name='Término del período')
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.VIGENTE)
    motivo_termino = models.TextField(blank=True, default='')
    # Claves que solo tienen valor mientras la dirigencia está vigente (únicas en
    # la base de datos): una persona por cargo único y organización, y un cargo
    # por persona.
    clave_cargo_vigente = models.CharField(max_length=40, unique=True, null=True, blank=True, editable=False)
    clave_socio_vigente = models.CharField(max_length=40, unique=True, null=True, blank=True, editable=False)
    registrado_por = models.ForeignKey(
        Usuario, on_delete=models.SET_NULL, null=True, blank=True, related_name='dirigencias_registradas',
    )
    registrado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-fecha_inicio', 'cargo_directivo']
        verbose_name = 'Dirigencia de organización'
        verbose_name_plural = 'Dirigencias de organizaciones'
        constraints = [
            models.CheckConstraint(
                condition=models.Q(fecha_termino__gt=models.F('fecha_inicio')),
                name='dirigencia_fechas_validas',
            ),
            models.CheckConstraint(condition=models.Q(estado__in=['VIGENTE', 'TERMINADA']), name='dirigencia_estado_valido'),
        ]
        indexes = [
            models.Index(fields=['estado', 'fecha_termino'], name='dirigencia_estado_termino_idx'),
        ]

    def __str__(self):
        return f'{self.cargo_directivo} de {self.organizacion}: {self.membresia.persona.nombre}'

    @property
    def organizacion(self):
        return self.membresia.organizacion

    @property
    def vigente(self):
        return self.estado == self.Estado.VIGENTE

    def clean(self):
        if not (self.fecha_inicio and self.fecha_termino):
            raise ValidationError('Indica el inicio y el término del período de la directiva.')
        if self.fecha_termino <= self.fecha_inicio:
            raise ValidationError({'fecha_termino': 'El término del período debe ser posterior al inicio.'})
        if not (self.membresia_id and self.cargo_directivo_id):
            return
        membresia = self.membresia
        if self.vigente:
            if not membresia.activa:
                raise ValidationError({'membresia': 'Solo un socio activo puede integrar la directiva.'})
            if self.fecha_inicio and self.fecha_inicio < membresia.fecha_ingreso:
                raise ValidationError({'fecha_inicio': 'El cargo no puede empezar antes de que la persona sea socia.'})
            if self._state.adding and not self.cargo_directivo.activo:
                raise ValidationError({'cargo_directivo': 'El cargo directivo está desactivado.'})

        organizacion_id = membresia.organizacion_id
        unico = self.cargo_directivo.unico_por_organizacion
        self.clave_cargo_vigente = f'{organizacion_id}-{self.cargo_directivo_id}' if self.vigente and unico else None
        self.clave_socio_vigente = str(self.membresia_id) if self.vigente else None

        # Períodos que se superponen, también con dirigencias ya terminadas.
        superpuestas = type(self).objects.filter(
            fecha_inicio__lte=self.fecha_termino, fecha_termino__gte=self.fecha_inicio,
        ).exclude(pk=self.pk)
        if self.vigente:
            superpuestas = superpuestas.filter(estado=self.Estado.VIGENTE)
        if unico and superpuestas.filter(
            membresia__organizacion_id=organizacion_id, cargo_directivo_id=self.cargo_directivo_id,
        ).exists():
            raise ValidationError(
                f'La organización ya tiene {self.cargo_directivo.nombre.lower()} en esas fechas.'
            )
        if superpuestas.filter(membresia_id=self.membresia_id).exists():
            raise ValidationError('La persona ya ocupa un cargo de la directiva en esas fechas.')

    def save(self, *args, **kwargs):
        self.clean()
        if kwargs.get('update_fields') is not None:
            kwargs['update_fields'] = set(kwargs['update_fields']) | {'clave_cargo_vigente', 'clave_socio_vigente'}
        super().save(*args, **kwargs)

    def terminar(self, fecha=None, motivo=''):
        """Termina la dirigencia antes de tiempo, conservando el registro."""
        fecha = fecha or timezone.localdate()
        self.estado = self.Estado.TERMINADA
        if fecha < self.fecha_termino:
            self.fecha_termino = max(fecha, self.fecha_inicio + timedelta(days=1))
        self.motivo_termino = motivo
        self.save()


class RegistroTuboTrabajo(models.Model):
    """Solicitud registrada en un 'tubo de trabajo' de la matriz SGR en Excel."""

    hoja = models.CharField(max_length=50)
    fila_origen = models.PositiveIntegerField()
    numero = models.PositiveIntegerField(null=True, blank=True, verbose_name="N°")
    fecha_solicitud = models.DateField(null=True, blank=True)
    actividad = models.TextField(verbose_name="Actividad / solicitud / problema")
    interno_externo = models.CharField(max_length=30, blank=True, default='')
    solicitante = models.CharField(max_length=255, blank=True, default='')
    territorio = models.CharField(max_length=100, blank=True, default='')
    delegacion = models.ForeignKey(
        Delegacion, on_delete=models.PROTECT, null=True, blank=True,
        related_name='registros_tubo',
    )
    responsable = models.CharField(max_length=150, blank=True, default='')
    fecha_compromiso = models.DateField(null=True, blank=True)
    area_apoyo = models.CharField(max_length=255, blank=True, default='', verbose_name="Área / persona de apoyo")
    avance_observaciones = models.TextField(blank=True, default='')
    estatus = models.CharField(max_length=50, blank=True, default='')
    codigo_verificacion_foto = models.CharField(max_length=100, blank=True, default='')
    observacion_importacion = models.TextField(blank=True, default='')
    importado_en = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Registro de tubo de trabajo"
        verbose_name_plural = "Registros de tubo de trabajo"
        ordering = ['hoja', 'fila_origen']
        constraints = [
            models.UniqueConstraint(fields=['hoja', 'fila_origen'], name='uniq_tubo_hoja_fila'),
        ]

    def __str__(self):
        return f"{self.hoja} #{self.numero or self.fila_origen}"


class CartaSeguimiento(models.Model):
    """Carta recibida y su seguimiento (hoja «TUBO CARTAS» de la matriz SGR).

    Puede venir de la planilla (hoja y fila de origen) o registrarse en el
    sistema. Los valores de «para», «estado» y «pronunciamiento» son los de las
    listas del Excel. No se borra: se cierra con estado «Finalizada» o «No aplica».
    """

    class Para(models.TextChoices):
        ALCALDESA = 'Alcaldesa', 'Alcaldesa'
        DELEGADO = 'Delegado', 'Delegado'
        OTRO = 'Otro', 'Otro'

    class Estado(models.TextChoices):
        EN_PROCESO = 'EN PROCESO', 'En proceso'
        APROBADA = 'APROBADA', 'Aprobada'
        FINALIZADA = 'FINALIZADA', 'Finalizada'
        NO_APLICA = 'NO APLICA', 'No aplica'

    class Pronunciamiento(models.TextChoices):
        GABINETE = 'GABINETE', 'Gabinete'
        DELEGADO = 'DELEGADO', 'Delegado'
        ALCALDESA = 'ALCALDESA', 'Alcaldesa'
        NO_APLICA = 'NO APLICA', 'No aplica'

    hoja = models.CharField(max_length=50, blank=True, default='')
    fila_origen = models.PositiveIntegerField(null=True, blank=True)
    delegacion = models.ForeignKey(
        Delegacion, on_delete=models.PROTECT, null=True, blank=True,
        related_name='cartas', verbose_name='Delegación',
    )
    registrado_por = models.ForeignKey(
        Usuario, on_delete=models.PROTECT, null=True, blank=True, related_name='cartas_registradas',
    )
    registrado_en = models.DateTimeField(null=True, blank=True)
    fecha = models.DateField(null=True, blank=True)
    numero = models.CharField(max_length=30, blank=True, default='', verbose_name="N°")
    para = models.CharField(max_length=150, blank=True, default='')
    remite = models.CharField(max_length=255, blank=True, default='')
    fono_contacto = models.CharField(max_length=50, blank=True, default='')
    actividad_tema = models.TextField(blank=True, default='', verbose_name="Actividad o tema")
    fecha_actividad = models.DateField(null=True, blank=True)
    encargado_seguimiento = models.CharField(max_length=150, blank=True, default='')
    estado = models.CharField(max_length=50, blank=True, default='')
    pronunciamiento = models.CharField(max_length=50, blank=True, default='')
    derivada_a = models.CharField(max_length=150, blank=True, default='')
    observacion = models.TextField(blank=True, default='')
    observacion_importacion = models.TextField(blank=True, default='')
    importado_en = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Carta en seguimiento"
        verbose_name_plural = "Cartas en seguimiento"
        ordering = ['hoja', 'fila_origen']
        constraints = [
            models.UniqueConstraint(fields=['hoja', 'fila_origen'], name='uniq_carta_hoja_fila'),
        ]

    def __str__(self):
        return f"Carta {self.numero or self.fila_origen or self.pk} - {self.remite}"

    @property
    def abierta(self):
        return (self.estado or '').upper() not in (self.Estado.FINALIZADA, self.Estado.NO_APLICA)


# =============================================================================
# CIBERSEGURIDAD: EVENTOS E INCIDENTES (Ley N° 21.663, Ley Marco de Ciberseguridad)
# =============================================================================
# Las municipalidades son prestadoras de servicios esenciales: deben prevenir,
# reportar y resolver incidentes, y reportar al CSIRT Nacional (ANCI) los que
# tengan efectos significativos (alerta temprana en 3 horas, actualización en
# 72 horas e informe final en 15 días corridos). Nada de esto se borra.

class EventoSeguridad(models.Model):
    """Evento de seguridad detectado automáticamente (evidencia para incidentes)."""

    class Tipo(models.TextChoices):
        BLOQUEO_INICIO_SESION = 'BLOQUEO_INICIO_SESION', 'Bloqueo por intentos fallidos de inicio de sesión'
        BLOQUEO_2FA = 'BLOQUEO_2FA', 'Bloqueo por códigos 2FA incorrectos'
        ACCESOS_DENEGADOS_REPETIDOS = 'ACCESOS_DENEGADOS_REPETIDOS', 'Accesos denegados repetidos'
        INTENTO_ALTERAR_AUDITORIA = 'INTENTO_ALTERAR_AUDITORIA', 'Intento de alterar la auditoría'
        TRIGGERS_AUDITORIA_AUSENTES = 'TRIGGERS_AUDITORIA_AUSENTES', 'Protección de la auditoría desactivada'
        EVIDENCIA_INFECTADA = 'EVIDENCIA_INFECTADA', 'Evidencia bloqueada por el antivirus'

    tipo = models.CharField(max_length=40, choices=Tipo.choices, db_index=True)
    detalle = models.TextField()
    usuario = models.ForeignKey(
        Usuario, on_delete=models.PROTECT, null=True, blank=True, related_name='eventos_seguridad',
    )
    ip_origen = models.GenericIPAddressField(null=True, blank=True)
    clave_agrupacion = models.CharField(max_length=200, blank=True, default='', db_index=True)
    alertado = models.BooleanField(default=False, help_text='Se envió correo a ALERTAS_EMAIL.')
    creado_en = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ['-creado_en', '-pk']
        verbose_name = 'Evento de seguridad'
        verbose_name_plural = 'Eventos de seguridad'

    def __str__(self):
        return f'{self.get_tipo_display()} ({self.creado_en:%d/%m/%Y %H:%M})'


class IncidenteSeguridad(models.Model):
    """Incidente de ciberseguridad y su ciclo de reporte al CSIRT Nacional."""

    PLAZOS = {
        'alerta_temprana': timedelta(hours=3),
        'actualizacion': timedelta(hours=72),
        'informe_final': timedelta(days=15),
    }
    NOMBRES_HITO = {
        'alerta_temprana': 'Alerta temprana (3 horas)',
        'actualizacion': 'Actualización: evaluación, gravedad, impacto e IoC (72 horas)',
        'informe_final': 'Informe final (15 días corridos)',
    }
    CAMPO_ENVIO = {
        'alerta_temprana': 'alerta_temprana_enviada_en',
        'actualizacion': 'actualizacion_enviada_en',
        'informe_final': 'informe_final_enviado_en',
    }

    class Categoria(models.TextChoices):
        # Referencial: ajustar a la taxonomía oficial de incidentes de la ANCI.
        ACCESO_NO_AUTORIZADO = 'ACCESO_NO_AUTORIZADO', 'Acceso no autorizado o intrusión'
        CODIGO_MALICIOSO = 'CODIGO_MALICIOSO', 'Código malicioso (malware, ransomware)'
        DISPONIBILIDAD = 'DISPONIBILIDAD', 'Afectación de disponibilidad (DoS, caída)'
        FUGA_INFORMACION = 'FUGA_INFORMACION', 'Fuga o exposición de información'
        FRAUDE = 'FRAUDE', 'Fraude o suplantación (phishing)'
        VULNERABILIDAD = 'VULNERABILIDAD', 'Explotación de una vulnerabilidad'
        OTRO = 'OTRO', 'Otro'

    class Severidad(models.TextChoices):
        BAJA = 'BAJA', 'Baja'
        MEDIA = 'MEDIA', 'Media'
        ALTA = 'ALTA', 'Alta'
        CRITICA = 'CRITICA', 'Crítica'

    class Estado(models.TextChoices):
        ABIERTO = 'ABIERTO', 'Abierto'
        CONTENIDO = 'CONTENIDO', 'Contenido'
        CERRADO = 'CERRADO', 'Cerrado'

    codigo = models.CharField(max_length=20, unique=True, editable=False)
    titulo = models.CharField(max_length=200, verbose_name='Título')
    descripcion = models.TextField(verbose_name='Descripción de lo ocurrido')
    categoria = models.CharField(max_length=30, choices=Categoria.choices, verbose_name='Categoría')
    severidad = models.CharField(max_length=10, choices=Severidad.choices, default=Severidad.MEDIA)
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.ABIERTO)
    detectado_en = models.DateTimeField(
        default=timezone.now, verbose_name='Detectado el',
        help_text='Los plazos de reporte corren desde que se tiene conocimiento del incidente.',
    )
    ocurrido_en = models.DateTimeField(null=True, blank=True, verbose_name='Ocurrido el (estimado)')
    # Criterios de efecto significativo (Ley 21.663): si alguno se cumple, se reporta.
    afecta_continuidad = models.BooleanField(default=False, verbose_name='Interrumpe la continuidad del servicio')
    afecta_personas = models.BooleanField(
        default=False, verbose_name='Afecta la integridad física o la salud de las personas',
    )
    afecta_datos_personales = models.BooleanField(default=False, verbose_name='Afecta sistemas con datos personales')
    sistemas_afectados = models.TextField(blank=True, default='', verbose_name='Sistemas afectados')
    impacto = models.TextField(blank=True, default='', verbose_name='Evaluación de gravedad e impacto')
    indicadores_compromiso = models.TextField(blank=True, default='', verbose_name='Indicadores de compromiso (IoC)')
    medidas_contencion = models.TextField(blank=True, default='', verbose_name='Medidas de contención y mitigación')
    causa_raiz = models.TextField(blank=True, default='', verbose_name='Causa raíz y lecciones aprendidas')
    folio_csirt = models.CharField(max_length=60, blank=True, default='', verbose_name='Folio del reporte en la ANCI')
    alerta_temprana_enviada_en = models.DateTimeField(null=True, blank=True)
    actualizacion_enviada_en = models.DateTimeField(null=True, blank=True)
    informe_final_enviado_en = models.DateTimeField(null=True, blank=True)
    eventos = models.ManyToManyField(EventoSeguridad, blank=True, related_name='incidentes')
    alertas_enviadas = models.JSONField(default=list, blank=True, editable=False)
    registrado_por = models.ForeignKey(Usuario, on_delete=models.PROTECT, related_name='incidentes_registrados')
    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)
    cerrado_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-detectado_en', '-pk']
        verbose_name = 'Incidente de seguridad'
        verbose_name_plural = 'Incidentes de seguridad'
        constraints = [
            check_estado('incidenteseguridad', ['ABIERTO', 'CONTENIDO', 'CERRADO']),
        ]

    def __str__(self):
        return f'{self.codigo} - {self.titulo}'

    @property
    def requiere_reporte(self):
        """Efecto significativo: debe reportarse al CSIRT Nacional."""
        return self.afecta_continuidad or self.afecta_personas or self.afecta_datos_personales

    def vence(self, hito):
        return self.detectado_en + self.PLAZOS[hito]

    def enviado_en(self, hito):
        return getattr(self, self.CAMPO_ENVIO[hito])

    def estado_hito(self, hito, ahora=None):
        """ENVIADO, VENCIDO, POR_VENCER (último cuarto del plazo), PENDIENTE o NO_APLICA."""
        if not self.requiere_reporte:
            return 'NO_APLICA'
        if self.enviado_en(hito):
            return 'ENVIADO'
        ahora = ahora or timezone.now()
        vence = self.vence(hito)
        if ahora > vence:
            return 'VENCIDO'
        if vence - ahora <= self.PLAZOS[hito] / 4:
            return 'POR_VENCER'
        return 'PENDIENTE'

    def hitos(self, ahora=None):
        return [
            {
                'clave': hito, 'nombre': self.NOMBRES_HITO[hito], 'vence': self.vence(hito),
                'enviado_en': self.enviado_en(hito), 'estado': self.estado_hito(hito, ahora),
            }
            for hito in self.PLAZOS
        ]

    def save(self, *args, **kwargs):
        if not self.codigo:
            anio = timezone.localdate().year
            ultimo = (
                type(self).objects.filter(codigo__startswith=f'INC-{anio}-')
                .order_by('-codigo').values_list('codigo', flat=True).first()
            )
            numero = int(ultimo.rsplit('-', 1)[1]) + 1 if ultimo else 1
            self.codigo = f'INC-{anio}-{numero:04d}'
        if self.estado == self.Estado.CERRADO and not self.cerrado_en:
            self.cerrado_en = timezone.now()
        elif self.estado != self.Estado.CERRADO:
            self.cerrado_en = None
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('Por normativa los incidentes no se eliminan; ciérralos.')


class AccionIncidente(models.Model):
    """Bitácora de acciones de un incidente (registro del SGSI). No se edita ni se borra."""

    incidente = models.ForeignKey(IncidenteSeguridad, on_delete=models.PROTECT, related_name='acciones')
    autor = models.ForeignKey(Usuario, on_delete=models.PROTECT, related_name='acciones_incidentes')
    texto = models.TextField()
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['creado_en', 'pk']
        verbose_name = 'Acción sobre un incidente'
        verbose_name_plural = 'Acciones sobre incidentes'

    def save(self, *args, **kwargs):
        if self.pk and not self._state.adding:
            raise ValidationError('La bitácora del incidente no se modifica: registra una nueva acción.')
        super().save(*args, **kwargs)


# =============================================================================
# COMUNICACIÓN ENTRE DELEGACIONES Y COORDINACIÓN (COL-06, HU-24)
# =============================================================================
class ConsultaInterna(models.Model):
    """Hilo de consulta entre una delegación y otra delegación o la coordinación.

    Reemplaza la comunicación informal de la matriz (diapositiva 20): queda con
    autor, fecha y referencia al registro, y nunca se borra.
    """

    class Estado(models.TextChoices):
        ABIERTA = 'ABIERTA', 'Abierta'
        RESUELTA = 'RESUELTA', 'Resuelta'

    asunto = models.CharField(max_length=200, verbose_name='Asunto')
    autor = models.ForeignKey(Usuario, on_delete=models.PROTECT, related_name='consultas_creadas')
    delegacion_origen = models.ForeignKey(
        Delegacion, on_delete=models.PROTECT, null=True, blank=True,
        related_name='consultas_enviadas', verbose_name='Delegación de origen',
    )
    delegacion_destino = models.ForeignKey(
        Delegacion, on_delete=models.PROTECT, null=True, blank=True,
        related_name='consultas_recibidas', verbose_name='Destino',
        help_text='Vacío = coordinación del sistema.',
    )
    referencia = models.CharField(
        max_length=120, blank=True, default='', verbose_name='Registro relacionado',
        help_text='Opcional: código de actividad, N° de compromiso o caso.',
    )
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.ABIERTA)
    creada_en = models.DateTimeField(auto_now_add=True)
    resuelta_en = models.DateTimeField(null=True, blank=True)
    resuelta_por = models.ForeignKey(
        Usuario, on_delete=models.PROTECT, null=True, blank=True, related_name='consultas_resueltas',
    )

    class Meta:
        ordering = ['-creada_en', '-pk']
        verbose_name = 'Consulta interna'
        verbose_name_plural = 'Consultas internas'
        constraints = [
            check_estado('consultainterna', ['ABIERTA', 'RESUELTA']),
        ]

    def __str__(self):
        return f'Consulta #{self.pk}: {self.asunto}'

    @property
    def destino_texto(self):
        return self.delegacion_destino.nombre if self.delegacion_destino_id else 'Coordinación del sistema'


class MensajeConsulta(models.Model):
    consulta = models.ForeignKey(ConsultaInterna, on_delete=models.PROTECT, related_name='mensajes')
    autor = models.ForeignKey(Usuario, on_delete=models.PROTECT, related_name='mensajes_consulta')
    texto = models.TextField()
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['creado_en', 'pk']
        verbose_name = 'Mensaje de consulta'
        verbose_name_plural = 'Mensajes de consultas'

    def save(self, *args, **kwargs):
        if self.pk and not self._state.adding:
            raise ValidationError('Los mensajes de una consulta no se modifican.')
        self.texto = (self.texto or '').strip()
        if not self.texto:
            raise ValidationError({'texto': 'El mensaje no puede estar vacío.'})
        super().save(*args, **kwargs)


# =============================================================================
# CATASTRO TERRITORIAL (CTX-01: organizaciones, infraestructura crítica, riesgos)
# =============================================================================
class ElementoCatastro(models.Model):
    """Elemento del catastro territorial de una delegación (contexto institucional, p. 7)."""

    class Tipo(models.TextChoices):
        INFRAESTRUCTURA = 'INFRAESTRUCTURA', 'Infraestructura crítica'
        RIESGO = 'RIESGO', 'Riesgo territorial'
        EQUIPAMIENTO = 'EQUIPAMIENTO', 'Equipamiento comunitario'
        REQUERIMIENTO = 'REQUERIMIENTO', 'Requerimiento ciudadano recurrente'

    class Nivel(models.TextChoices):
        BAJO = 'BAJO', 'Bajo'
        MEDIO = 'MEDIO', 'Medio'
        ALTO = 'ALTO', 'Alto'

    tipo = models.CharField(max_length=20, choices=Tipo.choices, verbose_name='Tipo')
    nombre = models.CharField(max_length=200, verbose_name='Nombre')
    delegacion = models.ForeignKey(
        Delegacion, on_delete=models.PROTECT, related_name='catastro', verbose_name='Delegación',
    )
    territorio = models.CharField(max_length=150, blank=True, default='', verbose_name='Territorio / sector')
    direccion = models.CharField(max_length=255, blank=True, default='', verbose_name='Dirección o referencia')
    descripcion = models.TextField(blank=True, default='', verbose_name='Descripción')
    nivel_criticidad = models.CharField(
        max_length=10, choices=Nivel.choices, default=Nivel.MEDIO, verbose_name='Nivel de criticidad',
    )
    latitud = models.FloatField(null=True, blank=True)
    longitud = models.FloatField(null=True, blank=True)
    activo = models.BooleanField(default=True, verbose_name='Vigente')
    actualizado_en = models.DateTimeField(auto_now=True)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['delegacion__nombre', 'tipo', 'nombre']
        verbose_name = 'Elemento del catastro territorial'
        verbose_name_plural = 'Catastro territorial'

    def __str__(self):
        return f'{self.get_tipo_display()}: {self.nombre}'

    @property
    def resumen_mantenedor(self):
        partes = [self.get_tipo_display(), self.delegacion.nombre if self.delegacion_id else '']
        if self.territorio:
            partes.append(self.territorio)
        partes.append(f'criticidad {self.get_nivel_criticidad_display().lower()}')
        return ' · '.join(p for p in partes if p)


# =============================================================================
# REGALOS NIÑOS (hoja «REGALOS NIÑOS» de la matriz SGR)
# =============================================================================
def normalizar_rut_menor(valor):
    """RUT del menor en formato único 12.345.678-K.

    El formulario municipal pide anteponer un cero si el RUT tiene menos de 8
    dígitos (01234567-8); aquí se aceptan ambas formas, con o sin puntos.
    """
    texto = (valor or '').strip().replace('.', '').replace(' ', '').upper()
    if '-' not in texto and len(texto) >= 2:
        texto = f'{texto[:-1]}-{texto[-1]}'
    cuerpo, _, dv = texto.partition('-')
    cuerpo = cuerpo.lstrip('0')
    return normalize_chilean_rut(f'{cuerpo}-{dv}')


class CampanaRegalos(models.Model):
    """Actividad de entrega de regalos a niños y niñas (Navidad, Día del Niño, Aniversario)."""

    class Tipo(models.TextChoices):
        NAVIDAD = 'NAVIDAD', 'Navidad'
        DIA_NINO = 'DIA_NINO', 'Día del Niño'
        ANIVERSARIO = 'ANIVERSARIO', 'Aniversario'

    nombre = models.CharField(max_length=150, unique=True, verbose_name='Nombre')
    tipo = models.CharField(max_length=15, choices=Tipo.choices, verbose_name='Tipo de actividad')
    anio = models.PositiveSmallIntegerField(verbose_name='Año')
    fecha_cierre_inscripcion = models.DateField(
        null=True, blank=True, verbose_name='Cierre de inscripciones',
        help_text='Desde el día siguiente no se aceptan nuevas inscripciones.',
    )
    activa = models.BooleanField(default=True, verbose_name='Activa')
    creada_por = models.ForeignKey(
        Usuario, on_delete=models.PROTECT, null=True, blank=True, related_name='campanas_regalos_creadas',
    )
    creada_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-anio', 'tipo', 'nombre']
        verbose_name = 'Campaña de regalos'
        verbose_name_plural = 'Campañas de regalos'

    def __str__(self):
        return self.nombre

    @property
    def inscripcion_abierta(self):
        return bool(
            self.activa
            and (not self.fecha_cierre_inscripcion or timezone.localdate() <= self.fecha_cierre_inscripcion)
        )


class InscripcionRegalo(models.Model):
    """
    Niño o niña inscrito en una campaña de regalos.

    Regla del curso: al elegir la unidad municipal, la inscripción queda a nombre
    del delegado municipal de esa delegación (lo asigna el sistema). Un mismo
    RUT no puede inscribirse dos veces en la misma campaña, aunque lo intente
    otra delegación: el sistema indica quién lo inscribió. No se borra: se anula.
    """

    class OtraUnidad(models.TextChoices):
        GABINETE = 'GABINETE', 'Gabinete'
        DIDECO = 'DIDECO', 'DIDECO'
        FAMILIA = 'FAMILIA', 'Departamento de la Familia'
        OTRA = 'OTRA', 'Otra unidad'

    class RangoEdad(models.TextChoices):
        R0_2 = '0-2', '0 a 2 años'
        R3_5 = '3-5', '3 a 5 años'
        R6_8 = '6-8', '6 a 8 años'
        R9_10 = '9-10', '9 a 10 años'
        OTRO = 'OTRO', 'Otra edad'

    class Genero(models.TextChoices):
        MASCULINO = 'M', 'Masculino'
        FEMENINO = 'F', 'Femenino'

    class Estado(models.TextChoices):
        INSCRITO = 'INSCRITO', 'Inscrito'
        ENTREGADO = 'ENTREGADO', 'Regalo entregado'
        ANULADO = 'ANULADO', 'Anulado'

    campana = models.ForeignKey(
        CampanaRegalos, on_delete=models.PROTECT, related_name='inscripciones', verbose_name='Campaña',
    )
    # Unidad municipal que ingresa la solicitud: una delegación u otra unidad.
    delegacion = models.ForeignKey(
        Delegacion, on_delete=models.PROTECT, null=True, blank=True,
        related_name='inscripciones_regalos', verbose_name='Delegación',
    )
    otra_unidad = models.CharField(
        max_length=10, choices=OtraUnidad.choices, blank=True, default='', verbose_name='Otra unidad municipal',
    )
    otra_unidad_detalle = models.CharField(max_length=100, blank=True, default='', verbose_name='¿Cuál unidad?')
    # A nombre de quién queda la inscripción: el delegado de la delegación elegida
    # (o quien registra, si la unidad no es una delegación).
    inscrito_a_nombre_de = models.ForeignKey(
        Usuario, on_delete=models.PROTECT, related_name='inscripciones_regalos_a_su_nombre',
        verbose_name='Inscrito a nombre de',
    )
    nombre_menor = models.CharField(max_length=150, verbose_name='Nombre del menor')
    rut_menor = models.CharField(max_length=15, verbose_name='RUT del menor')
    # Igual al RUT mientras la inscripción no esté anulada; NULL si se anula. La
    # restricción única sobre este campo impide duplicados también en MySQL.
    rut_vigente = models.CharField(max_length=15, null=True, blank=True, editable=False)
    rango_edad = models.CharField(max_length=5, choices=RangoEdad.choices, verbose_name='Rango de edad')
    edad_otra = models.CharField(max_length=30, blank=True, default='', verbose_name='Edad (si es otra)')
    genero = models.CharField(max_length=1, choices=Genero.choices, verbose_name='Género')
    folio_rsh = models.CharField(max_length=20, verbose_name='N° de folio de la cartola RSH')
    tramo_rsh = models.PositiveSmallIntegerField(verbose_name='Tramo RSH (%)')
    organizacion = models.ForeignKey(
        'OrganizacionComunitaria', on_delete=models.PROTECT, null=True, blank=True,
        related_name='inscripciones_regalos', verbose_name='JJ.VV. u organización (registro)',
    )
    organizacion_texto = models.CharField(
        max_length=255, blank=True, default='', verbose_name='JJ.VV. u organización que solicita',
    )
    telefono_contacto = models.CharField(
        max_length=15, validators=[validate_chilean_phone], verbose_name='Teléfono de contacto',
    )
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.INSCRITO)
    registrado_por = models.ForeignKey(
        Usuario, on_delete=models.PROTECT, related_name='inscripciones_regalos_registradas',
    )
    registrado_en = models.DateTimeField(auto_now_add=True)
    entregado_en = models.DateTimeField(null=True, blank=True)
    entregado_por = models.ForeignKey(
        Usuario, on_delete=models.SET_NULL, null=True, blank=True, related_name='regalos_entregados',
    )
    anulado_en = models.DateTimeField(null=True, blank=True)
    anulado_por = models.ForeignKey(
        Usuario, on_delete=models.SET_NULL, null=True, blank=True, related_name='inscripciones_regalos_anuladas',
    )
    motivo_anulacion = models.TextField(blank=True, default='')

    class Meta:
        ordering = ['-registrado_en', '-pk']
        verbose_name = 'Inscripción de regalo'
        verbose_name_plural = 'Inscripciones de regalos'
        constraints = [
            models.UniqueConstraint(fields=['campana', 'rut_vigente'], name='uniq_regalo_rut_por_campana'),
            check_estado('inscripcionregalo', ['INSCRITO', 'ENTREGADO', 'ANULADO']),
        ]

    def __str__(self):
        return f'{self.nombre_menor} ({self.campana})'

    @property
    def unidad_nombre(self):
        if self.delegacion_id:
            return self.delegacion.nombre
        if self.otra_unidad == self.OtraUnidad.OTRA and self.otra_unidad_detalle:
            return self.otra_unidad_detalle
        return self.get_otra_unidad_display()

    @property
    def organizacion_nombre(self):
        return self.organizacion.nombre if self.organizacion_id else self.organizacion_texto

    @staticmethod
    def delegado_de(delegacion):
        return (
            Usuario.objects.filter(rol=Usuario.Rol.DELEGADO, delegacion=delegacion, is_active=True)
            .order_by('pk').first()
        )

    def asignar_responsable(self, registrante):
        """La inscripción queda a nombre del delegado de la unidad elegida."""
        if self.delegacion_id:
            delegado = self.delegado_de(self.delegacion)
            if not delegado:
                raise ValidationError({
                    'delegacion': f'La {self.delegacion.nombre} no tiene un delegado activo: '
                                  'regístralo antes de inscribir.',
                })
            self.inscrito_a_nombre_de = delegado
        else:
            self.inscrito_a_nombre_de = registrante

    def inscripcion_existente(self):
        if not self.campana_id or not self.rut_menor:
            return None
        return (
            type(self).objects.filter(campana_id=self.campana_id, rut_vigente=self.rut_menor)
            .exclude(pk=self.pk)
            .select_related('delegacion', 'inscrito_a_nombre_de')
            .first()
        )

    def clean(self):
        super().clean()
        errores = {}
        try:
            self.rut_menor = normalizar_rut_menor(self.rut_menor)
        except ValidationError as error:
            errores['rut_menor'] = error.messages
        if self.telefono_contacto:
            try:
                self.telefono_contacto = normalize_chilean_phone(self.telefono_contacto)
            except ValidationError as error:
                errores['telefono_contacto'] = error.messages
        if bool(self.delegacion_id) == bool(self.otra_unidad):
            errores['delegacion'] = 'Elige una delegación u otra unidad municipal (solo una).'
        if self.otra_unidad == self.OtraUnidad.OTRA and not self.otra_unidad_detalle.strip():
            errores['otra_unidad_detalle'] = 'Indica cuál es la otra unidad.'
        if self.rango_edad == self.RangoEdad.OTRO and not self.edad_otra.strip():
            errores['edad_otra'] = 'Indica la edad.'
        if self.tramo_rsh is not None and not 0 <= self.tramo_rsh <= 100:
            errores['tramo_rsh'] = 'El tramo RSH es un porcentaje entre 0 y 100.'
        if not (self.organizacion_id or self.organizacion_texto.strip()):
            errores['organizacion_texto'] = 'Indica la JJ.VV. u organización que solicita.'
        if self._state.adding and self.campana_id and not self.campana.inscripcion_abierta:
            errores['campana'] = 'La inscripción de esta campaña está cerrada.'
        if 'rut_menor' not in errores and self.estado != self.Estado.ANULADO:
            existente = self.inscripcion_existente()
            if existente:
                delegado = existente.inscrito_a_nombre_de
                errores['rut_menor'] = (
                    f'RUT ya ingresado por {existente.unidad_nombre} '
                    f'(a nombre de {delegado.get_full_name() or delegado.username}) '
                    f'el {timezone.localtime(existente.registrado_en):%d/%m/%Y}.'
                )
        if errores:
            raise ValidationError(errores)

    def save(self, *args, **kwargs):
        self.rut_vigente = None if self.estado == self.Estado.ANULADO else self.rut_menor
        update_fields = kwargs.get('update_fields')
        if update_fields is not None and 'estado' in update_fields:
            kwargs['update_fields'] = list(set(update_fields) | {'rut_vigente'})
        super().save(*args, **kwargs)

    def anular(self, usuario, motivo):
        motivo = (motivo or '').strip()
        if not motivo:
            raise ValidationError('Indica el motivo de la anulación.')
        if self.estado == self.Estado.ANULADO:
            raise ValidationError('La inscripción ya está anulada.')
        self.estado = self.Estado.ANULADO
        self.anulado_en = timezone.now()
        self.anulado_por = usuario
        self.motivo_anulacion = motivo
        self.save(update_fields=['estado', 'anulado_en', 'anulado_por', 'motivo_anulacion'])

    def marcar_entregado(self, usuario):
        if self.estado != self.Estado.INSCRITO:
            raise ValidationError('Solo se registra la entrega de una inscripción vigente.')
        self.estado = self.Estado.ENTREGADO
        self.entregado_en = timezone.now()
        self.entregado_por = usuario
        self.save(update_fields=['estado', 'entregado_en', 'entregado_por'])
