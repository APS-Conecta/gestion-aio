#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the staff see while the suite is removed: remove.py runs in a process of its own, and meanwhile a browser opens
the suite's address over and over. Whatever it reads while the last backup's container runs is that the suite was closed,
and whom to ask for a file. The uninstall that cancel.py cancelled just before had the front say the same, and nothing
of it is left. This check ends as remove.py does."""

import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "aps" / "acceptance"))
from browser import SHOT_VIEWPORT, chromium, machine, suite_name
from playwright.sync_api import Error

from command import run

STATE = "/maintenance/aps-closed.json"  # in the front (aps/images/caddy/Dockerfile)
BACKUP = "nextcloud-aio-borgbackup"
SAYS = (
    "Esta suite se cerró",
    "Si necesitas un archivo, pídeselo a quien administra el servidor.",
)
evidence = Path(os.environ["EVIDENCE"])
suite = f"https://{suite_name()}"


def backing_up():
    return BACKUP in run("sudo docker ps --format '{{.Names}}'")[1].split()


def read(browser):
    """What the front's page says; "" when the suite answers, or nobody does."""
    context = browser.new_context(locale="es-CL", viewport=SHOT_VIEWPORT)
    try:
        page = context.new_page()
        if "x-aps-maintenance" not in page.goto(suite, timeout=20_000).headers:
            return ""
        page.wait_for_selector("main:visible")
        page.screenshot(path=evidence / "la-suite-se-cerro.png")
        return page.inner_text("main:visible")
    except Error:
        return ""
    finally:
        context.close()


machine(
    f"sudo docker exec nextcloud-aio-caddy sh -c 'test -L {STATE} && test ! -e {STATE}'"
)
said = []  # each reading with the backup running before and after it
with (
    chromium() as browser,
    subprocess.Popen([Path(__file__).with_name("remove.py")]) as removal,
):
    before = backing_up()
    while removal.poll() is None:
        text = read(browser)
        if (after := backing_up()) and before:
            said.append(text)
        before = after
if removal.returncode:
    sys.exit(removal.returncode)
if not said or not all(part in text for text in said for part in SAYS):
    sys.exit(f"while the last backup ran, the suite's address showed: {said}")
print(
    f"{suite} said that the suite was closed the {len(said)} times it was opened during the last backup"
)
