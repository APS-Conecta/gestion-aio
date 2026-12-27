#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«sudo aps-conecta desinstalar» on a server whose internet is cut opens the uninstall's page from what the server's own
image ships: «Antes de empezar» says how the suite is, and «Salir sin desinstalar» ends the page and leaves nothing of
it, with the suite's version and containers as they were. A release's command does not know the word yet."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from browser import (
    SHOT_VIEWPORT,
    TEST_BUILD,
    chromium,
    faults,
    machine,
    suite_name,
    verified,
    wizard_link,
)

from command import COMMAND, answers_at, expect, internet_cut, run

WORD = f"{COMMAND} desinstalar"
evidence = Path(os.environ["EVIDENCE"])


def installed():
    """The release the server holds and each container it runs, with its image and its start."""
    return machine(
        "cat /opt/aps-conecta/gestion/VERSION; sudo docker ps --quiet | sort | xargs sudo docker inspect "
        "--format '{{.Name}} {{.Image}} {{.State.StartedAt}}'"
    )


if not TEST_BUILD:
    code, out = run(WORD)
    expect(code, out, 2, "Uso:")
    sys.exit("a release offers the uninstall" if "desinstalar" in out else 0)

before = installed()
with internet_cut():
    with tempfile.NamedTemporaryFile() as console:
        subprocess.run(  # at a terminal of its own; one-command.sh masks the link's secret
            [
                Path(__file__).resolve().parents[1] / "one-command.sh",
                console.name,
                f"script --quiet --return --command '{WORD}' /dev/null",
            ],
            check=True,
        )
        link, printed = wizard_link(Path(console.name).read_text(encoding="utf-8"))
    url = urlsplit(link)
    with chromium(pinned=[verified(url.hostname, url.port, printed)]) as browser:
        page = browser.new_page(viewport=SHOT_VIEWPORT)
        found = faults(page)
        page.goto(link)
        rows = page.get_by_role("list", name="Estado de este servidor")
        for label, value in (
            ("Dirección", suite_name()),
            ("La suite", "Funciona"),
            ("Tareas en curso", "Ninguna"),
            ("Servicio de nombres", "No responde"),  # the internet is cut
        ):
            row = rows.get_by_role("listitem").filter(has_text=label)
            row.filter(has_text=value).wait_for()
        page.screenshot(path=evidence / "uninstall.png")
        page.get_by_role("button", name="Salir sin desinstalar").click()
        page.get_by_role("heading", name="No se desinstaló nada").wait_for()
if found:
    sys.exit(f"the page's faults: {found}")
code, out = run(
    "timeout 30 sh -c 'while systemctl is-active aps-uninstall || test -e /run/aps-uninstall; do sleep 1; done'"
)
expect(code, out, 0)
if answers_at(url.port):
    sys.exit(f"port {url.port} still answers")
left = machine("ls /run").split()
if [name for name in left if name.startswith("aps-")]:
    sys.exit(f"the command left files in /run: {left}")
if installed() != before:
    sys.exit(f"the server changed from\n{before}to\n{installed()}")
