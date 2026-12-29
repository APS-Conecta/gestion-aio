#!/bin/bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# Docker starts again an Entrance that ends, but not one that stands still: this does, whoever has the suite meanwhile,
# for the visitors of a frozen Entrance reach the other program and nobody reaches the suite. It also removes the version
# before (entrance-change.sh), once that ended beside one that serves.
ENTRANCE=nextcloud-aio-entrance
while sleep "${PAUSE:-5}"; do
  case "$(docker container inspect --format '{{.State.Status}} {{with .State.Health}}{{.Status}}{{end}}' "$ENTRANCE" 2> /dev/null)" in
    "running healthy")
      docker ps --all --quiet --filter 'name=^aps-conecta-entrance-before$' --filter status=exited | xargs -r docker rm --volumes > /dev/null ;;
    paused*) echo "The Entrance was paused. It goes on..." && docker unpause "$ENTRANCE" > /dev/null ;;
    "running unhealthy") echo "The Entrance stands still. Starting it again..." && docker restart --time 1 "$ENTRANCE" > /dev/null ;;
  esac
done
