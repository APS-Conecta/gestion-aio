#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The one command again, on the server the suite was removed from, and what the uninstall kept restored by the new
installation's wizard. «Restaurar una copia» finds the kept copies by itself and opens them with the key beside them, which
nobody types and the page never shows. The last one comes back onto the disk that holds the kept copies too, the system's,
as on a server with one disk. The centre has its address again, with the staff member's account, password and both files;
AIO's next backup goes to the backup folder, in a repository of its own, and a night after it is good. No file of what was
kept is touched all along. That night updates nothing: a test build's would follow `ci`, another build, and a release's
the release before it. The certificate is the first installation's (certificate.py), and a release's «Dirección», which
APS's token alone may give a cut establishment's name, finds the claim there."""

import os
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import quote

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
import certificate
from browser import (
    TEST_BUILD,
    aio_config,
    as_person_once_served,
    backup_archives,
    machine,
    occ,
    suite_name,
)
from centre import HAND_OVER, claim_for_the_restore
from playwright.sync_api import expect
from server import LATER, PERSON, SAVED, TEXT
from steps.backups import BACKUP_FOLDER
from suite import AIO_BACKUP_TIME, BORGBACKUP, MASTERCONTAINER
from wizard import OPENED_WITHIN, at_fresh_link, install, key_nowhere

MINUTE = 60_000  # as Playwright counts
ANSWERS_WITHIN = 10  # minutes for the suite to answer at its name once it is open
FOLDERS = "/srv/aps-conecta/conservado-* /mnt/aps-conecta/*/aps-conecta/conservado-*"
evidence = Path(os.environ["EVIDENCE"])


def as_it_is():
    """Each file and folder that was kept, with its mode, owner, size and times."""
    return machine(
        f"sudo sh -c \"find {FOLDERS} -printf '%p %y %m %u %s %T@ %C@\\n' | sort\""
    )


def unchanged(after):
    if as_it_is() != before:
        (evidence / "conservado.txt").write_text(f"{before}\n---\n{as_it_is()}")
        sys.exit(f"after {after}, what was kept is not as it was")
    print(f"after {after}, what was kept is as it was")


def the_files_are_back(when):
    """The staff member's two files, with the password they had before the uninstall."""
    folder = f"https://{suite_name()}/remote.php/dav/files/{PERSON}"
    until = time.monotonic() + ANSWERS_WITHIN * 60
    for file in (SAVED, LATER):
        status, body = as_person_once_served(
            PERSON,
            os.environ["RESTORE_PASSWORD"],
            "GET",
            f"{folder}/{quote(file)}",
            None,
            until,
        )
        if status != 200 or body.decode() != TEXT:
            sys.exit(f"{when}, {PERSON} does not get {file} at {folder}: HTTP {status}")
    print(f"{when}, {PERSON} signs in and has {SAVED} and {LATER} at {folder}")


before = as_it_is()
[kept] = machine("sudo sh -c 'ls -d /srv/aps-conecta/conservado-*'").split()
slug = Path(kept).name.split("-", 4)[4]  # conservado-<year>-<month>-<day>-<centre>
key = machine(f"sudo cat {kept}/clave-de-las-copias.txt").strip()
system = machine("findmnt --noheadings --output UUID /").strip()

subprocess.run(
    [REPO / "aps/acceptance/one-command.sh", os.environ["CONSOLE"]], check=True
)
certificate.put_back()
if not TEST_BUILD:
    machine(HAND_OVER, claim_for_the_restore(os.environ["JOB"]))
with at_fresh_link() as page:
    page.click("#restore")
    offered = page.locator("#copies-kept li")
    expect(offered).to_have_count(1)  # the other disk has files, and no copies
    expect(offered).to_contain_text(f"{kept}/copias")
    offered.locator("input").check()
    expect(page.locator("#copies-key")).to_be_hidden()
    page.click("#copies-look")
    expect(page.locator("#copies-status")).to_have_text(
        re.compile("^Se encontraron [0-9]+ copias[.]$"), timeout=OPENED_WITHIN * MINUTE
    )
    expect(page.locator("#copies-of")).to_contain_text(f"https://{slug}.")
    page.locator("#copies-list input").first.check()
    page.check(f'#restore-files input[value="{system}"]')
    page.check("#restore-lost")
    expect(page.locator("#old-server-off")).to_be_hidden()
    page.screenshot(path=evidence / "restaurar.png", full_page=True)
    if key in page.content():
        sys.exit("the page has the copies' key")
    unchanged("the look")
    page.click("#restore-start")
    expect(page.get_by_role("heading", name="Dirección")).to_be_visible(
        timeout=30 * MINUTE
    )
    expect(page.locator("#address-status")).to_have_text(
        re.compile("^Dirección asignada: "), timeout=5 * MINUTE
    )
    expect(page.locator("#address-status")).to_contain_text(f"https://{slug}.")
    key_nowhere(key)
    unchanged("the restore")
    page.click("#continue")
    expect(page.get_by_role("heading", name="Almacenamiento")).to_be_visible()
    page.check('#storage-backups input[value="folder"]')
    expect(page.locator("#storage-continue")).to_be_enabled()
    page.click("#storage-continue")
    expect(page.get_by_role("heading", name="Revisar")).to_be_visible()
    install(page, evidence)

occ("aps_suite:open")  # as an administrator does once the accounts are reviewed
the_files_are_back("after «Listo»")
certificate.is_the_kept_one()
if (goes := aio_config()["borg_backup_host_location"]) != BACKUP_FOLDER:
    sys.exit(f"AIO's next backup goes to {goes}")

pause = f"sed 2s/.*/automaticUpdatesAreNotEnabled/ {AIO_BACKUP_TIME} > /tmp/time && cat /tmp/time > {AIO_BACKUP_TIME}"
machine(f"sudo docker exec {MASTERCONTAINER} sh -c '{pause}'")
subprocess.run([REPO / "aps/acceptance/night.sh"], check=True)
ended = machine(
    f"sudo docker inspect --format '{{{{.State.Status}}}} {{{{.State.ExitCode}}}}' {BORGBACKUP}"
).strip()
archives = backup_archives()
if ended != "exited 0" or len(archives) != 1:
    sys.exit(f"after the night AIO's backup {ended} and lists {archives}")
machine(f"sudo test -f {BACKUP_FOLDER}/borg/config")
print(f"the night made the backup {archives[0]} in {BACKUP_FOLDER}")
the_files_are_back("after the night")
unchanged("the night")
