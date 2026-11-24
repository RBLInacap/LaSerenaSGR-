"""Exportación de informes a CSV y Excel (RF-033, HU-20, RNF-016).

Todo archivo exportado lleva un encabezado con el título, la fecha de generación
y los filtros aplicados, seguido de la tabla con encabezados legibles. Las celdas
que podrían interpretarse como fórmula se neutralizan en ambos formatos.
"""
import csv
from io import BytesIO

from django.http import HttpResponse
from django.utils import timezone

FORMATOS_EXPORTACION = ('csv', 'xlsx')
_INICIOS_FORMULA = ('=', '+', '-', '@', chr(9), chr(13))
CONTENT_TYPE_XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
_PROHIBIDOS_HOJA = '[]:*?/\\'


def celda_segura(valor):
    """Evita que un texto ingresado por usuarios se ejecute como fórmula en Excel."""
    if valor is None:
        return ''
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        return valor
    texto = str(valor)
    if texto and texto[0] in _INICIOS_FORMULA:
        return f"'{texto}"
    return texto


def texto_filtros(filtros):
    if isinstance(filtros, str):
        return filtros
    return '; '.join(f'{clave}={valor if valor not in (None, "") else "todos"}' for clave, valor in filtros.items())


def respuesta_exportacion(formato, nombre_base, titulo, filtros, encabezados, filas):
    """Devuelve el HttpResponse con el archivo CSV o XLSX listo para descargar."""
    generado = timezone.localtime()
    nombre = f'{nombre_base}_{generado:%Y%m%d_%H%M}'
    filtros_texto = texto_filtros(filtros) or 'sin filtros'
    filas = [[celda_segura(valor) for valor in fila] for fila in filas]
    if formato == 'xlsx':
        return _respuesta_xlsx(nombre, titulo, generado, filtros_texto, encabezados, filas)
    respuesta = HttpResponse(content_type='text/csv; charset=utf-8')
    respuesta['Content-Disposition'] = f'attachment; filename="{nombre}.csv"'
    respuesta.write('﻿')
    escritor = csv.writer(respuesta)
    escritor.writerow([titulo, 'Generado', generado.isoformat()])
    escritor.writerow(['Filtros', filtros_texto])
    escritor.writerow(encabezados)
    escritor.writerows(filas)
    return respuesta


def _respuesta_xlsx(nombre, titulo, generado, filtros_texto, encabezados, filas):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    libro = Workbook()
    hoja = libro.active
    # Excel no admite []:*?/\ en el nombre de la hoja (máximo 31 caracteres).
    hoja.title = (''.join(c for c in (titulo or 'Informe') if c not in _PROHIBIDOS_HOJA).strip() or 'Informe')[:31]
    hoja.append([titulo])
    hoja['A1'].font = Font(bold=True, size=13)
    hoja.append(['Generado', generado.strftime('%d/%m/%Y %H:%M')])
    hoja.append(['Filtros', filtros_texto])
    hoja.append([])
    hoja.append(list(encabezados))
    fila_encabezado = hoja.max_row
    relleno = PatternFill('solid', fgColor='B30000')
    for celda in hoja[fila_encabezado]:
        celda.font = Font(bold=True, color='FFFFFF')
        celda.fill = relleno
        celda.alignment = Alignment(vertical='center', wrap_text=True)
    for fila in filas:
        hoja.append(fila)
        for celda in hoja[hoja.max_row]:
            # Un texto que empieza con "=" se guarda como texto, nunca como fórmula.
            if isinstance(celda.value, str) and celda.value.startswith('='):
                celda.data_type = 's'
    hoja.freeze_panes = hoja.cell(row=fila_encabezado + 1, column=1)
    for indice, encabezado in enumerate(encabezados, start=1):
        largo = max(
            [len(str(encabezado))]
            + [len(str(fila[indice - 1])) for fila in filas[:500] if indice - 1 < len(fila)]
        )
        hoja.column_dimensions[get_column_letter(indice)].width = min(max(12, largo + 2), 60)
    buffer = BytesIO()
    libro.save(buffer)
    respuesta = HttpResponse(buffer.getvalue(), content_type=CONTENT_TYPE_XLSX)
    respuesta['Content-Disposition'] = f'attachment; filename="{nombre}.xlsx"'
    return respuesta
