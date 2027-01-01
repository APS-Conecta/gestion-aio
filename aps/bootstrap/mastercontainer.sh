#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# The mastercontainer's start, the only code that runs it: the bootstrap's install and rerun, and the Provisionador's
# «Almacenamiento» step, which moves the staff's files to another disk before AIO first creates Nextcloud's container,
# and its restore, which moves them there before AIO restores the copy.
# It runs from the unpacked bundle, whose release it starts: its tag (VERSION) and its pinned digest in images.lock. The
# pinned digest runs under the channel the release follows, `stable` for a release and `ci` for a test build, or under
# the <channel> a caller names: upstream takes its channel from the image's tag, so AIO's own nightly job moves the
# server to whatever that channel names. A test build's bundle
# carries Let's Encrypt's staging roots, which AIO's own folder of trusted CAs gives Nextcloud and Talk. The folder of a
# host's render devices is mounted in the mastercontainer, so AIO passes them to the containers that use a GPU, «IA»'s
# Ollama among them: as a folder and not as the device upstream's readme gives, for Docker does not start a container
# whose device is gone. The staff's files folder the Provisionador stored is AIO's NEXTCLOUD_DATADIR; with
# none stored, AIO keeps the files in its own volume. AIO's page is published on the port that the
# installer stored for it, 8080 without one, and the calls' is AIO's TALK_PORT.
# The mastercontainer this start replaces is removed first; its
# configuration volume stays, so an upgrade keeps everything AIO configured (a clean machine has none to keep, and with
# `fresh` the volume a failed start made goes too, or the rerun would refuse it as another installation's). AIO's
# startup apps leave out Deck, Notes and Tasks, which the suite never chose (gestion-aio#296).
# The mastercontainer reads the Caddy front's volume, so AIO's page presents the suite's own certificate.
# `card` makes the mastercontainer again with the render devices of a card that came after it, at a start of the server
# that nobody watches (provisionador/steps/local_ai.py), on the image it runs, which a night may have made newer than
# the bundle's: the one that ran stays aside until `settle`, and takes its place back when the new one does not come up,
# or with `back`. `settle` also mends what a power cut left half way.
# Usage: mastercontainer.sh fresh|keep [<channel>] | card | settle | back
set -euo pipefail

INSTALL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MASTERCONTAINER=ghcr.io/aps-conecta/gestion-mastercontainer
NAME=nextcloud-aio-mastercontainer
RETURNING=aps-conecta-returning  # the one set aside, as the repair command names one that is to take its name (go-back.sh)
DRI=/dev/dri  # the host's render devices, an AMD or Intel GPU's among them
FILES=/var/lib/aps-conecta/files-folder  # the staff's files folder, as the Provisionador stores it (suite.py)
PORTS=/var/lib/aps-conecta/ports  # the ports the installer chose (provisionador/ports.py)
STARTUP_APPS="twofactor_totp calendar contacts"  # AIO's default startup apps less Deck, Notes and Tasks

die() { printf '\nError: %s\n' "$*" >&2; exit 1; }
status() { # <container> <Status | Health.Status>
  local said
  said="$(docker container inspect --format "{{.State.$2}}" "$1" 2>/dev/null)" || said=missing
  echo "$said"
}
comes_up() {
  for _ in {1..60}; do
    [ "$(status "$NAME" Health.Status)" != healthy ] || return 0
    sleep 5
  done
  return 1
}
back() {
  docker update --restart always "$RETURNING" >/dev/null  # first: without one set aside, nothing below runs
  docker rm --force "$NAME" >/dev/null 2>&1 || true
  docker rename "$RETURNING" "$NAME"
  docker start "$NAME" >/dev/null
  comes_up || die "el contenedor maestro no responde. Ejecuta: sudo aps-conecta"
}

case "$1" in
  back) back; exit ;;
  settle)
    case "$(status "$RETURNING" Status) $(status "$NAME" Status)" in
      missing* | created*) ;;  # none, or the repair command's own
      *" running") if comes_up; then docker rm --force "$RETURNING" >/dev/null; else back; fi ;;
      *) back ;;
    esac
    exit ;;
esac

keep="$1" trusted=() card=() files=()
pinned="$(grep -m 1 "^$MASTERCONTAINER@sha256:" "$INSTALL_DIR/images.lock")" \
  || die "el paquete no indica la imagen del contenedor maestro. Infórmalo a APS Conecta."
case "$(cat "$INSTALL_DIR/VERSION")" in
  v0.0.0-ci.*) channel=ci ;;
  *) channel=stable ;;
esac
image="$MASTERCONTAINER:${2:-$channel}"
[ ! -d "$INSTALL_DIR/trusted-cacerts" ] || trusted=(--env "NEXTCLOUD_TRUSTED_CACERTS_DIR=$INSTALL_DIR/trusted-cacerts")
[ ! -d "$DRI" ] || card=(--volume "$DRI:$DRI:ro")
[ "$keep" != card ] || [ -n "${card[*]}" ] || die "el servidor no tiene $DRI."
[ ! -s "$FILES" ] || files=(--env "NEXTCLOUD_DATADIR=$(cat "$FILES")")
aio="$(sed -n 's/^aio=//p' "$PORTS" 2>/dev/null || true)"
calls="$(sed -n 's/^calls=//p' "$PORTS" 2>/dev/null || true)"
if [ "$keep" = card ]; then
  image="$(docker container inspect --format '{{.Config.Image}}' "$NAME")"
  docker tag "$(docker container inspect --format '{{.Image}}' "$NAME")" "$image"
  docker rename "$NAME" "$RETURNING"  # from here on a cut leaves one that `settle` finds
  { docker update --restart no "$RETURNING" && docker stop "$RETURNING"; } >/dev/null \
    || { back; die "no se pudo detener el contenedor maestro."; }
else
  echo "Descargando el contenedor maestro..."
  docker pull --quiet "$pinned" >/dev/null \
    || die "no se pudo descargar el contenedor maestro. Revisa la conexión a internet y vuelve a ejecutar el instalador."
  docker tag "$pinned" "$image"
  docker rm -f nextcloud-aio-mastercontainer >/dev/null 2>&1 || true
fi
docker run --init --sig-proxy=false --name nextcloud-aio-mastercontainer --restart always --detach \
  --publish "${aio:=8080}:8080" \
  --volume nextcloud_aio_mastercontainer:/mnt/docker-aio-config \
  --volume nextcloud_aio_caddy:/mnt/suite-caddy:ro \
  --volume /var/run/docker.sock:/var/run/docker.sock:ro --env "NEXTCLOUD_STARTUP_APPS=$STARTUP_APPS" \
  "${trusted[@]}" "${card[@]}" "${files[@]}" ${calls:+--env "TALK_PORT=$calls"} \
  "$image" >/dev/null \
  || { [ "$keep" != card ] || { back; die "no se pudo iniciar el contenedor maestro con la tarjeta gráfica: sigue el de antes."; }
       docker rm -f nextcloud-aio-mastercontainer >/dev/null 2>&1
       [ "$keep" = keep ] || docker volume rm nextcloud_aio_mastercontainer >/dev/null 2>&1 || true
       die "no se pudo iniciar el contenedor maestro. Revisa que el puerto $aio esté libre y vuelve a ejecutar el instalador."; }
[ "$keep" != card ] || {
  docker network connect nextcloud-aio "$NAME" >/dev/null 2>&1 || true  # as it was, before its page or the night does it
  comes_up || { back; die "el contenedor maestro no respondió con la tarjeta gráfica: sigue el de antes."; }
}
