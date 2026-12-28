#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# «sudo aps-conecta», as the installer leaves it on the server (/usr/local/sbin/aps-conecta). It only starts what the
# mastercontainer's image ships (aps-conecta.sh), from the image already on the server and without a pull, so each night
# brings the newer command and it works without internet and with the mastercontainer stopped. Docker keeps no log of what
# it says: the link to AIO's page is a secret. «liberar» alone is not the image's: the installed Provisionador frees the
# server's name, asking on the terminal, which works with Docker stopped too. «desinstalar» runs on the server itself: a
# copy of what that image ships opens the uninstall's page (aps/uninstall/open.sh), when its build offers it.
set -euo pipefail
MASTER=nextcloud-aio-mastercontainer
IMAGE=ghcr.io/aps-conecta/gestion-mastercontainer
PROVISIONADOR=/opt/aps-conecta/gestion/provisionador/provisionador.py
PAGE=/run/aps-uninstall  # the uninstall's page, while it is open (aps/uninstall/open.sh)
HALF_WAY=/var/lib/aps-uninstall  # an uninstall that is half way, with its own copy of its code (aps/uninstall/memory.py)

die() { printf '%s\n' "$@" "No se cambió nada." >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "Ejecuta este comando como administrador: sudo aps-conecta"
# while the suite is removed nothing else can be done with it, and Docker may have none of its images already
[ ! -e "$PAGE/removing" ] || exec bash "$PAGE/uninstall/open.sh"
[ ! -d "$HALF_WAY" ] || exec bash "$HALF_WAY/uninstall/open.sh"
if [ "${1:-}" = liberar ]; then
  [ -f "$PROVISIONADOR" ] || die "No se encuentra la instalación de APS Conecta Gestión. Vuelve a ejecutar el instalador."
  exec python3 "$PROVISIONADOR" release
fi
docker info > /dev/null 2>&1 || die "Docker no responde. Reinícialo con: sudo systemctl restart docker"
[ -z "$(docker ps -q --filter 'name=^aps-conecta-command$')" ] \
  || die "Este comando ya se está ejecutando en este servidor. Espera a que termine y vuelve a ejecutar: sudo aps-conecta"
image="$(docker container inspect -f '{{.Image}}' "$MASTER" 2> /dev/null || true)"
[ -n "$image" ] || image="$(docker image ls -q "$IMAGE" | head -n 1)"
[ -n "$image" ] || die "La imagen del contenedor maestro no está en este servidor. Vuelve a ejecutar el instalador."
version="$(docker image inspect -f '{{index .Config.Labels "org.opencontainers.image.version"}}' "$image")"
if [ "${1:-}" = desinstalar ]; then
  running="$(docker container inspect -f '{{.Config.Image}}' "$MASTER" 2> /dev/null || true)"
  [ -z "$running" ] || [[ "$running" == "$IMAGE":* ]] \
    || die "Este servidor tiene otra instalación de Nextcloud All-in-One (imagen $running), que este comando no toca."
  folder="$(mktemp -d /run/aps-conecta.XXXXXX)"
  trap 'rm -rf "$folder"' EXIT
  if docker run --rm --pull never --no-healthcheck --log-driver none --network none --entrypoint tar "$image" \
      -C /aps -c brand provisionador uninstall 2> /dev/null | tar -x -C "$folder" 2> /dev/null \
      && bash "$folder/uninstall/offered.sh" "$version"; then
    { : < /dev/tty > /dev/tty; } 2> /dev/null || die "La desinstalación se pide en un terminal del servidor."
    bash "$folder/uninstall/open.sh"
    exit
  fi
  rm -rf "$folder" # an image without the uninstall, or one that does not offer it: its own command says so
fi
exec docker run --rm --interactive --init --pull never --no-healthcheck --log-driver none --name aps-conecta-command --network host \
  --volume /var/run/docker.sock:/var/run/docker.sock:ro \
  --volume nextcloud_aio_mastercontainer:/mnt/docker-aio-config:ro --volume /:/host:ro \
  --env "APS_VERSION=$version" --entrypoint /aps/aps-conecta.sh "$image" "$@"
