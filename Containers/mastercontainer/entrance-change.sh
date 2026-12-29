#!/bin/bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# How a new version of the Entrance takes 443 and 80 from the one that runs, which is never stopped first (docs/adr/0010-*).
# AIO's start (php/src/Docker/DockerActionManager.php) runs `aside`, makes and starts the new container, and runs `settle`.
# The old one sees by itself that another has the ports, and ends with its last open connection, or after twelve hours
# (aps/images/entrance/entrance.py). entrance-watch.sh removes it then.
# Usage: entrance-change.sh <aside | settle>
ENTRANCE=nextcloud-aio-entrance
BEFORE=aps-conecta-entrance-before # without AIO's prefix, by which others look for the suite's containers
state() { docker container inspect --format '{{.State.Status}} {{with .State.Health}}{{.Status}}{{end}}' "$1" 2> /dev/null; }

case "${1:-}" in
  aside)
    # one of a change in the last twelve hours: a stop gives its open connections a few seconds
    if [ -n "$(state "$BEFORE")" ]; then docker stop "$BEFORE"; docker rm --force "$BEFORE" || exit; fi
    case "$(state "$ENTRANCE")" in
      "running healthy" | "running starting")
        # or Docker would start it again once it ends, and it would take the ports back
        docker update --restart no "$ENTRANCE" && docker rename "$ENTRANCE" "$BEFORE" \
          || { docker update --restart unless-stopped "$ENTRANCE"; exit 1; } ;;
      # it serves nobody, and entrance-watch.sh may be starting it again
      *) docker rm --force "$ENTRANCE" ;;
    esac ;;
  settle)
    # with a version before, fails when the new one does not serve within a minute: it goes, and the old one stays. AIO's
    # start runs it also for a change that was cut before this; with no version before there is nothing to judge
    [ -n "$(state "$BEFORE")" ] || exit 0
    for _ in $(seq 30); do
      [ "$(state "$ENTRANCE")" != "running healthy" ] || exit 0
      sleep 2
    done
    [ -n "$(state "$BEFORE")" ] || exit 0 # entrance-watch.sh removed it meanwhile, beside a new one that served
    docker stop "$ENTRANCE"
    docker rm --force "$ENTRANCE"
    docker rename "$BEFORE" "$ENTRANCE"
    docker update --restart unless-stopped "$ENTRANCE"
    # had the new one the ports for a moment, the old one ended, or is ending and unhealthy: entrance-watch.sh sees to that
    docker start "$ENTRANCE"
    exit 1 ;;
esac
