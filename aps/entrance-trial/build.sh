#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# The three images of the trial on top of a published test build, under tags of this run alone, and that build's bundle
# with the installer's changes. Usage: build.sh <test build> <folder for the bundle>
set -euo pipefail
cd "$(git rev-parse --show-toplevel)/aps/entrance-trial"
build="$1" out="$2" base="https://github.com/$GITHUB_REPOSITORY/releases/download/$1" run="trial-684-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
mkdir -p "$out/bundle"
curl -fsSL --retry 5 --retry-all-errors "$base/gestion-aio-$build.tar.gz" | tar -xzC "$out/bundle"
curl -fsSL --retry 5 --retry-all-errors -o "$out/install.sh" "$base/install.sh"
pinned() { grep -m 1 "^ghcr.io/aps-conecta/gestion-$1@" "$out/bundle/images.lock"; }
push() { # <name> <folder> [<build flags>]: the image's digest
  local tag="ghcr.io/aps-conecta/gestion-$1:$run-${2##*/}"
  docker build --quiet --provenance=false --tag "$tag" "${@:3}" "$2" > /dev/null
  { docker push "$tag" || { sleep 15; docker push "$tag"; }; } | grep -oE 'sha256:[0-9a-f]{64}' | tail -n 1 # GHCR answers «unknown blob» now and then
}
entrance="$(push caddy ../images/entrance)"
caddy="$(push caddy caddy --build-arg "BASE=$(pinned caddy)")"
address="$(pinned address)"
jq --arg caddy "$caddy" --arg entrance "$entrance" --arg address "${address#*@}" -f caddy-json.jq \
  ../../community-containers/caddy/caddy.json > mastercontainer/caddy.json
master="$(push mastercontainer mastercontainer --build-arg "BASE=$(pinned mastercontainer)")"
sed -i -e "s|^\(ghcr.io/aps-conecta/gestion-mastercontainer\)@.*|\1@$master|" \
  -e "s|^\(ghcr.io/aps-conecta/gestion-caddy\)@.*|\1@$caddy|" "$out/bundle/images.lock"
# AIO's page alone keeps a public port
sed -i 's/--publish 80:80 --publish 8080:8080 --publish 8443:8443/--publish 8080:8080/' "$out/bundle/bootstrap/mastercontainer.sh"
grep -q -- '  --publish 8080:8080 \\$' "$out/bundle/bootstrap/mastercontainer.sh"
tar -czf "$out/gestion-aio-$build.tar.gz" -C "$out/bundle" .
rm -r "$out/bundle"
sum="$(sha256sum "$out/gestion-aio-$build.tar.gz" | cut -d ' ' -f 1)"
sed -i "s/^BUNDLE_SHA256=.*/BUNDLE_SHA256=\"$sum\"/" "$out/install.sh"
grep -q "^BUNDLE_SHA256=\"$sum\"" "$out/install.sh"
printf 'entrance=ghcr.io/aps-conecta/gestion-caddy@%s\ncaddy=ghcr.io/aps-conecta/gestion-caddy@%s\n' "$entrance" "$caddy" \
  | tee "$out/images.env"
