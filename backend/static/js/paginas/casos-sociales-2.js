// Extraído de templates/casos_sociales.html para quitar 'unsafe-inline' de la CSP.
document.querySelectorAll('.ingreso-tubo-check').forEach((check) => {
  const campos = document.getElementById(check.dataset.objetivo);
  const actualizar = () => {
    campos.classList.toggle('d-none', !check.checked);
    campos.querySelectorAll('input[type=date], select').forEach((campo) => { campo.required = check.checked; });
  };
  check.addEventListener('change', actualizar);
  actualizar();
});
