// Extraído de templates/compromiso_form.html para quitar 'unsafe-inline' de la CSP.
// Territorio, responsable y actividad dependen de la delegación: solo se muestran
// las opciones que el servidor aceptará, para no perderse en listas completas.
document.addEventListener('DOMContentLoaded', () => {
  const delegacion = document.querySelector('[data-delegacion-origen]');
  if (!delegacion) return;
  const form = delegacion.form;
  const territorio = form.querySelector('[data-filtro-delegacion="territorio"]');
  const dependientes = Array.from(form.querySelectorAll('[data-filtro-delegacion]'));

  const delegacionesDe = option => (option.dataset.delegacion || '').split(' ').filter(Boolean);

  function filtrar() {
    const elegida = delegacion.value;
    dependientes.forEach(select => {
      let primeraVisible = null;
      Array.from(select.options).forEach(option => {
        if (!option.value) return;  // opción vacía ("---------")
        const propias = delegacionesDe(option);
        // Sin datos o comunal (sin delegación): vale para cualquier delegación.
        const visible = !elegida || !('delegacion' in option.dataset) || !propias.length
          || propias.includes(elegida);
        option.hidden = !visible;
        option.disabled = !visible;
        if (visible && !primeraVisible) primeraVisible = option;
      });
      const actual = select.options[select.selectedIndex];
      if (actual && actual.disabled) {
        const vacia = Array.from(select.options).find(option => !option.value);
        select.value = vacia ? '' : (primeraVisible ? primeraVisible.value : '');
      }
    });
  }

  function usarDelegacion(id) {
    if (!id || delegacion.value === id) return;
    const option = Array.from(delegacion.options).find(o => o.value === id && !o.disabled);
    if (option) {
      delegacion.value = id;
      filtrar();
    }
  }

  delegacion.addEventListener('change', filtrar);
  if (territorio) {
    territorio.addEventListener('change', () => {
      const propias = delegacionesDe(territorio.options[territorio.selectedIndex] || {dataset: {}});
      if (propias.length === 1) usarDelegacion(propias[0]);
    });
  }
  const actividad = form.querySelector('[data-filtro-delegacion="actividad"]');
  if (actividad) {
    actividad.addEventListener('change', () => {
      const propias = delegacionesDe(actividad.options[actividad.selectedIndex] || {dataset: {}});
      if (propias.length === 1) usarDelegacion(propias[0]);
    });
  }
  filtrar();
});
