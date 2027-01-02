#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The suite's apps in the installed suite: every default app is enabled, and so is each optional app the
operator ticked on «Revisar», and «IA» when the operator chose it, which its step installs,
while no other optional app is enabled (own and fork) or installed (store), nor AIO's Deck, Notes and Tasks (gestion-aio#296). Each own and fork app runs the version of the
App release whose tag aps/pins.json pins. For a staff member, each app with a screen, an optional one when ticked,
opens from its link in the app menu on its main page, which shows the app loaded, and the custom menu opens on
«Inicio» once IntraVox loaded it. Territorio finds a street for them through the place search. «IA», whose link a plain staff member does not have, opens so for a jefatura. With «Recursos Humanos» ticked, one change an HR officer makes through the app's OCS
API v1 shows in the Record sheet in Unidades/Recursos Humanos within 90 s, which the image's background-job worker
for the app's rewrite job takes, not the cron of every 5 minutes. With «Estadística» ticked, its settings answer
SOME's jefatura and the Director/a, and not the staff member. With «Tótem» ticked, it holds its starting set: a unidad
with its «Ventanilla 1» for each sector declared on «Equipos», «Pantalla 1» and «Tótem 1»."""

import json
import os
import secrets
import sys
import time
from pathlib import Path
from urllib.parse import quote

sys.path[:0] = [
    str(Path(__file__).resolve().parents[1]),
    str(Path(__file__).resolve().parents[2] / "provisionador"),
]
import apps
import teams
from apps import OPTIONAL
from browser import (
    as_person,
    chromium,
    custom_menu,
    first_password,
    occ,
    person,
    provisionador_file,
    provisionador_state,
    signed_in,
    suite_name,
)
from playwright.sync_api import Error
from steps.backups import BACKUP_TIME
from steps.passwords import FILE
from steps.people import ADMINS

# Each app with a screen, by its id: what its main page shows once the app loaded for a staff member, an ARIA role and
# its name, in the app's own Spanish.
SCREENS = {
    # not its heading, «Inicio», which IntraVox shows also when the page did not load
    "intravox": ("link", "Ver todos los avisos"),
    "epidemiologia": ("navigation", "Epidemiología"),
    "territorio": ("combobox", "Buscar lugares y calles"),
    "farmacia": ("group", "Vista"),
    "estadistica": ("navigation", "Estadística"),
    "totem": ("navigation", "Tótem"),
    "recursos_humanos": ("heading", "Mis días"),
    "ia": ("navigation", "IA"),
}
NAVIGATION = "/ocs/v2.php/core/navigation/apps?format=json"  # the app menu's links, as Nextcloud gives a person them
USER = "apps-prueba"
JEFATURA = "apps-jefatura"  # who opens «IA»
ADMIN = "apps-admin"

listed = json.loads(occ("app:list --output=json"))
state = provisionador_state()
ticked = set(state.get("optional", []))
ai_on = bool(state.get("ai"))


def wanted(app):
    """Whether the install has the app: a default one, an optional one the operator ticked, or «IA», on its choice."""
    if app is apps.IA:
        return ai_on
    return app["id"] not in OPTIONAL or app["id"] in ticked


def loaded(page, role, name):
    """Wait until the page shows an app loaded: its element with that ARIA role and name, then no request in flight."""
    page.get_by_role(role, name=name, exact=True).first.wait_for(timeout=60_000)
    page.wait_for_load_state("networkidle")


wrong = []
for app in apps.PINNED:
    version, tag = listed["enabled"].get(app["id"]), app.get("tag")
    print(
        f"{app['id']} ({app['source']}{', optional' if app['id'] in OPTIONAL else ''}): "
        f"{'enabled ' + version if version else 'not enabled'}{', pin ' + tag if tag else ''}"
    )
    if wanted(app) and not version:
        wrong.append(f"{app['id']} is not enabled")
    # The image puts every pinned app's folder in custom_apps, which app:list lists as disabled until enabled.
    if not wanted(app) and (
        app["id"] in listed["enabled"]
        or (app["source"] == "store" and app["id"] in listed["disabled"])
    ):
        wrong.append(f"{app['id']} was not ticked on «Revisar» but is installed")
    if wanted(app) and app["source"] != "store" and version and tag != f"v{version}":
        wrong.append(
            f"{app['id']} runs {version}, not the App release aps/pins.json pins ({tag})"
        )
# «Administración de la suite» ships in our Nextcloud image, enabled, running the release's version; only an
# administrator reads it.
suite_app = "aps_suite"
release = os.environ["TAG"].removeprefix("v")
if listed["enabled"].get(suite_app) != release:
    wrong.append(
        f"{suite_app} runs {listed['enabled'].get(suite_app)}, not the release {release}"
    )
admin_password = person(ADMIN, f"Administradora {secrets.token_hex(4)}", ADMINS)
status, body = as_person(
    ADMIN,
    admin_password,
    "GET",
    f"https://{suite_name()}/ocs/v2.php/apps/{suite_app}/api/v1/version?format=json",
)
answered = json.loads(body)["ocs"]["data"]["version"] if status == 200 else None
if answered != release:
    wrong.append(
        f"{suite_app} answered {ADMIN}, an administrator, {status} with version {answered}, not 200 with {release}"
    )
# It reads AIO's own settings through AIO's token: the nightly backup the install set, with its automatic updates.
status, body = as_person(
    ADMIN,
    admin_password,
    "GET",
    f"https://{suite_name()}/ocs/v2.php/apps/{suite_app}/api/v1/aio-settings?format=json",
)
read = json.loads(body)["ocs"]["data"] if status == 200 else status
nightly = {
    "daily_backup_time": BACKUP_TIME,
    "automatic_updates": True,
    "daily_backup": True,
}
if read != nightly:
    wrong.append(f"{suite_app} read AIO's settings as {read}, not {nightly}")
wrong += [
    f"{app} is installed, though the suite leaves it out of AIO's startup apps"
    for app in ("deck", "notes", "tasks")
    if app in listed["enabled"] or app in listed["disabled"]
]


def record_sheet(user, password):
    """The Record sheet's bytes in `user`'s files, or None while the folder has none."""
    path = quote("Unidades/Recursos Humanos/Planilla de respaldo.xlsx")
    status, body = as_person(
        user, password, "GET", f"{suite}/remote.php/dav/files/{user}/{path}"
    )
    return body if status == 200 else None


suite = f"https://{suite_name()}"
if "recursos_humanos" in ticked:
    officer = person("apps-rrhh", "Oficial Recursos Humanos", "role-recursos-humanos")
    joiner = f"apps-ficha-{secrets.token_hex(4)}"
    person(joiner, "Ingreso Recursos Humanos", teams.STAFF)
    before = record_sheet("apps-rrhh", officer)
    status, _ = as_person(
        "apps-rrhh",
        officer,
        "POST",
        f"{suite}/ocs/v2.php/apps/recursos_humanos/api/v1/people/{joiner}/start-date?format=json",
        json.dumps({"startDate": "2019-03-04", "reason": "Acceptance check"}).encode(),
        {"Content-Type": "application/json"},
    )
    if status != 200 and status != 201:
        wrong.append(f"apps-rrhh correcting a start date was answered {status}")
    deadline = time.monotonic() + 90
    while record_sheet("apps-rrhh", officer) in (before, None):
        if time.monotonic() > deadline:
            wrong.append("the Record sheet did not change within 90 s of a change")
            break
        time.sleep(5)
    else:
        print("the Record sheet shows a change within 90 s")


def links_of(user, password):
    """The app menu's links for that person, by app."""
    status, body = as_person(user, password, "GET", f"{suite}{NAVIGATION}")
    print(f"the app menu answered {status} to {user}")
    return (
        {entry["id"]: entry["href"] for entry in json.loads(body)["ocs"]["data"]}
        if status == 200
        else {}
    )


