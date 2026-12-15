# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the restore run's first server leaves for its second (run.sh restore): the suite's name, the backup's
repository on the runner and its archive, and the staff member who stored a file, with the file and its text. It
stays on the runner, out of the evidence, and holds no secret: run.sh hands the backup's encryption password and the
staff member's first password to the second server's checks in their environment (RESTORE_ENCRYPTION,
RESTORE_PASSWORD)."""

import json
import os
from pathlib import Path

PATH = Path(os.environ["RUNNER_TEMP"], "acceptance", "restore.json")


def keep(notes):
    """The notes written for the second server."""
    PATH.write_text(json.dumps(notes), encoding="utf-8")


def read():
    """The notes the first server left."""
    return json.loads(PATH.read_text(encoding="utf-8"))
