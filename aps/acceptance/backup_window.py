# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The nightly backup window: AIO's backup stops the suite from BACKUP_TIME until BACKUP_WINDOW_END (both in
aps/provisionador/steps/backups.py), so an acceptance run whose span overlaps that window fails on a stopped
suite (#207). The acceptance job calls `backup_window.py wait` right after it takes the CI queue's turn: a run
that would overlap the window sleeps until it is over, then starts. Nothing here retries a check."""

import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

BACKUPS = Path(__file__).resolve().parents[1] / "provisionador" / "steps" / "backups.py"
# A green run's span from the queue's turn to the job's end: 41 min (run 48214288258) and 43 min in all
# (run 48153352143), the longest of the green runs of December 2026; the next whole five minutes.
SPAN_MINUTES = 45
DAY = 24 * 60


def _minute_of_day(name):
    """The minute of the UTC day that backups.py's constant `name` holds."""
    hour, minute = re.search(
        rf'(?m)^{name} = "(\d\d):(\d\d)"', BACKUPS.read_text("utf-8")
    ).groups()
    return int(hour) * 60 + int(minute)


def minutes_to_wait(now):
    """Minutes `now` (an aware datetime) must wait: 0 when a run starting then ends before the window or
    starts after it, else the time to the window's end."""
    start, end = _minute_of_day("BACKUP_TIME"), _minute_of_day("BACKUP_WINDOW_END")
    minute = (
        now.astimezone(timezone.utc).hour * 60 + now.astimezone(timezone.utc).minute
    )
    before = (start - minute) % DAY  # minutes until the window opens
    inside = (minute - start) % DAY < end - start
    if inside or before <= SPAN_MINUTES:
        return (end - minute) % DAY
    return 0


if __name__ == "__main__":
    if sys.argv[1:] != ["wait"]:
        sys.exit("usage: backup_window.py wait")
    wait = minutes_to_wait(datetime.now(timezone.utc))
    if wait:
        print(
            f"A run now would overlap the nightly backup window; waiting {wait} min until it is over."
        )
        time.sleep(wait * 60)
