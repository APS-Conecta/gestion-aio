#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# The packages that the one command added (CONTEXT.md, «Installed record»), as the uninstall asks apt for them:
#   packages.sh takes <package>...   prints what purging them would remove, or bring in, by apt's own simulation
#   packages.sh purge <package>...   purges them, unless that would touch any other
#   packages.sh last                 removes, once the page's process ended (open.sh), what the uninstall needed to the end:
#                                    the packages that the page runs on, the command «aps-conecta» and the uninstall's
#                                    memory (memory.py). Only an uninstall that is done leaves the file it reads: a package
#                                    a line and then the path of each copy of the report, which gets a line if they stay
set -euo pipefail
HALF_WAY=/var/lib/aps-uninstall
LAUNCHER=/usr/local/sbin/aps-conecta
UNFINISHED=/var/lib/dpkg/updates  # not empty when a power cut ended dpkg: apt purges nothing until it is configured

apt() {
  env DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1 \
    apt-get -qq -y -o DPkg::Lock::Timeout=300 -o APT::Get::AutomaticRemove=false "$@"
}

takes() { apt -s purge "$@" | awk '$1 ~ /^(Purg|Remv|Inst)$/ { print $2 }'; }

purge() {
  local taken others
  if [ -n "$(ls -A "$UNFINISHED" 2> /dev/null)" ]; then
    env DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1 dpkg --configure -a > /dev/null || true
  fi
  taken="$(takes "$@")" || return
  others="$(grep -vxF -f <(printf '%s\n' "$@") <<< "$taken" || true)"
  [ -z "$others" ] || { echo "apt would touch other packages too: $others" >&2; return 1; }
  apt purge "$@" > /dev/null
}

last() {
  local packages reports report
  [ -e "$HALF_WAY/last" ] || return 0
  mapfile -t packages < <(grep -v '^/' "$HALF_WAY/last" | grep .)
  mapfile -t reports < <(grep '^/' "$HALF_WAY/last")
  # a server that is shutting down would cut apt half way
  if [ "${#packages[@]}" -gt 0 ] \
      && { [ "$(systemctl is-system-running)" = stopping ] || ! purge "${packages[@]}"; }; then
    for report in "${reports[@]}"; do
      printf '\nAl cerrarse la página no se pudieron quitar: %s. Se quedan en este servidor.\n' "${packages[*]}" \
        >> "$report" || true
    done
  fi
  # the command goes before the memory that it looks for
  rm -f "$LAUNCHER"
  sync
  rm -rf "$HALF_WAY.gone"
  mv "$HALF_WAY" "$HALF_WAY.gone"
  rm -rf "$HALF_WAY.gone"
}

"$@"
