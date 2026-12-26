#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The backup in «Administración de la suite», as an administrator sees and changes it in the browser: the destination,
the last backup's time and its result are AIO's. Another computer that does not answer over SSH is refused with the
reason and AIO keeps the destination; the runner is tested, saved, and takes AIO's next backup. The place then sends the
backups back to the disk 94-disk left them on, for 95-reboot. Each change is once in the
history and once in Nextcloud's audit log, and the copies in every earlier destination are the same files as before."""

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
from browser import (
    NEXTCLOUD,
    NIGHT,
    aio_config,
    aio_file,
    backup_archives,
    chromium,
    faults,
    machine,
    occ,
    server_setting,
    signed_in,
    suite_name,
)
from playwright.sync_api import expect
from steps.backups import BACKUP_FOLDER, COPIES
from suite import MOUNTS
from wizard import SSH

from command import copies, until_back

evidence = Path(os.environ["EVIDENCE"])
suite = f"https://{suite_name()}"
CHANGED = "Cambió el destino de las copias de seguridad a {}. Las copias anteriores siguen en {}."
CLOSED = 2222  # a port of the runner where nothing listens
TESTED = 300_000  # ms a test of a destination may take
REMOTE = f"ssh://{SSH['user']}@{SSH['host']}:22{SSH['folder']}"


def destination():
    config = aio_config()
    return config.get("borg_backup_host_location") or config.get("borg_remote_repo")


def kept():
    """Every file of the copies on the machine, in the backup folder and on its disks, with its checksum."""
    return "".join(copies(folder) for folder in OLD)


def on_the_runner():
    """The same of the copies on the runner."""
    folder = SSH["folder"]
    return subprocess.run(
        ["sudo", "sh", "-c", f"find {folder} -type f -exec sha256sum {{}} + | sort"],
        capture_output=True,
        check=True,
        text=True,
    ).stdout


def place(browser):
    """The place, opened by the administrator: its page, the backup's part of it, and what the page reports."""
    password = aio_config()["secrets"]["NEXTCLOUD_PASSWORD"]
    page = signed_in(browser, suite, "admin", password)
    found = faults(page)
    page.goto(f"{suite}/settings/admin/aps_suite")
    return page, page.locator("#aps-suite .backup"), found


def shown(section):
    """The page shows AIO's destination, and AIO's last backup in the centre's time, with no failure."""
    last = backup_archives()[-1]
    made = next(
        line.split(",")[1]
        for line in aio_file("backup_archives.list").splitlines()
        if line.startswith(f"{last},")
    )
    there = (
        datetime.strptime(made, "%Y-%m-%d %H:%M:%S")
        .replace(tzinfo=timezone.utc)
        .astimezone(ZoneInfo(server_setting("default_timezone")))
    )
    expect(section).to_contain_text(destination())
    expect(section).to_contain_text(
        re.compile(
            rf"Última copia\s*{there.day} de \w+ de {there.year}, {there:%-H:%M}"
        )
    )
    expect(section).not_to_contain_text("falló")
    print(f"the place shows {destination()} and the last backup, {last}")


def try_computer(section, port):
    """The runner as another computer, on that port, tested and, when it answers, saved."""
    section.get_by_text("Otro computador (SSH)").click()
    for label, value in (
        ("Nombre o dirección", SSH["host"]),
        ("Puerto", port),
        ("Usuario", SSH["user"]),
        ("Carpeta", SSH["folder"]),
    ):
        section.get_by_label(label, exact=True).fill(str(value))
    section.get_by_role("button", name="Probar y guardar").click()


def saved(page, section, to, left):
    """The page says the change and AIO holds it."""
    expect(section).to_contain_text(f"Las anteriores siguen en {left}.", timeout=TESTED)
    page.get_by_role("listitem").filter(has_text=CHANGED.format(to, left)).wait_for()
    if destination() != to:
        sys.exit(f"AIO keeps the backups in {destination()}, not in {to}")
    print(f"the place sent the backups from {left} to {to}")


disk = destination()
OLD = [BACKUP_FOLDER] + [
    folder.removesuffix("/borg")
    for folder in machine(f"sudo sh -c 'ls -d {MOUNTS}/*/{COPIES}/borg'").splitlines()
]
if not disk.startswith(f"{MOUNTS}/") or disk in OLD:
    sys.exit(f"the backups go to {disk}, not to the empty disk 94-disk left them on")
old = kept()
with chromium() as browser:
    page, section, found = place(browser)
    shown(section)
    if found:
        sys.exit(f"the page reports {found}")
    section.get_by_role("button", name="Cambiar el destino").click()
    try_computer(section, CLOSED)
    section.get_by_text("no responde por SSH").wait_for(timeout=TESTED)
    page.screenshot(path=evidence / "refused.png")
    if destination() != disk:
        sys.exit(f"a refused computer moved the backups to {destination()}")
    try_computer(section, 22)
    saved(page, section, REMOTE, disk)
    page.set_viewport_size({"width": 390, "height": 844})
    page.screenshot(path=evidence / "saved-390.png")
    if page.evaluate("document.documentElement.scrollWidth") > 390:
        sys.exit("the page is wider than a phone's screen")
    page.close()
    before = backup_archives()[-1]
    machine(NIGHT)
    until_back()
    remote = on_the_runner()
    if not remote or backup_archives()[-1] == before:
        sys.exit(f"AIO's backup did not land in {REMOTE}")
    page, section, found = place(browser)
    shown(section)
    section.get_by_role("button", name="Cambiar el destino").click()
    section.locator("fieldset").get_by_text(disk).click()
    section.get_by_role("button", name="Probar y guardar").click()
    saved(page, section, disk, REMOTE)
    page.screenshot(path=evidence / "back.png")
    if found:
        sys.exit(f"the page reports {found}")
    audit = occ("config:system:get logfile_audit").strip()
    said = [
        json.loads(row)["message"]
        for row in machine(f"{NEXTCLOUD} cat {audit}").splitlines()
    ]
    for line in (CHANGED.format(REMOTE, disk), CHANGED.format(disk, REMOTE)):
        lines = page.get_by_role("listitem").filter(has_text=line).count()
        if (lines, said.count(line)) != (1, 1):
            sys.exit(f"«{line}» is not once in the history and the audit log")
if (kept(), on_the_runner()) != (old, remote):
    sys.exit(f"the copies in {OLD} or in {REMOTE} are not the same files as before")
print(f"the backups go to {destination()}, and the old copies stay where they were")