def opens(page, user, links, app):
    """The app opens for that person from its link in the app menu."""
    role, name = SCREENS[app]
    try:
        page.goto(f"{suite}{links[app]}")
        loaded(page, role, name)
    except KeyError:
        wrong.append(f"{app} has no link in the app menu for {user}")
    except Error as failure:
        wrong.append(
            f"{app} does not show its {role} «{name}» for {user}: {failure.message.splitlines()[0]}"
        )
    else:
        print(
            f"{app} opens from the app menu on its main page for {user}, showing its {role} «{name}»"
        )


# staff, as the people step makes them
password = person(USER, "Prueba Aplicaciones", teams.STAFF)
links = links_of(USER, password)
refused, _ = as_person(
    USER,
    password,
    "GET",
    f"{suite}/ocs/v2.php/apps/aps_suite/api/v1/version?format=json",
)
if refused != 403:
    wrong.append(f"{suite_app} answered {USER}, a staff member, {refused}, not 403")
with chromium() as browser:
    page = signed_in(browser, suite, USER, password)
    for app in apps.PINNED:
        if app["id"] in SCREENS and app is not apps.IA and wanted(app):
            opens(page, USER, links, app["id"])
    page.goto(suite)  # «Inicio», where every login lands
    try:
        loaded(page, *SCREENS["intravox"])
        # The link showing «Archivos»: its icon's alt repeats that label, so its accessible name is «Archivos Archivos».
        custom_menu(page).get_by_role("link").filter(
            has=page.get_by_text("Archivos", exact=True)
        ).wait_for(timeout=60_000)
    except Error as failure:
        wrong.append(
            f"the custom menu does not open on a loaded «Inicio» for {USER}: {failure.message.splitlines()[0]}"
        )
    else:
        print(f"the custom menu opens on «Inicio» for {USER}")
    if ai_on:
        its = person(JEFATURA, "Prueba Jefatura", teams.STAFF, "role-jefe-unidad", teams.JEFATURAS)  # fmt: skip
        page = signed_in(browser, suite, JEFATURA, its)
        opens(page, JEFATURA, links_of(JEFATURA, its), "ia")
