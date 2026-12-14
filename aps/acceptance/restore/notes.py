# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the restore run's first server leaves for its second (run.sh restore): the suite's name, the backup's
repository on the runner, its encryption password and its archive, and the staff member who stored a file, with their
first password, the file and its text. It stays on the runner, which only its own user reads, and out of the evidence;
run.sh masks its secrets in the log already."""

import json
import os
from pathlib import Path

PATH = Path(os.environ["RUNNER_TEMP"], "acceptance", "restore.json")


def keep(notes):
    """The notes written for the second server, readable by the runner's user alone."""
    PATH.touch(mode=0o600)
    PATH.write_text(json.dumps(notes), encoding="utf-8")


def read():
    """The notes the first server left."""
    return json.loads(PATH.read_text(encoding="utf-8"))
