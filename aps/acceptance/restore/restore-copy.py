#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The restore run's last server (run.sh restore), once open-copies left the first server's copies in the folder the
wizard offers, on the system disk. The operator picks the copy's date and the disk for the staff's files. Nothing starts
until they accept what is lost and say the old server is off, nor onto the disk that holds the copies. The restore onto the second disk is cut
half-way, its Provisionador killed; the wizard says so, asks for that disk while it is not connected, restores the same
copy again on it and goes on to «Dirección», where the centre of the copy has its address, with nothing chosen on
«Centro».

The copies stay as they were, AIO keeps the staff's files on the second disk and holds neither a backup destination nor
a nightly time, and the key is in no journal nor file of the wizard's. AIO's page is never opened."""

import atexit
import os
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
import copies
import notes
from browser import machine
from playwright.sync_api import expect
from steps.backups import BACKUP_FOLDER
from wizard import (
    at_fresh_link,
    data_disk,
    kill_during,
    look_for_copies,
    restored_files,
)

from provisionador import OLD_SERVER

MINUTE = 60_000  # as Playwright counts
KEY = os.environ["RESTORE_ENCRYPTION"]
kept = notes.read()
evidence = Path(os.environ["EVIDENCE"])
data_id = data_disk()
system_id = machine("findmnt --noheadings --output UUID /").strip()


def as_they_are():
    """Each file of the copies, with its size and times."""
    return machine(f"sudo find {BACKUP_FOLDER} -printf '%p %y %s %T@ %C@\\n' | sort")


def pick(page):
    """The copies looked for and the first server's newest one picked."""
    look_for_copies(page, BACKUP_FOLDER, KEY)
    expect(page.locator("#copies-status")).to_have_text(
        notes.found(kept), timeout=20 * MINUTE
    )
    page.locator("#copies-list input").first.check()


def refused(page, reason):
    page.click("#restore-start")
    expect(page.locator("#restore-status")).to_have_text(reason)
    print(f"the restore does not start: {reason}")


# the evidence of a failure: the folder as the check leaves it, or as it found it when run.sh's time limit ends it
listing = evidence / "copias.txt"
before = as_they_are()
listing.write_text(before)
atexit.register(lambda: listing.write_text(as_they_are()))
with at_fresh_link() as page:
    page.click("#restore")
    pick(page)
    page.check(f'#restore-files input[value="{system_id}"]')
    refused(page, copies.CONFIRM_LOST)
    page.check("#restore-lost")
    refused(page, OLD_SERVER)
    page.check("#old-server-off")
    refused(page, copies.SAME_DRIVE)
    page.check(f'#restore-files input[value="{data_id}"]')
    page.screenshot(
        path=evidence / "restaurar.png",
        full_page=True,
        mask=[page.locator("#copies-key")],
    )
    page.click("#restore-start")
    kill_during("restore")
    expect(page.locator("#copies-status")).to_have_text(copies.CUT, timeout=5 * MINUTE)
    page.screenshot(
        path=evidence / "cortada.png",
        full_page=True,
        mask=[page.locator("#copies-key")],
    )
    print("the restore whose Provisionador was killed says it was cut")

    listed = page.evaluate("fetch('/api/copies').then(answer => answer.json())")
    listed["files"] = [disk for disk in listed["files"] if disk["id"] != data_id]
    asked = []
    page.on(
        "request",
        lambda request: (
            asked.append(request.method)
            if request.url.endswith("/api/copies")
            else None
        ),
    )
    page.route(
        "**/api/copies",
        lambda route: (
            route.fulfill(json=listed)
            if route.request.method == "GET"
            else route.fallback()
        ),
    )
    page.click("#copies-disks-again")
    expect(page.locator("#copies-status")).to_have_text(
        f"{copies.CUT} {copies.KEPT_DISK_GONE}"
    )
    expect(page.locator("#restore-files input:checked")).to_have_count(0)
    page.unroute("**/api/copies")
    page.click("#copies-disks-again")
    expect(page.locator(f'#restore-files input[value="{data_id}"]')).to_be_checked()
    expect(page.locator("#copies-status")).to_have_text(copies.CUT)
    if asked != ["GET", "GET"]:
        sys.exit(f"two searches for disks asked for them {len(asked)} times")
    print("without the disk the cut restore began to write, the page asks for it")

    pick(page)
    expect(page.locator(f'#restore-files input[value="{data_id}"]')).to_be_checked()
    expect(page.locator("#restore-files input:enabled")).to_have_count(0)
    page.check("#restore-lost")
    page.click("#restore-start")
    expect(page.get_by_role("heading", name="Dirección")).to_be_visible(
        timeout=30 * MINUTE
    )
    expect(page.locator("#address-status")).to_have_text(
        re.compile("^Dirección asignada: "), timeout=5 * MINUTE
    )
    expect(page.locator("#address-status")).to_contain_text(f"https://{kept['name']}")
    page.screenshot(path=evidence / "direccion.png")
print(f"restored {kept['archive']}; «Dirección» has {kept['name']}")

if as_they_are() != before:
    sys.exit("the restore wrote in the copies' folder")
print("the copies are as they were")
restored_files(data_id, kept["user"], KEY)
