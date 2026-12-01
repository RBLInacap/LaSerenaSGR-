#!/usr/bin/env bash
# R1 (Actividad 5): despliegue versionado y repetible del SGR en la EC2.
#
# Aplica toda la configuración que en las pruebas de la Actividad 4 se había
# hecho a mano (DEF-01, 03, 04, 05, 06 y 09) y la protección de /media/, y
# termina con la lista de verificación de los casos del servidor
# (deploy/verificar_servidor.sh). Se puede ejecutar varias veces: cada paso
# revisa el estado antes de cambiarlo.
#
# Uso (en la EC2, como root):
#   sudo bash /srv/sgr/app/deploy/desplegar.sh            # despliega origin/main
#   sudo bash /srv/sgr/app/deploy/desplegar.sh --sin-git  # no actualiza el código
#
# Variables opcionales: SGR_APP (/srv/sgr/app), SGR_VENV (/srv/sgr/venv),
# SGR_ENV (/etc/sgr.env), SGR_RAMA (main).
set -euo pipefail

APP="${SGR_APP:-/srv/sgr/app}"
VENV="${SGR_VENV:-/srv/sgr/venv}"
ENV_FILE="${SGR_ENV:-/etc/sgr.env}"
RAMA="${SGR_RAMA:-main}"
ACTUALIZAR_GIT=1
[[ "${1:-}" == "--sin-git" ]] && ACTUALIZAR_GIT=0

paso() { printf '\n==> %s\n' "$*"; }
falla() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

[[ $EUID -eq 0 ]] || falla "Ejecuta el script con sudo."
[[ -d "$APP/.git" ]] || falla "No existe el repositorio en $APP."
if [[ ! -f "$ENV_FILE" && -f "$APP/backend/.env" ]]; then
  ENV_FILE="$APP/backend/.env"
fi
[[ -f "$ENV_FILE" ]] || falla "No existe el archivo de configuración $ENV_FILE."

django() {
  sudo -u sgr bash -c 'set -a; . "$1"; set +a; cd "$2/backend"; shift 3; exec "$0" manage.py "$@"' \
    "$VENV/bin/python" "$ENV_FILE" "$APP" _ "$@"
}

valor_env() { grep -E "^$1=" "$ENV_FILE" | tail -n 1 | cut -d= -f2- || true; }

fijar_env() {
  # Agrega la variable si falta o reemplaza su valor; deja una sola línea (Actividad 3: .env sin repetidos).
  local clave="$1" valor="$2"
  if grep -qE "^$clave=" "$ENV_FILE"; then
    local temporal
    temporal="$(mktemp)"
    awk -v k="$clave" -v v="$valor" -F= '
      $1 == k { if (!hecho) { print k "=" v; hecho = 1 }; next } { print }
    ' "$ENV_FILE" > "$temporal"
    cat "$temporal" > "$ENV_FILE"
    rm -f "$temporal"
  else
    printf '%s=%s\n' "$clave" "$valor" >> "$ENV_FILE"
  fi
}

# ---------------------------------------------------------------------------
paso "1. Respaldo previo de la base de datos (R2)"
django respaldar_base_datos

# ---------------------------------------------------------------------------
if [[ $ACTUALIZAR_GIT -eq 1 ]]; then
  paso "2. Código: $RAMA desde GitHub (nunca se edita código en el servidor, R2)"
  if [[ -n "$(sudo -u sgr git -C "$APP" status --porcelain --untracked-files=no)" ]]; then
    falla "Hay cambios hechos a mano en $APP. Súbelos al repositorio o descártalos antes de desplegar."
  fi
  sudo -u sgr git -C "$APP" fetch --quiet origin
  sudo -u sgr git -C "$APP" checkout --quiet "$RAMA"
  sudo -u sgr git -C "$APP" merge --ff-only --quiet "origin/$RAMA"
fi
echo "Commit desplegado: $(sudo -u sgr git -C "$APP" rev-parse --short HEAD)"

paso "3. Dependencias"
sudo -u sgr "$VENV/bin/pip" install --quiet -r "$APP/backend/requirements.txt"

