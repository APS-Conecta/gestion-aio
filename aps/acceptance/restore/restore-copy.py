#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The restore run's second server (run.sh restore), once open-copies left the first server's copies in the folder the
wizard offers, on the system disk. The operator picks the copy's date and the disk for the staff's files. Nothing starts
until they accept what is lost, nor onto the disk that holds the copies. The restore onto the second disk is cut
half-way, its Provisionador killed; the wizard says so and restores the same copy again on the same disk, and goes on to
«Dirección», where the centre of the copy has its address, with nothing chosen on «Centro».

The copies stay as they were, AIO keeps the staff's files on the second disk and holds neither a backup destination nor
a nightly time, and the key is in no journal nor file of the wizard's. AIO's page is never opened."""

import os
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
import copies
import notes
from browser import (
    SHOT_VIEWPORT,
    aio_config,
    chromium,
    files_folder,
    machine,
    verified,
)
from playwright.sync_api import expect
from steps.backups import BACKUP_FOLDER
from steps.storage import FOLDER
from suite import AIO_BACKUP_TIME, MASTERCONTAINER, MOUNTS
from wizard import fresh_link, kill_during, look_for_copies

MINUTE = 60_000  # as Playwright counts
KEY = os.environ["RESTORE_ENCRYPTION"]
kept = notes.read()
evidence = Path(os.environ["EVIDENCE"])
data_id = machine(
    f"sudo blkid --match-tag UUID --output value $(sudo blkid --label {os.environ['DATA_LABEL']})"
).strip()
system_id = machine("findmnt --noheadings --output UUID /").strip()


def as_they_are():
    """Each file of the copies, with its size and times."""
    return machine(f"sudo find {BACKUP_FOLDER} -printf '%p %y %s %T@ %C@\\n' | sort")


def pick(page):
    """The copies looked for and the first server's one picked."""
    look_for_copies(page, BACKUP_FOLDER, KEY)
    expect(page.locator("#copies-status")).to_have_text(
        "Se encontró 1 copia.", timeout=20 * MINUTE
    )
    page.check("#copies-list input")


def refused(page, reason):
    page.click("#restore-start")
    expect(page.locator("#restore-status")).to_have_text(reason)
    print(f"the restore does not start: {reason}")


before = as_they_are()
link, printed = fresh_link()
url = urlsplit(link)
with chromium(pinned=[verified(url.hostname, url.port, printed)]) as browser:
    page = browser.new_page(viewport=SHOT_VIEWPORT)
    page.goto(link)
    page.click("#restore")
    pick(page)
    page.check(f'#restore-files input[value="{system_id}"]')
    refused(page, copies.CONFIRM_LOST)
    page.check("#restore-lost")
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
folder = f"{MOUNTS}/{data_id}/{FOLDER}"
if files_folder() != folder:
    sys.exit(f"AIO keeps the staff's files in {files_folder()}, not in {folder}")
machine(f"sudo test -d '{folder}/{kept['user']}/files'")
config = aio_config()
if config.get("borg_backup_host_location") or config.get("borg_remote_repo"):
    sys.exit("AIO holds a backup destination before «Instalar»")
machine(f"sudo docker exec {MASTERCONTAINER} test ! -e {AIO_BACKUP_TIME}")
if KEY in machine("sudo journalctl --no-pager --output cat"):
    sys.exit("the copies' key is in the journal")
if holding := machine(
    "sudo grep -rslF -f - /var/lib/aps-conecta || true", stdin=KEY
).strip():
    sys.exit(f"the copies' key is in {holding}")
print(
    f"the copies are as they were, the files are in {folder}, and AIO has nowhere to back up to and no time for it"
)
