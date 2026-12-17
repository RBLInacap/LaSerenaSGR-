// Menú lateral contraíble en escritorio (>= 992 px). En el celular el menú ya es un panel
// deslizable (offcanvas) y este botón no se muestra.
// Se carga en el <head>: la preferencia guardada se aplica antes de pintar la página, así
// el menú no aparece abierto y luego se cierra al cambiar de pantalla.
(function () {
  var CLAVE = 'sgr_menu_contraido';
  var CLASE = 'sgr-menu-contraido';
  var raiz = document.documentElement;

  try {
    if (localStorage.getItem(CLAVE) === '1') raiz.classList.add(CLASE);
  } catch (e) {}

  document.addEventListener('DOMContentLoaded', function () {
    var boton = document.querySelector('[data-sgr-contraer-menu]');
    if (!boton) return;

    function actualizar() {
      var contraido = raiz.classList.contains(CLASE);
      var texto = contraido ? 'Mostrar menú lateral' : 'Contraer menú lateral';
      boton.setAttribute('aria-expanded', contraido ? 'false' : 'true');
      boton.setAttribute('aria-label', texto);
      boton.setAttribute('title', texto);
    }

    actualizar();
    boton.addEventListener('click', function () {
      var contraido = raiz.classList.toggle(CLASE);
      try { localStorage.setItem(CLAVE, contraido ? '1' : '0'); } catch (e) {}
      actualizar();
    });
  });
})();
