// Extraído de templates/terreno_movil.html para quitar 'unsafe-inline' de la CSP.
let map, marker;
let currentLat = -29.9027;
let currentLng = -71.2519;

function initMap() {
  if (typeof L === 'undefined') return;
  map = L.map('map-terreno').setView([currentLat, currentLng], 14);
  L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}', {
    maxZoom: 19,
    attribution: 'Tiles &copy; Esri &mdash; Fuentes: Esri, DeLorme, NAVTEQ, USGS, METI'
  }).addTo(map);

  marker = L.marker([currentLat, currentLng], { draggable: true }).addTo(map);

  marker.on('dragend', function() {
    const pos = marker.getLatLng();
    updateCoords(pos.lat, pos.lng);
    programarBusquedaDireccionCercana(pos.lat, pos.lng);
  });

  map.on('click', function(e) {
    marker.setLatLng(e.latlng);
    updateCoords(e.latlng.lat, e.latlng.lng);
    programarBusquedaDireccionCercana(e.latlng.lat, e.latlng.lng);
  });
}

let geocodeTimeout = null;
let reverseGeocodeTimeout = null;
let reverseGeocodeRequestId = 0;
let addressEditVersion = 0;
let autoFilledAddress = '';
function programarBusquedaDireccionCercana(lat, lng) {
  window.clearTimeout(reverseGeocodeTimeout);
  const requestId = ++reverseGeocodeRequestId;
  const editVersion = addressEditVersion;
  const input = document.getElementById('inp-direccion');
  if (autoFilledAddress && input.value === autoFilledAddress) {
    input.value = '';
    autoFilledAddress = '';
  }
  reverseGeocodeTimeout = window.setTimeout(() => {
    buscarDireccionCercana(lat, lng, requestId, editVersion);
  }, 1100);
}

async function buscarDireccionCercana(lat, lng, requestId, editVersion) {
  const input = document.getElementById('inp-direccion');
  const feedback = document.getElementById('geocode-feedback');
  if (feedback) {
    feedback.className = 'small mt-1 text-muted d-block';
    feedback.textContent = 'Buscando la dirección más cercana...';
  }
  try {
    const params = new URLSearchParams({ lat: String(lat), lng: String(lng) });
    const response = await fetch(`/api/geocodificar/?${params}`);
    const data = await response.json();
    if (requestId !== reverseGeocodeRequestId || editVersion !== addressEditVersion) return;
    if (!response.ok) {
      throw new Error(data.error || 'No fue posible buscar la dirección cercana.');
    }
    if (!data.encontrado) {
      if (feedback) {
        feedback.className = 'small mt-1 text-warning-emphasis d-block';
        feedback.textContent = 'No se encontró una dirección cercana. Puedes escribirla manualmente.';
      }
      return;
    }

    input.value = data.direccion_encontrada;
    autoFilledAddress = data.direccion_encontrada;
    if (feedback) {
      feedback.className = 'small mt-1 text-success fw-semibold d-block';
      feedback.textContent = data.numero_encontrado
        ? `Dirección cercana encontrada: ${data.direccion_encontrada}`
        : `Calle cercana encontrada (sin número disponible): ${data.direccion_encontrada}`;
    }
  } catch (error) {
    if (requestId !== reverseGeocodeRequestId || editVersion !== addressEditVersion) return;
    if (feedback) {
      feedback.className = 'small mt-1 text-warning-emphasis d-block';
      feedback.textContent = 'No se pudo obtener la dirección automáticamente. Puedes escribirla manualmente.';
    }
  }
}

function buscarDireccionEnMapa() {
  const input = document.getElementById('inp-direccion');
  const feedback = document.getElementById('geocode-feedback');
  const btn = document.getElementById('btn-buscar-calle');
  const query = (input ? input.value : '').trim();
  if (!query || query.length < 3) return;

  if (feedback) {
    feedback.className = 'small mt-1 text-muted d-block';
    feedback.innerHTML = '<span class="spinner-border spinner-border-sm me-1 text-danger"></span> Localizando dirección en el mapa...';
  }
  if (btn) btn.disabled = true;

  fetch(`/api/geocodificar/?q=${encodeURIComponent(query)}`)
    .then(res => res.json())
    .then(data => {
      if (btn) btn.disabled = false;
      if (data.encontrado && data.lat && data.lng) {
        updateCoords(data.lat, data.lng);
        if (map && marker) {
          marker.setLatLng([data.lat, data.lng]);
          map.setView([data.lat, data.lng], 16);
          marker.bindPopup(`<b>${query}</b><br><small class="text-secondary">${data.direccion_encontrada}</small>`).openPopup();
        }
        if (feedback) {
          feedback.className = 'small mt-1 text-success fw-semibold d-block';
          feedback.innerHTML = `<i class="bi bi-check2-circle me-1"></i> Punto localizado en el mapa: Lat ${data.lat.toFixed(4)}, Lng ${data.lng.toFixed(4)}`;
        }
      } else {
        if (feedback) {
          feedback.className = 'small mt-1 text-warning-emphasis d-block';
          feedback.innerHTML = '<i class="bi bi-info-circle me-1"></i> No se encontró el número exacto. Puedes hacer clic en el mapa para ajustar el marcador.';
        }
      }
    })
    .catch(err => {
      if (btn) btn.disabled = false;
      if (feedback) {
        feedback.className = 'small mt-1 text-secondary d-block';
        feedback.innerHTML = '<i class="bi bi-geo-alt me-1"></i> Puedes hacer clic en el mapa para fijar las coordenadas exactas.';
      }
    });
}

