#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# Assembles a release's assets in <out-dir>:
#   gestion-aio-<tag>.tar.gz          the bundle: VERSION, images.lock (every image the release runs, by digest),
#                                     services.json, the mastercontainer's start, the pin file, the bootstrap's committed
#                                     copy (the Provisionador reads the disk floors there and won't start without it), the
#                                     Provisionador, the fixed groups it reads (the Suite app's), the DEIS register, the
#                                     brand and the uninstall;
#                                     a test build's also trusted-cacerts/, Let's Encrypt's staging roots, one per file
#   install.sh                        the stable-name bootstrap, with the tag and bundle checksum filled in, and whether it
#                                     offers the uninstall
#   gestion-aio-<tag>-install.sh      the same bootstrap under its versioned name
#   SHA256SUMS                        checksums of the three
# Usage: package.sh <tag> <mastercontainer image@digest> <nextcloud image@digest> <caddy image@digest>
#                   <speech image@digest> <reader image@digest> <borgbackup image@digest> <address image@digest>
#                   <entrance image@digest> <out-dir>
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
[ "$#" -eq 10 ] || { echo "usage: $0 <tag> <mastercontainer-ref> <nextcloud-ref> <caddy-ref> <speech-ref> <reader-ref> <borgbackup-ref> <address-ref> <entrance-ref> <out-dir>" >&2; exit 2; }
tag=$1 mastercontainer=$2 nextcloud=$3 caddy=$4 speech=$5 reader=$6 borgbackup=$7 address=$8 entrance=$9 out=${10}
bundle="gestion-aio-$tag.tar.gz"

stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT
printf '%s\n' "$tag" > "$stage/VERSION"
{
  printf '%s\n' "$mastercontainer" "$nextcloud" "$caddy" "$speech" "$reader" "$borgbackup" "$address" "$entrance"
  jq -r '.aio_services_v1[] | select(.image_tag | startswith("sha256:")) | "\(.image)@\(.image_tag)"' php/containers.json
} > "$stage/images.lock"
# The one choice between test builds and releases: a test build claims names under ci.gestion.apsconecta.cl from
# the name service's CI deployment and gets its certificates from Let's Encrypt's staging service, whose roots the
# server then trusts (install.sh hands trusted-cacerts/ to AIO, which mounts it in Nextcloud and Talk). services.json
# also says `test_build`, which the wizard reads to list the register's test establishments (#214).
trusted=()
case "$tag" in
  v0.0.0-ci.*) url=https://gestion-nombres-ci.apsconecta.workers.dev suffix=ci.gestion.apsconecta.cl
               acme_ca=https://acme-staging-v02.api.letsencrypt.org/directory trusted=(trusted-cacerts) build=true
               mkdir "$stage/trusted-cacerts"
               awk -v dir="$stage/trusted-cacerts" '
                 /BEGIN CERTIFICATE/ { n++; out = dir "/letsencrypt-staging-" n ".crt" }
                 out { print > out }
                 /END CERTIFICATE/ { close(out); out = "" }' aps/acceptance/letsencrypt-staging-roots.pem ;;
  *) url=https://gestion-nombres.apsconecta.workers.dev suffix=gestion.apsconecta.cl
     acme_ca=https://acme-v02.api.letsencrypt.org/directory build=false ;;
esac
jq -n --arg url "$url" --arg suffix "$suffix" --arg acme_ca "$acme_ca" --argjson test_build "$build" '{$url, $suffix, $acme_ca, $test_build}' > "$stage/services.json"

mkdir -p "$out"
tar --sort=name --owner=0 --group=0 --numeric-owner --mtime=@0 --exclude='test_*.py' --exclude=uninstall/mockup -czf "$out/$bundle" \
  -C "$stage" VERSION images.lock services.json "${trusted[@]}" \
  -C "$PWD/aps" bootstrap/install.sh bootstrap/mastercontainer.sh command/launcher.sh pins.json provisionador deis brand uninstall \
  suite/appinfo/info.xml suite/lib/groups.json suite/lib/folders.json
sha="$(sha256sum "$out/$bundle" | cut -d ' ' -f 1)"
if aps/uninstall/offered.sh "$tag"; then uninstall=yes; else uninstall=no; fi
sed -e "s|^RELEASE_TAG=\"\"$|RELEASE_TAG=\"$tag\"|" \
    -e "s|^BUNDLE_SHA256=\"\"$|BUNDLE_SHA256=\"$sha\"|" \
    -e "s|^UNINSTALL=\"\"|UNINSTALL=\"$uninstall\"|" aps/bootstrap/install.sh > "$out/install.sh"
[ "$(grep -cE '^(RELEASE_TAG|BUNDLE_SHA256|UNINSTALL)="[^"]+"' "$out/install.sh")" -eq 3 ] \
  || { echo "package: install.sh was not filled in" >&2; exit 1; }
cp "$out/install.sh" "$out/gestion-aio-$tag-install.sh"
(cd "$out" && sha256sum "$bundle" install.sh "gestion-aio-$tag-install.sh" > SHA256SUMS)
