// Extraído de templates/dashboard_general.html para quitar 'unsafe-inline' de la CSP.
(() => {
  const updatedAt = document.getElementById('dashboard-updated-at');
  const refreshButton = document.getElementById('dashboard-refresh-now');
  if (!updatedAt || !refreshButton) return;

  updatedAt.dateTime = new Date().toISOString();
  updatedAt.textContent = new Intl.DateTimeFormat('es-CL', {
    timeStyle: 'short'
  }).format(new Date());

  refreshButton.addEventListener('click', () => window.location.reload());
  window.setInterval(() => {
    if (document.visibilityState === 'visible') window.location.reload();
  }, 60_000);
})();
