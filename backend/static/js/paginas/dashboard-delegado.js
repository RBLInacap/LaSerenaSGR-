// Extraído de templates/dashboard_delegado.html para quitar 'unsafe-inline' de la CSP.
(function () {
  const puntos = JSON.parse(document.getElementById('puntos-mapa-territorial').textContent);
  const mapa = L.map('mapa-territorial');
  L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}', {
    maxZoom: 19,
    attribution: 'Tiles &copy; Esri'
  }).addTo(mapa);
  const capa = L.featureGroup(puntos.map(function (p) {
    return L.circleMarker([p.lat, p.lng], { radius: 6, color: '#B30000', fillOpacity: 0.6 })
      .bindTooltip('Solicitud del ' + p.fecha.split('-').reverse().join('/'));
  })).addTo(mapa);
  const encuadrar = function () {
    mapa.invalidateSize();
    mapa.fitBounds(capa.getBounds(), { padding: [20, 20], maxZoom: 15 });
  };
  encuadrar();
  // Si el panel se abrió en otra pestaña, el mapa se dibuja al mostrar la suya.
  const pestana = document.getElementById('pestana-principal');
  if (pestana) pestana.addEventListener('shown.bs.tab', encuadrar);
})();
