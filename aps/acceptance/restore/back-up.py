#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The restore run's first server (run.sh restore). From «Dirección», which 15-wizard reached, the operator walks the
wizard to «Listo»: «Equipos» as 17-install fills it, the staff's files on the second disk, the backup on the runner
over SSH, and every optional app and «IA» left off. AIO keeps the staff's files on the second disk; a staff member saves
a file in their own files at the suite's name; AIO's backup runs, as its nightly job would, and leaves an archive in the
runner's repository. What the second server needs stays on the runner (notes.py)."""

import os
import sys
import time
from pathlib import Path
from urllib.parse import quote

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
import notes
from browser import (
    aio_config,
    aio_file,
    as_person_when_up,
    data_folder,
    files_folder,
    first_password,
    machine,
    provisionador_file,
    suite_name,
)
from playwright.sync_api import expect
from steps.passwords import FILE
from steps.storage import FOLDER
from suite import MOUNTS
from wizard import at_almacenamiento, install, other_computer

PERSON = "ana.rojas"  # the staff member whose file the restore brings back
SAVED = "Antes de la restauración.txt"  # the file they save before the backup
ANSWERED_WITHIN = 10  # minutes for the suite to answer at its name once «Listo» shows

evidence = Path(os.environ["EVIDENCE"])
data = machine(f"sudo blkid --label {os.environ['DATA_LABEL']}").strip()
data_id = machine(f"sudo blkid --match-tag UUID --output value {data}").strip()
with at_almacenamiento() as page:
    expect(page.locator(f'#storage-files li[data-id="{data_id}"] span')).to_have_text(
        "Se usará"
    )
    other_computer(page, evidence)
    page.click("#storage-continue")
    expect(page.get_by_role("heading", name="Revisar")).to_be_visible()
    page.screenshot(path=evidence / "revisar.png")
    install(page, evidence)
    page.screenshot(path=evidence / "listo.png")

folder, (disk, point) = data_folder()
if files_folder() != f"{MOUNTS}/{data_id}/{FOLDER}":
    sys.exit(
        f"AIO does not keep the staff's files on the second disk {data}, but in {folder}"
    )
name = suite_name()
password = first_password(provisionador_file(FILE), PERSON) or sys.exit(
    f"the passwords file does not list {PERSON}"
)
text = f"{PERSON} guardó este archivo en el primer servidor.\n"
status, _ = as_person_when_up(
    PERSON,
    password,
    "PUT",
    f"https://{name}/remote.php/dav/files/{PERSON}/{quote(SAVED)}",
    text.encode(),
    time.monotonic() + ANSWERED_WITHIN * 60,
)
if status not in (201, 204):  # 204: a retry after a PUT that timed out but stored it
    sys.exit(f"{PERSON} does not save {SAVED} at https://{name}: HTTP {status}")
print(
    f"{PERSON} saved {SAVED}; AIO keeps the staff's files in {folder}, on {disk} at {point}"
)

config = aio_config()
repository = config["borg_remote_repo"] or sys.exit(
    "AIO's backup does not go to the runner"
)
print(
    f"running AIO's backup to {repository}, as its nightly job does, then starting the suite again"
)
machine(
    "sudo docker exec --env DAILY_BACKUP=1 --env START_CONTAINERS=1 nextcloud-aio-mastercontainer /daily-backup.sh"
)
# AIO's archive list, written after each borg run: "<date>_<time>-nextcloud-aio,<when>" per suite archive
archives = [
    line.split(",")[0]
    for line in aio_file("backup_archives.list").splitlines()
    if "-nextcloud-aio," in line
]
if not archives:
    sys.exit(f"AIO's backup to {repository} left no archive")
notes.keep(
    {
        "name": name,
        "repository": repository,
        "encryption": config["secrets"]["BORGBACKUP_PASSWORD"],
        "archive": archives[-1],
        "user": PERSON,
        "password": password,
        "file": SAVED,
        "text": text,
    }
)
print(
    f"AIO's backup left the archive {archives[-1]} in {repository}; the notes for the second server stay on the runner"
)
