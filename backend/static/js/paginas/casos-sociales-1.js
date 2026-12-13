// Extraído de templates/casos_sociales.html para quitar 'unsafe-inline' de la CSP.
document.querySelectorAll('.tipo-atencion-select').forEach(tipoSelect => {
  const form = tipoSelect.closest('form');
  const subatencionSelect = form.querySelector('.subatencion-select');
  const options = Array.from(subatencionSelect.querySelectorAll('option[data-tipo-atencion]'));

  const actualizarSubatenciones = () => {
    const tipoId = tipoSelect.value;
    let subatencionesActivas = 0;
    options.forEach(option => {
      const coincide = option.dataset.tipoAtencion === tipoId;
      option.hidden = !coincide;
      option.disabled = !coincide;
      if (coincide) subatencionesActivas += 1;
    });
    subatencionSelect.value = '';
    subatencionSelect.disabled = !tipoId || subatencionesActivas === 0;
    subatencionSelect.required = subatencionesActivas > 0;
    subatencionSelect.options[0].textContent = tipoId
      ? (subatencionesActivas ? 'Selecciona una subatención...' : 'Sin subatenciones configuradas')
      : 'Selecciona un tipo de atención primero...';
  };

  tipoSelect.addEventListener('change', actualizarSubatenciones);
  actualizarSubatenciones();
});
