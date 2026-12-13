// Extraído de templates/mantenedores/ponderaciones_form.html para quitar 'unsafe-inline' de la CSP.
document.addEventListener('DOMContentLoaded', () => {
  const container = document.getElementById('ponderacionItems');
  const totalForms = document.getElementById('id_items-TOTAL_FORMS');
  const template = document.getElementById('ponderacionItemTemplate');
  const addButton = document.getElementById('agregarPonderacionItem');
  const sumBadge = document.getElementById('ponderacionSuma');

  const actualizarSuma = () => {
    let total = 0;
    container.querySelectorAll('.ponderacion-row').forEach(row => {
      const weight = row.querySelector('input[name$="-ponderador"]');
      const active = row.querySelector('input[name$="-activo"]');
      if (weight && active && active.checked) {
        total += Number.parseFloat(weight.value) || 0;
      }
    });
    const totalRedondeado = Math.round(total * 100) / 100;
    sumBadge.textContent = `Suma vigente: ${totalRedondeado.toFixed(2)}%`;
    sumBadge.className = totalRedondeado === 100
      ? 'badge text-bg-success'
      : 'badge text-bg-warning';
  };

  addButton.addEventListener('click', () => {
    const index = Number.parseInt(totalForms.value, 10);
    const html = template.innerHTML.replace(/__prefix__/g, String(index));
    container.insertAdjacentHTML('beforeend', html);
    totalForms.value = String(index + 1);
    actualizarSuma();
  });

  container.addEventListener('input', actualizarSuma);
  container.addEventListener('change', actualizarSuma);
  actualizarSuma();
});
