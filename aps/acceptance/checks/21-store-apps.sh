#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# The suite app updates the store's apps every night: the host has no timer for it, Nextcloud's start updates no app on
# Saturdays, and the job, run here as cron runs it in the container the night makes, reads AIO, asks the store and leaves
# no failure, and every app of ours stays at the image's version.
set -euo pipefail
"$MACHINE" sudo bash -s << 'CONTAINER'
set -euo pipefail
if systemctl list-unit-files --no-legend 'aps-apps.*' | grep -q .; then
  echo "the host still has a timer for the store's apps" >&2
  exit 1
fi
if docker exec nextcloud-aio-nextcloud grep -n 'date +%u' /entrypoint.sh; then
  echo "Nextcloud's start still updates every app on Saturdays" >&2
  exit 1
fi
nextcloud() { docker exec --user www-data --env UPDATE_NEXTCLOUD_APPS=yes nextcloud-aio-nextcloud php "$@"; }
nextcloud /var/www/html/cron.php 'OCA\ApsSuite\BackgroundJob\UpdateStoreApps'
docker exec nextcloud-aio-nextcloud test -f /tmp/aps-store-apps-updated \
  || { echo "cron ran no job of the suite app for the store's apps" >&2; exit 1; }
failed="$(nextcloud /var/www/html/occ config:app:get aps_suite store_apps_failed --default-value='[]')"
[ "$failed" = '[]' ] || { echo "the store's apps did not update: $failed" >&2; exit 1; }
# shellcheck disable=SC2016 # expands in the container
docker exec nextcloud-aio-nextcloud sh -ec 'for app in /usr/src/nextcloud/aps_apps/*; do
  cmp "$app/appinfo/info.xml" "/var/www/html/custom_apps/${app##*/}/appinfo/info.xml"; done' \
  || { echo "an app of ours is not at the version the image carries" >&2; exit 1; }
echo "the suite app updates the store's apps, and the host has no timer for them"
CONTAINER
