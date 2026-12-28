#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# How «sudo aps-conecta» goes back to the release before a failed update: the whole data of the backup made just before
# it, together with that release's images, never one without the other (ADR 0007). aps-conecta.sh sources it. What it
# needs is on the server (release-before.sh), so it works without internet.
#
# A file in the configuration volume, which a restore leaves alone, says how far it got (GOING_BACK, suite-back.sh). From
# the first step until the mastercontainer is the release before's, neither the night nor the boot service starts the
# suite, after a power cut either; the command, run again, goes on from the step that was cut:
#   copying    the suite stops and the safety copy is made; nothing was replaced, so it can still be undone
#   restoring  the data is being replaced: only finishing it leaves a suite that works
#   returning  the data is back, and the failed release marked and in the history; the mastercontainer is replaced, and
#              starts the suite on its own images
BACKUP=nextcloud-aio-borgbackup # AIO's, as it made the last backup: its image, mounts and settings
COPY=aps-conecta-copy           # the same with another task; it stays, stopped, with its log until the next one
RETURNING=aps-conecta-returning # the release before's mastercontainer until it takes its name
SAFETY="before-going-back"      # ends a safety copy's name: neither AIO nor the wizard takes one for a night's
step="" safety=""
# shellcheck disable=SC2016 # expands in Borg's container; the variables as AIO's start.sh sets them
OPENED='export BORG_PASSPHRASE="${BACKUP_RESTORE_PASSWORD:-$BORG_PASSWORD}" BORG_RELOCATED_REPO_ACCESS_IS_OK=yes \
  BORG_REPO="${BORG_REMOTE_REPO:-/mnt/borgbackup/borg}" \
  BORG_RSH="ssh -o StrictHostKeyChecking=accept-new -i /nextcloud_aio_volumes/nextcloud_aio_mastercontainer/data/id_borg"
'

recorded_image() { recorded image | sed -n "s/^$1 .* //p"; } # <container>: its image in the release before
recorded_master() { recorded_image "$MASTER"; }
going() { sed -n "s/^$1=//p" "$GOING_BACK" 2> /dev/null || true; }
when() { # <a copy's name, or seconds since 1970>: its date and hour in the centre's time
  # shellcheck disable=SC2016 # PHP's own variables
  php -r 'date_default_timezone_set($argv[1] ?: "America/Santiago");
    $at = ctype_digit($argv[2]) ? (int) $argv[2] : strtotime(strtr(substr($argv[2], 0, 15), "_", "T") . "Z");
    echo date("d-m-Y", $at), " a las ", date("H:i", $at);' "$(fact timezone)" "$1"
}
plain() { # <a name>: without what a console's keyboard may lack
  local name="${1,,}" pair
  for pair in áa ée íi óo úu üu ñn Áa Ée Íi Óo Úu Üu Ñn; do name="${name//${pair%?}/${pair: -1}}"; done
  xargs <<< "${name//[\'\"\\]/}"
}

# A script beside release-before.sh's functions, with AIO's configuration volume writable, whatever the mastercontainer does
on_volume() { # <script> [<its arguments>]
  docker run --rm --pull never --no-healthcheck --network none --log-driver none --entrypoint bash \
    --volume nextcloud_aio_mastercontainer:/mnt/docker-aio-config "$(docker inspect -f '{{.Image}}' "$COMMAND")" \
    -c "source /suite-back.sh && source /release-before.sh && $1" bash "${@:2}"
}
note_step() { # <step> [<what else to do before it is noted>]: whole, or the step before stays
  step="$1"
  on_volume "${2:-true} && write_whole \"\$GOING_BACK\" <<< \"\$1\"" "$(printf '%s\n' "step=$step" "since=$since" \
    "from=$from" "failed=$failed" "safety=$safety")" "$since $failed $before $backup $safety" "$(digests)"
}

