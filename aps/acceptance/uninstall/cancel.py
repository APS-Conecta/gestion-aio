#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The uninstall cancelled when its last backup cannot be written, on the suite that remove.py removes next. The
repository takes no file, not even root's: AIO's backup stops the suite and fails, and the page is in pause and says why.
«Cancelar y volver a abrir la suite» brings the suite back with the staff member's file and AIO's list of backups. The
repository is then as it was, and the staff member saves another file, which only the last backup of remove.py has."""

import os
import sys
import time
from pathlib import Path
from urllib.parse import quote

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
from browser import (
    aio_config,
    as_person_when_up,
    backup_archives,
    first_password,
    machine,
    provisionador_file,
    suite_name,
)
from playwright.sync_api import expect
from server import LATER, PERSON, SAVED, TEXT
from steps.passwords import FILE
from suite import AIO_DATA, MASTERCONTAINER
from uninstall_page import at_page, gone

MINUTE = 60_000
ANSWERS_WITHIN = 10  # minutes for the suite to answer once it is opened again

evidence = Path(os.environ["EVIDENCE"])
archives = backup_archives()
place = aio_config()["borg_backup_host_location"]
password = first_password(provisionador_file(FILE), PERSON)
folder = f"https://{suite_name()}/remote.php/dav/files/{PERSON}"

machine(f"sudo chattr +i '{place}/borg'")
try:
    with at_page() as page:
        page.get_by_role("list", name="Estado de este servidor").get_by_text(
            "Funciona"
        ).wait_for()
        page.get_by_role("button", name="Continuar").click()
        expect(page.locator("#last")).to_be_checked(timeout=60_000)
        page.get_by_role("button", name="Continuar").click()
        expect(page.locator("#summary")).to_contain_text("Se hace primero")
        page.fill("#word", "Desinstalar")
        page.get_by_role("button", name="Desinstalar", exact=True).click()
        page.get_by_role("heading", name="Desinstalación en pausa").wait_for(
            timeout=20 * MINUTE
        )
        expect(page.locator("#steps")).to_contain_text(
            f"No se pudo escribir en {place}, donde se guardan las copias."
        )
        page.screenshot(path=evidence / "en-pausa.png", full_page=True)
        page.get_by_role("button", name="Cancelar y volver a abrir la suite").click()
        page.get_by_role("heading", name="No se desinstaló nada").wait_for(
            timeout=20 * MINUTE
        )
        expect(page.locator("#stopped")).to_contain_text(
            "La suite vuelve a quedar como estaba."
        )
        page.screenshot(path=evidence / "cancelada.png", full_page=True)
        page.get_by_role("button", name="Salir sin desinstalar").click()
        page.get_by_role("heading", name="No se desinstaló nada").wait_for()
finally:
    machine(f"sudo chattr -i '{place}/borg'")
gone()


def ask(method, file, body, wanted):
    """What the staff member's own client gets, once Nextcloud answers behind the suite's front."""
    until = time.monotonic() + ANSWERS_WITHIN * 60
    while True:
        status, answer = as_person_when_up(
            PERSON, password, method, f"{folder}/{quote(file)}", body, until
        )
        if status in wanted:
            return answer.decode()
        if time.monotonic() > until:
            sys.exit(f"after the cancelling, {method} {file} answers HTTP {status}")
        time.sleep(10)


if ask("GET", SAVED, None, (200,)) != TEXT:
    sys.exit(f"{SAVED} is not as {PERSON} saved it")
if backup_archives() != archives:
    sys.exit(f"AIO lists the backups {backup_archives()}, not {archives}")
# one left behind makes the next start of the mastercontainer run a night
machine(f"sudo docker exec {MASTERCONTAINER} test ! -e {AIO_DATA}/daily_backup_running")
ask("PUT", LATER, TEXT.encode(), (201, 204))
print(f"the suite is open again with {SAVED}, and {PERSON} saved {LATER}")
