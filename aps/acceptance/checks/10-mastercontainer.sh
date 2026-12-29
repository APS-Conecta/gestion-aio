#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# The mastercontainer runs the image the release pins, under the channel the release follows: `ci` for a test build,
# `stable` for a release. On a machine where nothing else has them, the installer chose the usual ports. Nothing listens on 8443.
# Beside the machine's web server, the installer said before the suite's downloads that it shares its ports; alone, nothing.
set -euo pipefail
image=ghcr.io/aps-conecta/gestion-mastercontainer
case "$TAG" in
  v0.0.0-ci.*) channel=ci ;;
  *) channel=stable ;;
esac
version="$("$MACHINE" cat /opt/aps-conecta/gestion/VERSION)"
[ "$version" = "$TAG" ] || { echo "the machine holds the bundle of $version, not $TAG" >&2; exit 1; }
lock="$("$MACHINE" cat /opt/aps-conecta/gestion/images.lock)"
pinned="$(grep -m 1 "^$image@sha256:" <<< "$lock")"
read -r running runs id <<< "$("$MACHINE" "sudo docker inspect -f '{{.State.Running}} {{.Config.Image}} {{.Image}}' nextcloud-aio-mastercontainer")"
expected="$("$MACHINE" "sudo docker image inspect -f '{{.Id}}' $pinned")"
echo "nextcloud-aio-mastercontainer: running $running, $runs, $id; $TAG pins $pinned, $expected"
[[ "$running" = true && "$runs" = "$image:$channel" && "$id" = "$expected" ]] \
  || { echo "the mastercontainer does not run $pinned as $image:$channel" >&2; exit 1; }
ports="$("$MACHINE" sudo cat /var/lib/aps-conecta/ports)"
[ "$ports" = $'page=8081\naio=8080\ncalls=3478' ] || { echo "the ports are not the usual ones: $ports" >&2; exit 1; }
on_8443="$("$MACHINE" "sudo ss -Hltnu 'sport = :8443'")"
[ -z "$on_8443" ] || { echo "something listens on 8443: $on_8443" >&2; exit 1; }
if [ -n "${BESIDE:-}" ]; then # run.sh's beside_another_program
  shares="Este servidor ya usa los puertos 80 y 443 con $BESIDE. La suite los comparte y $BESIDE sigue igual."
  sed '/Descargando el contenedor maestro/,$d' "$CONSOLE" | grep -F "$shares" \
    || { echo "the installer does not say before the suite's downloads that it shares the web server's ports" >&2; exit 1; }
elif grep -F 'Este servidor ya usa' "$CONSOLE"; then
  echo "nothing else runs on the machine, and the installer names it" >&2
  exit 1
fi