with_borg() { # <ro | rw> [<docker run's options>] <image> [<its arguments>]: the key goes in through a pipe
  local settings
  settings="$(docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$BACKUP" 2> /dev/null)" || return
  docker rm --force "$COPY" > /dev/null 2>&1 || true
  docker run --pull never --no-healthcheck --init --name "$COPY" --volumes-from "$BACKUP:$1" \
    --env-file <(printf '%s\n' "$settings") \
    --read-only --tmpfs /tmp --tmpfs /nextcloud_aio_volumes --device /dev/fuse --cap-add SYS_ADMIN \
    --security-opt apparmor=unconfined "${@:2}" > /dev/null 2>&1
}
borg_image() { docker inspect -f '{{.Image}}' "$BACKUP" 2> /dev/null; }
borg() { # <ro | rw> <script> [<its arguments>]
  with_borg "$1" --entrypoint sh "$(borg_image)" -c "$OPENED$2" sh "${@:3}"
}

# shellcheck disable=SC2016 # expands in Borg's container, which writes nothing: not even its lock
copy_opens() { borg ro 'export BORG_BASE_DIR=/tmp; borg --bypass-lock list --short --glob-archives "$1" | grep -qxF "$1"' "$backup"; }
break_lock() { borg rw 'borg break-lock' || true; } # one this command left in a cut: nobody else writes there meanwhile
save_safety_copy() { # without the logs AIO's backup leaves out; of the safety copies, the last one stays
  # shellcheck disable=SC2016 # expands in Borg's container
  borg rw 'aio=/nextcloud_aio_volumes/nextcloud_aio_nextcloud
    borg create --compression auto,zstd --exclude "$aio/data/nextcloud.log*" --exclude "$aio/data/audit.log" \
      --exclude "${aio}_data/lost+found" --exclude-from /borg_excludes "::$1" /nextcloud_aio_volumes/ || exit
    borg prune --glob-archives "*-$2" --keep-last 1 || true' "$safety" "$SAFETY"
}
restore_backup() { # AIO's own restore, of the whole copy; the accounts are last night's, so nobody has to review them
  with_borg rw --env BORG_MODE=restore --env "SELECTED_RESTORE_TIME=$backup" --env RESTORE_EXCLUDE_PREVIEWS= \
    --env APS_GOING_BACK=1 "$(borg_image)"
}

# Whether the last update broke the suite and the server has all it takes to go back; says what is missing when not.
way_back() {
  local image missing copies
  from="$(docker inspect -f '{{.Image}}' "$MASTER" 2> /dev/null)" || return 1
  image="$(recorded_master)"
  [ -n "$(recorded updating)" ] && [ -n "$image" ] && [ "$image" != "$from" ] || return 1
  before="$(recorded release)" backup="$(recorded backup)" failed="$APS_VERSION"
  say "La actualización a la versión $failed falló: la suite no volvió a responder después de ella."
  missing="$(
    recorded image | sed 's/.* //' | xargs docker image inspect > /dev/null 2>&1 \
      || say "- Falta una parte de la versión $before en este servidor."
    [ -n "$(digests)" ] || say "- No se pudo reconocer la versión que falló, y se volvería a instalar."
    if copy_opens; then
      copies="$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/mnt/borgbackup"}}{{.Source}}{{end}}{{end}}' "$BACKUP")"
      [ -z "$copies" ] || disk "de la copia de seguridad" "$copies" # none on another computer
    else
      say "- No se pudo abrir la copia de seguridad que se hizo justo antes. Revisa que el disco de las copias esté conectado."
    fi
  )"
  [ -n "$missing" ] || return 0
  say "No se puede volver a la versión $before:" && say "$missing"
  return 1
}
digests() { # the failed release's, as the registry gives them (release-before.sh, FAILED)
  docker image inspect -f '{{range .RepoDigests}}{{println .}}{{end}}' "$from" | sed -n 's/.*@//p'
}

offer_to_go_back() {
  local centre at
  # shellcheck disable=SC2016 # PHP's own variables
  centre="$(php -r 'echo json_decode(file_get_contents($argv[1]))->centre->name ?? "";' \
    "$HOST/var/lib/aps-conecta/provisionador/state.json")"
  centre="${centre:-$domain}"
  at="$(when "$backup")"
  say "Puedes volver a la versión $before con la copia de seguridad del $at, hecha justo antes de actualizar."
  say "Se perderá todo lo que se guardó en la suite después del $at."
  say "Antes de volver se guarda una copia de cómo está ahora."
  answer "Para volver, escribe el nombre del establecimiento ($centre). Para no volver, presiona Enter:"
  [ -n "$REPLY" ] || return 0
  [ "$(plain "$REPLY")" = "$(plain "$centre")" ] || refuse "El nombre no coincide."
  refuse_if_under_way # a night may have started while the question waited
  refuse_if_updating
  since="$(date +%s)"
  hold_suite now || refuse "$UNDER_WAY" "Espera a que termine y vuelve a ejecutar: sudo aps-conecta"
  # shellcheck disable=SC2016 # expands in on_volume's container
  note_step copying 'cp -p "$CONFIGURATION" "$KEPT_CONFIGURATION"' || refuse "No se pudo escribir en este servidor."
  go_back
}

