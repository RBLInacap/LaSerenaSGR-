#!/usr/bin/env bash
# R1 (Actividad 5): lista de verificación del servidor.
#
# Repite, de forma automática, los casos de prueba que dependen de la
# configuración del servidor y que fallaron en la primera ejecución de la
# Actividad 4 (CP-07, 16, 20, 22, 24 y 25), más la protección de /media/, la
# verificación en dos pasos (R8), la coherencia de datos (R3) y que el servidor
# tenga el mismo commit que main (R2). Termina con código 1 si algo falla.
#
# Uso (en la EC2):  sudo bash /srv/sgr/app/deploy/verificar_servidor.sh [dominio]
set -uo pipefail

APP="${SGR_APP:-/srv/sgr/app}"
VENV="${SGR_VENV:-/srv/sgr/venv}"
ENV_FILE="${SGR_ENV:-/etc/sgr.env}"
[[ ! -f "$ENV_FILE" && -f "$APP/backend/.env" ]] && ENV_FILE="$APP/backend/.env"
BACKUP_DIR="/var/backups/sgr"

valor_env() { grep -E "^$1=" "$ENV_FILE" 2>/dev/null | tail -n 1 | cut -d= -f2- ; }
DOMINIO="${1:-$(valor_env ALLOWED_HOSTS | cut -d, -f1)}"
DOMINIO="${DOMINIO:-127.0.0.1}"
[[ -n "$(valor_env BACKUP_DIR)" ]] && BACKUP_DIR="$(valor_env BACKUP_DIR)"

FALLAS=0
ok() { printf '  [OK]    %s\n' "$*"; }
mal() { printf '  [FALLA] %s\n' "$*"; FALLAS=$((FALLAS + 1)); }
revisar() { local descripcion="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$descripcion"; else mal "$descripcion"; fi; }
codigo_http() { curl -sk -o /dev/null -w '%{http_code}' --resolve "$DOMINIO:443:127.0.0.1" "https://$DOMINIO$1"; }
django() {
  sudo -u sgr bash -c 'set -a; . "$1"; set +a; cd "$2/backend"; shift 3; exec "$0" manage.py "$@"' \
    "$VENV/bin/python" "$ENV_FILE" "$APP" _ "$@"
}

echo "Verificación del servidor SGR ($DOMINIO) - $(date '+%d-%m-%Y %H:%M')"

echo "CP-16 Disponibilidad (DEF-01)"
for servicio in sgr nginx mariadb; do
  revisar "$servicio activo" systemctl is-active --quiet "$servicio"
  politica="$(systemctl show -p Restart --value "$servicio")"
  [[ "$politica" == "on-failure" || "$politica" == "always" ]] && ok "$servicio con reinicio automático ($politica)" \
    || mal "$servicio sin reinicio automático (Restart=$politica)"
done
revisar "Vigilancia sgr-monitor.timer activa" systemctl is-active --quiet sgr-monitor.timer
[[ "$(codigo_http /health/)" == "200" ]] && ok "/health/ responde 200" || mal "/health/ no responde 200"

echo "CP-20 Confidencialidad"
redireccion="$(curl -s -o /dev/null -w '%{http_code}' --resolve "$DOMINIO:80:127.0.0.1" "http://$DOMINIO/login/")"
[[ "$redireccion" == "301" ]] && ok "HTTP redirige a HTTPS (301)" || mal "HTTP responde $redireccion en vez de 301"
permisos="$(stat -c '%a' "$ENV_FILE")"
[[ "${permisos: -1}" == "0" ]] && ok "$ENV_FILE no es legible por otros usuarios ($permisos)" \
  || mal "$ENV_FILE es legible por cualquier usuario ($permisos)"

echo "CP-22 Auditoría (DEF-03, DEF-04)"
[[ "$(valor_env TRUSTED_PROXY_COUNT)" == "1" ]] && ok "TRUSTED_PROXY_COUNT=1 (IP real del usuario)" \
  || mal "TRUSTED_PROXY_COUNT no es 1: la auditoría registraría 127.0.0.1"
[[ -n "$(valor_env ALERTAS_EMAIL)" ]] && ok "ALERTAS_EMAIL configurado" || mal "ALERTAS_EMAIL vacío: las alertas no llegan"
revisar "Triggers de auditoría inmutable instalados" bash -c \
  "mariadb -N -e \"SELECT COUNT(*) FROM information_schema.triggers WHERE trigger_name IN ('auditorias_no_update','auditorias_no_delete')\" | grep -qx 2"

echo "CP-24 Respaldo (DEF-05, DEF-06)"
revisar "sgr-respaldo.timer activo" systemctl is-active --quiet sgr-respaldo.timer
revisar "El respaldo usa el comando del proyecto" grep -q 'respaldar_base_datos' /etc/systemd/system/sgr-respaldo.service
if grep -rqsE 'MYSQL_PWD=|--password|mysqldump|mariadb-dump' /etc/systemd/system/sgr-*.service; then
  mal "Hay una contraseña o un volcado manual en una unidad de systemd"
else
  ok "Ninguna unidad de systemd contiene contraseñas"
