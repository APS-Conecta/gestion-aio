#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# What «sudo aps-conecta» runs, inside a container of the mastercontainer's image (launcher.sh): the server's disk is
# read-only at /host, AIO's configuration volume read-only at /mnt/docker-aio-config, and Docker is the server's. It
# says whether the suite, its address, its disks and its last backup are well, and offers a restart when something is
# down, the Entrance's alone when nothing else is, or, after an update that broke the suite, the way back to the release before it (go-back.sh). A change to the
# suite goes through the mastercontainer, as AIO's own night makes it; the way back also replaces its data and the
# mastercontainer itself, and only «disco», which prepares a disk for the backups, reaches the server itself (on-server.sh).
# «destrabar» ends a night that hangs.
# «abrir» opens AIO's page to the server's network for a while, from a container of its own; «cuentas» opens the suite to
# everyone after a restore, for when no administrator can review the accounts on its page.
set -euo pipefail
HOST=/host
DATA=/mnt/docker-aio-config/data
MASTER=nextcloud-aio-mastercontainer
NEXTCLOUD=nextcloud-aio-nextcloud
ENTRANCE=nextcloud-aio-entrance
COMMAND=aps-conecta-command # this container, as launcher.sh names it
DISK=aps-conecta-disk
PAGE=aps-conecta-page
PAGE_MINUTES=30
DISKS_UNREAD="No se pudieron leer los discos de este servidor."
STALE_HOURS=48 # a night's backup was missed
UNDER_WAY="Hay una copia de seguridad, una restauración, un reinicio de la suite o la actualización nocturna en curso."
UPDATING="La suite se está actualizando. Si se detiene ahora, puede quedar con aplicaciones apagadas o sin funcionar."
TAKEN=75 # alone's exit code while another stops and starts the suite, whom UNDER_WAY then names
ITSELF="el comando «sudo aps-conecta»"
ENTRANCE_LOST="La puerta de entrada de la suite no está funcionando."
INSTALLER="curl -fsSL https://github.com/APS-Conecta/gestion-aio/releases/latest/download/install.sh | sudo bash"
# shellcheck source=/dev/null
source /suite-back.sh # GOING_BACK, CRON, NIGHT_LOCK, NIGHTLY, HUNG, busy_with and update_under_way
# shellcheck source=/dev/null
source /release-before.sh # HISTORY, ROOM_GB and recorded
# shellcheck source=/dev/null
source /aps/go-back.sh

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
say_down() { # <the containers that are not up, without AIO's prefix>
  local name
  for name; do
    if [ "nextcloud-aio-$name" = "$ENTRANCE" ]; then say "- $ENTRANCE_LOST"; else say "- $name $(fault "nextcloud-aio-$name")."; fi
  done
}
fact() { sed -n "s/^$1=//p" <<< "$facts"; }
read_facts() { facts="$(php /aps/facts.php)" || refuse "No se pudo leer la configuración de la suite."; }
# The suite, asked on this server under its own name, so no internet or DNS is needed: at any address of the server but
# 127.0.0.1, which the Entrance leaves alone. Docker's own networks have one with the network cable out too.
answers() {
  local status address
  address="$(ip -4 -o address show scope global | sed -n '1s/.* inet \([0-9.]*\).*/\1/p')"
  status="$(curl -ksS --max-time 10 --resolve "$domain:443:${address:-127.0.0.1}" "https://$domain/status.php" 2> /dev/null)" \
    && [[ "$status" == *'"maintenance":false'* ]]
}
down_containers() { # each of the suite's containers that is not up, without AIO's prefix
  local name
  for name in $(fact container); do up "$name" || say "${name#nextcloud-aio-}"; done
}
answers_inside() { # through its front, on Docker's own network, without the Entrance
  # shellcheck disable=SC2016 # expands in the mastercontainer
  docker exec --user www-data "$MASTER" bash -c 'source /suite-back.sh && domain="$1" && suite_answers' bash "$domain" 2> /dev/null
}
suite_well() { [ -z "$(down_containers)" ] && answers; }

# Runs in the mastercontainer as the only one that stops and starts the suite (suite-back.sh), or not at all.
alone() { # <command> [<its arguments>]
  local said code=0
  said="$(docker exec --user www-data "$MASTER" bash -c \
    "source /suite-back.sh && { take_suite now '$ITSELF' || exit $TAKEN; } && \"\$@\" > /dev/null" bash "$@" 2> /dev/null)" \
    || code=$?
  [ "$code" != "$TAKEN" ] || UNDER_WAY="$said"
  return "$code"
}

