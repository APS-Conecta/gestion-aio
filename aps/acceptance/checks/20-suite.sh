#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# The suite «Instalar» started runs at the name «Dirección» claimed: AIO started exactly the core, our Caddy image as
# the reverse proxy, the address container, the Entrance, the place search and the chosen components (Talk's recording server among them when AIO's switch for it is on;
# 70-talk checks the switch follows the hardware) and «IA»'s community containers when the wizard has it on
# (17-install ticks it; an upgrade from a release that installed it keeps it, which 18-upgrade checks), each from an
# image the release pins by digest — ours in images.lock, a community container's in its own definition, which the
# release's mastercontainer holds — and every one runs, healthy where it has a health check. The machine's memory
# use is printed then.
set -euo pipefail
chosen=(nextcloud-aio-apache nextcloud-aio-caddy nextcloud-aio-clamav nextcloud-aio-database nextcloud-aio-eurooffice
  nextcloud-aio-fulltextsearch nextcloud-aio-imaginary nextcloud-aio-nextcloud
  nextcloud-aio-notify-push nextcloud-aio-redis nextcloud-aio-talk nextcloud-aio-address
  nextcloud-aio-entrance nextcloud-aio-places)
aio='sudo docker exec nextcloud-aio-mastercontainer cat /mnt/docker-aio-config/data/configuration.json'
[ "$("$MACHINE" "$aio" | jq -r '.isTalkRecordingEnabled // false')" != true ] || chosen+=(nextcloud-aio-talk-recording)
# «IA»'s container too, when the wizard has it on — the operator ticked it on «Revisar» (17-install) or a
# release that installed it left it on at an upgrade (18-upgrade): Ollama's.
[ "$("$MACHINE" sudo cat /var/lib/aps-conecta/provisionador/state.json | jq -r '.ai // false')" != true ] \
  || chosen+=(nextcloud-aio-ollama)
# Beside it, the Speech model and the reader where AIO lists them: 83-speech and 86-reader check that it should.
listed=" $("$MACHINE" "$aio" | jq -r '.aio_community_containers // ""') "
[[ "$listed" != *" speech "* ]] || chosen+=(nextcloud-aio-speech)
[[ "$listed" != *" reader "* ]] || chosen+=(nextcloud-aio-reader nextcloud-aio-reader-parser)
lock="$("$MACHINE" cat /opt/aps-conecta/gestion/images.lock)"
# A community container's image is pinned by digest in its own definition, which the release's mastercontainer holds.
community() { # <container>: the image@digest its community container definition pins
  "$MACHINE" "sudo docker exec nextcloud-aio-mastercontainer cat /var/www/docker-aio/community-containers/$1/$1.json" \
    | jq -r '.aio_services_v1[0] | .image + "@" + .image_tag'
}
pins="$lock
$(community ollama)"
started="$("$MACHINE" "sudo docker ps --all --format '{{.Names}}'" | { grep -vx nextcloud-aio-mastercontainer || true; } | sort)"
if [ "$started" != "$(printf '%s\n' "${chosen[@]}" | sort)" ]; then
  printf 'AIO started these containers, not exactly the core, the chosen components and IA:\n%s\n' "$started" >&2
  exit 1
fi
for name in $started; do
  image="$("$MACHINE" "sudo docker inspect -f '{{.Config.Image}}' $name")"
  echo "$name $image"
  grep -qxF "$image" <<< "$pins" || { echo "$name runs $image, which $TAG does not pin" >&2; exit 1; }
done
format='{{.Name}} {{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}-{{end}}'
for _ in $(seq 90); do
  states="$("$MACHINE" "sudo docker inspect -f '$format' ${chosen[*]}")"
  if ! grep -qvE ' running (healthy|-)$' <<< "$states"; then
    echo "$states"
    "$MACHINE" free --mebi
    exit 0
  fi
  sleep 10
done
echo "$states"
echo "not every container ran healthy within 15 minutes" >&2
exit 1
