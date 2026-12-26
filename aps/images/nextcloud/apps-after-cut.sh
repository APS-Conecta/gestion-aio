#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# Nextcloud's update turns its apps off and keeps which were on in memory alone, so one that is stopped half way would
# leave them off for good: «occ app:update» waits without limit for a download that hangs, and after an hour AIO's page
# and the repair command stop it (update_under_way, Containers/mastercontainer/suite-back.sh). /entrypoint.sh, which
# sources this (Dockerfile), notes each app before it turns it off, `<app> <its state>`, and the note goes once the update
# turned them on again. It is beside upstream's update.failed: a restore takes both away.
APPS_BEFORE="$NEXTCLOUD_DATA_DIR/update.apps"

enabled_before() { # <app>: its state as an update that was cut noted it, or as it is, and then it is noted
  local state
  if ! grep -qs "^$1 " "$APPS_BEFORE"; then
    state="$(php /var/www/html/occ config:app:get "$1" enabled)" || return
    echo "$1 $state" >> "$APPS_BEFORE"
  fi
  sed -n "s/^$1 //p" "$APPS_BEFORE"
}

turn_on_apps_before() { # after an update that was cut with Nextcloud's own part done, which no start repeats
  local app state
  [ -f "$APPS_BEFORE" ] || return 0
  run_upgrade_if_needed_due_to_app_update
  while read -r app state <&3; do
    [ "$state" != no ] || continue
    if ! php /var/www/html/occ app:enable "$app"; then
      php /var/www/html/occ app:disable "$app"
    elif [ "$state" != yes ]; then
      php /var/www/html/occ config:app:set "$app" enabled --value="$state"
    fi
  done 3< "$APPS_BEFORE"
  rm "$APPS_BEFORE"
}
