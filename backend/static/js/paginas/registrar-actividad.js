// Extraído de templates/registrar_actividad.html para quitar 'unsafe-inline' de la CSP.
document.addEventListener('DOMContentLoaded', () => {
  const solicitanteSelect = document.getElementById('solicitanteId');
  const contactoTelefonoInput = document.getElementById('contactoTelefono');
  solicitanteSelect.addEventListener('change', () => {
    const selectedOption = solicitanteSelect.selectedOptions[0];
    contactoTelefonoInput.value = selectedOption
      ? selectedOption.dataset.contactoTelefono || ''
      : '';
  });

  const checkbox = document.getElementById('crearCompromiso');
  const fields = [
    document.getElementById('compromisoFecha'),
    document.getElementById('territorio'),
    document.getElementById('areaApoyo'),
    document.getElementById('compromisoDescripcion'),
  ];
  const commitmentGroup = document.getElementById('camposCompromiso');
  const updateCommitmentFields = () => {
    if (commitmentGroup) commitmentGroup.hidden = !checkbox.checked;
    fields.forEach(field => {
      field.disabled = !checkbox.checked;
      field.required = checkbox.checked;
    });
  };
  checkbox.addEventListener('change', updateCommitmentFields);
  updateCommitmentFields();

  const funcionarioSelect = document.getElementById('funcionarioId');
  const itemSelect = document.getElementById('itemMedicion');
  const tipoActividadSelect = document.getElementById('tipoActividad');
  const servicioSelect = document.getElementById('catalogoServicio');
  const feedback = document.getElementById('itemsMedicionFeedback');
  const form = itemSelect.closest('form');
  const submitButton = form.querySelector('button[type="submit"]');
  const submitInitiallyDisabled = submitButton.disabled;
  let itemsRequestId = 0;

  async function cargarItemsMedicion(funcionarioId) {
    const requestId = ++itemsRequestId;
    const selectedItemId = itemSelect.value;
    const selectedTipoActividadId = tipoActividadSelect.value;
    const selectedServicioId = servicioSelect.value;
    if (!funcionarioId) {
      itemSelect.replaceChildren(new Option('Selecciona un funcionario primero...', ''));
      itemSelect.required = false;
      itemSelect.disabled = false;
      tipoActividadSelect.replaceChildren(
        new Option('Selecciona un funcionario primero...', '')
      );
      tipoActividadSelect.required = false;
      tipoActividadSelect.disabled = false;
      servicioSelect.replaceChildren(
        new Option('Selecciona un funcionario primero...', '')
      );
      servicioSelect.disabled = false;
      feedback.textContent = '';
      submitButton.disabled = submitInitiallyDisabled;
      return;
    }

    itemSelect.replaceChildren(new Option('Cargando ítems...', ''));
    itemSelect.disabled = true;
    tipoActividadSelect.replaceChildren(
      new Option('Cargando tipos de actividad...', '')
    );
    tipoActividadSelect.disabled = true;
    servicioSelect.replaceChildren(new Option('Cargando servicios...', ''));
    servicioSelect.disabled = true;
    submitButton.disabled = true;
    feedback.textContent = '';

    try {
      const url = new URL(itemSelect.dataset.itemsUrl, window.location.origin);
      url.searchParams.set('funcionario_id', funcionarioId);
      const response = await fetch(url, {
        headers: { Accept: 'application/json' },
      });
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.error || 'No se pudieron cargar los ítems.');
      }
      if (requestId !== itemsRequestId) return;

      const placeholder = data.items.length
        ? 'Selecciona un ítem de medición...'
        : 'Atención General de Terreno';
      itemSelect.replaceChildren(new Option(placeholder, ''));
      data.items.forEach(item => {
        const option = new Option(item.label, String(item.id));
        itemSelect.add(option);
      });
      itemSelect.required = data.required;
      itemSelect.value = data.items.some(
        item => String(item.id) === selectedItemId
      ) ? selectedItemId : '';
      itemSelect.disabled = false;
      tipoActividadSelect.replaceChildren(
        new Option('Selecciona un tipo de actividad...', '')
      );
      data.tipos_actividad.forEach(tipo => {
        tipoActividadSelect.add(new Option(tipo.label, String(tipo.id)));
      });
      tipoActividadSelect.required = data.tipo_actividad_required;
      tipoActividadSelect.dataset.required = String(
        data.tipo_actividad_required
      );
      tipoActividadSelect.value = data.tipos_actividad.some(
        tipo => String(tipo.id) === selectedTipoActividadId
      ) ? selectedTipoActividadId : '';
      tipoActividadSelect.disabled = false;
      servicioSelect.replaceChildren(
        new Option('Sin servicio de catálogo', '')
      );
      data.servicios.forEach(servicio => {
        servicioSelect.add(new Option(servicio.label, String(servicio.id)));
      });
      servicioSelect.value = data.servicios.some(
        servicio => String(servicio.id) === selectedServicioId
      ) ? selectedServicioId : '';
      servicioSelect.disabled = false;
      submitButton.disabled = submitInitiallyDisabled;
      feedback.textContent = data.items.length
        ? 'Ítems vigentes cargados para el cargo y período del funcionario.'
        : 'Este funcionario no tiene ítems vigentes; se registrará como atención general.';
    } catch (error) {
      if (requestId !== itemsRequestId) return;
      console.error('Error al cargar los ítems de medición:', error);
      itemSelect.replaceChildren(new Option('Error al cargar los ítems', ''));
      itemSelect.required = true;
      itemSelect.disabled = true;
      tipoActividadSelect.replaceChildren(
        new Option('Error al cargar tipos de actividad', '')
      );
      tipoActividadSelect.required = true;
      tipoActividadSelect.disabled = true;
      servicioSelect.replaceChildren(
        new Option('Error al cargar servicios', '')
      );
      servicioSelect.disabled = true;
      feedback.textContent = 'No fue posible cargar los ítems. Vuelve a seleccionar el funcionario para reintentar.';
    }
  }

  if (funcionarioSelect) {
    funcionarioSelect.addEventListener('change', () => {
      cargarItemsMedicion(funcionarioSelect.value);
    });
  }
});

