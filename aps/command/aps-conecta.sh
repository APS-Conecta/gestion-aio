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
UNDER_WAY="Hay una copia de seguridad, una restauración o la actualización nocturna en curso."
INSTALLER="curl -fsSL https://github.com/APS-Conecta/gestion-aio/releases/latest/download/install.sh | sudo bash"

say() { printf '%s\n' "$*"; }
refuse() { printf '%s\n' "$@" "No se cambió nada."; exit 1; }

state_of() { # <container>: "<status> <health>", or "missing"
  local state # docker inspect prints an empty line before it fails on a missing container: keep none of it
  state="$(docker inspect -f '{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}}' "$1" 2> /dev/null)" \
    || state=missing
  say "$state"
}
up() { # <container>
  case "$(state_of "$1")" in
    "running unhealthy"*) return 1 ;;
    running*) return 0 ;;
    *) return 1 ;;
  esac
}
fault() { # <container>: what to say of one that is not up
  case "$(state_of "$1")" in
    missing) say "no existe" ;;
    exited* | created* | dead*) say "está detenido" ;;
    *) say "está con problemas" ;;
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

# A night, a backup, a restore or an update. The lock file is the one daily-backup.sh reads; one left behind with the
# mastercontainer stopped holds no night.
under_way() {
  local names
  names="$(docker ps --format '{{.Names}}')" || exit 1
  grep -qxE 'nextcloud-aio-(borgbackup|watchtower)' <<< "$names" \
    || { [ -f "$DATA/daily_backup_running" ] && grep -qx "$MASTER" <<< "$names"; }
}
refuse_if_under_way() {
  ! under_way || refuse "$UNDER_WAY" "Espera a que termine y vuelve a ejecutar: sudo aps-conecta"
}

# Never while the wizard, a night, a backup or a restore is under way.
refuse_unless_free() {
  grep -qs '"closed": true' "$HOST/var/lib/aps-conecta/provisionador/state.json" \
    || refuse "El asistente de instalación no ha terminado: ábrelo con el enlace del instalador." \
      "Para obtener un enlace nuevo:  $INSTALLER"
  refuse_if_under_way
}

disk() { # <whose, with its preposition> <folder on the server>: its line when the folder is missing or nearly full
  local free
  free="$(df -Pk "$HOST$2" 2> /dev/null | awk 'NR == 2 {print int($4 / 1048576)}')" || free=""
  if [ -z "$free" ]; then
    say "- No se encuentra el disco $1 ($2)."
  elif [ "$free" -lt "$MIN_FREE_GB" ]; then
    say "- Queda menos de $MIN_FREE_GB GB en el disco $1 ($2)."
  fi
}
report_disks() {
  local lines files backup
  files="$(fact files)" backup="$(fact backup)"
  lines="$(
    disk "del sistema" "$(docker info -f '{{.DockerRootDir}}')"
    case "$files" in /*) disk "de los archivos" "$files" ;; esac
    case "$backup" in /*) disk "de la copia de seguridad" "$backup" ;; esac
  )"
  if [ -z "$lines" ]; then say "Discos: con espacio."; else say "Discos:" && say "$lines"; fi
}
report_backup() {
  local when age code
  when="$(fact backup_time)" age="$(fact backup_age_hours)"
  if [ -z "$(fact backup)" ]; then
    say "Copia de seguridad: no hay un destino configurado."
    return 0
  fi
  if [ -z "$when" ]; then
    say "Copia de seguridad: todavía no hay ninguna."
  else
    say "Última copia de seguridad: $when UTC."
    [ -z "$age" ] || [ "$age" -lt "$STALE_HOURS" ] || say "- Tiene $STALE_HOURS horas o más."
  fi
  # AIO's own reading of the last operation (GetBackupcontainerExitCode); no container, no operation.
  code="$(docker inspect -f '{{.State.ExitCode}}' nextcloud-aio-borgbackup 2> /dev/null)" || code=0
  [ "$code" -le 0 ] || say "- La última operación de copia terminó con un error."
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
  refuse_if_under_way # a night may have started while the question waited
  trap '' HUP         # a terminal that closes from here on must not leave the suite stopped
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
    # A mastercontainer started over a leftover lock file runs that night's backup at once (cron.sh).
    if under_way; then
      say "$UNDER_WAY" "La suite queda a cargo de esa tarea: espera a que termine y vuelve a ejecutar: sudo aps-conecta"
      return 1
    fi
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
  for name in $(down_containers); do say "- $name $(fault "nextcloud-aio-$name")."; done
  say "Anota este mensaje y pide ayuda a APS Conecta."
  return 1
}

diagnose() {
  local name down master="" answered=""
  refuse_unless_free
  facts="$(php /aps/facts.php)" || refuse "No se pudo leer la configuración de la suite."
  domain="$(fact domain)"
  up "$MASTER" || master=down
  down="$(down_containers)"
  ! answers || answered=yes
  if [ -z "$master$down" ] && [ -n "$answered" ]; then
    say "La suite funciona."
    say "Dirección: https://$domain responde en este servidor."
  else
    say "La suite tiene problemas:"
    [ -z "$master" ] || say "- El contenedor maestro $(fault "$MASTER")."
    for name in $down; do say "- $name $(fault "nextcloud-aio-$name")."; done
    [ -n "$answered" ] || say "- https://$domain no responde en este servidor."
  fi
  getent hosts "$domain" > /dev/null 2>&1 \
    || say "Aviso: el nombre $domain no se resuelve desde este servidor (sin internet, es esperable)."
  report_disks
  report_backup
  if [ -z "$master$down" ] && [ -n "$answered" ]; then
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
