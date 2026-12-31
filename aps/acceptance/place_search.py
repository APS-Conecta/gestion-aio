# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The wait for the place search's first data, which it downloads by itself (aps/images/places/places.py)."""

import sys
import time

WITHIN = 15 * 60  # seconds, for about 630 MB
RESTARTS = 3
FAILED = "places: its data was not renewed"


def wait(ready, log, restart):
    """Until `ready()`. After a download that failed the container waits an hour for the next one, so `restart()` has it
    look at once, three times at most: the registry can answer «not found» to what it holds (#789). `log()` is what it
    said since its last start."""
    deadline, restarts = time.monotonic() + WITHIN, 0
    while not ready():
        said = log()
        failed = FAILED in said
        if time.monotonic() >= deadline or (failed and restarts == RESTARTS):
            sys.exit(
                f"the place search has no data, after {WITHIN // 60} minutes or {RESTARTS} restarts:\n{said}"
            )
        if failed:
            print(said)
            restart()
            restarts += 1
        time.sleep(5)