# A night, a backup, a restore, an update or another start of the suite. The lock file is the one daily-backup.sh reads;
# one left behind with the mastercontainer stopped holds no night.
under_way() {
  local names code=0
  names="$(docker ps --format '{{.Names}}')" || exit 1
  if [ -f "$DATA/daily_backup_running" ] && grep -qx "$MASTER" <<< "$names"; then
    UNDER_WAY="$(busy_with "$NIGHTLY")"
    return 0
  fi
  ! grep -qxE 'nextcloud-aio-(borgbackup|watchtower)' <<< "$names" || return 0
  grep -qx "$MASTER" <<< "$names" || return 1
  alone true || code=$?
  [ "$code" = "$TAKEN" ]
}
refuse_if_under_way() {
  ! under_way || refuse "$UNDER_WAY" "Espera a que termine y vuelve a ejecutar: sudo aps-conecta"
}
# Before anything that stops the suite, and again after each question about it
refuse_if_updating() {
  ! update_under_way || refuse "$UPDATING" "Espera unos minutos y vuelve a ejecutar: sudo aps-conecta"
}

refuse_unless_installed() {
  grep -qs '"closed": true' "$HOST/var/lib/aps-conecta/provisionador/state.json" \
    || refuse "El asistente de instalación no ha terminado: ábrelo con el enlace del instalador." \
      "Para obtener un enlace nuevo:  $INSTALLER"
}
# Never while the wizard, a night, a backup or a restore is under way.
refuse_unless_free() {
  refuse_unless_installed
  refuse_if_under_way
}

disk() { # <whose, with its preposition> <folder on the server>: its line when the folder is missing or nearly full
  local free
  free="$(df -Pk "$HOST$2" 2> /dev/null | awk 'NR == 2 {print int($4 / 1048576)}')" || free=""
  if [ -z "$free" ]; then
    say "- No se encuentra el disco $1 ($2)."
  elif [ "$free" -lt "$ROOM_GB" ]; then
    say "- Queda menos de $ROOM_GB GB en el disco $1 ($2)."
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
  [[ "$lines" != *"copia de seguridad"* ]] || say "Para guardar las copias en otro disco: sudo aps-conecta disco"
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

answer() { # <question>: what the person typed, on REPLY; nothing when the terminal closed
  printf '\n%s ' "$1"
  read -r REPLY || REPLY=""
  say ""
}
yes_to() { # <question>
  answer "$1 [s/N]"
  case "$REPLY" in s | S | si | Si | sí | Sí) ;; *) return 1 ;; esac
}

wait_for_master() {
  for _ in $(seq 60); do
    [ "$(state_of "$MASTER")" != "running healthy" ] || break
    sleep 5
  done
}
restart_suite() { alone sh -c "php $CRON/StopContainers.php && php $CRON/StartContainers.php"; }
wait_for_suite() {
  for _ in $(seq 90); do
    if suite_well && up "$MASTER"; then
      say "La suite volvió a responder."
      return 0
    fi
    sleep 10
  done
  say "La suite sigue sin responder."
  # shellcheck disable=SC2046 # a word for each container
  say_down $(down_containers)
  say "Anota este mensaje y pide ayuda a APS Conecta."
  return 1
}

night_under_way() { # and not a backup container alone, which may be the page's restore
  local UNDER_WAY="" # what under_way says this time
  under_way && [[ "$UNDER_WAY" == *"$HUNG"* ]]
}
free_night() { # one that hangs: whatever it waits for ends, and the mastercontainer starts again without its lock file
  refuse_unless_installed
  night_under_way || refuse "No hay una copia nocturna en curso."
  say "Esto corta la copia de seguridad o la actualización de esta noche. Hazlo solo si lleva muchas horas."
  yes_to "¿Cortarla ahora?" || refuse "La copia nocturna sigue en curso."
  night_under_way || refuse "No hay una copia nocturna en curso." # it may have ended while the question waited
  trap '' HUP
  # the mastercontainer first, or the night goes on once its backup ends; the other two may not exist
  if docker stop "$MASTER" > /dev/null \
    && { docker stop -t 60 nextcloud-aio-borgbackup nextcloud-aio-watchtower > /dev/null 2>&1 || true; } \
    && on_volume "rm -f \"\$NIGHT_LOCK\"" && docker start "$MASTER" > /dev/null; then
    wait_for_master
    say "La copia nocturna se cortó. Revisa la suite con: sudo aps-conecta"
  else
    say "No se pudo destrabar la copia nocturna. Revisa la suite con: sudo aps-conecta"
    exit 1
  fi
}

