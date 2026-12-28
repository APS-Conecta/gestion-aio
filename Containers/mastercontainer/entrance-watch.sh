#!/bin/bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# Docker starts again an Entrance that ends, but not one that stands still: this does, whoever has the suite meanwhile,
# for the visitors of a frozen Entrance reach the other program and nobody reaches the suite.
ENTRANCE=nextcloud-aio-entrance
while sleep "${PAUSE:-5}"; do
  case "$(docker container inspect --format '{{.State.Status}} {{with .State.Health}}{{.Status}}{{end}}' "$ENTRANCE" 2> /dev/null)" in
    paused*) echo "The Entrance was paused. It goes on..." && docker unpause "$ENTRANCE" > /dev/null ;;
    "running unhealthy") echo "The Entrance stands still. Starting it again..." && docker restart --time 1 "$ENTRANCE" > /dev/null ;;
  esac
done
