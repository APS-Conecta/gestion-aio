#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The restore run's last server (run.sh restore), right after the one command: the wizard's first question, answered
«Restaurar una copia» with what the first server's Recovery sheet says. The first server's copies are on a connected
disk nobody mounted, and beside them a folder each with copies in use, with none and with another program's files. With
the right disk and key the page lists the first server's copies, the newest first, with its size and establishment; with
a wrong key and in each of those folders it says which of them it is.

The disk and the folders stay as they were, a look that ends, that is refused or whose Provisionador is killed leaves
nothing mounted or running, AIO is new again, and the key is in no address, process list, log, journal or file. The
copies then wait in the backup folder, as an operator who brought them would leave them, for restore-copy."""

import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
import copies
import notes
from browser import SHOT_VIEWPORT, chromium, faults, machine, verified
from playwright.sync_api import expect
from steps.backups import BACKUP_FOLDER, COPIES
from suite import AIO_DATA, BORGBACKUP, READER, VIEW
from wizard import SSH, copies_look, fresh_link, kill_during, look_for_copies

FOLDERS = "/srv/copias-de-prueba"
IN_USE, EMPTY, OTHER = (f"{FOLDERS}/{name}" for name in ("en-uso", "vacia", "otras"))
KEY = os.environ["RESTORE_ENCRYPTION"]
kept = notes.read()
evidence = Path(os.environ["EVIDENCE"])

data = machine(f"sudo blkid --label {os.environ['DATA_LABEL']}").strip()
data_id = machine(f"sudo blkid --match-tag UUID --output value {data}").strip()


def on_the_disk(command):
    """The command run on the machine with the second disk mounted at /mnt, unmounted again."""
    machine(
        f"sudo sh -c 'mount {data} /mnt && {{ {command}; }}; rc=$?; umount /mnt; exit $rc'"
    )


def as_they_are():
    """What tells whether anyone wrote on the disk, its superblock, or in the folders, each file's size and time."""
    return machine(
        f"sudo dumpe2fs -h {data} 2> /dev/null && sudo find {FOLDERS} -printf '%p %y %s %T@ %C@\\n' | sort"
    )


def left_behind():
    """What a look at copies left on the machine: a folder, a mount, a container, or a file of AIO's."""
    seen = machine(
        f"sudo ls {VIEW.parent}; cat /proc/mounts; sudo docker ps --all --format '{{{{.Names}}}}'; "
        f"sudo docker exec nextcloud-aio-mastercontainer ls {AIO_DATA}"
    )
    return [
        name
        for name in (
            VIEW.name,
            READER,
            BORGBACKUP,
            "configuration.json",
            "backupsecret",
            "backup_archives.list",
        )
        if name in seen
    ]


def nothing_left(after):
    if left := left_behind():
        sys.exit(f"after {after}, the server still has {left}")


def refused(page, place, reason, key=KEY):
    said = copies_look(page, place, key)
    if said != reason or page.locator("#copies-found").is_visible():
        sys.exit(f"{place}: the page says «{said}», not «{reason}»")
    nothing_left(f"the refusal of {place}")
    print(f"{place}: {said}")


# The first server's repository, the backup's folder on the runner itself, brought to a folder and to the disk as its
# Backup disk would hold it; then the folder's copies are in use.
subprocess.run(
    [
        "bash",
        "-o",
        "pipefail",
        "-c",
        'sudo tar -C "$1" -c . | "$MACHINE" "$2"',
        "bash",
        SSH["folder"],
        f"sudo sh -c 'mkdir -p {IN_USE}/{copies.BORG} {EMPTY} {OTHER} && tar -C {IN_USE}/{copies.BORG} -x'",
    ],
    check=True,
)
on_the_disk(f"mkdir -p /mnt/{COPIES} && cp -a {IN_USE}/{copies.BORG} /mnt/{COPIES}/")
machine(
    f"sudo sh -c 'mkdir {IN_USE}/{copies.BORG}/lock.exclusive && echo otro > {OTHER}/respaldo.tib'"
)
before = as_they_are()

