// Extraído de templates/mantenedores/metas_funcionario.html para quitar 'unsafe-inline' de la CSP.
document.addEventListener('DOMContentLoaded', () => {
  const tabla = document.getElementById('metasTabla');
  const suma = document.getElementById('metasSuma');
  const actualizar = () => {
    let total = 0;
    tabla.querySelectorAll('tbody tr').forEach(fila => {
      const aplica = fila.querySelector('.meta-aplica');
      const peso = fila.querySelector('.meta-ponderacion');
      if (aplica && peso && aplica.checked) total += Number.parseFloat(peso.value) || 0;
    });
    const redondeado = Math.round(total * 100) / 100;
    suma.textContent = `Suma: ${redondeado.toFixed(2)}%`;
    suma.className = redondeado === 100 ? 'badge text-bg-success' : 'badge text-bg-warning';
  };
  tabla.addEventListener('input', actualizar);
  tabla.addEventListener('change', actualizar);
});
