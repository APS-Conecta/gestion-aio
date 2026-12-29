#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# One night of AIO's own nightly job on the machine (backup, update, start), run.sh's upgrade: the job's backup time
# is set two minutes ahead, which restarts its loop (Containers/mastercontainer/backup-time-file-watcher.sh), and this
# waits for the job to start, which makes its lock file, and to end, which removes it (a night that holds the update
# back removes it before it starts the containers, which the last wait below covers). The mastercontainer update
# recreates the mastercontainer with the lock file in place and the job goes on in the new one, so the mastercontainer
# answers nothing for a while. It then waits for the suite to run again; with «down», the night installs a release that
# breaks it, and the suite must not. With «begun», the one command of a newer release began the night, whose lock file is
# there already.
# Usage: night.sh [down | begun]
set -euo pipefail
master=nextcloud-aio-mastercontainer
in_master() { # the script on stdin, run in the mastercontainer; prints nothing while it is down
  "$MACHINE" "sudo docker exec -i $master sh -s" 2> /dev/null || true
}
state() {
  in_master << 'SH'
if [ -f /mnt/docker-aio-config/data/daily_backup_running ]; then echo running; else echo idle; fi
SH
}
next=""
[ "${1:-}" != begun ] || next="the one command's run"
for _ in $(seq 36); do
  [ -z "$next" ] || break
  next="$(in_master << 'SH'
set -e
file=/mnt/docker-aio-config/data/daily_backup_time
next="$(date -d "@$(( $(date +%s) + 120 ))" +%H:%M)"
{ echo "$next"; tail -n +2 "$file"; } > /tmp/backup-time
cat /tmp/backup-time > "$file"
echo "$next"
SH
)"
  [ -z "$next" ] || break
  sleep 5
done
[ -n "$next" ] || { echo "the mastercontainer does not answer: no night was set" >&2; exit 1; }
echo "AIO's nightly job is set for $next"
# The answer that ends a wait decides it: a held-back night makes its lock file again once the containers started
# (suite-back.sh, hold_lock), and a second question may also get no answer.
for _ in $(seq 60); do now="$(state)"; [ "$now" != running ] || break; sleep 10; done
[ "$now" = running ] || { echo "AIO's nightly job did not start at $next" >&2; exit 1; }
for _ in $(seq 360); do now="$(state)"; [ "$now" != idle ] || break; sleep 10; done
[ "$now" = idle ] || { echo "AIO's nightly job did not end within 60 minutes" >&2; exit 1; }
if [ "${1:-}" = down ]; then
  up="$("$MACHINE" "sudo docker ps --format '{{.Names}} {{.Status}}'")"
  ! grep -q '^nextcloud-aio-nextcloud .*(healthy)' <<< "$up" || { echo "the suite runs after an update that breaks it" >&2; exit 1; }
  echo "AIO's night is over, and the suite is down"
  exit 0
fi
for _ in $(seq 90); do
  up="$("$MACHINE" "sudo docker ps --format '{{.Names}} {{.Status}}'")" || true
  # of the suite's own: the Entrance's version before is unhealthy while its last connections end (entrance-change.sh)
  if grep -q '^nextcloud-aio-nextcloud .*(healthy)' <<< "$up" && ! grep -qE '^nextcloud-aio-.*(health: starting|unhealthy)' <<< "$up"; then
    echo "AIO's night is over, and the suite runs"
    exit 0
  fi
  sleep 10
done
echo "$up"
echo "the suite does not run within 15 minutes after AIO's night" >&2
exit 1
