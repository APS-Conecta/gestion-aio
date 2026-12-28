#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The suite beside a program that has the usual ports of its pages and calls (another-program.py): the wizard, AIO's page
and the calls each got another one, and the program was never stopped. A night and a reboot keep them: «sudo aps-conecta
abrir» opens AIO's page before and after the reboot, and the uninstall's link has the wizard's port. run.sh makes a call
before this (70-talk) and another one after it."""

import json
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
from browser import (
    NIGHT,
    aio_config,
    chromium,
    machine,
    provisionador_state,
    stored_ports,
    suite_name,
)
from server import look, machine_before
from uninstall_page import link

from command import enter, open_page, reboot, until_back

TAKEN = {8080, 8081, 8443, 3478}

ports, before = stored_ports(), machine_before()
if set(ports) != {"page", "aio", "calls"} or TAKEN & set(ports.values()):
    sys.exit(f"the suite's ports are {ports}, with {sorted(TAKEN)} another program's")
if (page := provisionador_state()["server"]["port"]) != ports["page"]:
    sys.exit(f"the wizard was on {page}, not on {ports['page']}")


def opens_aio_s_page():
    with chromium() as browser:
        enter(
            browser.new_page(locale="es-CL"),
            open_page()[suite_name()],
            aio_config()["password"],
        )


if (program := look()["other program"]) != before["other program"]:
    sys.exit(f"the other program is not as it was: {program}")
machine(NIGHT)
until_back()
opens_aio_s_page()
address, _ = link()
if (uninstall := urlsplit(address).port) != ports["page"]:
    sys.exit(f"the uninstall's page is on {uninstall}, not on {ports['page']}")
reboot()
until_back()
opens_aio_s_page()
if (now := stored_ports()) != ports:
    sys.exit(f"the ports were {ports} and are {now}")
# The reboot started the other program anew, which the checks of the uninstall after this one compare with.
before["other program"] = look()["other program"]
Path(os.environ["MACHINE_BEFORE"]).write_text(json.dumps(before), encoding="utf-8")
print(f"with {sorted(TAKEN)} taken the suite keeps {ports}, a night and a reboot later")
