#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# «sudo aps-conecta», as the installer leaves it on the server (/usr/local/sbin/aps-conecta). It only starts what the
# mastercontainer's image ships (aps-conecta.sh), from the image already on the server and without a pull, so each night
# brings the newer command and it works without internet and with the mastercontainer stopped. Docker keeps no log of what
# it says: the link to AIO's page is a secret. «liberar» alone is not the image's: the installed Provisionador frees the
# server's name, asking on the terminal, which works with Docker stopped too.
set -euo pipefail
MASTER=nextcloud-aio-mastercontainer
IMAGE=ghcr.io/aps-conecta/gestion-mastercontainer
PROVISIONADOR=/opt/aps-conecta/gestion/provisionador/provisionador.py

die() { printf '%s\n' "$@" "No se cambió nada." >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "Ejecuta este comando como administrador: sudo aps-conecta"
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
exec docker run --rm --interactive --init --pull never --no-healthcheck --log-driver none --name aps-conecta-command --network host \
  --volume /var/run/docker.sock:/var/run/docker.sock:ro \
  --volume nextcloud_aio_mastercontainer:/mnt/docker-aio-config:ro --volume /:/host:ro \
  --env "APS_VERSION=$version" --entrypoint /aps/aps-conecta.sh "$image" "$@"
