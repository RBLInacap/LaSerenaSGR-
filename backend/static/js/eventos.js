// Comportamientos comunes declarados con atributos data-*, en reemplazo de los
// onchange/onerror en línea, para que la CSP no necesite 'unsafe-inline'.
// Se carga en el <head> para que el respaldo de imágenes funcione desde la
// primera imagen de la página.
(function () {
  // <select data-autoenviar>: envía su formulario al cambiar (filtros).
  document.addEventListener('change', function (evento) {
    var campo = evento.target;
    if (campo.matches && campo.matches('[data-autoenviar]') && campo.form) {
      campo.form.submit();
    }
  });

  // <img data-respaldo="url">: si la imagen no carga, muestra la de respaldo
  // una sola vez. El evento error no burbujea, por eso se escucha en captura.
  document.addEventListener('error', function (evento) {
    var img = evento.target;
    if (img.tagName === 'IMG' && img.dataset.respaldo && !img.dataset.respaldoAplicado) {
      img.dataset.respaldoAplicado = '1';
      img.src = img.dataset.respaldo;
    }
  }, true);
})();