# One that a power cut or an error left half way: finished, or undone while nothing was replaced.
resume_going_back() {
  step="$(going step)"
  [ -n "$step" ] || return 0
  since="$(going since)" from="$(going from)" failed="$(going failed)" safety="$(going safety)"
  before="$(recorded release)" backup="$(recorded backup)"
  hold_suite || refuse "$UNDER_WAY" # it waits for another to end, and fails with the mastercontainer
  say "Este servidor estaba volviendo a la versión $before y no alcanzó a terminar."
  if ! yes_to "¿Terminar ahora? La suite no funciona hasta que termine."; then
    [ "$step" != copying ] || undo
    say "La suite sigue detenida. Para terminar, vuelve a ejecutar: sudo aps-conecta"
    exit 1
  fi
  refuse_if_updating # a server that started again goes on with the update it was going back from
  go_back
}

# Holds the lock of the suite's stops and starts (suite-back.sh) until the command ends or the failed release's
# mastercontainer goes. One that is not up starts nothing, and the step's file keeps it out if it comes back; the release
# before's has a lock of its own, which restart_suite takes.
hold_suite() { # [now]
  local line
  trap '' HUP INT TERM # a terminal that closes from here on must not leave the server half way
  up "$MASTER" && [ "$(docker inspect -f '{{.Image}}' "$MASTER")" = "$from" ] || return 0
  coproc HOLDER { docker exec --interactive --user www-data "$MASTER" \
    bash -c "source /suite-back.sh && COMMAND_GOES_BACK=1 take_suite ${1:-wait} '$ITSELF' && echo held && exec cat" 2> /dev/null; }
  while read -r line <&"${HOLDER[0]}"; do [ "$line" != held ] || return 0; done
  return 1
}

go_back() { # from the step noted
  if [ "$step" = copying ]; then
    copy_what_there_is
    note_step restoring || unfinished
  fi
  [ "$step" != restoring ] || restore_data
  return_to_images
}
unfinished() {
  say "No se pudo terminar. La suite sigue detenida."
  say "Revisa que el disco de las copias esté conectado y vuelve a ejecutar: sudo aps-conecta"
  say "Si vuelve a pasar, anota este mensaje y pide ayuda a APS Conecta."
  exit 1
}
undo() { # with the lock held
  # shellcheck disable=SC2016 # expands in on_volume's container
  on_volume 'rm -f "$GOING_BACK" "$KEPT_CONFIGURATION"' || unfinished
  docker exec --user www-data "$MASTER" php "$CRON/StartContainers.php" > /dev/null 2>&1 || true
  say "No se restauró nada: los datos de la suite quedaron como estaban."
  exit 1
}

copy_what_there_is() {
  local up=""
  say "Deteniendo la suite..."
  ! up "$MASTER" || docker exec --user www-data "$MASTER" php "$CRON/StopContainers.php" > /dev/null 2>&1 || true
  up="$(docker ps --format '{{.Names}}' | grep '^nextcloud-aio-' | grep -vxE 'nextcloud-aio-(mastercontainer|caddy|entrance)')" || true
  [ -z "$up" ] || { say "No se pudo detener la suite." && undo; }
  say "Guardando una copia de cómo está ahora. No apagues el servidor..."
  safety="$(date -u +%Y%m%d_%H%M%S)-$SAFETY" # a new name each time: a cut may have left the one before whole
  break_lock
  if save_safety_copy; then
    say "La copia quedó guardada."
  else
    safety=""
    say "No se pudo guardar una copia de cómo está ahora."
    yes_to "¿Volver de todas formas? Lo que se perderá no se podrá recuperar." || undo
  fi
}

