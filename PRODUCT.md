# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

- **Funcionarios municipales** de las delegaciones territoriales: registran su actividad diaria, evidencias fotográficas y compromisos con vecinos. Trabajan en computador y también desde el celular en terreno.
- **Delegados**: siguen y validan el trabajo de su delegación (evidencias, compromisos, casos sociales).
- **Coordinadores y administradores**: siguen el cumplimiento de toda la comuna en paneles, semáforo e informes, y mantienen los catálogos (metas, períodos, ítems, funcionarios). Trabajan sobre todo en computador.
- **Usuarios de consulta**: solo lectura dentro de su ámbito.

El uso es mixto: escritorio en la oficina y celular en terreno (confirmado por el equipo).

## Product Purpose

Sistema de Gestión de Resultados (Matriz SGR) de la Ilustre Municipalidad de La Serena. Registra actividades, evidencias, compromisos (tubo de trabajo), casos y atenciones sociales, y mide el cumplimiento de metas por funcionario y delegación en trimestres, con un semáforo de avance. El éxito es que cada funcionario sepa qué le falta para cumplir y que la coordinación vea a tiempo qué delegación o compromiso está atrasado.

## Positioning

Es una herramienta interna hecha a la medida de la organización territorial de La Serena: delegaciones, territorios, metas por funcionario, semáforo trimestral e incentivos. No es un sistema genérico de tareas.

## Operating Context

- Trabajo diario en oficinas municipales y en terreno (visitas a vecinos, juntas de vecinos, organizaciones).
- Seguimiento por trimestre: contador de días al cierre, metas a la fecha y semáforo.
- Exportación de planillas a CSV y Excel; informes y auditoría.
- Empezó como proyecto académico (Ingeniería de Software, Inacap) y se va a implementar de verdad en la Municipalidad.

## Capabilities and Constraints

- Django 5.2 con plantillas del servidor, Bootstrap 5.3 y Bootstrap Icons por CDN; JavaScript propio en `backend/static/js/paginas/`. La política de seguridad (CSP) no admite JavaScript en línea.
- Permisos por rol según `docs/MATRIZ_PERMISOS.md` (verificada por pruebas automáticas).
- Términos propios que se mantienen: tubo de trabajo, semáforo, delegación, territorio, compromiso, evidencia, período de medición, mantenedores.
- No se cambian textos ni contenido sin aprobación del equipo; los cambios de diseño se hacen sin tocar la copia.
- Indefinido: dominio y fecha de puesta en producción.

## Brand Commitments

- Identidad tomada del portal laserena.cl: rojo municipal, escudo y logotipo oficiales, estilo institucional. No hay manual de marca oficial; la referencia es el portal (confirmado por el equipo).
- Nombre en pantalla: "Matriz SGR" / "Sistema de Gestión de Resultados", de la Ilustre Municipalidad de La Serena.
- Activos en `backend/static/img/`: escudo y texto horizontales en blanco, logo de La Serena, ilustración del faro y de los queltehues.
- Pie institucional con Transparencia Activa, Ley del Lobby y política de privacidad del portal municipal.

## Evidence on Hand

- Datos de demostración locales (`python manage.py poblar_sgr`); no hay datos reales en el repositorio.
- No hay testimonios, cifras públicas ni fotografías propias de terreno: no inventarlos.

## Product Principles

1. El funcionario en terreno es tan importante como la coordinación en la oficina: todo flujo de registro tiene que funcionar bien en un celular.
2. El estado del trabajo se ve de un vistazo (semáforo, vencidos, pendientes) antes que el detalle.
3. Institucional y confiable antes que llamativo: es una herramienta pública de la Municipalidad.
4. Un mismo término y un mismo patrón para lo mismo en todo el sistema.

## Accessibility & Inclusion

- Objetivo WCAG 2.1 AA (requisito no funcional RNF-012 en el código): contraste de texto ≥ 4,5:1, foco visible, botones de al menos 24 px (44 px en pantallas táctiles), respeto de "reducir movimiento".
- Interfaz en español de Chile.
