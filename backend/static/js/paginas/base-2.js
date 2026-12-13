// Extraído de templates/base.html para quitar 'unsafe-inline' de la CSP.
// Al abrir una ventana modal, el cursor queda en el campo marcado con data-autofocus
// (por ejemplo, el motivo de una anulación).
document.addEventListener('shown.bs.modal', function (event) {
  const campo = event.target.querySelector('[data-autofocus]');
  if (campo) campo.focus();
});

// Accesibilidad (WCAG 2.1.1): una tabla más ancha que la pantalla se desplaza con las flechas
// del teclado. Solo las tablas que realmente se desplazan entran en el orden de tabulación,
// y el lector de pantalla las anuncia como región con el título de su tarjeta.
(function () {
  function limpiar(texto) {
    return (texto || '').replace(/\s+/g, ' ').trim().slice(0, 80);
  }
  // Nombre de la tabla: su leyenda (caption), o el título de su tarjeta/sección, o el último
  // título que aparece antes de ella en la página.
  function nombreTabla(contenedor) {
    const tabla = contenedor.querySelector('table');
    if (tabla && tabla.caption && limpiar(tabla.caption.textContent)) return limpiar(tabla.caption.textContent);
    const etiqueta = tabla && tabla.getAttribute('aria-label');
    if (etiqueta) return etiqueta;
    const bloque = contenedor.closest('.card, section');
    const titulo = bloque && bloque.querySelector('h1, h2, h3, h4, h5, h6');
    if (titulo && limpiar(titulo.textContent)) return 'Tabla: ' + limpiar(titulo.textContent);
    let anterior = null;
    document.querySelectorAll('main h1, main h2, main h3, main h4, main h5, main h6').forEach(function (h) {
      if (h.compareDocumentPosition(contenedor) & Node.DOCUMENT_POSITION_FOLLOWING) anterior = h;
    });
    if (anterior && limpiar(anterior.textContent)) return 'Tabla: ' + limpiar(anterior.textContent);
    const cabecera = bloque && bloque.querySelector('.card-header');
    return cabecera && limpiar(cabecera.textContent) ? 'Tabla: ' + limpiar(cabecera.textContent) : 'Tabla de datos';
  }
  function revisarTablasDesplazables() {
    document.querySelectorAll('.table-responsive').forEach(function (contenedor) {
      const desplazable = contenedor.scrollWidth > contenedor.clientWidth + 1;
      if (desplazable && !contenedor.hasAttribute('tabindex')) {
        contenedor.setAttribute('tabindex', '0');
        contenedor.setAttribute('data-sgr-desplazable', '');
        if (!contenedor.hasAttribute('role')) contenedor.setAttribute('role', 'region');
        if (!contenedor.hasAttribute('aria-label') && !contenedor.hasAttribute('aria-labelledby')) {
          contenedor.setAttribute('aria-label', nombreTabla(contenedor));
        }
      } else if (!desplazable && contenedor.hasAttribute('data-sgr-desplazable')) {
        contenedor.removeAttribute('tabindex');
        contenedor.removeAttribute('data-sgr-desplazable');
      }
    });
  }
  let espera;
  document.addEventListener('DOMContentLoaded', revisarTablasDesplazables);
  window.addEventListener('load', revisarTablasDesplazables);
  window.addEventListener('resize', function () {
    clearTimeout(espera);
    espera = setTimeout(revisarTablasDesplazables, 200);
  });
  // El lector de pantalla anuncia "página actual" en el menú del usuario (criterio 2.4.8);
  // en el menú lateral, aria-current ya viene marcado desde el servidor.
  document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('.institutional-header .dropdown-item[href]').forEach(function (enlace) {
      if (enlace.getAttribute('href') === window.location.pathname) enlace.setAttribute('aria-current', 'page');
    });
  });
  document.addEventListener('shown.bs.tab', revisarTablasDesplazables);
  document.addEventListener('shown.bs.collapse', revisarTablasDesplazables);
  window.sgrRevisarTablasDesplazables = revisarTablasDesplazables;
})();
