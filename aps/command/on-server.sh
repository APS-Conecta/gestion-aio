#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# on-server.sh <script, from this folder> [<its arguments>]: the script on the server itself, in its first process's mount
# and network namespaces and with its own Python, with this one's standard input. A container of the mastercontainer's
# image that lives for one command has the rights over the server that mounting, formatting and testing a disk take, and
# whoever asks for it never does. Its name lets one run at a time. The files go through a pipe to a folder in the server's
# memory, gone when the command ends.
set -euo pipefail
image="$(docker inspect -f '{{.Image}}' nextcloud-aio-mastercontainer)"
# shellcheck disable=SC2016 # expands in that container and on the server
exec docker run --rm --pull never --interactive --no-healthcheck --network none --name aps-conecta-disk --privileged --pid host \
  --entrypoint sh "$image" -c 'exec 3<&0; tar -C /aps -c command provisionador bootstrap | APS_IMAGE="/proc/$$/root" nsenter -t 1 -m -n -- sh -c '\''
    folder="$(mktemp -d /run/aps-conecta.XXXXXX)" || exit 10
    trap "rm -rf $folder" EXIT
    script="$1" && shift && tar -C "$folder" -x && python3 -I -B "$folder/command/$script" "$@" <&3'\'' sh "$@"' sh "$@"
