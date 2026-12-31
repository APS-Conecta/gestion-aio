#!/bin/bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# Who may stop and start the suite, how the night brings it back and what the maintenance page
# (aps/images/caddy/maintenance.html) says meanwhile. daily-backup.sh, cron.sh, lost-card.sh, the repair command
# (aps/command/aps-conecta.sh), AIO's page (php/src/Controller/DockerController.php) and the installer's upgrade
# (aps/bootstrap/install.sh, aps/provisionador/suite.py) source it. The maintenance page reads the state from the Caddy
# front's volume, which only the front writes; a front that is old, missing or restarting loses the page its state,
# never the night its way.
CRON=/var/www/docker-aio/php/src/Cron
NIGHT_LOCK=/mnt/docker-aio-config/data/daily_backup_running
NIGHT_STATE=/mnt/suite-caddy/aps-night.json
FRONT=nextcloud-aio-caddy
GOING_BACK=/mnt/docker-aio-config/release-before/going-back # the command's way back, half way (aps/command/go-back.sh)
TAKEN_BY=/mnt/docker-aio-config/data/suite-holder # the name of who took the suite last, who has it while the lock is held
NIGHTLY="la copia de seguridad y la actualización nocturnas"
HUNG="Si la copia nocturna quedó atascada, ejecuta «sudo aps-conecta destrabar» en el servidor"

# Only one of the night, lost-card.sh, the repair command, AIO's page and the installer's upgrade stops and starts the
# suite at a time: the one that holds this file's lock, on descriptor 8. The kernel drops the lock when its holder ends,
# a crash or a reboot included. The night's lock file cannot serve: one left behind makes the next boot run a night
# (cron.sh). While the command goes back to the release before, nobody else gets the lock from the failed release's
# mastercontainer: a power cut frees it with the data half replaced.
take_suite() { # <now | wait> <its name, in Spanish>: waits for another holder to end; with «now», fails and says who it is
  exec 8< "${BASH_SOURCE[0]}"
  if ! flock -n 8; then
    [ "${1:-}" != now ] || { busy_with "$(grep -s . "$TAKEN_BY" || echo "otro inicio de la suite")"; return 1; }
    echo "Waiting for the suite's other start to end"
    flock 8
  fi
  rm -f "$TAKEN_BY" # another user's, maybe
  echo "${2:-}" > "$TAKEN_BY"
  [ -z "${COMMAND_GOES_BACK:-}" ] && going_back || return 0
  [ "${1:-}" != now ] || echo "El servidor está volviendo a la versión anterior. Si eso se cortó, ejecuta «sudo aps-conecta» en el servidor."
  return 1
}
busy_with() { echo "Hay otra tarea en curso: $1.$([ "$1" != "$NIGHTLY" ] || echo " $HUNG.")"; } # <the name of who has the suite>
going_back() { # from this mastercontainer's release
  [ -f "$GOING_BACK" ] || return 1
  local image
  image="$(timeout 10 docker container inspect --format '{{.Image}}' nextcloud-aio-mastercontainer)" || return 0
  grep -qxF "from=$image" "$GOING_BACK"
}

nextcloud_updates() { # itself, or its apps [, for so many seconds or more]
  docker exec nextcloud-aio-nextcloud pgrep ${1:+-O "$1"} -f '/data/update.log|occ (upgrade|app:update)' &> /dev/null
}
# Whether whoever would stop the suite by hand, on AIO's page or with the repair command, must wait: a stop in the middle
# of an update leaves the apps off, or a Nextcloud that does not start again. One that is an hour old is stuck, and holds
# nobody: a clean machine's whole night, with its backup and its update, took five minutes at most.
update_under_way() { nextcloud_updates && ! nextcloud_updates 3600; }

in_front() { # <script> [<argument>]
  timeout 10 docker exec "$FRONT" sh -c "$1" sh "${2:-}" || echo "The maintenance page could not be told the night's state."
}
tell_page() { # night | restarting | failed
  # shellcheck disable=SC2016 # expands in the front
  in_front 'printf "%s\n" "$1" > /data/aps-night.new && mv /data/aps-night.new /data/aps-night.json' \
    "{\"state\":\"$1\",\"since\":$(date +%s)}"
}
clear_page() { in_front 'rm -f /data/aps-night.json'; }

# the suite's name and containers, as AIO would run them, without those it opens without (MAY_BE_MISSING,
# php/src/Controller/DockerController.php); 1 when it has no front to be asked through
read_suite() {
  local facts
  facts="$(su-exec www-data php /aps/facts.php)" || return 1
  domain="$(sed -n 's/^domain=//p' <<< "$facts")"
  mapfile -t containers < <(sed -nE '/=nextcloud-aio-(address|places)$/d; s/^container=//p' <<< "$facts")
  [ -n "$domain" ] && [[ " ${containers[*]} " == *" $FRONT "* ]]
}
suite_answers() { # under its own name, through its front, so no DNS is needed
  curl -ks --max-time 10 --connect-to "$domain:443:$FRONT:443" "https://$domain/status.php" \
    | grep -q '"maintenance":false'
}