function updateCoords(lat, lng) {
  currentLat = lat;
  currentLng = lng;
  document.getElementById('gps-latitud').value = lat;
  document.getElementById('gps-longitud').value = lng;
  const badge = document.getElementById('gps-coords-badge');
  if (badge) {
    badge.innerText = `Lat: ${lat.toFixed(4)}, Lng: ${lng.toFixed(4)}`;
  }
}

function obtenerUbicacionGPS() {
  const feedback = document.getElementById('geocode-feedback');
  if (!navigator.geolocation) {
    feedback.className = 'small mt-1 text-danger d-block';
    feedback.textContent = 'Tu navegador no soporta geolocalización GPS.';
    return;
  }
  const badge = document.getElementById('gps-coords-badge');
  if (badge) badge.innerText = 'Obteniendo GPS...';

  navigator.geolocation.getCurrentPosition(
    function(pos) {
      const lat = pos.coords.latitude;
      const lng = pos.coords.longitude;
      updateCoords(lat, lng);
      programarBusquedaDireccionCercana(lat, lng);
      if (map && marker) {
        map.setView([lat, lng], 16);
        marker.setLatLng([lat, lng]);
        marker.bindPopup('<b>Tu ubicación GPS actual</b>').openPopup();
      }
      feedback.className = 'small mt-1 text-success d-block';
      feedback.textContent = 'Ubicación GPS capturada correctamente.';
    },
    function() {
      feedback.className = 'small mt-1 text-warning-emphasis d-block';
      feedback.textContent = 'No se pudo acceder al GPS. Puedes hacer clic en el mapa para ubicar el marcador.';
      if (badge) badge.innerText = `Lat: ${currentLat.toFixed(4)}, Lng: ${currentLng.toFixed(4)}`;
    },
    { enableHighAccuracy: true, timeout: 8000 }
  );
}

function seleccionarItem(radio) {
  document.querySelectorAll('.item-btn').forEach(b => {
    b.classList.remove('active', 'border-danger', 'bg-danger-subtle');
  });
  const parentLabel = radio.closest('.item-btn');
  if (parentLabel) {
    parentLabel.classList.add('active', 'border-danger', 'bg-danger-subtle');
  }
}

function seleccionarActividadExistente(select) {
  const option = select.options[select.selectedIndex];
  const existing = Boolean(select.value);
  window.clearTimeout(reverseGeocodeTimeout);
  reverseGeocodeRequestId++;
  autoFilledAddress = '';

  // Con una actividad existente solo se agregan fotos: los pasos 1 y 2 se ocultan
  // completos (antes quedaban algunos campos bloqueados y otros editables, y el
  // mapa movía un punto que no se guardaba). Los campos ocultos se deshabilitan
  // para que no bloqueen el envío ni se envíen.
  ['activity-task-section', 'activity-location-section'].forEach(id => {
    const section = document.getElementById(id);
    section.classList.toggle('d-none', existing);
    section.querySelectorAll('input, textarea, select, button').forEach(control => {
      control.disabled = existing;
    });
  });

  const resumen = document.getElementById('actividad-resumen');
  resumen.classList.toggle('d-none', !existing);
  const datos = existing ? option.dataset : {};
  const escribir = (id, valor, vacio) => {
    const elemento = document.getElementById(id);
    elemento.textContent = valor || vacio;
    elemento.classList.toggle('text-secondary', !valor);
  };
  escribir('resumen-codigo', existing ? `#${select.value}${datos.codigo ? ' · ' + datos.codigo : ''}` : '', '');
  escribir('resumen-fecha', datos.fecha, '—');
  escribir('resumen-funcionario', datos.funcionario, '—');
  escribir('resumen-item', datos.itemName, 'Actividad general sin ítem medible');
  escribir('resumen-solicitud', datos.solicitud, '—');
  escribir('resumen-accion', datos.accion, 'Sin detalle registrado');
  escribir('resumen-direccion', datos.direccion, 'Sin dirección registrada');
  escribir('resumen-contacto', datos.contacto, 'Sin nombre registrado');
  escribir('resumen-telefono', datos.telefono, 'Sin teléfono registrado');

  if (!existing) {
    const checkedRadio = document.querySelector('input[name="item_medicion"]:checked')
      || document.querySelector('input[name="item_medicion"]');
    if (checkedRadio) {
      checkedRadio.checked = true;
      seleccionarItem(checkedRadio);
    }
    if (map) {
      // El mapa estuvo oculto: recalcula su tamaño al volver a mostrarse.
      window.setTimeout(() => map.invalidateSize(), 50);
    }
  }
}

