#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# Puts Nextcloud's own release <version> in the place of the server's code in <folder>, AIO's /usr/src/nextcloud, only
# if the key in <key file> with that <fingerprint> signed the archive and it is that version. What AIO's image adds
# stays: its app, its config files, custom_apps and data. Only files that differ are written, to keep the layer small.
# A server newer than <version> is refused and left as it is: a base image that moves ahead of it fails the build.
# Usage: server-release.sh <version> <key file> <fingerprint> <folder>
set -euo pipefail
version=$1 key=$2 fingerprint=$3 folder=$4
held="$(grep -F "\$OC_VersionString = " "$folder/version.php" | cut -d "'" -f 2)"
[ "$(printf '%s\n' "$held" "$version" | sort -V | tail -n 1)" = "$version" ] \
  || { echo "the server is Nextcloud $held, newer than $version" >&2; exit 1; }
work="$(mktemp -d)"
export GNUPGHOME="$work"
trap 'gpgconf --kill all; rm -rf "$work"' EXIT
archive="$work/nextcloud-$version.tar.bz2"
curl -fsSL --retry 5 -o "$archive" \
  "https://github.com/nextcloud-releases/server/releases/download/v$version/nextcloud-$version.tar.bz2"
curl -fsSL --retry 5 -o "$archive.asc" "https://download.nextcloud.com/server/releases/nextcloud-$version.tar.bz2.asc"
gpg --batch --import "$key"
gpg --batch --status-file "$work/status" --verify "$archive.asc" "$archive"
grep -q "^\[GNUPG:\] VALIDSIG .* $fingerprint\$" "$work/status" \
  || { echo "the archive is not signed by the pinned key $fingerprint" >&2; exit 1; }
tar -xjf "$archive" -C "$work"
grep -qxF "\$OC_VersionString = '$version';" "$work/nextcloud/version.php" \
  || { echo "the archive is not Nextcloud $version" >&2; exit 1; }
rsync -rl --checksum --delete --exclude=/apps/nextcloud-aio/ --exclude='/config/*.config.php' --exclude=/custom_apps/ \
  --exclude=/data/ "$work/nextcloud/" "$folder/"