review_pending() { # a restored copy whose accounts no administrator reviewed yet: nobody else enters (aps/suite/lib/Door.php)
  # shellcheck disable=SC2016 # expands in Nextcloud's container
  docker exec "$NEXTCLOUD" sh -c 'test -e "$NEXTCLOUD_DATA_DIR/aps-accounts-review/pending"' > /dev/null 2>&1
}
open_to_everyone() {
  refuse_unless_installed
  up "$NEXTCLOUD" || refuse "Nextcloud $(fault "$NEXTCLOUD"). Ejecuta primero: sudo aps-conecta"
  review_pending || refuse "La suite no espera una revisión de cuentas."
  say "Se restauró una copia de seguridad. Por ahora solo entran los administradores, hasta que uno revise las cuentas en «Administración de la suite»."
  say "Si la abres sin esa revisión, también podrá entrar quien ya no trabaja aquí y tenía cuenta el día de la copia."
  yes_to "¿Abrir la suite para todos ahora?" || refuse "La suite sigue abierta solo para los administradores."
  # the app's own way leaves a line in the history; without it, the mark goes all the same
  docker exec --user www-data "$NEXTCLOUD" php /var/www/html/occ aps_suite:open > /dev/null 2>&1 || true
  # shellcheck disable=SC2016 # expands in Nextcloud's container
  docker exec "$NEXTCLOUD" sh -c 'rm -rf "$NEXTCLOUD_DATA_DIR/aps-accounts-review"' > /dev/null 2>&1 \
    || refuse "No se pudo abrir la suite. Anota este mensaje y pide ayuda a APS Conecta."
  say "La suite está abierta para todos."
}

restart() {
  local code="$TAKEN"
  yes_to "¿Reiniciar ahora? La suite puede quedar sin servicio unos minutos." || refuse "No se reinició."
  refuse_if_under_way # a night may have started while the question waited
  refuse_if_updating
  trap '' HUP # a terminal that closes from here on must not leave the suite stopped
  if ! up "$MASTER"; then
    [ "$(state_of "$MASTER")" != missing ] \
      || refuse "El contenedor maestro no existe. Con internet, vuelve a ejecutar el instalador:  $INSTALLER"
    say "Iniciando el contenedor maestro..."
    docker restart "$MASTER" > /dev/null
    wait_for_master
  fi
  if ! suite_well; then
    # A mastercontainer started over a leftover lock file runs that night's backup at once (cron.sh).
    if ! under_way; then
      say "Reiniciando la suite. Puede tardar varios minutos..."
      code=0
      restart_suite || code=$?
    fi
    if [ "$code" = "$TAKEN" ]; then
      say "$UNDER_WAY" "La suite queda a cargo de esa tarea: espera a que termine y vuelve a ejecutar: sudo aps-conecta"
      return 1
    fi
  fi
  wait_for_suite
}

restart_entrance() { # 1 when that did not bring the suite back
  yes_to "¿Iniciarla de nuevo ahora? Ningún otro programa de este servidor cambia." || refuse "No se reinició."
  refuse_if_under_way # a night may have started while the question waited
  refuse_if_updating
  trap '' HUP
  docker unpause "$ENTRANCE" > /dev/null 2>&1 || true # one that is paused hears no stop
  docker restart "$ENTRANCE" > /dev/null || true
  for _ in $(seq 12); do
    if suite_well; then
      say "La suite volvió a responder."
      return 0
    fi
    sleep 5
  done
  say "$ENTRANCE_LOST"
  return 1
}

diagnose() {
  local down master="" answered="" entrance=""
  refuse_unless_installed
  resume_going_back
  refuse_if_under_way
  read_facts
  domain="$(fact domain)"
  up "$MASTER" || master=down
  down="$(down_containers)"
  ! answers || answered=yes
  if [ -z "$master$down" ] && [ -n "$answered" ]; then
    say "La suite funciona."
    say "Dirección: https://$domain responde en este servidor."
  elif [[ -z "$master" && "nextcloud-aio-${down:-entrance}" = "$ENTRANCE" ]] && [ "$(state_of "$ENTRANCE")" != missing ] && answers_inside; then
    entrance=lost # it alone is
    say "$ENTRANCE_LOST"
  else
    say "La suite tiene problemas:"
    [ -z "$master" ] || say "- El contenedor maestro $(fault "$MASTER")."
    # shellcheck disable=SC2086 # a word for each container
    say_down $down
    [ -n "$answered" ] || say "- https://$domain no responde en este servidor."
  fi
  [ -z "$(fact apart)" ] || say "Aviso: $(fact apart)"
  getent hosts "$domain" > /dev/null 2>&1 \
    || say "Aviso: el nombre $domain no se resuelve desde este servidor (sin internet, es esperable)."
  report_disks
  report_backup
  report_history
  if review_pending; then
    say "Se restauró una copia de seguridad: solo entran los administradores, hasta que uno revise las cuentas en «Administración de la suite»."
    say "Para abrirla sin esa revisión: sudo aps-conecta cuentas"
  fi
  if [ -z "$master$down" ] && [ -n "$answered" ]; then
    say "No se cambió nada."
  else
    refuse_if_updating
    if [ -n "$entrance" ] && restart_entrance; then return; fi
    if [ -z "$answered" ] && way_back; then offer_to_go_back; fi
    restart
  fi
}