restore_data() {
  say "Restaurando la copia de seguridad. Puede tardar varias horas si hay muchos archivos: no apagues el servidor..."
  # AIO's restore rewrites its configuration in several goes and keeps this server's own values from what it finds: a cut
  # in between must not leave it an empty file to read
  # shellcheck disable=SC2016 # expands in on_volume's container
  on_volume 'cp -p "$KEPT_CONFIGURATION" "$CONFIGURATION"' || unfinished
  break_lock
  restore_backup || unfinished
  # shellcheck disable=SC2016 # expands in on_volume's container
  note_step returning 'write_whole "$FAILED" <<< "$3" && note_history "$2" && update_ended' || unfinished
  # shellcheck disable=SC2016 # expands in on_volume's container
  on_volume 'rm -f "$KEPT_CONFIGURATION"' || true
}

# The mastercontainer AIO's update would make, on the release before's image: the same name, channel, ports, volumes and
# settings. It is whole before the failed release's goes, so a cut leaves one of the two to go on with.
replace_master() {
  local channel made network
  if [ "$(docker inspect -f '{{.Image}}' "$MASTER" 2> /dev/null)" = "$from" ]; then
    channel="$(docker inspect -f '{{.Config.Image}}' "$MASTER")"
    docker rm --force "$RETURNING" > /dev/null 2>&1 || true
    docker tag "$(recorded_master)" "$channel" || return
    # shellcheck disable=SC2016 # PHP's own variables
    made="$(docker inspect "$MASTER" "$from" | php -r '[$old, $image] = json_decode(stream_get_contents(STDIN));
      echo json_encode(["Image" => $old->Config->Image, "HostConfig" => $old->HostConfig,
        "Env" => array_values(array_diff($old->Config->Env, $image->Config->Env ?? [])),
        "ExposedPorts" => $old->Config->ExposedPorts]);')" || return
    curl -fsS --unix-socket /var/run/docker.sock -H 'Content-Type: application/json' --data-binary @- \
      "http://localhost/containers/create?name=$RETURNING" <<< "$made" > /dev/null || return
    for network in $(docker inspect -f '{{range $name, $_ := .NetworkSettings.Networks}}{{println $name}}{{end}}' "$MASTER"); do
      docker network connect "$network" "$RETURNING" > /dev/null 2>&1 || true # it has the default one already
    done
    docker rm --force "$MASTER" > /dev/null || return
  fi
  [ "$(state_of "$MASTER")" != missing ] || docker rename "$RETURNING" "$MASTER" || return
  docker start "$MASTER" > /dev/null && wait_for_master
}

return_to_images() {
  local front
  say "Iniciando la versión $before..."
  replace_master || unfinished
  # AIO's stop leaves these two up unless their image changed, and without internet it can't tell
  for front in nextcloud-aio-caddy nextcloud-aio-entrance; do
    [ "$(docker inspect -f '{{.Image}}' "$front" 2> /dev/null)" = "$(recorded_image "$front")" ] \
      || docker stop "$front" > /dev/null 2>&1 || true
  done
  restart_suite || true # a suite that does not start is said below
  # shellcheck disable=SC2016 # expands in on_volume's container
  on_volume 'rm -f "$GOING_BACK" "$KEPT_CONFIGURATION"' || unfinished
  docker rm --force "$COPY" > /dev/null 2>&1 || true
  # the containers of the release that runs, which may not be this command's own
  # shellcheck disable=SC2034 # aps-conecta.sh reads it
  facts="$(docker exec --user www-data "$MASTER" php /aps/facts.php)" || read_facts
  domain="$(fact domain)"
  wait_for_suite || exit 1
  say "El servidor volvió a la versión $before, con los datos del $(when "$backup")."
  review_pending || say "El personal ya puede entrar."
  say "La versión $failed no se instalará de nuevo: la suite se actualizará cuando haya una más nueva."
  exit 0
}

report_history() { # each time this server went back, and the safety copy made then
  local at failed before backup safety
  while read -r at failed before backup safety; do
    say "El $(when "$at") este servidor volvió de la versión $failed a la versión $before, con la copia del $(when "$backup")."
    [ -z "$safety" ] || say "- Copia hecha antes de volver, el $(when "$safety"): $safety"
  done < <(cat "$HISTORY" 2> /dev/null)
}
