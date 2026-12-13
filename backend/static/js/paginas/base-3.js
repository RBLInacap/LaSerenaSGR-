// Extraído de templates/base.html para quitar 'unsafe-inline' de la CSP.
const STORAGE_KEY = 'matriz_sgr_offline_queue';

function actualizarEstadoRed() {
  const syncBtn = document.getElementById('sync-btn');
  const offlineCountSpan = document.getElementById('offline-count');
  const queue = obtenerColaOffline();

  if (!syncBtn || !offlineCountSpan) return;

  if (queue.length > 0) {
    syncBtn.classList.remove('d-none');
    offlineCountSpan.innerText = queue.length;
    if (navigator.onLine) {
      sincronizarColaOffline();
    }
  } else {
    syncBtn.classList.add('d-none');
  }
}

function obtenerColaOffline() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    return raw ? JSON.parse(raw) : [];
  } catch {
    return [];
  }
}

let sincronizando = false;

function guardarRegistroOffline(registro) {
  const queue = obtenerColaOffline();
  const yaExiste = queue.some(q => q.id_local === registro.id_local);
  if (!yaExiste) {
    queue.push(registro);
    localStorage.setItem(STORAGE_KEY, JSON.stringify(queue));
    actualizarEstadoRed();
  }
}

async function sincronizarColaOffline() {
  if (sincronizando) return;
  const queue = obtenerColaOffline();
  if (queue.length === 0) return;

  sincronizando = true;
  localStorage.setItem(STORAGE_KEY, JSON.stringify([]));

  const syncBtn = document.getElementById('sync-btn');
  if (syncBtn) syncBtn.disabled = true;

  let enviados = 0;
  const pendientesDeReintento = [];

  for (const item of queue) {
    try {
      const csrfCookie = document.cookie.split('; ').find(cookie => cookie.startsWith('csrftoken='));
      const csrf = document.querySelector('[name=csrfmiddlewaretoken]')?.value
        || (csrfCookie ? decodeURIComponent(csrfCookie.split('=')[1]) : '');
      const res = await fetch('/api/actividades/', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': csrf
        },
        body: JSON.stringify(item)
      });
      if (res.ok) {
        enviados++;
      } else {
        pendientesDeReintento.push(item);
      }
    } catch (e) {
      pendientesDeReintento.push(item);
    }
  }

  if (pendientesDeReintento.length > 0) {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(pendientesDeReintento));
  }
  sincronizando = false;
  if (syncBtn) syncBtn.disabled = false;
  actualizarEstadoRed();
  if (enviados > 0) {
    alert("¡Sincronización completada! Se registraron " + enviados + " actividades.");
    window.location.reload();
  }
}

window.addEventListener('online', actualizarEstadoRed);
window.addEventListener('offline', actualizarEstadoRed);
document.addEventListener('DOMContentLoaded', actualizarEstadoRed);

document.getElementById('sync-btn')?.addEventListener('click', () => sincronizarColaOffline());
