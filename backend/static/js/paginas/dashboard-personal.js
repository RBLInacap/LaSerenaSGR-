// Extraído de templates/dashboard_personal.html para quitar 'unsafe-inline' de la CSP.
function validarRunSolicitante(input, mostrarError) {
  const raw = input.value.trim();
  input.setCustomValidity('');
  input.classList.remove('is-invalid');
  if (!raw) {
    if (mostrarError) {
      input.setCustomValidity('El RUN del solicitante es obligatorio.');
      input.classList.add('is-invalid');
    }
    return false;
  }

  const compact = raw.replace(/\./g, '');
  const runParts = compact.match(/^(\d{7,8})-([\dkK])$/);
  if (!runParts) {
    if (mostrarError) {
      input.setCustomValidity('Ingresa el RUN con puntos, guion y dígito verificador.');
      input.classList.add('is-invalid');
    }
    return false;
  }

  const body = runParts[1];
  const dv = runParts[2].toUpperCase();
  let total = 0;
  let multiplier = 2;
  for (let i = body.length - 1; i >= 0; i--) {
    total += Number(body[i]) * multiplier;
    multiplier = multiplier === 7 ? 2 : multiplier + 1;
  }
  const remainder = 11 - (total % 11);
  const expected = remainder === 10 ? 'K' : remainder === 11 ? '0' : String(remainder);
  if (dv !== expected) {
    if (mostrarError) {
      input.setCustomValidity('El dígito verificador del RUN no es válido.');
      input.classList.add('is-invalid');
    }
    return false;
  }

  if (mostrarError) {
    const groupedBody = body.replace(/\B(?=(\d{3})+(?!\d))/g, '.');
    input.value = `${groupedBody}-${dv}`;
    input.classList.remove('is-invalid');
  }
  return true;
}

function validarTelefonoSolicitante(input, mostrarError) {
  input.setCustomValidity('');
  const raw = input.value.trim();
  const digits = window.chileanMobileDigits(raw);
  const valid = !raw || (
    digits.length === 8 &&
    new Set(`9${digits}`).size > 1
  );
  input.setCustomValidity(valid ? '' : 'Ingresa 8 dígitos válidos para un móvil chileno.');
  input.classList.toggle('is-invalid', !valid && mostrarError);
  return valid;
}

function limitarTelefonoSolicitante(input) {
  const digits = window.chileanMobileDigits(input.value);
  input.value = digits;
  validarTelefonoSolicitante(input, true);
}

function normalizarTelefonoSolicitante(input) {
  if (input.value.trim()) limitarTelefonoSolicitante(input);
}

function validarCorreoSolicitante(input, mostrarError) {
  input.setCustomValidity('');
  const valid = input.checkValidity();
  input.setCustomValidity(valid ? '' : 'Ingresa un correo electrónico válido.');
  input.classList.toggle('is-invalid', !valid && mostrarError);
  return valid;
}

function validarFechaNoFutura(inp) {
  // La fecha máxima viene del atributo max del campo (la fecha de hoy del servidor).
  const hoyStr = inp.max;
  const errDiv = document.getElementById('fechaErrorMsg');
  if (inp.value > hoyStr) {
    if (errDiv) errDiv.classList.remove('d-none');
    inp.setCustomValidity('La fecha de la actividad no puede ser posterior a hoy.');
  } else if (errDiv) {
    errDiv.classList.add('d-none');
    inp.setCustomValidity('');
  }
}

function toggleSeccionCompromiso(chk) {
  const sec = document.getElementById('seccionCompromisoCollapse');
  const compFecha = document.getElementById('compFechaInp');
  if (chk.checked) {
    sec.classList.remove('d-none');
    compFecha.required = true;
    sec.querySelector('[name="compromiso_descripcion"]').required = true;
  } else {
    sec.classList.add('d-none');
    compFecha.required = false;
    sec.querySelector('[name="compromiso_descripcion"]').required = false;
  }
}

function setupPhotoPicker(inputId, previewId) {
  const input = document.getElementById(inputId);
  const preview = document.getElementById(previewId);
  if (!input || !preview) return;
  let files = [];

  function render() {
    preview.replaceChildren();
    files.forEach((file, index) => {
      const card = document.createElement('div');
      card.className = 'position-relative border rounded p-1';
      const img = document.createElement('img');
      img.alt = file.name;
      img.className = 'rounded';
      img.style.cssText = 'width:72px;height:72px;object-fit:cover';
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'btn btn-danger btn-sm position-absolute top-0 end-0 p-0 px-1';
      remove.setAttribute('aria-label', 'Quitar ' + file.name);
      remove.textContent = '×';
      remove.addEventListener('click', () => {
        files.splice(index, 1);
        updateInput();
        render();
      });
      const reader = new FileReader();
      reader.onload = event => { img.src = event.target.result; };
      reader.readAsDataURL(file);
      card.append(img, remove);
      preview.append(card);
    });
  }

  function updateInput() {
    const transfer = new DataTransfer();
    files.forEach(file => transfer.items.add(file));
    input.files = transfer.files;
  }

  input.addEventListener('change', () => {
    files = files.concat(Array.from(input.files || []));
    updateInput();
    render();
  });
}

