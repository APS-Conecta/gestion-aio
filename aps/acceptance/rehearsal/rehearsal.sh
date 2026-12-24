#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# Throwaway LXD servers on the development VPS where an agent rehearses the suite as a person would (#408): a suite
# server ready for the one command and a small one that receives its backups over SSH. Run as root. These are system
# containers: they cannot format or mount a disk, which stays with the clean-machine run (aps/acceptance/run.sh).
#   rehearsal.sh up                  create both
#   rehearsal.sh down                release the suite's name and remove every ensayo-* server, also after a failure
#   rehearsal.sh power-off <server>  cut its power
#   rehearsal.sh restart <server>    start it again, or reboot it
#   rehearsal.sh offline <server>    cut its internet; the bridge, where this VPS and the backups are, stays
#   rehearsal.sh online <server>     give its internet back (a restart does too)
# `up` also removes every ensayo-* server left for more than a day.
# Use only test builds: the rehearsal's centre is the test register's row whose name ends in «Ensayo».
set -euo pipefail

readonly SUITE=ensayo-suite COPIES=ensayo-copias IMAGE=ubuntu:24.04
readonly MINE='.[] | select(.name | startswith("ensayo-"))'

die() { echo "rehearsal: $*" >&2; exit 1; }
usage() { die "usage: $0 up | down | (power-off | restart | offline | online) <ensayo-server>"; }
lx() { lxc "$@" < /dev/null; }  # launch and init hang on an open stdin
servers() { lx list --format json | jq -r "$MINE${1:-} | .name"; }

refuse_closed_hours() {
  local now
  now=$((10#$(date -u +%H%M)))
  [ "$now" -lt 530 ] || [ "$now" -ge 800 ] \
    || die "closed between 05:30 and 08:00 UTC, when gestion is backed up and reset"
}

internet() { # replace|del <server>: two blackhole routes cover every address beyond the server's own networks
  lx exec "$2" -- sh -c "ip route $1 blackhole 0.0.0.0/1 && ip route $1 blackhole 128.0.0.0/1"
}

# Frees the name the suite claimed, with the claim's own credential, which never leaves the server.
release_name() {
  local try
  lx start "$SUITE" > /dev/null 2>&1 || true
  internet del "$SUITE" > /dev/null 2>&1 || true
  for try in 1 2 3 4 5 6; do
    # The empty state skips release's unfinished-install refusal: the server is deleted next.
    lx exec "$SUITE" -- sh -c '[ ! -d /opt/aps-conecta/gestion/provisionador ] ||
      python3 /opt/aps-conecta/gestion/provisionador/provisionador.py release --state "$(mktemp -d)"' && return 0
    [ "$try" = 6 ] || sleep 5
  done
  echo "rehearsal: the suite's name was not released; the next rehearsal's claim replaces it (#214)" >&2
}

remove() { # <server>
  [ "$1" != "$SUITE" ] || release_name
  lx delete --force "$1" || return 1  # set -e is ignored under `||`, so a failure is returned by hand
  echo "removed $1"
}

remove_each() { # [<jq filter>]
  local names server failed=0
  names="$(servers "${1:-}")" || return 1
  for server in $names; do remove "$server" || failed=1; done
  return "$failed"
}

up() {
  local running memory disk
  refuse_closed_hours
  remove_each ' | select((.created_at | sub("\\.[0-9]+"; "") | fromdateiso8601) < now - 86400)'
  running="$(servers | tr '\n' ' ')"
  [ -z "$running" ] || die "one rehearsal at a time: ${running}exists; remove it with: $0 down"
  memory="$(free -b | awk '/^Mem:/ {print $7}')"
  [ "$memory" -ge $((12 * 1024 ** 3)) ] || die "less than 12 GiB of memory is available"
  disk="$(df --output=avail -B 1 /var/snap/lxd/common | awk 'NR == 2')"
  [ "$disk" -ge 80000000000 ] || die "less than 80 GB of disk is available"
  trap 'trap - EXIT; remove_each' EXIT
  lx launch "$IMAGE" "$SUITE" -c limits.cpu=4 -c limits.memory=8GiB -c security.nesting=true \
    -c security.syscalls.intercept.mknod=true -c security.syscalls.intercept.setxattr=true
  lx launch "$IMAGE" "$COPIES" -c limits.cpu=1 -c limits.memory=1GiB
  # cloud-init exits 2 when it finished with recoverable errors
  lx exec "$SUITE" -- cloud-init status --wait > /dev/null || [ $? -eq 2 ]
  lx exec "$COPIES" -- cloud-init status --wait > /dev/null || [ $? -eq 2 ]
  # A user with no password, as the clean-machine run's: whoever rehearses authorizes AIO's public key for it.
  lx exec "$COPIES" -- sh -ec 'export DEBIAN_FRONTEND=noninteractive
    apt-get -qq update
    apt-get -qq install -y --no-install-recommends openssh-server borgbackup > /dev/null
    useradd --create-home --shell /bin/bash --password "*" copias'
  trap - EXIT
  lx list '^ensayo-' -c ns4
  echo "run the one command of a test build with: lxc exec $SUITE -- bash"
  echo "backups over SSH: user copias on $COPIES, folder /home/copias/aps-conecta; authorize AIO's public key there"
  echo "when done: $0 down"
}

main() {
  case "${1:-}" in
    up | down) [ "$#" -eq 1 ] || usage ;;
    power-off | restart | offline | online)
      [[ "${2:-}" =~ ^ensayo-[a-z0-9-]+$ ]] || die "only ensayo-* servers are touched, not '${2:-}'"
      [ "$#" -eq 2 ] || usage
      ;;
    *) usage ;;
  esac
  exec 9> /run/lock/ensayo.lock
  flock -n 9 || die "another rehearsal command is running"
  case "$1" in
    up) up ;;
    down) remove_each ;;
    *)
      refuse_closed_hours
      case "$1" in
        power-off) lx stop --force "$2" ;;
        restart) lx start "$2" 2> /dev/null || lx restart --force "$2" ;;
        offline) internet replace "$2" ;;
        online) internet del "$2" ;;
      esac
      ;;
  esac
}

main "$@"
