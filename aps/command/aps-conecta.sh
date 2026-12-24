#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# What «sudo aps-conecta» runs, inside a container of the mastercontainer's image (launcher.sh): the server's disk is
# read-only at /host, AIO's configuration volume read-only at /mnt/docker-aio-config, and Docker is the server's. It
# says whether the suite, its address, its disks and its last backup are well, and offers a restart when something is
# down. A change to the server goes through the mastercontainer, as AIO's own night makes it.
set -euo pipefail
HOST=/host
DATA=/mnt/docker-aio-config/data
MASTER=nextcloud-aio-mastercontainer
CRON=/var/www/docker-aio/php/src/Cron
MIN_FREE_GB=5  # AIO's own low-space threshold (php/src/Cron/CheckFreeDiskSpace.php)
STALE_HOURS=48 # a night's backup was missed
INSTALLER="curl -fsSL https://github.com/APS-Conecta/gestion-aio/releases/latest/download/install.sh | sudo bash"

say() { printf '%s\n' "$*"; }
refuse() { printf '%s\n' "$@" "No se cambió nada."; exit 1; }

state_of() { # <container>: "<status> <health>", or "missing"
  docker inspect -f '{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}}' "$1" 2> /dev/null \
    || echo missing
}
up() { # <container>
  case "$(state_of "$1")" in
    "running unhealthy"*) return 1 ;;
    running*) return 0 ;;
    *) return 1 ;;
  esac
}
fact() { sed -n "s/^$1=//p" <<< "$facts"; }
answers() { # the suite, asked on this server under its own name, so no internet or DNS is needed
  local status
  status="$(curl -ksS --max-time 10 --resolve "$domain:443:127.0.0.1" "https://$domain/status.php" 2> /dev/null)" \
    && [[ "$status" == *'"maintenance":false'* ]]
}
down_containers() { # each of the suite's containers that is not up, without AIO's prefix
  local name
  for name in $(fact container); do up "$name" || say "${name#nextcloud-aio-}"; done
}
suite_well() { [ -z "$(down_containers)" ] && answers; }

# Never while the wizard, a night, a backup or a restore is under way. The lock file is the one daily-backup.sh reads;
# one left behind with the mastercontainer stopped holds no night.
refuse_unless_free() {
  local names
  grep -qs '"closed": true' "$HOST/var/lib/aps-conecta/provisionador/state.json" \
    || refuse "El asistente de instalación no ha terminado: ábrelo con el enlace del instalador." \
      "Para obtener un enlace nuevo:  $INSTALLER"
  names="$(docker ps --format '{{.Names}}')"
  if grep -qxE 'nextcloud-aio-(borgbackup|watchtower)' <<< "$names" \
    || { [ -f "$DATA/daily_backup_running" ] && grep -qx "$MASTER" <<< "$names"; }; then
    refuse "Hay una copia de seguridad, una restauración o la actualización nocturna en curso." \
      "Espera a que termine y vuelve a ejecutar: sudo aps-conecta"
  fi
}

disk() { # <whose> <folder on the server>: its line when the folder is missing or nearly full
  local free
  free="$(df -Pk "$HOST$2" 2> /dev/null | awk 'NR == 2 {print int($4 / 1048576)}')" || free=""
  if [ -z "$free" ]; then
    say "- No se encuentra el disco de $1 ($2)."
  elif [ "$free" -lt "$MIN_FREE_GB" ]; then
    say "- Queda menos de $MIN_FREE_GB GB en el disco de $1 ($2)."
  fi
}
report_disks() {
  local lines files backup
  files="$(fact files)" backup="$(fact backup)"
  lines="$(
    disk "el sistema" "$(docker info -f '{{.DockerRootDir}}')"
    case "$files" in /*) disk "los archivos" "$files" ;; esac
    case "$backup" in /*) disk "la copia de seguridad" "$backup" ;; esac
  )"
  if [ -z "$lines" ]; then say "Discos: con espacio."; else say "Discos:" && say "$lines"; fi
}
report_backup() {
  local when age
  when="$(fact backup_time)" age="$(fact backup_age_hours)"
  if [ -z "$(fact backup)" ]; then
    say "Copia de seguridad: no hay un destino configurado."
  elif [ -z "$when" ]; then
    say "Copia de seguridad: todavía no hay ninguna."
  else
    say "Última copia de seguridad: $when."
    [ -z "$age" ] || [ "$age" -lt "$STALE_HOURS" ] || say "- Tiene $STALE_HOURS horas o más."
  fi
}

restart() {
  local reply name
  printf '\n¿Reiniciar ahora? La suite puede quedar sin servicio unos minutos. [s/N] '
  read -r reply || reply=""
  say ""
  case "$reply" in
    s | S | si | Si | sí | Sí) ;;
    *) refuse "No se reinició." ;;
  esac
  if ! up "$MASTER"; then
    [ "$(state_of "$MASTER")" != missing ] \
      || refuse "El contenedor maestro no existe. Con internet, vuelve a ejecutar el instalador:  $INSTALLER"
    say "Iniciando el contenedor maestro..."
    docker restart "$MASTER" > /dev/null
    for _ in $(seq 60); do
      [ "$(state_of "$MASTER")" != "running healthy" ] || break
      sleep 5
    done
  fi
  if ! suite_well; then
    say "Reiniciando la suite. Puede tardar varios minutos..."
    for name in StopContainers StartContainers; do
      docker exec --user www-data "$MASTER" php "$CRON/$name.php" > /dev/null 2>&1 || break
    done
  fi
  for _ in $(seq 90); do
    if suite_well && up "$MASTER"; then
      say "La suite volvió a responder."
      return 0
    fi
    sleep 10
  done
  say "La suite sigue sin responder."
  for name in $(down_containers); do say "- $name sigue detenido."; done
  say "Anota este mensaje y pide ayuda a APS Conecta."
  return 1
}

diagnose() {
  local name down master=""
  refuse_unless_free
  facts="$(php /aps/facts.php)" || refuse "No se pudo leer la configuración de la suite."
  domain="$(fact domain)"
  up "$MASTER" || master=down
  down="$(down_containers)"
  if [ -z "$master$down" ] && answers; then
    say "La suite funciona."
    say "Dirección: https://$domain responde en este servidor."
  else
    say "La suite tiene problemas:"
    [ -z "$master" ] || say "- El contenedor maestro está detenido."
    for name in $down; do say "- $name está detenido."; done
    answers || say "- https://$domain no responde en este servidor."
  fi
  getent hosts "$domain" > /dev/null 2>&1 \
    || say "Aviso: el nombre $domain no se resuelve desde este servidor (sin internet, es esperable)."
  report_disks
  report_backup
  if [ -z "$master" ] && [ -z "$down" ] && answers; then
    say "No se cambió nada."
  else
    restart
  fi
}

say "APS Conecta Gestión ${APS_VERSION:-(versión desconocida)}"
# The command's actions: a new one is one more line here.
case "${1:-}" in
  "") diagnose ;;
  *)
    say "Uso: sudo aps-conecta"
    exit 2
    ;;
esac
