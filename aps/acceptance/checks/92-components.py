#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""An administrator turns Talk off in «Administración de la suite»: the choice is saved and Talk still runs; after AIO's
night, one that updates nothing as with the updates paused, its container does not run, its app is off and the page says
so. Turned on there, Talk waits for the next night, which starts every container that ran before, and the conversation
staff wrote before is there with its message."""

import json
import os
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from browser import (
    NIGHT,
    aio_config,
    as_person,
    chromium,
    machine,
    occ,
    signed_in,
    suite_name,
)
from playwright.sync_api import expect

TALK, CONTAINER = "spreed", "nextcloud-aio-talk"
MESSAGE = "El turno de la tarde empieza a las 14:00."
evidence = Path(os.environ["EVIDENCE"])
suite = f"https://{suite_name()}"
password = aio_config()["secrets"]["NEXTCLOUD_PASSWORD"]
wrong = []


def talk(method, path, **body):
    """What Talk's own API answers the administrator."""
    status, answer = as_person(
        "admin",
        password,
        method,
        f"{suite}/ocs/v2.php/apps/{TALK}/api/{path}",
        urllib.parse.urlencode(body).encode() if body else None,
        {"Accept": "application/json"},
    )
    if status not in (200, 201):
        sys.exit(f"Talk answers {status} at {path}")
    return json.loads(answer)["ocs"]["data"]


def running():
    return set(machine("sudo docker ps --format '{{.Names}}'").split())


def app_on():
    return TALK in json.loads(occ("app:list --output=json"))["enabled"]


def turn(browser, on, shot):
    """Turns Talk on or off on the page, which says it waits for the night, and by then it is saved in AIO."""
    page = signed_in(browser, suite, "admin", password)
    page.goto(f"{suite}/settings/admin/aps_suite")
    switch = page.get_by_role("switch", name="Talk")
    expect(switch).to_be_checked(checked=not on)
    said = "Se enciende" if on else "Se apaga"
    waits = page.get_by_text(f"{said} en la próxima ventana nocturna")
    if waits.count():
        wrong.append(f"before the change the page says «{said}»")
    page.locator("#aps-suite").get_by_text("Talk", exact=True).click()
    waits.wait_for()
    expect(switch).to_be_checked(checked=on)
    page.screenshot(path=evidence / f"{shot}.png", full_page=True)
    did = "Encendió" if on else "Apagó"
    page.get_by_role("listitem").filter(
        has_text=f"{did} Talk a partir de la próxima ventana nocturna."
    ).wait_for()
    if (chosen := aio_config()["aps_chosen_components"]) != {"talk": on}:
        wrong.append(f"AIO keeps {chosen} for the night")
    page.close()


before = running()
if CONTAINER not in before:
    sys.exit(f"{CONTAINER} does not run")
room = talk("POST", "v4/room", roomType=2, roomName="Turno de la tarde")["token"]
talk("POST", f"v1/chat/{room}", message=MESSAGE)
with chromium() as browser:
    turn(browser, False, "components-off")
    if CONTAINER not in running() or not app_on():
        wrong.append("Talk stopped before the night")
    print(machine(NIGHT))
    if gone := before - running():
        print(f"after the night these do not run: {sorted(gone)}")
    if not {CONTAINER} <= gone <= {CONTAINER, f"{CONTAINER}-recording"}:
        wrong.append(f"with Talk off, the night left out {sorted(gone)}")
    if app_on():
        wrong.append("with Talk off, its app is on")
    turn(browser, True, "components-on")
    if CONTAINER in running():
        wrong.append("Talk started before the night")
    print(machine(NIGHT))
if missing := before - running():
    wrong.append(f"with Talk on, the night left out {sorted(missing)}")
elif MESSAGE not in [
    m["message"] for m in talk("GET", f"v1/chat/{room}?lookIntoFuture=0")
]:
    wrong.append("the conversation did not come back with its message")
if wrong:
    sys.exit("\n".join(wrong))
print("Talk went off and came back by night, with its conversation")
