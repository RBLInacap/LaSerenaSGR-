// Extraído de templates/base.html para quitar 'unsafe-inline' de la CSP.
// Navegación continua: el menú conserva su desplazamiento entre páginas y deja
// a la vista la opción actual (también al abrirlo en el celular).
(function () {
  var barra = document.getElementById('appSidebar');
  if (!barra) return;
  var CLAVE = 'sgr_menu_desplazamiento';
  var escritorio = window.matchMedia('(min-width: 992px)');
  function contenedor() {
    return escritorio.matches ? barra : barra.querySelector('.offcanvas-body');
  }
  function mostrar(elemento, centrar) {
    var caja = contenedor();
    if (!elemento || !caja || !caja.clientHeight) return;
    var r = elemento.getBoundingClientRect();
    var rc = caja.getBoundingClientRect();
    // Parte del menú que de verdad se ve: con la página arriba, la cabecera
    // empuja la barra hacia abajo y su borde inferior queda fuera de la pantalla.
    var arriba = Math.max(rc.top, 0);
    var abajo = Math.min(rc.bottom, window.innerHeight);
    if (centrar) {
      if (r.top < arriba || r.bottom > abajo) caja.scrollTop += r.top - arriba - (abajo - arriba) / 2;
    } else if (r.bottom > abajo) {
      caja.scrollTop += Math.min(r.bottom - abajo + 12, r.top - arriba - 56);
    }
  }
  try {
    var guardado = sessionStorage.getItem(CLAVE);
    if (guardado !== null && escritorio.matches) barra.scrollTop = parseInt(guardado, 10) || 0;
  } catch (e) {}
  mostrar(barra.querySelector('[aria-current="page"]'), true);
  window.addEventListener('pagehide', function () {
    try { if (escritorio.matches) sessionStorage.setItem(CLAVE, String(barra.scrollTop)); } catch (e) {}
  });
  barra.addEventListener('shown.bs.collapse', function (evento) { mostrar(evento.target, false); });
  barra.addEventListener('shown.bs.offcanvas', function () {
    mostrar(barra.querySelector('[aria-current="page"]'), true);
  });
})();
