// Extraído de templates/registrar_solicitante.html para quitar 'unsafe-inline' de la CSP.
document.addEventListener('DOMContentLoaded', () => {
  const run = document.getElementById('solicitanteRun');
  const phone = document.getElementById('telefono');
  const form = document.getElementById('solicitanteForm');
  function showError(field, message) {
    const target = document.querySelector(`[data-error-for="${field.name}"]`);
    field.classList.toggle('is-invalid', Boolean(message));
    if (target) {
      target.textContent = message;
      target.classList.toggle('d-block', Boolean(message));
    }
    return !message;
  }
  function validateRun() {
    const parts = run.value.trim().match(/^(\d\.\d{3}\.\d{3}|\d{2}\.\d{3}\.\d{3})-([\dkK])$/);
    if (!parts) {
      return showError(run, 'Ingresa el RUN con puntos y guion, por ejemplo 12.345.678-5.');
    }
    const body = run.value.trim().split('-')[0].replace(/\./g, '');
    if (body.startsWith('0')) {
      return showError(run, 'El RUN no puede comenzar con cero.');
    }
    let total = 0;
    let factor = 2;
    for (let i = body.length - 1; i >= 0; i--) {
      total += Number(body[i]) * factor;
      factor = factor === 7 ? 2 : factor + 1;
    }
    const remainder = 11 - total % 11;
    const dv = remainder === 10 ? 'K' : remainder === 11 ? '0' : String(remainder);
    if (parts[2].toUpperCase() === dv) {
      run.value = `${body.replace(/\B(?=(\d{3})+(?!\d))/g, '.')}-${dv}`;
      return showError(run, '');
    } else {
      return showError(run, 'El dígito verificador del RUN no es válido.');
    }
  }
  function formatPhone() {
    const digits = window.chileanMobileDigits(phone.value);
    phone.value = digits;
    const valid = !digits || (digits.length === 8 && new Set(`9${digits}`).size > 1);
    return showError(phone, valid ? '' : 'Ingresa 8 dígitos válidos para un móvil chileno.');
  }
  function validateRequiredField(field) {
    const value = field.value.trim();
    if (!value) return showError(field, 'Este campo es obligatorio.');
    if (field.type === 'email' && field.validity.typeMismatch) {
      return showError(field, 'Ingresa un correo electrónico válido.');
    }
    return showError(field, '');
  }
  run.addEventListener('input', () => showError(run, ''));
  run.addEventListener('blur', validateRun);
  phone.addEventListener('input', formatPhone);
  form.querySelectorAll('[required]').forEach(field => {
    if (field !== run) {
      field.addEventListener('input', () => validateRequiredField(field));
      field.addEventListener('change', () => validateRequiredField(field));
    }
  });
  form.addEventListener('submit', event => {
    const runValid = validateRun();
    const phoneValid = formatPhone();
    const requiredValid = Array.from(form.querySelectorAll('[required]'))
      .filter(field => field !== run)
      .map(validateRequiredField)
      .every(Boolean);
    if (!runValid || !phoneValid || !requiredValid) {
      event.preventDefault();
      form.querySelector('.is-invalid')?.focus();
    }
  });
});
