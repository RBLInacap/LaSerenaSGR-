---
name: Matriz SGR — Ilustre Municipalidad de La Serena
description: Sistema de Gestión de Resultados; herramienta interna para funcionarios, delegados y coordinación.
colors:
  carmesi-la-serena: "#B30000"
  carmesi-oscuro: "#800000"
  carmesi-claro: "#CC1A1A"
  carmesi-suave: "#FDF2F4"
  teja: "#B33D00"
  teja-oscuro: "#8A3000"
  teja-suave: "#FFF4EC"
  naranjo: "#E08000"
  dorado-heraldico: "#C8963E"
  amarillo-acento: "#FDE68A"
  fondo-limpio: "#F4F2F2"
  blanco: "#FFFFFF"
  fondo-tabla: "#FAF8F8"
  gris-calido: "#EEEAEA"
  borde-suave: "#E5E0E0"
  borde-pestana: "#DAD3D3"
  borde-medio: "#CFC7C7"
  texto-oscuro: "#221E1E"
  texto-secundario: "#463F3F"
  texto-mutado: "#615A5A"
  gris-calido-texto: "#3A3434"
  icono-mutado: "#8A8080"
  pie-oscuro: "#1A1A1A"
  semaforo-verde: "#16A34A"
  semaforo-ambar: "#D97706"
typography:
  headline:
    fontFamily: "Source Sans 3, system-ui, -apple-system, sans-serif"
    fontSize: "1.6rem"
    fontWeight: 700
    lineHeight: 1.2
    letterSpacing: "0"
  title:
    fontFamily: "Source Sans 3, system-ui, -apple-system, sans-serif"
    fontSize: "1.25rem"
    fontWeight: 700
    lineHeight: 1.25
  body:
    fontFamily: "Source Sans 3, system-ui, -apple-system, sans-serif"
    fontSize: "1rem"
    fontWeight: 400
    lineHeight: 1.5
    letterSpacing: "0"
  cifra-principal:
    fontFamily: "Source Sans 3, system-ui, -apple-system, sans-serif"
    fontSize: "2.5rem"
    fontWeight: 700
    lineHeight: 1.15
  cifra:
    fontFamily: "Source Sans 3, system-ui, -apple-system, sans-serif"
    fontSize: "1.75rem"
    fontWeight: 700
    lineHeight: 1.15
  small:
    fontFamily: "Source Sans 3, system-ui, -apple-system, sans-serif"
    fontSize: "0.875rem"
    fontWeight: 400
    lineHeight: 1.45
  label:
    fontFamily: "Source Sans 3, system-ui, -apple-system, sans-serif"
    fontSize: "0.8rem"
    fontWeight: 600
    letterSpacing: "0.02em"
  overline:
    fontFamily: "Source Sans 3, system-ui, -apple-system, sans-serif"
    fontSize: "0.72rem"
    fontWeight: 700
    letterSpacing: "0.04em"
rounded:
  badge: "4px"
  chico: "6px"
  radio: "8px"
  pestana: "0.7rem"
  pildora: "999px"
spacing:
  xs: "0.25rem"
  sm: "0.5rem"
  md: "1rem"
  lg: "1.5rem"
  xl: "3rem"
components:
  button-primary:
    backgroundColor: "{colors.carmesi-la-serena}"
    textColor: "{colors.blanco}"
    rounded: "{rounded.chico}"
  button-primary-hover:
    backgroundColor: "{colors.carmesi-oscuro}"
  button-outline:
    backgroundColor: "{colors.blanco}"
    textColor: "{colors.carmesi-la-serena}"
    rounded: "{rounded.chico}"
  button-secondary:
    backgroundColor: "{colors.blanco}"
    textColor: "{colors.texto-secundario}"
    rounded: "{rounded.chico}"
  button-secondary-hover:
    backgroundColor: "{colors.gris-calido}"
    textColor: "{colors.texto-oscuro}"
  input:
    backgroundColor: "{colors.blanco}"
    textColor: "{colors.texto-oscuro}"
    rounded: "{rounded.chico}"
  card:
    backgroundColor: "{colors.blanco}"
    textColor: "{colors.texto-oscuro}"
    rounded: "{rounded.radio}"
  page-header:
    backgroundColor: "{colors.carmesi-la-serena}"
    textColor: "{colors.blanco}"
    rounded: "{rounded.radio}"
    padding: "1.35rem 1.6rem"
  nav-link-active:
    backgroundColor: "{colors.carmesi-la-serena}"
    textColor: "{colors.blanco}"
    rounded: "{rounded.chico}"
  tab-active:
    backgroundColor: "{colors.blanco}"
    textColor: "{colors.carmesi-la-serena}"
    rounded: "{rounded.pestana}"
  tab:
    backgroundColor: "#E8E3E3"
    textColor: "{colors.texto-secundario}"
    rounded: "{rounded.pestana}"
