// Extraído de templates/partials/panel_interacciones.html para quitar 'unsafe-inline' de la CSP.
(() => {
  if (!window.bootstrap) return;
  const lista = document.querySelector('[data-sgr-pestanas]');
  if (lista) {
    const botones = Array.from(lista.querySelectorAll('[data-bs-toggle="tab"]'));
    const guardada = botones.find((boton) => '#' + boton.dataset.sgrNombre === window.location.hash);
    if (guardada) bootstrap.Tab.getOrCreateInstance(guardada).show();
    botones.forEach((boton) => boton.addEventListener('shown.bs.tab', () => {
      history.replaceState(null, '', '#' + boton.dataset.sgrNombre);
    }));
  }
  document.querySelectorAll('[data-bs-toggle="tooltip"]').forEach((elemento) => {
    bootstrap.Tooltip.getOrCreateInstance(elemento);
  });
})();