# A state the night could not clear, or «failed» until somebody repaired the suite. cron.sh asks between nights.
clear_page_when_back() {
  if [ -f "$NIGHT_STATE" ] && [ ! -f "$NIGHT_LOCK" ] && read_suite && suite_answers; then clear_page; fi
}

# Notes in `failed` each container that is missing or did not start, or that restarted in both of the last two spans of
# four looks, and in `stopped` each one somebody stopped: Docker starts one that ends by itself again. While Nextcloud
# prepares itself, which can take long, only Nextcloud and what it needs for that count.
look() {
  local name state status restarts finished error needed=""
  nc -z nextcloud-aio-nextcloud 9000 || needed=" nextcloud-aio-nextcloud nextcloud-aio-database nextcloud-aio-redis "
  for name in "${containers[@]}"; do
    state="$(docker inspect --format '{{.State.Status}} {{.RestartCount}} {{.State.FinishedAt}} {{.State.Error}}' "$name" \
      2> /dev/null)" || state="missing 0"
    read -r status restarts finished error <<< "$state"
    if [ $((looks % 4)) = 0 ]; then
      if [ "$restarts" -gt "${before[$name]:-$restarts}" ]; then spans[$name]=$((${spans[$name]:-0} + 1)); else spans[$name]=0; fi
      before[$name]="$restarts"
    fi
    [[ -z "$needed" || "$needed" == *" $name "* ]] || continue
    case "$status" in running | restarting) [ "${spans[$name]}" -ge 2 ] || continue ;; esac
    if [ "$status" = exited ] && [ -z "$error" ] && [[ "$finished" > "$began" ]]; then
      stopped+=("$name")
    else
      failed+=("$name")
    fi
  done
  looks=$((looks + 1))
}
# Whether the suite answers: 1 after an hour in which Nextcloud did not update itself, or once two looks in a row find a
# container that failed. 2 when a restart would do harm: Nextcloud's updates took the wait to six hours, and another may
# follow, or somebody stopped the suite.
suite_back() {
  local -A before=() spans=()
  local failed=() stopped=() failed_before looks=0 waits=0 updated=0 began
  began="$(date -u +%Y-%m-%dT%H:%M:%S)"
  until suite_answers; do
    failed_before="${failed[*]}"
    failed=() stopped=()
    # a restart never cuts an update, nor the steps between two: a start of Nextcloud updates its apps one by one
    if nextcloud_updates; then updated="$waits"; else look; fi
    if [ -n "${stopped[*]}" ]; then
      echo "Somebody stopped the suite, which stays as it is: ${stopped[*]}"
      clear_page
      return 2
    fi
    if [ "$waits" -ge 720 ]; then
      echo "Nextcloud's updates took six hours: the suite is not restarted."
      return 2
    fi
    if [ -n "$failed_before" ] && [ -n "${failed[*]}" ]; then
      echo "The suite did not start: ${failed[*]}"
      return 1
    fi
    if [ $((waits - updated)) -ge 120 ]; then
      echo "The suite did not answer in time."
      return 1
    fi
    echo "Waiting for the suite to answer"
    sleep 30
    waits=$((waits + 1))
  done
}

hold_lock() { # with the restart, once made: a failed backup removes the lock file
  su-exec www-data touch "$NIGHT_LOCK"
  [ -z "$RESTARTED" ] || echo restarted >> "$NIGHT_LOCK"
}
# After the night's start: a suite that does not come back is restarted once, never twice, and no copy is restored.
# The lock file keeps the repair command and AIO's page out meanwhile, and remembers the restart for a mastercontainer
# that starts again half way.
bring_back() {
  read_suite || { echo "AIO names no suite that can be asked. Going on..."; clear_page; return 0; }
  local came_back
  hold_lock
  while true; do
    suite_back
    came_back="$?"
    [ "$came_back" = 1 ] || break
    if [ -n "$RESTARTED" ]; then
      echo "The suite could not start again after its one restart."
      tell_page failed
      return 1
    fi
    RESTARTED=1
    hold_lock
    echo "Restarting the suite, once..."
    tell_page restarting
    su-exec www-data php "$CRON/StopContainers.php"
    [ -z "$BACKUP_FAILED" ] || rm -f "$NIGHT_LOCK" # as its first start: Nextcloud's app updates stay off
    start_containers
    hold_lock
  done
  [ "$came_back" != 0 ] || clear_page
  return "$came_back"
}