link, printed = fresh_link()
url = urlsplit(link)
asked = []
with chromium(pinned=[verified(url.hostname, url.port, printed)]) as browser:
    page = browser.new_page(viewport=SHOT_VIEWPORT)
    page.on("request", lambda request: asked.append(request.url))
    found = faults(page)
    page.goto(link)
    expect(page.locator("#new-install")).to_be_visible()
    page.screenshot(path=evidence / "primera-pregunta.png")
    with page.expect_response("**/api/state"):  # not the one the wait below is for
        page.click("#restore")
    expect(page.locator(f'#copies-disks input[value="{data_id}"]')).to_be_enabled()

    # The disks' answer, which offers the backup folder, comes when the operator is in the empty field: what they type
    # is what the field has.
    folder = page.locator("#copies-folder")
    expect(folder).to_have_value(BACKUP_FOLDER)
    page.check('#copies input[value="folder"]')
    folder.fill("")
    page.route("**/api/copies", lambda route: (folder.focus(), route.continue_()))
    with page.expect_response("**/api/state"):  # asked for once the folder was offered
        page.click("#copies-disks-again")
    page.unroute("**/api/copies")
    page.keyboard.insert_text(IN_USE)
    expect(folder).to_have_value(IN_USE)
    print("the folder offered is not written into the path being typed")

    said = copies_look(page, data_id, KEY)
    page.screenshot(
        path=evidence / "copias.png", full_page=True, mask=[page.locator("#copies-key")]
    )
    if said != notes.found(kept):
        sys.exit(f"with the sheet's disk and key the page says «{said}»")
    listed = page.locator("#copies-list li")
    expect(listed).to_have_count(notes.copies(kept))
    year = copies.NAME.fullmatch(kept["archive"])[1]
    expect(listed.first.locator("strong")).to_contain_text(year)
    expect(listed.first.locator("span")).to_have_text(re.compile(r"^[0-9.]+ [MG]B$"))
    expect(page.locator("#copies-of")).to_contain_text(f"https://{kept['name']}")
    nothing_left("the look that listed the copy")
    print(
        f"the disk {data}: {page.inner_text('#copies-of')} {page.inner_text('#copies-list')}"
    )
    if found:
        sys.exit(f"the page logged errors or policy violations: {found}")

    refused(page, data_id, copies.WRONG_KEY, key="clave-equivocada")
    refused(page, IN_USE, copies.LOCKED)
    refused(page, EMPTY, copies.EMPTY)
    refused(page, OTHER, copies.OTHER)

    look_for_copies(page, data_id, KEY)
    kill_during("test")
    expect(page.locator("#copies-status")).to_contain_text("No se pudo comunicar")
    nothing_left("a look whose Provisionador was killed")
    print("the Provisionador, killed during a look, left nothing once it started again")
    if copies_look(page, data_id, KEY) != notes.found(kept):
        sys.exit("the look after the killed one does not list the copies")
    nothing_left("the last look")

if as_they_are() != before:
    sys.exit("a look at copies wrote on their disk or in their folder")
print("the disk's superblock and every file of the folders are as before the looks")
if any(KEY in address for address in asked):
    sys.exit("the copies' key is in an address the page asked for")
if KEY in machine("sudo journalctl --no-pager --output cat"):
    sys.exit("the copies' key is in the journal")
kept_in = "/var/lib/aps-conecta /var/lib/docker/volumes /var/lib/docker/containers"
holding = machine(
    f"sudo ls {kept_in} > /dev/null && {{ sudo grep -rslF -f - {kept_in} || true; }}",
    stdin=KEY,
)
if holding:
    sys.exit(f"the copies' key is in {holding}")
print("the key is in no address, command line, journal, container's log or file")

on_the_disk(f"rm -r /mnt/{COPIES.split('/')[0]}")
machine(
    f"sudo sh -c 'rmdir {IN_USE}/{copies.BORG}/lock.exclusive && mkdir -p {BACKUP_FOLDER} && "
    f"mv {IN_USE}/{copies.BORG} {BACKUP_FOLDER}/ && rm -r {FOLDERS}'"
)