let activityMap;
let activityMarker;
let activityCurrentLat = -29.9027;
let activityCurrentLng = -71.2519;
let activityGeocodeTimeout;
let activityReverseGeocodeTimeout;
let activityRequestId = 0;
let activityAddressEditVersion = 0;
let activityAutoFilledAddress = '';

function mostrarFeedbackUbicacion(message, className = 'small mt-1 text-secondary') {
  const feedback = document.getElementById('actividad-geocode-feedback');
  feedback.className = className;
  feedback.textContent = message;
}

function actualizarCoordenadasActividad(lat, lng) {
  activityCurrentLat = lat;
  activityCurrentLng = lng;
  document.getElementById('actividad-latitud').value = lat;
  document.getElementById('actividad-longitud').value = lng;
  document.getElementById('actividad-coordenadas').textContent =
    `Lat: ${lat.toFixed(4)}, Lng: ${lng.toFixed(4)}`;
}

function programarDireccionCercanaActividad(lat, lng) {
  window.clearTimeout(activityReverseGeocodeTimeout);
  const requestId = ++activityRequestId;
  const editVersion = activityAddressEditVersion;
  const input = document.getElementById('direccion');
  if (activityAutoFilledAddress && input.value === activityAutoFilledAddress) {
    input.value = '';
    activityAutoFilledAddress = '';
  }
  activityReverseGeocodeTimeout = window.setTimeout(async () => {
    mostrarFeedbackUbicacion('Buscando la dirección más cercana...');
    try {
      const params = new URLSearchParams({ lat: String(lat), lng: String(lng) });
      const response = await fetch(`/api/geocodificar/?${params}`);
      const data = await response.json();
      if (requestId !== activityRequestId || editVersion !== activityAddressEditVersion) return;
      if (!response.ok) throw new Error(data.error || 'No fue posible buscar la dirección.');
      if (!data.encontrado) {
        mostrarFeedbackUbicacion('No se encontró una dirección cercana. Puedes escribirla manualmente.', 'small mt-1 text-warning');
        return;
      }
      input.value = data.direccion_encontrada;
      activityAutoFilledAddress = data.direccion_encontrada;
      mostrarFeedbackUbicacion(`Dirección cercana encontrada: ${data.direccion_encontrada}`, 'small mt-1 text-success');
    } catch (error) {
      if (requestId === activityRequestId && editVersion === activityAddressEditVersion) {
        mostrarFeedbackUbicacion('No se pudo obtener la dirección automáticamente. Puedes escribirla manualmente.', 'small mt-1 text-warning');
      }
    }
  }, 1100);
}

