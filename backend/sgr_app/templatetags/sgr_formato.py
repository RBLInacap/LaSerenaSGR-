"""Filtros de presentación: muestran datos técnicos en lenguaje de las personas usuarias."""
import json

from django import template

register = template.Library()

# Códigos de acción de la auditoría y su nombre legible. Un código nuevo se muestra igual,
# sin guiones bajos y con mayúscula inicial.
ACCIONES = {
    'CREACION': 'Creación',
    'CREAR': 'Creación',
    'MODIFICACION': 'Modificación',
    'ELIMINACION': 'Eliminación',
    'APROBACION': 'Aprobación',
    'LOGIN': 'Inicio de sesión',
    'INICIO_SESION': 'Inicio de sesión',
    'ACCESO_DENEGADO': 'Acceso denegado',
    'VALIDAR_EVIDENCIA': 'Validación de evidencia',
    'BAJA_LOGICA': 'Desactivación',
    'REACTIVACION': 'Reactivación',
    'CAMBIO_ESTADO': 'Cambio de estado',
    'CAMBIO_ESTADO_COMPROMISO': 'Cambio de estado de compromiso',
    'CAMBIO_ESTADO_AUTOMATICO_COMPROMISO': 'Cambio automático de compromiso',
    'CREAR_COMPROMISO': 'Nuevo compromiso',
    'ANULAR_COMPROMISO': 'Anulación de compromiso',
    'REACTIVAR_COMPROMISO': 'Reactivación de compromiso',
    'REASIGNAR_ACTUALIZAR_COMPROMISO': 'Reasignación de compromiso',
    'ADJUNTAR_EVIDENCIA_COMPROMISO': 'Evidencia de compromiso',
    'AVISO_VECINO_COMPROMISO': 'Aviso al vecino',
    'ANULAR_ACTIVIDAD': 'Anulación de actividad',
    'REGISTRO_TODO_EN_UNO': 'Registro de actividad',
    'REGISTRO_ACTIVIDAD_TERRENO': 'Registro en terreno',
    'REGISTRAR_ATENCION_SOCIAL': 'Atención social',
    'CREAR_AJUSTE_INCENTIVO': 'Ajuste de incentivo',
    'REABRIR_PERIODO': 'Reapertura de período',
    'VERSIONAR_PARAMETROS_PERIODO': 'Parámetros del período',
    'REPLICAR_PONDERACION_ITEM': 'Réplica de ponderación',
    'CONFIGURAR_REGLA_ALERTA': 'Regla de alerta',
    'REVISAR_ALERTA': 'Revisión de alerta',
    'INTENTO_ALTERAR_AUDITORIA': 'Intento de alterar la auditoría',
    'INTENTO_ALTERACION': 'Intento de alteración',
    'REPORTE_CSIRT_INCIDENTE': 'Reporte al CSIRT',
    'RENOVAR_ACCESO_FUNCIONARIO': 'Renovación de acceso',
    'CARGAR_MATRIZ_MUNICIPAL': 'Carga de la matriz municipal',
}

# Tono de la insignia según el tipo de acción.
TONO_RIESGO = {'ACCESO_DENEGADO', 'INTENTO_ALTERAR_AUDITORIA', 'INTENTO_ALTERACION', 'ELIMINACION'}
TONO_ALTA = {'CREACION', 'CREAR', 'CREAR_COMPROMISO', 'APROBACION', 'VALIDAR_EVIDENCIA'}


@register.filter
def accion_legible(codigo):
    codigo = str(codigo or '')
    if codigo in ACCIONES:
        return ACCIONES[codigo]
    texto = codigo.replace('_', ' ').strip().lower()
    return texto[:1].upper() + texto[1:]


@register.filter
def tono_accion(codigo):
    """Clase de la insignia: riesgo en rojo, altas y aprobaciones en verde, el resto neutro."""
    if codigo in TONO_RIESGO:
        return 'badge-rojo'
    if codigo in TONO_ALTA:
        return 'badge-verde'
    return 'bg-secondary'


def _texto(valor):
    if isinstance(valor, (dict, list)):
        return json.dumps(valor, ensure_ascii=False)
    if valor in (None, ''):
        return '—'
    return str(valor)


@register.filter
def pares_auditoria(valor):
    """Convierte el JSON de un registro de auditoría en pares (campo, valor) legibles."""
    if valor in (None, '', {}, []):
        return []
    if isinstance(valor, dict):
        return [(str(clave).replace('_', ' '), _texto(dato)) for clave, dato in valor.items()]
    return [('', _texto(valor))]
