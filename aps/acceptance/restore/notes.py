# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the restore run's first server leaves for its second (run.sh restore): the suite's name, the backup's
repository on the runner and its archive, and the staff member who stored a file, with the file and its text. An older
release's first server also leaves how many copies it made, its accounts and what its staff member keeps in the apps
(older.py). It stays on the runner, out of the evidence, and holds no secret: run.sh hands the backup's encryption
password and the staff member's first password to the later servers' checks in their environment (RESTORE_ENCRYPTION,
RESTORE_PASSWORD)."""

import json
import os
import time
from pathlib import Path

from browser import aio_file, as_person_when_up

PATH = Path(os.environ["RUNNER_TEMP"], "acceptance", "restore.json")
ANSWERS_WITHIN = 10  # minutes for the suite to answer once its containers started


def keep(notes):
    """The notes written for the later servers."""
    PATH.write_text(json.dumps(notes), encoding="utf-8")


def read():
    """The notes the first server left."""
    return json.loads(PATH.read_text(encoding="utf-8"))


def copies(kept):
    """How many copies the first server made."""
    return kept.get("copies", 1)


def night():
    """The hour (UTC) of the server's nightly job and its pause, as AIO's backup time file holds them."""
    return aio_file("daily_backup_time").split("\n")[:2]


def found(kept):
    """What «Restaurar una copia» says once it opened the first server's copies."""
    made = copies(kept)
    return "Se encontró 1 copia." if made == 1 else f"Se encontraron {made} copias."


def dav(kept, password, method, path, body=None):
    """The status and body the suite answers the staff member at the DAV path, once it answers: while its containers
    start the connection fails, or the answer is a 5xx."""
    url = f"https://{kept['name']}/remote.php/dav/{path}"
    deadline = time.monotonic() + ANSWERS_WITHIN * 60
    while True:
        status, answer = as_person_when_up(
            kept["user"], password, method, url, body, deadline
        )
        if status < 500 or time.monotonic() > deadline:
            return status, answer
        time.sleep(10)
