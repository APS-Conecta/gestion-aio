# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The address container's own word, in its log, that it published the server's address."""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "images" / "address"))
from address import EVERY

WITHIN = EVERY + 60  # seconds until the container's next try has ended


def wait(log):
    """Waits until the last try in `log()` held and prints the failed ones before it; the check fails when none does."""
    deadline = time.monotonic() + WITHIN
    while (tries := log().splitlines())[-1:] != ["address published"]:
        if time.monotonic() >= deadline:
            sys.exit("\n".join(["the address container published no address:", *tries]))
        time.sleep(5)
    for line in tries:
        if line != "address published":
            print(line)