document.addEventListener('DOMContentLoaded', () => {
  document.getElementById('inp-direccion').addEventListener('input', () => {
    addressEditVersion++;
    autoFilledAddress = '';
  });
  const checkedRadio = document.querySelector('input[name="item_medicion"]:checked');
  if (checkedRadio) {
    seleccionarItem(checkedRadio);
  }
  setTimeout(initMap, 200);

  const photosInput = document.getElementById('input-fotos-terreno');
  const photosPreview = document.getElementById('preview-fotos-terreno');
  let photos = [];
  function renderPhotoPreviews() {
    photosPreview.replaceChildren();
    photos.forEach((photo, index) => {
      const card = document.createElement('div');
      card.className = 'position-relative border rounded p-1';
      const image = document.createElement('img');
      image.alt = photo.name;
      image.className = 'rounded';
      image.style.cssText = 'width:90px;height:90px;object-fit:cover';
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'btn btn-danger btn-sm position-absolute top-0 end-0 p-0 px-1';
      remove.setAttribute('aria-label', 'Quitar ' + photo.name);
      remove.textContent = '×';
      remove.addEventListener('click', () => {
        photos.splice(index, 1);
        updatePhotoInput();
        renderPhotoPreviews();
      });
      if ((photo.type || '').startsWith('image/')) {
        const reader = new FileReader();
        reader.onload = event => { image.src = event.target.result; };
        reader.readAsDataURL(photo);
      } else {
        // Documento PDF (RF-012): se muestra un ícono en lugar de la vista previa.
        image.src = '/static/img/evidencia_terreno_placeholder.svg';
        image.alt = 'Documento ' + photo.name;
      }
      card.append(image, remove);
      photosPreview.append(card);
    });
  }
  function updatePhotoInput() {
    const transfer = new DataTransfer();
    photos.forEach(photo => transfer.items.add(photo));
    photosInput.files = transfer.files;
  }
  photosInput.addEventListener('change', () => {
    photos = photos.concat(Array.from(photosInput.files || []));
    updatePhotoInput();
    renderPhotoPreviews();
  });

  const activitySelect = document.getElementById('actividad-existente');
  activitySelect.addEventListener('change', event => {
    seleccionarActividadExistente(event.target);
  });
  // El navegador puede restaurar la selección al volver atrás.
  if (activitySelect.value) seleccionarActividadExistente(activitySelect);
  const submitButton = document.getElementById('btn-enviar');
  document.getElementById('form-terreno').addEventListener('submit', event => {
    if (!photosInput.files.length) {
      event.preventDefault();
      photosInput.setCustomValidity('Adjunta al menos una fotografía.');
      photosInput.reportValidity();
      return;
    }
    photosInput.setCustomValidity('');
    submitButton.disabled = true;
    submitButton.innerHTML = '<span class="spinner-border spinner-border-sm me-2"></span> Guardando...';
  });

  const inpDir = document.getElementById('inp-direccion');
  if (inpDir) {
    inpDir.addEventListener('blur', function() {
      if (!this.readOnly && this.value.trim().length >= 4) {
        buscarDireccionEnMapa();
      }
    });
    inpDir.addEventListener('input', function() {
      clearTimeout(geocodeTimeout);
      if (!this.readOnly && this.value.trim().length >= 6) {
        geocodeTimeout = setTimeout(buscarDireccionEnMapa, 1000);
      }
    });
  }
});

// Antes eran atributos onchange/onkeydown/onclick en la plantilla.
document.querySelectorAll('input[data-seleccion-item]').forEach((radio) => {
  radio.addEventListener('change', () => seleccionarItem(radio));
});
document.getElementById('inp-direccion')?.addEventListener('keydown', (evento) => {
  if (evento.key === 'Enter') {
    evento.preventDefault();
    buscarDireccionEnMapa();
  }
});
document.getElementById('btn-buscar-calle')?.addEventListener('click', () => buscarDireccionEnMapa());
document.getElementById('btn-gps-terreno')?.addEventListener('click', () => obtenerUbicacionGPS());
