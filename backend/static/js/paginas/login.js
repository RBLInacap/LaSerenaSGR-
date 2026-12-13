// Extraído de templates/login.html para quitar 'unsafe-inline' de la CSP.
document.getElementById('toggle-password').addEventListener('click', function () {
  const passwordInput = document.getElementById('inp-pwd');
  const isVisible = passwordInput.type === 'text';
  const icon = this.querySelector('i');

  passwordInput.type = isVisible ? 'password' : 'text';
  this.setAttribute('aria-pressed', String(!isVisible));
  this.setAttribute('aria-label', isVisible ? 'Mostrar contraseña' : 'Ocultar contraseña');
  icon.classList.toggle('bi-eye', isVisible);
  icon.classList.toggle('bi-eye-slash', !isVisible);
});
