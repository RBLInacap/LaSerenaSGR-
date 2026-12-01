"""R7 (Actividad 5): paginación de la API sin cambiar el formato de la respuesta.

El cuerpo sigue siendo una lista JSON, como antes, para no romper a quienes ya
usan la API; los datos de paginación van en encabezados HTTP:

- `X-Total-Count`: total de registros del filtro.
- `Link`: enlaces `rel="next"` y `rel="prev"` (RFC 8288).

Parámetros: `?page=N` y `?por_pagina=N` (máximo 500; 100 por defecto).
"""

from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response


class PaginacionPorEncabezados(PageNumberPagination):
    page_size = 100
    page_size_query_param = 'por_pagina'
    max_page_size = 500

    def get_paginated_response(self, data):
        enlaces = [
            f'<{url}>; rel="{relacion}"'
            for url, relacion in ((self.get_next_link(), 'next'), (self.get_previous_link(), 'prev'))
            if url
        ]
        encabezados = {'X-Total-Count': str(self.page.paginator.count)}
        if enlaces:
            encabezados['Link'] = ', '.join(enlaces)
        return Response(data, headers=encabezados)

    def get_paginated_response_schema(self, schema):
        return schema
