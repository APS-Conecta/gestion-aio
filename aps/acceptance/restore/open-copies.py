#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The restore run's second server (run.sh restore), right after the one command: the wizard's first question, answered
«Restaurar una copia» with what the first server's Recovery sheet says. The first server's copies are on a connected
disk nobody mounted, and beside them a folder each with copies in use, with none and with another program's files. With
the right disk and key the page lists the first server's one copy, with its size and establishment; with a wrong key and
in each of those folders it says which of them it is.

The disk and the folders stay as they were, a look that ends, that is refused or whose Provisionador is killed leaves
nothing mounted or running, AIO is new again, and the key is in no address, process list, log, journal or file. A fresh
link then waits for 15-wizard, which goes on with «Instalación nueva»."""

import os
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
import copies
import notes
from browser import SHOT_VIEWPORT, chromium, faults, machine, verified
from playwright.sync_api import expect
from steps.backups import COPIES
from suite import AIO_DATA, BORGBACKUP, READER, VIEW
from wizard import SSH, fresh_link, print_link

FOLDERS = "/srv/copias-de-prueba"
IN_USE, EMPTY, OTHER = (f"{FOLDERS}/{name}" for name in ("en-uso", "vacia", "otras"))
OPENED_WITHIN = 20  # minutes: the first look also pulls AIO's borg image
OPENING = "Abriendo las copias"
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


def submit(page, place, key):
    """The place, the disk's id or a folder, and the key typed, and the copies looked for."""
    folder = place.startswith("/")
    page.check(f'#copies input[value="{"folder" if folder else place}"]')
    if folder:
        page.fill("#copies-folder", place)
    page.fill("#copies-key", key)
    page.click("#copies-look")


def look(page, place, key=KEY):
    """What the page says once it looked; the key is in no process's command line meanwhile."""
    submit(page, place, key)
    deadline = time.monotonic() + OPENED_WITHIN * 60
    while OPENING in (said := page.inner_text("#copies-status")):
        if key in machine("sudo ps -ww -eo args"):
            sys.exit("the copies' key is in a process's command line")
        if time.monotonic() > deadline:
            sys.exit(f"the copies were not opened within {OPENED_WITHIN} minutes")
        page.wait_for_timeout(500)
    return said


def refused(page, place, reason, key=KEY):
    said = look(page, place, key)
    if said != reason or page.locator("#copies-found").is_visible():
        sys.exit(f"{place}: the page says «{said}», not «{reason}»")
    nothing_left(f"the refusal of {place}")
    print(f"{place}: {said}")


def aio_answers():
    """AIO's page is waited for: the wizard may have restarted it."""
    machine(
        'timeout 180 sh -c \'until curl -fsko /dev/null --header "Sec-Fetch-Site: none" https://127.0.0.1:8080/login; '
        "do sleep 2; done'"
    )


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
    page.click("#restore")
    expect(page.locator(f'#copies-disks input[value="{data_id}"]')).to_be_enabled()

    said = look(page, data_id)
    page.screenshot(
        path=evidence / "copias.png", full_page=True, mask=[page.locator("#copies-key")]
    )
    if said != "Se encontró 1 copia.":
        sys.exit(f"with the sheet's disk and key the page says «{said}»")
    listed = page.locator("#copies-list li")
    expect(listed).to_have_count(1)
    year = copies.NAME.fullmatch(kept["archive"])[1]
    expect(listed.locator("strong")).to_contain_text(year)
    expect(listed.locator("span")).to_have_text(re.compile(r"^[0-9.]+ [MG]B$"))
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

    submit(page, data_id, KEY)
    machine(
        f"timeout 300 sh -c 'until sudo docker container inspect {BORGBACKUP} > /dev/null 2>&1; do sleep 0.1; done' "
        "&& sudo systemctl kill --signal=KILL aps-provisionador"
    )
    expect(page.locator("#copies-status")).to_contain_text(
        "No se pudo comunicar", timeout=60_000
    )
    machine(
        f"timeout 180 sh -c 'while sudo test -e {VIEW}; do sleep 1; done'"
    )  # systemd starts the Provisionador again, which undoes the look before it answers
    aio_answers()
    nothing_left("a look whose Provisionador was killed")
    print("the Provisionador, killed during a look, left nothing once it started again")
    if look(page, data_id) != "Se encontró 1 copia.":
        sys.exit("the look after the killed one does not list the copy")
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
machine(f"sudo rm -r {FOLDERS}")
print_link(os.environ["CONSOLE"])