fi
ultimo="$(ls -1t "$BACKUP_DIR"/sgr-respaldo-*.gz 2>/dev/null | head -n 1)"
if [[ -z "$ultimo" ]]; then
  mal "No hay respaldos en $BACKUP_DIR"
else
  [[ -s "$ultimo" ]] && ok "Último respaldo con contenido: $(basename "$ultimo")" || mal "El último respaldo está vacío"
  [[ "$(stat -c '%a' "$ultimo")" == "600" ]] && ok "Respaldo con permisos 600" || mal "Respaldo legible por otros usuarios"
  revisar "SHA-256 del respaldo coincide" bash -c "cd '$BACKUP_DIR' && sha256sum -c --status '$(basename "$ultimo").sha256'"
  revisar "Respaldo de menos de 26 horas" bash -c "[[ \$(( \$(date +%s) - \$(stat -c %Y '$ultimo') )) -lt 93600 ]]"
fi
revisar "Prueba trimestral de restauración programada (R5)" systemctl is-active --quiet sgr-prueba-restauracion.timer
[[ -n "$(valor_env BACKUP_S3_BUCKET)" ]] && ok "Copia de respaldos fuera de la instancia (S3)" \
  || mal "Sin copia de respaldos fuera de la instancia: configura BACKUP_S3_BUCKET (R5)"

echo "CP-25 Antivirus (DEF-07)"
revisar "clamd activo" bash -c "systemctl is-active --quiet clamd@scan || systemctl is-active --quiet clamd"
[[ "$(valor_env EVIDENCE_ANTIVIRUS)" == "clamd" ]] && ok "EVIDENCE_ANTIVIRUS=clamd" || mal "El antivirus de evidencias está desactivado"
revisar "El archivo de prueba EICAR se bloquea" django shell -c "
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from sgr_app.services.antivirus import MENSAJE_INFECTADO, escanear_archivo
eicar = ContentFile(b'X5O!P%@AP[4\\\\PZX54(P^)7CC)7}\$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!\$H+H*', name='eicar.txt')
try:
    escanear_archivo(eicar)
except ValidationError as error:
    # Con el antivirus caído también hay ValidationError: solo vale el bloqueo por infección.
    raise SystemExit(0 if MENSAJE_INFECTADO in error.messages else 1)
raise SystemExit(1)
"

echo "CP-07 Subida de evidencias (DEF-09)"
configuracion_nginx="$(nginx -T 2>/dev/null)"
grep -qE 'client_max_body_size +20m' <<<"$configuracion_nginx" && ok "Nginx acepta hasta 20 MB por envío" \
  || mal "Nginx sin client_max_body_size 20m (rechazaría fotos de 5 MiB)"
grep -qE 'server_tokens +off' <<<"$configuracion_nginx" && ok "Nginx no muestra su versión" || mal "Nginx muestra su versión"

echo "Brecha 8 /media/"
[[ "$(valor_env MEDIA_X_ACCEL_PREFIX)" == "/media-protegida/" ]] && ok "MEDIA_X_ACCEL_PREFIX configurado" \
  || mal "MEDIA_X_ACCEL_PREFIX no es /media-protegida/"
[[ "$(codigo_http /media-protegida/evidencias/prueba.jpg)" == "404" ]] && ok "/media-protegida/ no se puede pedir directamente" \
  || mal "/media-protegida/ responde sin pasar por Django"
codigo_media="$(codigo_http /media/evidencias/prueba.jpg)"
[[ "$codigo_media" == "302" ]] && ok "/media/ sin sesión redirige al login" || mal "/media/ sin sesión responde $codigo_media (debe ser 302)"

echo "R8 Verificación en dos pasos"
grep -q 'ADMINISTRADOR' <<<"$(valor_env TWO_FACTOR_REQUIRED_ROLES)" && ok "2FA obligatoria para jefaturas: $(valor_env TWO_FACTOR_REQUIRED_ROLES)" \
  || mal "La verificación en dos pasos no es obligatoria para las jefaturas"

echo "R3 Coherencia de datos (DEF-02)"
revisar "verificar_coherencia sin hallazgos críticos" django verificar_coherencia

echo "R2 Versión desplegada"
local_commit="$(sudo -u sgr git -C "$APP" rev-parse HEAD 2>/dev/null)"
remoto_commit="$(sudo -u sgr git -C "$APP" ls-remote origin refs/heads/main 2>/dev/null | cut -f1)"
[[ -n "$local_commit" && "$local_commit" == "$remoto_commit" ]] && ok "El servidor tiene el mismo commit que main (${local_commit:0:7})" \
  || mal "El servidor (${local_commit:0:7}) no está en el commit de main (${remoto_commit:0:7})"
[[ -z "$(sudo -u sgr git -C "$APP" status --porcelain --untracked-files=no 2>/dev/null)" ]] && ok "Sin cambios de código hechos a mano" \
  || mal "Hay cambios de código hechos a mano en el servidor"

echo
if [[ $FALLAS -eq 0 ]]; then
  echo "Resultado: todo correcto."
else
  echo "Resultado: $FALLAS punto(s) con falla."
fi
exit $(( FALLAS > 0 ))