function moverMarcadorActividad(lat, lng, buscarDireccion = true) {
  actualizarCoordenadasActividad(lat, lng);
  if (activityMarker) activityMarker.setLatLng([lat, lng]);
  if (activityMap) activityMap.setView([lat, lng], 16);
  if (buscarDireccion) programarDireccionCercanaActividad(lat, lng);
}

function buscarDireccionActividad() {
  const query = document.getElementById('direccion').value.trim();
  if (query.length < 3) return;
  const button = document.getElementById('btn-buscar-direccion');
  button.disabled = true;
  mostrarFeedbackUbicacion('Localizando dirección en el mapa...');
  fetch(`/api/geocodificar/?q=${encodeURIComponent(query)}`)
    .then(response => response.json())
    .then(data => {
      if (data.encontrado && Number.isFinite(Number(data.lat)) && Number.isFinite(Number(data.lng))) {
        moverMarcadorActividad(Number(data.lat), Number(data.lng), false);
        mostrarFeedbackUbicacion(`Punto localizado: ${data.direccion_encontrada || query}`, 'small mt-1 text-success');
      } else {
        mostrarFeedbackUbicacion('No se encontró la dirección. Puedes ajustar el punto en el mapa.', 'small mt-1 text-warning');
      }
    })
    .catch(() => mostrarFeedbackUbicacion('No se pudo localizar la dirección. Puedes ajustar el punto en el mapa.', 'small mt-1 text-warning'))
    .finally(() => { button.disabled = false; });
}

function obtenerUbicacionActividad() {
  if (!navigator.geolocation) {
    mostrarFeedbackUbicacion('Tu navegador no soporta geolocalización.', 'small mt-1 text-danger');
    return;
  }
  const button = document.getElementById('btn-ubicacion-actual');
  button.disabled = true;
  mostrarFeedbackUbicacion('Obteniendo ubicación GPS...');
  navigator.geolocation.getCurrentPosition(
    position => {
      moverMarcadorActividad(position.coords.latitude, position.coords.longitude);
      mostrarFeedbackUbicacion('Ubicación GPS capturada correctamente.', 'small mt-1 text-success');
      button.disabled = false;
    },
    () => {
      mostrarFeedbackUbicacion('No se pudo acceder al GPS. Puedes ubicar el marcador manualmente.', 'small mt-1 text-warning');
      button.disabled = false;
    },
    { enableHighAccuracy: true, timeout: 8000 }
  );
}