let modalVerFotoInstance = null;
// Los datos se leen de atributos data-*, que el navegador entrega como texto;
// así un nombre con comillas no puede inyectar JavaScript.
document.addEventListener('click', function (event) {
  const boton = event.target.closest('.js-ver-foto');
  if (!boton) return;
  abrirModalFoto(boton.dataset.fotoUrl, boton.dataset.codigo, boton.dataset.estado, boton.dataset.item);
});

function abrirModalFoto(imgUrl, codigo, estado, item) {
  const imgEl = document.getElementById('modalFotoImg');
  imgEl.onerror = function() {
    this.onerror = null;
    this.src = '/static/img/evidencia_terreno_placeholder.svg';
  };
  imgEl.src = imgUrl || '/static/img/evidencia_terreno_placeholder.svg';
  imgEl.alt = 'Evidencia ' + (codigo || '') + ' de ' + (item || 'la actividad') + ' (' + (estado || 'en revisión').toLowerCase() + ')';
  document.getElementById('modalFotoCodigo').textContent = codigo || 'SGR-FOTO';
  document.getElementById('modalFotoEstado').textContent = estado || 'En Revisión';
  document.getElementById('modalFotoItem').textContent = item || 'Actividad';

  const modalEl = document.getElementById('modalVerFoto');
  if (!modalVerFotoInstance) {
    modalVerFotoInstance = bootstrap.Modal.getOrCreateInstance(modalEl);
  }
  modalVerFotoInstance.show();
}

document.addEventListener('DOMContentLoaded', () => {
  const evidenceModal = document.getElementById('modalAgregarEvidencia');
  const evidenceForm = document.getElementById('formAgregarEvidencia');
  if (evidenceModal && evidenceForm) {
    evidenceModal.addEventListener('show.bs.modal', event => {
      const button = event.relatedTarget;
      evidenceForm.action = `/personal/actividades/${button.dataset.actividadId}/evidencias/`;
    });
  }
  setupPhotoPicker('inpFotoModal', 'previewContainerModal');
  setupPhotoPicker('inputEvidenciasAdicionales', 'previewEvidenciasAdicionales');
  const fechaActividad = document.getElementById('inpFechaActividad');
  if (fechaActividad) validarFechaNoFutura(fechaActividad);
  const commitmentToggle = document.getElementById('switchGeneraCompromiso');
  if (commitmentToggle && commitmentToggle.checked) toggleSeccionCompromiso(commitmentToggle);
  const activityForm = document.querySelector('form[action*="registrar-actividad"]');
  if (activityForm) {
    const runInput = document.getElementById('solicitanteRun');
    const emailInput = document.getElementById('solicitanteCorreo');
    const phoneInput = document.getElementById('solicitanteTelefono');
    activityForm.addEventListener('submit', event => {
      const runValid = validarRunSolicitante(runInput, true);
      const emailValid = validarCorreoSolicitante(emailInput, true);
      const phoneValid = validarTelefonoSolicitante(phoneInput, true);
      if (!runValid || !emailValid || !phoneValid || !activityForm.checkValidity()) {
        event.preventDefault();
        activityForm.reportValidity();
      }
    });
    emailInput.addEventListener('input', () => validarCorreoSolicitante(emailInput, true));
    phoneInput.addEventListener('input', () => limitarTelefonoSolicitante(phoneInput));
    phoneInput.addEventListener('blur', () => normalizarTelefonoSolicitante(phoneInput));
    limitarTelefonoSolicitante(phoneInput);
  }
});

// Antes eran atributos onchange/oninput/onblur en la plantilla.
(function () {
  const fecha = document.getElementById('inpFechaActividad');
  fecha?.addEventListener('change', () => validarFechaNoFutura(fecha));
  const run = document.getElementById('solicitanteRun');
  run?.addEventListener('input', () => validarRunSolicitante(run, false));
  run?.addEventListener('blur', () => validarRunSolicitante(run, true));
  const compromiso = document.getElementById('switchGeneraCompromiso');
  compromiso?.addEventListener('change', () => toggleSeccionCompromiso(compromiso));
})();
