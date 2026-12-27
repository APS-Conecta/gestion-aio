#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# The packages that the one command added (CONTEXT.md, «Installed record»), as the uninstall asks apt for them:
#   packages.sh takes <package>...   prints what purging them would remove, or bring in, by apt's own simulation
#   packages.sh purge <package>...   purges them, unless that would touch any other
#   packages.sh last <file>          purges, once the page's process ended (open.sh), those that the page needed: the file,
#                                    which run.py leaves once the report is written, has a package a line and then the
#                                    path of each copy of the report, which gets a line if they stay
set -euo pipefail

apt() {
  env DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1 \
    apt-get -qq -y -o DPkg::Lock::Timeout=300 -o APT::Get::AutomaticRemove=false "$@"
}

takes() { apt -s purge "$@" | awk '$1 ~ /^(Purg|Remv|Inst)$/ { print $2 }'; }

purge() {
  local taken others
  taken="$(takes "$@")" || return
  others="$(grep -vxF -f <(printf '%s\n' "$@") <<< "$taken" || true)"
  [ -z "$others" ] || { echo "apt would touch other packages too: $others" >&2; return 1; }
  apt purge "$@" > /dev/null
}

last() {
  local packages reports report
  [ -s "$1" ] || return 0
  mapfile -t packages < <(grep -v '^/' "$1")
  mapfile -t reports < <(grep '^/' "$1")
  # a server that is shutting down would cut apt half way
  if [ "$(systemctl is-system-running)" != stopping ] && purge "${packages[@]}"; then return; fi
  for report in "${reports[@]}"; do
    printf '\nAl cerrarse la página no se pudieron quitar: %s. Se quedan en este servidor.\n' "${packages[*]}" >> "$report"
  done
}

"$@"