# ---------------------------------------------------------------------------
paso "4. Variables de configuración ($ENV_FILE)"
# DEF-03: un solo proxy (Nginx) delante de Django, para registrar la IP real.
fijar_env TRUSTED_PROXY_COUNT 1
# Brecha 8: Nginx entrega /media/ solo después de que Django revisa el permiso.
fijar_env MEDIA_X_ACCEL_PREFIX /media-protegida/
# R8: verificación en dos pasos obligatoria para las jefaturas.
[[ -n "$(valor_env TWO_FACTOR_REQUIRED_ROLES)" ]] || fijar_env TWO_FACTOR_REQUIRED_ROLES ADMINISTRADOR,COORDINADOR,DELEGADO
# DEF-07: antivirus de evidencias.
[[ "$(valor_env EVIDENCE_ANTIVIRUS)" == "clamd" ]] || fijar_env EVIDENCE_ANTIVIRUS clamd
# DEF-04: el correo de alertas no se puede inventar; debe definirlo el equipo.
[[ -n "$(valor_env ALERTAS_EMAIL)" ]] || falla "ALERTAS_EMAIL está vacío en $ENV_FILE: agrega los correos de los responsables."
[[ "$(valor_env DEBUG)" == "False" ]] || falla "DEBUG debe ser False en producción."
chown root:sgr "$ENV_FILE"
chmod 640 "$ENV_FILE"

# ---------------------------------------------------------------------------
paso "5. Base de datos, estáticos y revisión de despliegue"
django migrate --noinput
django collectstatic --noinput --verbosity 0
django check --deploy --fail-level WARNING

# ---------------------------------------------------------------------------
paso "6. systemd: reinicio automático (DEF-01) y tareas programadas (DEF-05, DEF-06, R5)"
for servicio in sgr nginx mariadb; do
  install -d -m 755 "/etc/systemd/system/$servicio.service.d"
  cat > "/etc/systemd/system/$servicio.service.d/restart.conf" <<'UNIDAD'
[Service]
Restart=on-failure
RestartSec=5
UNIDAD
done
# El respaldo usa el comando del proyecto (comprime, SHA-256, permisos 600, clave desde el .env).
bash "$APP/deploy/instalar_tareas.sh"
if grep -rqsE 'MYSQL_PWD=|--password|mysqldump|mariadb-dump' /etc/systemd/system/sgr-*.service; then
  falla "Hay una contraseña escrita en una unidad de systemd (DEF-06). Quítala: el respaldo la lee del .env."
fi
find /var/backups/sgr -type f -name 'sgr-respaldo-*' ! -perm 600 -exec chmod 600 {} +
systemctl daemon-reload

# ---------------------------------------------------------------------------
paso "7. Nginx: límite de subida (DEF-09) y protección de /media/ (brecha 8)"
cat > /etc/nginx/conf.d/sgr_subidas.conf <<'NGINX'
# R1: 3 fotos de 5 MiB por registro; el límite por archivo lo controla Django.
client_max_body_size 20m;
server_tokens off;
NGINX
SITIO="$(grep -lE 'proxy_pass +http://127\.0\.0\.1:8000' /etc/nginx/conf.d/*.conf | head -n 1 || true)"
[[ -n "$SITIO" ]] || falla "No encontré el sitio del SGR en /etc/nginx/conf.d (proxy_pass a 127.0.0.1:8000)."
if grep -qE 'location +/media/' "$SITIO"; then
  falla "$SITIO publica /media/ directamente. Quita ese bloque location: los archivos los entrega Django con permiso."
fi
# Nginx lee los archivos subidos (grupo nginx, solo lectura) para entregarlos con X-Accel-Redirect.
install -d -o sgr -g nginx -m 2750 "$APP/backend/media"
chgrp -R nginx "$APP/backend/media"
chmod -R g+rX,o-rwx "$APP/backend/media"
find "$APP/backend/media" -type d -exec chmod g+s {} +
if ! grep -q 'media-protegida' "$SITIO"; then
  cp -p "$SITIO" "$SITIO.antes-de-desplegar"
  # Inserta la ubicación interna antes del primer "location / {" del bloque HTTPS.
  awk -v inc="    include $APP/deploy/nginx/sgr_media.conf;" '
    !hecho && /location +\/ +\{/ { print inc; print ""; hecho = 1 } { print }
  ' "$SITIO.antes-de-desplegar" > "$SITIO"
fi
if ! nginx -t; then
  [[ -f "$SITIO.antes-de-desplegar" ]] && cp -p "$SITIO.antes-de-desplegar" "$SITIO"
  falla "La configuración de Nginx no es válida; se restauró la anterior."
fi

# ---------------------------------------------------------------------------
paso "8. Reinicio de servicios"
systemctl restart sgr
systemctl reload nginx
systemctl is-active --quiet clamd@scan 2>/dev/null || systemctl enable --now clamd@scan 2>/dev/null || \
  echo "AVISO: no se pudo activar clamd@scan; revisa la instalación de ClamAV (DEF-07)."

# ---------------------------------------------------------------------------
paso "9. Lista de verificación del servidor"
SGR_APP="$APP" SGR_VENV="$VENV" SGR_ENV="$ENV_FILE" bash "$APP/deploy/verificar_servidor.sh"