on_server() { /aps/on-server.sh disk.py "$@" < /dev/null; } # <disk.py's command> [<its arguments>]

prepare_disk() {
  local name shown how mark code=0
  refuse_unless_free
  up "$MASTER" || refuse "El contenedor maestro $(fault "$MASTER"). Ejecuta primero: sudo aps-conecta"
  ! up "$DISK" || refuse "Este servidor ya está preparando un disco o probando un destino para las copias. Espera a que termine."
  shown="$(on_server list)" || refuse "${shown:-$DISKS_UNREAD}"
  [ -n "$shown" ] \
    || refuse "No hay un disco libre para las copias. Conecta uno y vuelve a ejecutar: sudo aps-conecta disco"
  say "Discos libres para guardar las copias de seguridad:"
  say "$shown"
  answer "Escribe el nombre del disco que quieres usar:"
  name="${REPLY#/dev/}"
  [ -n "$name" ] || refuse "No se eligió un disco."
  shown="$(on_server show "$name")" || refuse "${shown:-$DISKS_UNREAD}"
  read -r how mark <<< "$shown"
  say "${shown#*$'\n'}"
  if [ "$how" = erase ]; then
    answer "Se borrará TODO lo que hay en este disco, sin vuelta atrás. Para borrarlo, escribe su nombre ($name):"
    [ "$REPLY" = "$name" ] || refuse "El nombre no coincide. El disco no se borró."
    refuse_unless_free
    say "Preparando el disco. Puede tardar varios minutos: no lo desconectes ni apagues el servidor."
    trap '' HUP INT TERM # a closed terminal does not leave the disk without a format
    mark="$(on_server erase "$name" "$mark")" || code=$?
    case "$code" in
      0) say "El disco quedó vacío y listo." ;;
      10) refuse "$mark" ;;
      *) say "${mark:-El disco puede haber quedado a medio borrar. Vuelve a ejecutar: sudo aps-conecta disco}" && exit 1 ;;
    esac
    trap - HUP INT TERM
  fi
  yes_to "¿Guardar las copias de seguridad en este disco desde la próxima noche?" \
    || { say "Las copias siguen donde estaban. Para usar este disco: sudo aps-conecta disco" && exit 1; }
  ! under_way || { say "$UNDER_WAY" "Las copias siguen donde estaban. Espera y ejecuta: sudo aps-conecta disco" && exit 1; }
  trap '' HUP INT TERM
  shown="$(on_server use "$name" "$mark")" || code=$?
  say "${shown:-No se pudo usar el disco. Revisa el estado con: sudo aps-conecta}"
  return "$((code > 0))"
}

close_page() { # without an error when there is none
  docker rm -f "$PAGE" > /dev/null || refuse "No se pudo cerrar la página de AIO. Vuelve a ejecutar: sudo aps-conecta cerrar"
}
# The link itself lands on AIO's sign-in. curl says what a browser does when a person types an address, which AIO asks
# for, and reads the link from its standard input: any process of the server may read its arguments.
page_answers() {
  local landed
  landed="$(printf 'url = "https://localhost:%s/%s"\n' "$port" "$key" \
    | curl -ks --max-time 20 -o /dev/null -w '%{redirect_url}' -H 'Sec-Fetch-Site: none' --config -)" || return 1
  [ "$landed" = "https://localhost:$port/login" ]
}
fingerprint() { # of the passing certificate at the server's address, as browsers show it
  { curl -ks --max-time 20 -o /dev/null -w '%{certs}' "https://$address:$port/" || true; } \
    | php -r 'echo implode(":", str_split(strtoupper(openssl_x509_fingerprint(stream_get_contents(STDIN), "sha256")), 2));'
}
link() { printf '\n%s\n\n    https://%s:%s/%s\n' "$1" "$2" "$port" "$key"; } # <what to say of it> <host>

