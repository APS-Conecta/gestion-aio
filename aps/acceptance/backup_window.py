# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The nightly backup window: AIO's backup stops the suite from BACKUP_TIME until BACKUP_WINDOW_END (both in
aps/provisionador/steps/backups.py), so an acceptance run whose span overlaps that window fails on a stopped
suite (#207). The acceptance job calls `backup_window.py wait` right after it takes the CI queue's turn: a run
that would overlap the window sleeps until it is over, then starts. Nothing here retries a check."""

import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "provisionador"))
from steps.backups import BACKUP_TIME, BACKUP_WINDOW_END

# A green run's span from the queue's turn to the job's end: 46 min (run 51726643291) and 51 min (run 51708947027) in
# December 2026, before 94-disk, whose one more night takes 3 to 5, and 92-maintenance's two nights without Nextcloud,
# about 20: 80. Then 18-go-back, with the night that fails and the night after, 45 at most by estimate (#422).
SPAN_MINUTES = 125
# One share of the checks, a restore or an uninstall, a machine each: 45 at most by estimate, from the times of the
# checks in runs 52066233191, 52074348334, 52083257035 and 52089234228 (#698). On `acceptance`, 17-install's start that
# fails adds 16 and 97-entrance 10, by estimate too (#687). `empty-server` runs every check, so it counts as a run of
# one machine does (aps-acceptance.yml).
PART_MINUTES = 75
DAY = 24 * 60


def _minute_of_day(clock):
    """The minute of the UTC day that an 'HH:MM' constant holds."""
    hour, minute = clock.split(":")
    return int(hour) * 60 + int(minute)


START, END = _minute_of_day(BACKUP_TIME), _minute_of_day(BACKUP_WINDOW_END)


def minutes_to_wait(now, span=SPAN_MINUTES):
    """Minutes `now` (an aware datetime) must wait: 0 when a run starting then ends before the window or
    starts after it, else the time to the window's end."""
    start, end = START, END
    minute = (
        now.astimezone(timezone.utc).hour * 60 + now.astimezone(timezone.utc).minute
    )
    before = (start - minute) % DAY  # minutes until the window opens
    inside = (minute - start) % DAY < end - start
    if inside or before <= span:
        return (end - minute) % DAY
    return 0


if __name__ == "__main__":
    if sys.argv[1:] not in (["wait"], ["wait", "part"]):
        sys.exit("usage: backup_window.py wait [part]")
    span = PART_MINUTES if sys.argv[2:] else SPAN_MINUTES
    wait = minutes_to_wait(datetime.now(timezone.utc), span)
    if wait:
        print(
            f"A run now would overlap the nightly backup window; waiting {wait} min until it is over."
        )
        time.sleep(wait * 60)