---

# Design System: Matriz SGR

## Overview

**Creative North Star: "La libreta de terreno"**

El SGR es la libreta que el funcionario municipal lleva a la calle y que la coordinación revisa en la oficina: práctica, directa, cálida y sin adornos. Cada pantalla existe para registrar algo rápido o para ver de un vistazo qué falta. La identidad viene del portal laserena.cl (rojo municipal, escudo, faro), pero aplicada con la sobriedad de una herramienta de trabajo, no de un sitio promocional.

Rojo y blanco, los colores de La Serena: hojas blancas sobre un fondo gris casi blanco, bordes finos y texto casi negro. El rojo municipal es la tinta que marca lo importante: la acción principal, dónde estás en el menú, lo atrasado. El encabezado rojo plano con el faro de La Serena es el único momento de presencia institucional en cada pantalla; el resto se mantiene en calma para que los datos se lean. Los queltehues, aves de la zona, acompañan al pie del menú lateral y del pie institucional.

El sistema evita los rasgos que delatan una interfaz generada por IA: degradados, cajas translúcidas, antetítulos de color, botones que saltan al pasar el mouse y filas de tarjetas iguales.

Lo que se rechaza: cualquier cosa que haga ver el sistema como una plantilla genérica de Bootstrap o de panel de administración (grises azulados, azul por defecto, tarjetas iguales en grilla sin jerarquía, íconos decorativos de relleno).

**Key Characteristics:**
- Rojo y blanco; neutros casi puros, sin crema ni grises azulados.
- El rojo municipal es señal, no decoración.
- Un solo momento institucional por pantalla: el encabezado rojo con el faro.
- Todo flujo de registro funciona con el pulgar en un celular.
- Movimiento mínimo y rápido; nada se anima en acciones de todos los días.

## Colors

Paleta del portal laserena.cl: un rojo municipal dominante sobre blanco, tonos teja y naranjo solo para estados y neutros casi puros con un leve tinte rojo.

