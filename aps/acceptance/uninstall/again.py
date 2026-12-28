#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The one command again, on the server the suite was removed from: a new installation, whose wizard asks its first
question and holds nothing of the old one, on the Docker that it brought again where the uninstall took it, while what was kept stays where it was. The centre's name, which the uninstall
released, is free: a test build claims it again, as any server would, without APS's token, and the workflow's last step
releases it; a release only finds it free (centre.py)."""

import os
import subprocess
import sys
from pathlib import Path

APS = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(APS / "acceptance"), str(APS / "provisionador")]
from browser import machine, provisionador_state
from centre import claim_again
from playwright.sync_api import expect
from wizard import REPO, at_fresh_link

KEPT = "sudo sh -c 'find /srv/aps-conecta /mnt/aps-conecta/*/aps-conecta -maxdepth 2 | sort'"
before = machine(KEPT)
subprocess.run(
    [REPO / "aps/acceptance/one-command.sh", os.environ["CONSOLE"]], check=True
)
with at_fresh_link() as page:
    expect(
        page.get_by_role("heading", name="¿Qué harás en este servidor?")
    ).to_be_visible()
    page.screenshot(path=Path(os.environ["EVIDENCE"]) / "asistente.png")
machine("sudo docker container inspect nextcloud-aio-mastercontainer > /dev/null")
held = provisionador_state()
if old := {"centre", "address", "install"} & {k for k, v in held.items() if v}:
    sys.exit(f"the wizard starts with {old} of the old installation")
if machine(KEPT) != before:
    sys.exit("the new installation changed what was kept")
print("the wizard asks its first question, and what was kept is as it was")

claim_again(os.environ["JOB"])
