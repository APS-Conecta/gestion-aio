#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Suite manifest's apps in the installed suite: every default app is enabled, and so is each optional app the
operator ticked on «Revisar», while no other optional app is installed. Each own and fork app runs the version of the
App release whose tag the lock file records. «Recursos Humanos», when ticked, opens for a staff member on «Mis días»
(its screenshot goes to the evidence)."""

import json
import os
import sys
from pathlib import Path

sys.path[:0] = [
    str(Path(__file__).resolve().parents[1]),
    str(Path(__file__).resolve().parents[2] / "provisionador"),
]
import teams
from browser import (
    HR_APP,
    chromium,
    log_in,
    occ,
    person,
    provisionador_file,
    provisionador_state,
    suite_name,
)
from playwright.sync_api import Error
from steps.apps import LOCK, MANIFEST, OPTIONAL

MY_DAYS = f'#{HR_APP} h2:text-is("Mis días")'  # the page every staff member starts on, once the app loaded
USER = "apps-prueba"

listed = json.loads(occ("app:list --output=json"))
ticked = set(provisionador_state().get("optional", []))
lock = json.loads(provisionador_file(LOCK))
wrong = []
for app in MANIFEST:
    wanted = app["id"] not in OPTIONAL or app["id"] in ticked
    version, tag = listed["enabled"].get(app["id"]), lock.get(app["id"])
    print(
        f"{app['id']} ({app['source']}{', optional' if app['id'] in OPTIONAL else ''}): "
        f"{'enabled ' + version if version else 'not enabled'}{', lock ' + tag if tag else ''}"
    )
    if wanted and not version:
        wrong.append(f"{app['id']} is not enabled")
    if not wanted and (
        app["id"] in listed["enabled"] or app["id"] in listed["disabled"]
    ):
        wrong.append(f"{app['id']} was not ticked on «Revisar» but is installed")
    if wanted and app["source"] != "store" and version and tag != f"v{version}":
        wrong.append(
            f"{app['id']} runs {version}, not the App release the lock file records ({tag})"
        )
if HR_APP in ticked:
    password = person(
        USER, "Prueba Aplicaciones Opcionales", teams.STAFF
    )  # staff, as the people step makes them
    suite = f"https://{suite_name()}"
    with chromium() as browser:
        page = browser.new_page(locale="es-CL")
        try:
            log_in(page, suite, USER, password)
            page.goto(f"{suite}/apps/{HR_APP}/")
            page.wait_for_selector(MY_DAYS, timeout=60_000)
            print(f"{HR_APP} opens on «Mis días» for {USER}")
        except Error as failure:
            wrong.append(
                f"{HR_APP} does not open on «Mis días» for {USER}: {failure.message.splitlines()[0]}"
            )
        page.screenshot(path=Path(os.environ["EVIDENCE"]) / f"{HR_APP}.png")
if wrong:
    sys.exit("\n".join(wrong))
print(
    "every default app and each ticked optional app is enabled, own and fork apps at their locked tags"
)