document.addEventListener('DOMContentLoaded', () => {
  if (typeof L !== 'undefined') {
    activityMap = L.map('mapa-actividad').setView([activityCurrentLat, activityCurrentLng], 14);
    L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}', {
      maxZoom: 19,
      attribution: 'Tiles &copy; Esri'
    }).addTo(activityMap);
    activityMarker = L.marker([activityCurrentLat, activityCurrentLng], { draggable: true }).addTo(activityMap);
    activityMarker.on('dragend', () => {
      const position = activityMarker.getLatLng();
      moverMarcadorActividad(position.lat, position.lng);
    });
    activityMap.on('click', event => moverMarcadorActividad(event.latlng.lat, event.latlng.lng));
    const savedLat = Number(document.getElementById('actividad-latitud').value);
    const savedLng = Number(document.getElementById('actividad-longitud').value);
    if (Number.isFinite(savedLat) && Number.isFinite(savedLng) &&
        savedLat >= -90 && savedLat <= 90 && savedLng >= -180 && savedLng <= 180 &&
        document.getElementById('actividad-latitud').value !== '' &&
        document.getElementById('actividad-longitud').value !== '') {
      actualizarCoordenadasActividad(savedLat, savedLng);
      activityMarker.setLatLng([savedLat, savedLng]);
      activityMap.setView([savedLat, savedLng], 16);
    }
  }
  const addressInput = document.getElementById('direccion');
  addressInput.addEventListener('input', () => {
    activityAddressEditVersion++;
    activityAutoFilledAddress = '';
    window.clearTimeout(activityGeocodeTimeout);
    if (addressInput.value.trim().length >= 6) {
      activityGeocodeTimeout = window.setTimeout(buscarDireccionActividad, 1000);
    }
  });
  addressInput.addEventListener('blur', () => {
    if (addressInput.value.trim().length >= 4) buscarDireccionActividad();
  });
  addressInput.addEventListener('keydown', event => {
    if (event.key === 'Enter') {
      event.preventDefault();
      buscarDireccionActividad();
    }
  });

  const photoInput = document.getElementById('fotos');
  const preview = document.getElementById('photoPreview');
  let files = [];
  function updatePhotos() {
    const transfer = new DataTransfer();
    files.forEach(file => transfer.items.add(file));
    photoInput.files = transfer.files;
    preview.replaceChildren();
    files.forEach((file, index) => {
      const card = document.createElement('div');
      card.className = 'position-relative border rounded p-1';
      const image = document.createElement('img');
      image.alt = file.name;
      image.className = 'rounded';
      image.style.cssText = 'width:76px;height:76px;object-fit:cover';
      if ((file.type || '').startsWith('image/')) {
        const reader = new FileReader();
        reader.onload = event => { image.src = event.target.result; };
        reader.readAsDataURL(file);
      } else {
        // Documento PDF (RF-012): se muestra un ícono en lugar de la vista previa.
        image.src = '/static/img/evidencia_terreno_placeholder.svg';
        image.alt = 'Documento ' + file.name;
      }
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'btn btn-danger btn-sm position-absolute top-0 end-0 p-0 px-1';
      remove.setAttribute('aria-label', 'Quitar ' + file.name);
      remove.textContent = '×';
      remove.addEventListener('click', () => {
        files.splice(index, 1);
        updatePhotos();
      });
      card.append(image, remove);
      preview.append(card);
    });
  }
  photoInput.addEventListener('change', () => {
    files = files.concat(Array.from(photoInput.files || []));
    updatePhotos();
  });
});

// Antes eran atributos onclick en la plantilla.
document.getElementById('btn-buscar-direccion')?.addEventListener('click', () => buscarDireccionActividad());
document.getElementById('btn-ubicacion-actual')?.addEventListener('click', () => obtenerUbicacionActividad());

// Errores de validación: además del resumen de arriba, cada mensaje aparece junto a su campo
// y el nombre en el resumen lleva al campo.
document.addEventListener('DOMContentLoaded', () => {
  const formulario = document.getElementById('formActividad');
  const resumen = document.getElementById('resumenErrores');
  if (!formulario || !resumen) return;
  resumen.querySelectorAll('li[data-campo]').forEach((item) => {
    const nombre = item.dataset.campo;
    if (!nombre) return;
    const buscar = (n) => formulario.querySelector(`[name="${CSS.escape(n)}"]:not([type="hidden"])`);
    const campo = buscar(nombre) || buscar(`${nombre}_id`);
    if (!campo || !campo.id) return;
    campo.classList.add('is-invalid');
    campo.setAttribute('aria-invalid', 'true');
    const mensaje = document.createElement('div');
    mensaje.className = 'invalid-feedback d-block';
    mensaje.id = `error-${campo.id}`;
    mensaje.textContent = item.dataset.mensaje;
    (campo.closest('.input-group') || campo).insertAdjacentElement('afterend', mensaje);
    const descrito = campo.getAttribute('aria-describedby');
    campo.setAttribute('aria-describedby', descrito ? `${descrito} ${mensaje.id}` : mensaje.id);
    const etiqueta = item.querySelector('strong');
    if (etiqueta) {
      const enlace = document.createElement('a');
      enlace.href = `#${campo.id}`;
      enlace.className = 'alert-link';
      enlace.textContent = etiqueta.textContent;
      enlace.addEventListener('click', (evento) => {
        evento.preventDefault();
        campo.scrollIntoView({ block: 'center' });
        campo.focus({ preventScroll: true });
      });
      etiqueta.replaceChildren(enlace);
    }
  });
});
