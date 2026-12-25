#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# Replaces the Nextcloud server's code in <folder>, AIO's /usr/src/nextcloud, with Nextcloud's own release <version>,
# downloaded as upstream's Containers/nextcloud/Dockerfile does. It changes nothing unless the archive's signature is
# made by the key in <key file> whose fingerprint is <fingerprint>, and the archive is that version. What AIO's image
# adds to the release stays: its app, its config files and the empty custom_apps and data; every other file the release
# does not hold goes. Only the files that differ are written, so the image grows by those alone.
# Usage: server-release.sh <version> <key file> <fingerprint> <folder>
set -euo pipefail
[ "$#" -eq 4 ] || { echo "usage: $0 <version> <key file> <fingerprint> <folder>" >&2; exit 2; }
version=$1 key=$2 fingerprint=$3 folder=$4
work="$(mktemp -d)"
export GNUPGHOME="$work/gnupg"
trap 'gpgconf --kill all; rm -rf "$work"' EXIT
mkdir -m 700 "$GNUPGHOME"
archive="$work/nextcloud-$version.tar.bz2"
curl -fsSL --retry 5 -o "$archive" \
  "https://github.com/nextcloud-releases/server/releases/download/v$version/nextcloud-$version.tar.bz2"
curl -fsSL --retry 5 -o "$archive.asc" \
  "https://download.nextcloud.com/server/releases/nextcloud-$version.tar.bz2.asc"
gpg --batch --import "$key"
gpg --batch --status-file "$work/status" --verify "$archive.asc" "$archive"
grep -q "^\[GNUPG:\] VALIDSIG .* $fingerprint\$" "$work/status" \
  || { echo "the archive is not signed by the pinned key $fingerprint" >&2; exit 1; }
tar -xjf "$archive" -C "$work"
grep -qxF "\$OC_VersionString = '$version';" "$work/nextcloud/version.php" \
  || { echo "the archive is not Nextcloud $version" >&2; exit 1; }
rsync -rl --checksum --delete --exclude=/apps/nextcloud-aio/ --exclude='/config/*.config.php' --exclude=/custom_apps/ \
  --exclude=/data/ "$work/nextcloud/" "$folder/"
