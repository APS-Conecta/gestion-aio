# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The uninstall's page as an operator opens it: from the link that the one command prints."""

import contextlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from browser import SHOT_VIEWPORT, chromium, faults, verified, wizard_link
from playwright.sync_api import expect

from command import run

ACCEPTANCE = Path(__file__).resolve().parents[1]
WORD = f"{os.environ['COMMAND']} -s -- desinstalar"
# The page looks at the whole server before it answers.
expect.set_options(timeout=60_000)


def link():
    """The link that the one command prints for the uninstall's page, at a terminal of its own; one-command.sh masks it."""
    with tempfile.NamedTemporaryFile() as console:
        subprocess.run(
            [
                ACCEPTANCE / "one-command.sh",
                console.name,
                f"script --quiet --return --command '{WORD}' /dev/null",
            ],
            check=True,
        )
        return wizard_link(Path(console.name).read_text(encoding="utf-8"))


@contextlib.contextmanager
def at_page():
    """The page in a browser of its own; any fault of it fails the check."""
    address, fingerprint = link()
    url = urlsplit(address)
    with chromium(pinned=[verified(url.hostname, url.port, fingerprint)]) as browser:
        page = browser.new_page(viewport=SHOT_VIEWPORT)
        found = faults(page)
        page.goto(address)
        yield page
        if found:
            sys.exit(f"the page's faults: {found}")


def gone():
    """The page's service ended and left nothing of itself; the packages that it alone needed go meanwhile."""
    code, out = run(
        "timeout 600 sh -c 'while systemctl is-active aps-uninstall || test -e /run/aps-uninstall; do sleep 1; done'"
    )
    if code:
        sys.exit(f"the page did not end:\n{out}")