# AIO's page for whoever has the link, on a free port of the server and under its firewall as it is: Docker publishes no
# port. The container ends by itself, whatever becomes of this command, and Docker never starts it again; what it must
# keep secret goes in through a pipe, and Docker keeps no log of it.
open_page() {
  local folder image name opening key port aio address text opened="" seconds=$((PAGE_MINUTES * 60))
  refuse_unless_installed
  up "$MASTER" || refuse "El contenedor maestro $(fault "$MASTER"). Ejecuta primero: sudo aps-conecta"
  read_facts
  name="$(fact domain)"
  folder="$(mktemp -d)"
  mkdir "$folder/aps-page"
  # the certificate as AIO's own page gets it, so the suite's front may be down
  opening="$({ docker exec "$MASTER" curl -fsS "http://127.0.0.1:9876/certificate?server_name=$name" || true; } \
    | php /aps/opening.php "$folder/aps-page" "$DATA/configuration.json" "$seconds")" \
    || refuse "No se pudo preparar la página de AIO."
  facts+=$'\n'"$opening"
  key="$(fact key)" port="$(fact port)" address="$(fact address)"
  aio="$(sed -n 's/^aio=//p' "$HOST/var/lib/aps-conecta/ports" 2> /dev/null || true)"
  image="$(docker inspect -f '{{.Image}}' "$COMMAND")"
  close_page
  if docker create --rm --init --pull never --no-healthcheck --name "$PAGE" --network host --log-driver none \
    --user www-data --cap-drop ALL --cap-add NET_BIND_SERVICE --security-opt no-new-privileges \
    --env "APS_NAME=$name" --env "APS_ADDRESS=$address" --env "APS_PORT=$port" --env "APS_AIO_PORT=${aio:-8080}" --entrypoint timeout "$image" \
    -s KILL "$seconds" caddy run --config /aps/page.Caddyfile --adapter caddyfile > /dev/null \
    && tar -C "$folder" -c aps-page | docker cp - "$PAGE:/run" > /dev/null \
    && docker start "$PAGE" > /dev/null; then
    for _ in $(seq 15); do
      ! page_answers || { opened=yes && break; }
      sleep 1
    done
  fi
  rm -r "$folder"
  if [ -z "$opened" ]; then
    close_page
    refuse "La página de AIO no respondió, así que quedó cerrada. Revisa el estado con: sudo aps-conecta"
  fi
  say "La página de AIO está abierta por $PAGE_MINUTES minutos. Entra con uno de estos enlaces y la frase de contraseña de AIO."
  if [ -n "$(fact named)" ]; then
    link "Desde un computador de la red del establecimiento:" "$name"
    link "Si el nombre no responde, usa la dirección del servidor:" "$address"
  else
    link "El certificado de $name no está vigente en este servidor. Usa la dirección del servidor:" "$address"
  fi
  say $'\n'"Con la dirección, el navegador advertirá que la conexión no es privada. Continúa solo si la huella SHA-256 del certificado es:"
  say $'\n'"    $(fingerprint)"$'\n'
  say "Si no responde, el cortafuegos puede tener cerrado el puerto $port. No lo cambies: usa el túnel SSH."
  text="$(< /aps/provisionador/tunnel.txt)"
  text="${text//\{port\}/$port}"
  say $'\n'"${text//\{suffix\}//$key}"$'\n'
  say "Si el inicio de sesión aparece bloqueado, abre el enlace de nuevo. No lo compartas."
  say "Para cerrar la página antes: sudo aps-conecta cerrar"
}

say "APS Conecta Gestión ${APS_VERSION:-(versión desconocida)}"
# The command's actions: a new one is one more line here. «liberar» and «desinstalar» never get here: launcher.sh runs them.
case "${1:-}" in
  "") diagnose ;;
  disco) prepare_disk ;;
  abrir) open_page ;;
  cerrar) close_page && say "La página de AIO está cerrada." ;;
  cuentas) open_to_everyone ;;
  destrabar) free_night ;;
  *)
    say "Uso:"
    say "  sudo aps-conecta          revisa la suite y ofrece repararla"
    say "  sudo aps-conecta disco    prepara un disco para las copias de seguridad"
    say "  sudo aps-conecta abrir    abre la página de AIO por $PAGE_MINUTES minutos"
    say "  sudo aps-conecta cerrar   cierra la página de AIO"
    say "  sudo aps-conecta cuentas  abre la suite para todos después de restaurar una copia, sin revisar las cuentas"
    say "  sudo aps-conecta destrabar  corta una copia nocturna que quedó atascada"
    say "  sudo aps-conecta liberar  libera el nombre del establecimiento, para usarlo en otro servidor o retirar este"
    say "  sudo aps-conecta desinstalar  quita APS Conecta Gestión de este servidor"
    exit 2
    ;;
esac
