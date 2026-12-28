#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Administración de la suite», opened by an administrator from Nextcloud's administration settings: it shows the
installed version and a history with no line yet, and links the settings of each of our apps that is on, which open. The
pause turns AIO's automatic updates off with the daily backup on, and Nextcloud's start then updates none of the store's
apps; resuming turns them on, and its start updates them. Moving the ventana nocturna moves AIO's backup time, and the
time «IA» holds, to the same hour in UTC and keeps the pause as it is; it goes back to its first hour at the end. Every
change is in the history and in Nextcloud's audit log. The page fits a phone."""

import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from browser import (
    NEXTCLOUD,
    aio_config,
    aio_file,
    chromium,
    faults,
    machine,
    occ,
    server_setting,
    signed_in,
    suite_name,
)
from playwright.sync_api import Error, expect

evidence = Path(os.environ["EVIDENCE"])
suite = f"https://{suite_name()}"
SWITCH = "Pausar las actualizaciones automáticas"
# What each app's settings show an administrator: an ARIA role and its name, in the app's own Spanish.
SETTINGS = {
    "ia": ("heading", "Grupos editores"),
    "estadistica": ("heading", "Cifras REM cargadas"),
    "territorio": ("heading", "Comuna"),
    "recursos_humanos": ("heading", "Ajustes"),
    "totem": ("navigation", "Tótem"),
}
CONTAINER = "nextcloud-aio-nextcloud"
# What `occ app:update` prints for an app the store has nothing newer for, and for one it updated. Nextcloud's start also
# prints «.htaccess has been updated» and «Config value was not updated», which are about no app.
UPDATE_TRIED = re.compile(r".+ up-to-date or no updates could be found|\w+ updated")
WINDOW = "Hora de tu centro"
wrong = []


def start_nextcloud():
    """What Nextcloud's container prints as it starts once more, until it is healthy."""
    machine(f"sudo docker restart {CONTAINER}")
    since = machine(
        f"sudo docker inspect --format '{{{{.State.StartedAt}}}}' {CONTAINER}"
    ).strip()
    health = f"sudo docker inspect --format '{{{{.State.Health.Status}}}}' {CONTAINER}"
    deadline = time.monotonic() + 10 * 60
    while machine(health).strip() != "healthy":
        if time.monotonic() > deadline:
            sys.exit(f"{CONTAINER} is not healthy 10 minutes after its restart")
        time.sleep(5)
    return machine(f"sudo docker logs --since {since} {CONTAINER} 2>&1")


enabled = json.loads(occ("app:list --output=json"))["enabled"]
with chromium() as browser:
    page = signed_in(
        browser, suite, "admin", aio_config()["secrets"]["NEXTCLOUD_PASSWORD"]
    )
    found = faults(page)
    page.goto(f"{suite}/settings/admin/overview")
    page.get_by_role("link", name="Administración de la suite").click()
    release = os.environ["TAG"].removeprefix("v")
    page.get_by_text(f"Versión instalada: {release}", exact=True).wait_for()
    page.get_by_text("Todavía no hay actualizaciones ni cambios.").wait_for()
    switch = page.get_by_role("switch", name=SWITCH)
    expect(switch).not_to_be_checked()
    page.screenshot(path=evidence / "place.png")
    links = {
        link.inner_text().strip(): link.get_attribute("href")
        for link in page.locator("#aps-suite").get_by_role("link").all()
    }
    print(f"the page links {links}")
    if len(links) != len(SETTINGS.keys() & enabled.keys()):
        wrong.append(f"{sorted(SETTINGS.keys() & enabled.keys())} are on, not {links}")
    lines = page.get_by_role("listitem")
    for paused, line in (
        (True, "Pausó las actualizaciones automáticas."),
        (False, "Reanudó las actualizaciones automáticas."),
    ):
        page.get_by_text(SWITCH, exact=True).click()
        lines.filter(has_text=line).wait_for()
        expect(switch).to_be_checked(checked=paused)
        backup, updates = aio_file("daily_backup_time").split("\n")[:2]
        if not backup or (updates == "automaticUpdatesAreNotEnabled") != paused:
            wrong.append(f"{line} left AIO's backup at {backup!r} with {updates!r}")
        started = start_nextcloud()
        tried = [row for row in started.splitlines() if UPDATE_TRIED.fullmatch(row)]
        print(f"after «{line}» Nextcloud's start printed {tried}")
        if bool(tried) == paused:
            wrong.append(f"after «{line}» Nextcloud's start printed {tried}")
        page.reload()
        expect(switch).to_be_checked(checked=paused)
        page.set_viewport_size({"width": 390, "height": 844})
        page.screenshot(path=evidence / f"place-390-{'paused' if paused else 'on'}.png")
        if page.evaluate("document.documentElement.scrollWidth") > 390:
            wrong.append("the page is wider than a phone's screen")
        page.set_viewport_size({"width": 1280, "height": 900})
    offset = datetime.now(ZoneInfo(server_setting("default_timezone"))).utcoffset()
    first = aio_file("daily_backup_time").split("\n")
    hour = (datetime.strptime(first[0], "%H:%M") + offset).hour
    there = (hour + 12) % 24  # its night never begins while this check runs
    if abs((datetime.now(ZoneInfo("UTC")) + offset).hour - there) in (0, 1, 23):
        there = (hour + 9) % 24
    moves = []
    for start, end in ((hour, there), (there, hour)):
        page.get_by_role("combobox", name=WINDOW).focus()
        page.keyboard.type(f"{end:02}:00")
        page.get_by_role("option").filter(has_text=f"{end:02}:00–").wait_for()
        page.keyboard.press("Enter")
        moves.append(
            f"Movió la ventana nocturna de las {start:02}:00 a las {end:02}:00."
        )
        lines.filter(has_text=moves[-1]).wait_for()
        page.screenshot(path=evidence / f"place-window-{end:02}.png")
        utc = (datetime(2026, 1, 1, end) - offset).strftime("%H:%M")
        held = aio_file("daily_backup_time").split("\n")
        if held != [utc, *first[1:]]:
            wrong.append(f"the window at {end}:00 left AIO's backup file as {held}")
        if "ia" in enabled and occ("config:app:get ia backup_time").strip() != utc:
            wrong.append(f"«IA» does not hold {utc}, the time AIO holds")
    audit = occ("config:system:get logfile_audit").strip()
    said = [
        json.loads(row)["message"]
        for row in machine(f"{NEXTCLOUD} cat {audit}").splitlines()
    ]
    for entry in (
        "Pausó las actualizaciones automáticas.",
        "Reanudó las actualizaciones automáticas.",
        *moves,
    ):
        if (lines.filter(has_text=entry).count(), said.count(entry)) != (1, 1):
            wrong.append(f"«{entry}» is not once in the history and the audit log")
    if found:
        wrong.append(f"the page reports {found}")
    for app in SETTINGS.keys() & enabled.keys():
        href = next((url for url in links.values() if f"/{app}" in url), None)
        role, name = SETTINGS[app]
        try:
            page.goto(f"{suite}{href}")
            if app == "ia":
                # since v0.4.0 its page is only the way to its own «Configuración»
                page.get_by_role("link", name="Ir a «Configuración»").click()
            page.get_by_role(role, name=name, exact=True).first.wait_for(timeout=60_000)
        except Error as failure:
            wrong.append(f"{app}'s link, {href}, does not open its settings: {failure}")
        else:
            print(f"{app}'s link opens its settings")
if wrong:
    sys.exit("\n".join(wrong))
print(
    "the place shows the version, pauses and resumes, moves the ventana nocturna and opens each app's settings"
)
