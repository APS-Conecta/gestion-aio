# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«sudo aps-conecta» as a person runs it on the machine: the checks type its answers and read what it says."""

import os
import subprocess
import sys

COMMAND = "sudo aps-conecta"
MASTER = "nextcloud-aio-mastercontainer"


def run(command, answer=""):
    """The exit code and the output of one command line on the machine."""
    r = subprocess.run(
        [os.environ["MACHINE"], command],
        input=answer,
        capture_output=True,
        text=True,
        check=False,
    )
    return r.returncode, r.stdout + r.stderr


def expect(code, out, wanted, *said):
    print(out)
    if code != wanted or any(s not in out for s in said):
        sys.exit(f"exit {code}, not {wanted}, or missing from the output: {said}")
