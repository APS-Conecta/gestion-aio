#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The suite that remove.py removes and, on Ubuntu, the one installed after it, and the strict server's (run.sh): from
«Dirección», which 15-wizard reached, the operator walks the wizard to «Listo» with the staff's files on the second disk and the backup in the backup
folder, a staff member saves a file and AIO backs up, as its nightly job would."""

import os
import sys
import time
from pathlib import Path
from urllib.parse import quote

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
from browser import (
    NIGHT,
    as_person_when_up,
    backup_archives,
    files_folder,
    first_password,
    machine,
    provisionador_file,
    suite_name,
)
from playwright.sync_api import expect
from server import PERSON, SAVED, TEXT
from steps.passwords import FILE
from steps.storage import FOLDER
from suite import MOUNTS
from wizard import at_almacenamiento, data_disk, install

ANSWERS_WITHIN = 10  # minutes for the suite to answer at its name once «Listo» shows

with at_almacenamiento() as page:
    page.check('#storage-backups input[value="folder"]')
    expect(page.locator('#storage-backups li[data-id="folder"] span')).to_have_text(
        "Se usará"
    )
    page.click("#storage-continue")
    expect(page.get_by_role("heading", name="Revisar")).to_be_visible()
    install(page, Path(os.environ["EVIDENCE"]))
if files_folder() != f"{MOUNTS}/{data_disk()}/{FOLDER}":
    sys.exit(f"the staff's files are in {files_folder()}, not on the second disk")
password = first_password(provisionador_file(FILE), PERSON) or sys.exit(
    f"the passwords file does not list {PERSON}"
)
status, _ = as_person_when_up(
    PERSON,
    password,
    "PUT",
    f"https://{suite_name()}/remote.php/dav/files/{PERSON}/{quote(SAVED)}",
    TEXT.encode(),
    time.monotonic() + ANSWERS_WITHIN * 60,
)
if status not in (201, 204):  # 204: a retry after a PUT that timed out but stored it
    sys.exit(f"{PERSON} does not save {SAVED}: HTTP {status}")
machine(NIGHT)
archives = backup_archives() or sys.exit("AIO's backup left no archive")
print(f"{PERSON} saved {SAVED} and AIO made the backup {archives[-1]}")
