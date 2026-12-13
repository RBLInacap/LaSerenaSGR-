// Extraído de templates/tubo_trabajo.html para quitar 'unsafe-inline' de la CSP.
// DEF-10: las ventanas de la Planilla ya se generan fuera de la tabla. Además se
// mueven al cuerpo de la página para que ningún contenedor de la pestaña (con
// desplazamiento o animación) las recorte o las deje bajo el fondo gris.
document.querySelectorAll('#tab-planilla .modal').forEach((modal) => {
  document.body.appendChild(modal);
});

(() => {
  const delegacion = document.getElementById('nuevo-compromiso-delegacion');
  const actividad = document.getElementById('nuevo-compromiso-actividad');
  if (!delegacion || !actividad) return;

  const filtrarActividades = () => {
    Array.from(actividad.options).forEach((opcion) => {
      if (!opcion.value) return;
      opcion.disabled = opcion.dataset.delegacion !== delegacion.value;
    });
    if (actividad.selectedOptions[0]?.disabled) actividad.value = '';
  };

  delegacion.addEventListener('change', filtrarActividades);
  filtrarActividades();
})();