# What Territorio asks while a person types, in Valdivia. 31-place-search waited for the data. Never its /osm-search, which
# goes to OpenStreetMap's public service.
status, body = as_person(
    USER,
    password,
    "POST",
    f"{suite}/index.php/apps/territorio/place-search",
    json.dumps(
        {
            "text": "general lagos",
            "south": -39.9,
            "west": -73.3,
            "north": -39.75,
            "east": -73.15,
        }
    ).encode(),
    {"Content-Type": "application/json"},
)
names = [row["name"] for row in json.loads(body)["rows"]] if status == 200 else []
print(f"Territorio's place search answered {status} to {USER} with {names}")
if not any("general lagos" in name.lower() for name in names):
    wrong.append(
        f"Territorio finds no «general lagos» for {USER}: {status} with {names}"
    )
# Every jefatura configures Estadística without being a Nextcloud admin: the suite delegated its settings to them.
if "estadistica" in ticked:
    some, director = (
        first_password(provisionador_file(FILE), user)  # never printed
        for user in ("jefe.some", "director")
    )
    for user, secret, expected in (
        ("jefe.some", some, 200),
        ("director", director, 200),
        (USER, password, 403),
    ):
        status, _ = as_person(
            user, secret, "GET", f"{suite}/index.php/apps/estadistica/admin/ingests"
        )
        print(f"Estadística's settings answered {status} to {user}")
        if status != expected:
            wrong.append(
                f"Estadística's settings answered {status} to {user}, not {expected}"
            )
# Tótem starts with a unidad for each sector of «Equipos», with its «Ventanilla 1», and with a screen and a kiosk.
if "totem" in ticked:
    held = {}
    for kind in ("servicios", "boxes", "pantallas", "totems"):
        status, body = as_person(
            USER, password, "GET", f"{suite}/index.php/apps/totem/{kind}"
        )
        held[kind] = json.loads(body) if status == 200 else []
    unidades = {unidad["id"]: unidad["name"] for unidad in held["servicios"]}
    found = {
        "unidades": sorted(unidades.values()),
        "ventanillas": sorted(
            (box["name"], *(unidades.get(its, "?") for its in box["servicioIds"]))
            for box in held["boxes"]
        ),
        "pantallas": [pantalla["name"] for pantalla in held["pantallas"]],
        "tótems": [totem["name"] for totem in held["totems"]],
    }
    sectors = sorted(t["name"] for t in state["teams"] if t["kind"] == "sector")
    expected = {
        "unidades": sectors,
        "ventanillas": [("Ventanilla 1", sector) for sector in sectors],
        "pantallas": ["Pantalla 1"],
        "tótems": ["Tótem 1"],
    }
    print(f"Tótem starts with {found}")
    if found != expected:
        wrong.append(f"Tótem starts with {found}, not {expected}")
if wrong:
    sys.exit("\n".join(wrong))
print(
    "every default app and each ticked optional app is enabled, own and fork apps at their locked tags, and each one "
    "with a screen opens for staff, or for a jefatura when it is «IA»"
)