### Primary
- **Carmesí La Serena** (#B30000): acción principal (botón relleno), ítem activo del menú, links, foco de campos, barra vertical de los títulos de sección, semáforo rojo.
- **Carmesí oscuro** (#800000): estado hover y presionado del botón principal y de los links.
- **Carmesí suave** (#FDF2F4): fondo de hover en el menú lateral y en los links de navegación.

### Secondary
- **Teja** (#B33D00) y **Teja oscuro** (#8A3000) sobre **Teja suave** (#FFF4EC): estado "reprogramado" y avisos informativos.
- **Amarillo acento** (#FDE68A): solo para el texto de advertencia sobre superficies oscuras. Ya no se usa en el encabezado.

### Neutral
- **Fondo limpio** (#F4F2F2): fondo de página, gris casi blanco.
- **Blanco** (#FFFFFF): tarjetas, tablas, campos, menús desplegables y el menú lateral.
- **Fondo de tabla** (#FAF8F8): encabezados de tabla y hover de filas.
- **Gris cálido** (#EEEAEA): hover de botones secundarios y del menú.
- **Borde suave** (#E5E0E0), **Borde de pestaña** (#DAD3D3), **Borde medio** (#CFC7C7): de más tenue a más marcado; tarjetas, pestañas y campos/botones secundarios.
- **Texto oscuro** (#221E1E), **Texto secundario** (#463F3F), **Texto mutado** (#615A5A): jerarquía de texto. **Ícono mutado** (#8A8080): íconos del menú en reposo.
- **Pie oscuro** (#1A1A1A): pie institucional.

### Semáforo
Cada estado se muestra con la **etiqueta del semáforo** (`partials/semaforo_etiqueta.html`, clase `.sgr-luz`): un rectángulo chico sin borde (radio 4px, como las demás insignias) con un punto de color intenso (verde #16A34A, ámbar #D97706, rojo carmesí) y la palabra en un tono oscuro del mismo color, sobre un fondo suave. Sobria para no recargar las tablas, pero se distingue de un vistazo; la palabra dice el estado también a quien no distingue colores. Textos ≥ 7:1 sobre su fondo. Variante grande `.sgr-luz-grande` para el estado global de la ficha personal. El rojo se muestra rojo aunque no haya un período de medición configurado (el aviso amarillo de la pantalla ya lo explica). Las insignias `.badge-verde`, `.badge-ambar`, `.badge-rojo` y `.badge-teja` quedan para otros estados (vencido, realizado, etc.); los puntos `.sgr-punto-*` solo para conteos por color.

### Named Rules
**The Red Signal Rule.** El carmesí marca una sola cosa por zona: la acción principal, el lugar actual o lo atrasado. Si dos cosas rojas compiten en la misma vista, una sobra.

**The Red and White Rule.** Rojo municipal y blanco mandan. Ningún gris azulado de Bootstrap (#495057, #6C757D, azul #0D6EFD) ni tonos crema: todo neutro sale de la familia de arriba.

## Typography

**Fuente única:** Source Sans 3 (400 a 800, Google Fonts), con `system-ui` de respaldo. Sobria y ejecutiva, muy usada en sitios del sector público; es compacta, así que caben bien las tablas y cifras del semáforo, y sus números se alinean en columnas (`tabular-nums`). Una sola familia para todo; la jerarquía la dan el tamaño y el peso, sin espaciado negativo.

### Hierarchy
- **Headline** (700, 1.6rem, 1.2, -0.01em; 1.35rem en celular): el título de cada pantalla, dentro del encabezado rojo o del encabezado compacto.
- **Title** (700, 1.25rem, 1.25): títulos de sección y de tarjeta, con barra roja a la izquierda.
- **Body** (400, 1rem, 1.5, -0.01em): texto general; párrafos del encabezado con un ancho máximo de 72ch.
- **Label** (600, 0.8rem, 0.02em): antetítulo sobre el título y etiquetas de formulario.
- **Overline** (700, 0.72rem, 0.04em, mayúsculas): títulos de grupo en las filas de detalle.
- **Texto chico**: nunca bajo 12 px (`max(0.875em, 12px)`).

## Layout

- Bootstrap 5.3: contenedor fluido, filas y columnas; puntos de quiebre sm 576, md 768, lg 992, xl 1200 y xxl 1400 px.
- Menú lateral de 272 px fijo desde lg (992 px); bajo eso pasa a un panel deslizable (offcanvas) que se abre con el botón de la barra superior.
- Escala de espaciado de Bootstrap (0.25, 0.5, 1, 1.5 y 3rem). El encabezado de página usa 1.35rem × 1.6rem (1.1rem en celular).
- Formularios en un contenedor de hasta 880 px centrado (`.sgr-contenedor-form`).
- Tablas anchas con desplazamiento horizontal; en celular y tablet el N° y las acciones quedan fijos (`.sgr-tabla-fija`).

## Elevation & Depth

Plano con bordes: las capas se separan con bordes finos cálidos y una sombra apenas perceptible, nunca con relieve marcado.

**Shadow Vocabulary:**
- Tarjeta: `0 1px 3px rgba(60, 40, 20, 0.05)`, siempre con borde de 1px #E8E1D9.
- Ítem activo del menú superior: `0 1px 2px rgba(43, 37, 32, 0.2)`.
- Anillo de foco de campos: `0 0 0 0.25rem rgba(179, 0, 0, 0.15)`.

**The Flat Ledger Rule.** Las tarjetas no se elevan al pasar el mouse ni llevan sombras de color: ninguna es un link, y el relieve sugeriría que se pueden clicar.

## Shapes

- Curvas suaves y contenidas: 8px en tarjetas y encabezados, 6px en botones, campos y links del menú, 4px en insignias.
- Pestañas tipo archivador: esquinas redondeadas solo arriba (0.7rem); la pestaña abierta en blanco se une a la hoja de abajo.
- **The Bar Rule.** Una barra vertical roja de 4px a la izquierda marca los títulos de sección y el encabezado compacto, tomada de laserena.cl. Es la única forma de "borde lateral" permitida.

## Components

### Botones
Firmes y legibles. Principal relleno en carmesí con texto blanco (hover carmesí oscuro); contorno carmesí para acciones secundarias importantes; contorno gris (#CFC7C7) para acciones neutras (hover gris cálido). Peso 600, radio de 6px. Al pasar el puntero solo cambian de color (no suben); al presionar se hunden (`scale(0.97)`, 160ms). En pantallas táctiles miden ~44px de alto.

### Campos
Fondo blanco, borde #D6CCC1, texto café oscuro. Al enfocarse: borde carmesí y anillo `rgba(179,0,0,0.15)`. Siempre con etiqueta visible arriba.

### Tarjetas
Hoja blanca, borde #E8E1D9, radio de 8px, sombra mínima. Sin efecto al pasar el mouse.

### Encabezado de página (componente propio)
Banda roja plana (#B30000, sin degradado) con la ilustración del faro al 20% de opacidad abajo a la derecha. Lleva antetítulo blanco al 85%, título blanco y, en los paneles, el contador de días del trimestre: sin caja translúcida, separado del título por una línea blanca fina (a la izquierda en escritorio, arriba en celular), con el número grande y la barra en blanco. Hay una variante compacta para formularios: sin banda, con la barra roja a la izquierda.

### Navegación
Barra superior roja y plana (sin sombra): botón "Menú", escudo y logotipo en blanco, una sola línea separadora antes de "Matriz SGR" (700) y, debajo del nombre, el período activo como texto chico (400, blanco al 85%, sin caja); a la derecha, las iniciales y el nombre del usuario (500). Pesos distintos para que el nombre del sistema mande. Menú lateral blanco: hover gris cálido y la opción activa en rojo municipal sobre carmesí suave (#FDF2F4); submenús con línea guía izquierda. Al pie, los queltehues dibujados en carmesí al 22% (la ilustración blanca se usa como máscara CSS).

### Pestañas tipo archivador
Fondo gris claro (#F1EEEE), pestañas gris (#E8E3E3) y la activa en blanco con una línea roja interior arriba. Cambian al instante, sin fundido.

### Tablas
Fondo blanco, encabezado #FAF8F8 con texto secundario, hover de fila en el mismo tono. Fila de detalle desplegable en #FAF8F8.

### Semáforo e insignias
Luz del semáforo (`.sgr-luz`) para todo estado verde/ámbar/rojo, siempre a través de `partials/semaforo_etiqueta.html`. Insignias con fondo suave, texto oscuro del mismo tono y borde para los demás estados.

### Pie institucional
Franja oscura (#1A1A1A) con borde superior rojo de 3px, escudo en blanco y links a Transparencia Activa, Ley del Lobby y Privacidad.

## Do's and Don'ts

### Do:
- **Do** usar los tokens de `:root` en `base.html` (`var(--carmesi-la-serena)`, `var(--texto-secundario)`, etc.) en vez de escribir colores a mano.
- **Do** mantener el contraste de texto en 4,5:1 o más (3:1 en textos grandes), también sobre el encabezado rojo.
- **Do** dar a todo botón o link al menos 24px de área táctil, y ~44px en pantallas táctiles.
- **Do** limitar el movimiento a color, borde y pequeños desplazamientos de 160 a 200ms con las curvas `--ease-out`, `--ease-in-out` y `--ease-drawer`, y respetar "reducir movimiento".
- **Do** limitar los efectos de hover con movimiento a `@media (hover: hover) and (pointer: fine)`.
- **Do** usar las pestañas de archivador (`.sgr-pestanas-cabecera`) para toda vista con pestañas; nada de pestañas tipo píldora.
- **Do** mostrar el cumplimiento junto a su meta con la barra de avance (`.sgr-avance`): relleno del color del semáforo y marca vertical oscura en la meta a hoy; en tablas, la versión `.sgr-avance-mini` bajo el porcentaje. Es `aria-hidden`: las cifras siempre van escritas al lado.
- **Do** dejar en gris las acciones destructivas que se repiten en cada fila o tarjeta (Anular: `.sgr-boton-anular`); se vuelven rojas solo al pasar el mouse o con el foco.
- **Do** marcar el estado de una columna del tablero con el color de su ícono, no con una franja de color sobre la columna.
- **Do** ordenar los filtros en una grilla de columnas iguales desde tablet (`.sgr-filtros-cuerpo`), con los botones juntos al final.
- **Do** agrupar las cifras de un resumen en una sola hoja (`.sgr-resumen`) separadas por líneas, no en tarjetas sueltas; la cifra que manda va a la izquierda con sus enlaces de detalle.
- **Do** dejar en la fila de una planilla solo lo que se revisa de una mirada y llevar el resto a una fila "Detalle" (`.sgr-fila-detalle`), como en el tubo de trabajo; en celular la fila pasa a ficha apilada.
- **Do** armar cada bloque de un formulario largo como sección (`.sgr-form-bloque`): desde 992px el título va en una columna a la izquierda y los campos a la derecha; los campos opcionales que dependen de una casilla se muestran solo al marcarla.
- **Do** partir los formularios largos en bloques con un título corto (`.sgr-bloque-titulo`) y, en celular, dejar la acción de guardar en una barra fija abajo (`.sgr-form-acciones`).
- **Do** mostrar cada error de validación junto a su campo, además del resumen de arriba.
- **Do** mantener el menú lateral en blanco, con la opción abierta en carmesí suave con texto e ícono rojos, títulos de grupo en tipo de frase (sin mayúsculas). En escritorio queda fijo a la vista (sticky), se desplaza por su cuenta si no cabe y se contrae con el botón "Menú" de la barra superior (ícono ☰ y la palabra "Menú", sin caja ni borde): se desliza hacia la izquierda (260 ms, `--ease-drawer`; sin animación con "reducir movimiento") y el contenido ocupa todo el ancho. La elección se recuerda entre pantallas (`static/js/menu-lateral.js`, localStorage). En celular y tablet (< 992 px) la barra roja queda fija arriba para tener siempre a mano el botón "Menú"; mientras se escribe en un campo se suelta, para dejarle espacio al formulario con el teclado abierto. Los grupos siguen el ciclo real del trabajo (`sgr_app/menu_lateral.py`): Inicio (panel y alertas) → Registro en terreno (actividad diaria y fotos) → Seguimiento (tubo de trabajo, casos, cartas, regalos y consultas) → Comunidad (organizaciones y catastro) → Revisión → Resultados (ficha personal, semáforo, informes) → Administración. El antetítulo de cada pantalla repite el nombre de su grupo.
- **Do** poner la acción principal de cada panel justo bajo el encabezado; en el panel del funcionario, "Registrar actividad" va primero y a todo el ancho en el celular.
- **Do** dejar los íconos de los títulos de sección en gris; el rojo es para la acción principal, el lugar actual y lo atrasado.

### Don't:
- **Don't** usar los grises azulados ni el azul por defecto de Bootstrap.
- **Don't** usar sombras de color ni brillos alrededor de elementos (glow).
- **Don't** animar la entrada de las páginas ni el cambio de pestañas.
- **Don't** armar pantallas como grillas de tarjetas iguales con ícono + título + texto: es el aspecto de plantilla que se quiere evitar.
- **Don't** usar degradados (tampoco en el encabezado ni en el login), cajas translúcidas tipo vidrio ni antetítulos de color: son rasgos típicos de una interfaz generada por IA.
- **Don't** hacer que los botones o tarjetas salten al pasar el mouse.
