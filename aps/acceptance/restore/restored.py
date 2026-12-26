#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The restore run's last server (run.sh restore), once restore-copy restored the copy and «Dirección» took the first
server's name back: the Provisionador's journal says it freed the name with the credential the restore brought back
before claiming it. The operator walks on to «Listo» without «Equipos»: «Almacenamiento», where the second disk holds
the staff's files for good, and the backup folder, which holds the first server's copies; «Revisar», whose «Instalar»
starts the restored suite. From its first answer on a staff member who administers nothing, and who asks all along, is
refused, until an administrator enters in a browser, disables who has left and opens the suite to everyone. The file of
the centre's first administrator is back, on the second disk, their first password from the first server still signs them
in, the suite answers at its name on this server, and AIO's next backup goes on in the same copies."""

import os
import subprocess
import sys
import threading
import time
from http.client import HTTPException
from pathlib import Path
from urllib.parse import quote

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
import notes
import published
from browser import (
    NIGHT,
    SHOT_VIEWPORT,
    aio_config,
    as_person,
    as_person_when_up,
    backup_archives,
    chromium,
    data_folder,
    machine,
    person,
    signed_in,
    suite_name,
)
from playwright.sync_api import expect
from steps.storage import FOLDER
from suite import FREED, MOUNTS
from wizard import at_fresh_link, data_disk, install

ANSWERED_WITHIN = 10  # minutes for the suite to answer at its name once «Listo» shows
GONE = "quien.se.fue"  # the account the review disables
ADDRESS_WITHIN = 2  # minutes for the name's record to answer this server's address

kept = notes.read()
name = suite_name()
if name != kept["name"]:
    sys.exit(f"the restored server holds {name}, not the first server's {kept['name']}")
journal = machine("sudo journalctl --unit aps-provisionador --no-pager --output cat")
if FREED.format(name) not in journal:
    sys.exit(
        f"the Provisionador's journal does not say «Dirección» freed {name} with the restored credential"
    )
print(
    f"«Dirección» freed {name} with the credential the restore brought back, then claimed it"
)

evidence = Path(os.environ["EVIDENCE"])
file = f"https://{name}/remote.php/dav/files/{kept['user']}/{quote(kept['file'])}"
staff = os.environ["RESTORE_STAFF"]
staff_password = os.environ["RESTORE_STAFF_PASSWORD"]
staff_files = f"https://{name}/remote.php/dav/files/{staff}/"
listo, answers = threading.Event(), set()


def ask():
    """The staff member's phone, which asks for their files with every second of the suite's start."""
    while not listo.wait(1):
        try:
            answers.add(as_person(staff, staff_password, "PROPFIND", staff_files)[0])
        except (OSError, HTTPException):
            pass  # the suite is not there yet


phone = threading.Thread(target=ask, daemon=True)
data_id = data_disk()
with at_fresh_link() as page:
    page.click("#continue")
    expect(page.get_by_role("heading", name="Almacenamiento")).to_be_visible()
    expect(page.locator(f'#storage-files li[data-id="{data_id}"] span')).to_have_text(
        "Se usará"
    )
    expect(page.locator("#storage-files input:enabled")).to_have_count(0)
    page.check('#storage-backups input[value="folder"]')
    expect(page.locator("#storage-continue")).to_be_enabled()
    page.screenshot(path=evidence / "almacenamiento.png")
    page.click("#storage-continue")
    expect(page.get_by_role("heading", name="Revisar")).to_be_visible()
    page.screenshot(path=evidence / "revisar.png")
    phone.start()
    install(page, evidence)
    expect(page.locator("#accounts-review")).to_be_visible()
    expect(page.locator("#suite-address")).to_have_text(f"https://{name}")
    page.screenshot(path=evidence / "listo.png")

status, _ = as_person_when_up(
    staff,
    staff_password,
    "PROPFIND",
    staff_files,
    None,
    time.monotonic() + ANSWERED_WITHIN * 60,
)
# the phone asks on its own: the suite may have refused this check first
deadline = time.monotonic() + ANSWERED_WITHIN * 60
while 503 not in answers and time.monotonic() < deadline:
    time.sleep(1)
listo.set()
phone.join()
# 502 and 504 are the front's, while the suite behind it starts
if status != 503 or not {503} <= answers <= {502, 503, 504}:
    sys.exit(f"before the review {staff} is answered {status}, and {answers}")
gone_password = person(GONE, "Quien ya no trabaja aquí")
with chromium() as browser:
    page = browser.new_page(viewport=SHOT_VIEWPORT)
    page.goto(f"https://{name}/")
    expect(page.locator("body")).to_contain_text("tiene que revisar las cuentas")
    page.screenshot(path=evidence / "espera.png")
    admin = aio_config()["secrets"]["NEXTCLOUD_PASSWORD"]
    page = signed_in(browser, f"https://{name}", "admin", admin)
    page.goto(f"https://{name}/settings/admin/aps_suite")
    accounts = page.get_by_role("list", name="Cuentas por revisar")
    accounts.get_by_role("listitem").filter(has_text=GONE).get_by_text(GONE).click()
    page.screenshot(path=evidence / "revision.png")
    page.get_by_role("button", name="Desactivar 1 cuenta y abrir la suite").click()
    expect(page.get_by_text("La suite está abierta para todos.")).to_be_visible()
status, _ = as_person(GONE, gone_password, "GET", file.replace(kept["user"], GONE))
if status < 400:
    sys.exit(f"{GONE}, disabled in the review, is answered {status}")
status, _ = as_person(staff, staff_password, "PROPFIND", staff_files)
if status != 207:
    sys.exit(f"after the review {staff} is answered {status}")
print(f"nobody but an administrator entered before the review: {sorted(answers)}")

status, body = as_person_when_up(
    kept["user"],
    os.environ["RESTORE_PASSWORD"],
    "GET",
    file,
    None,
    time.monotonic() + ANSWERED_WITHIN * 60,
)
if status != 200 or body.decode("utf-8") != kept["text"]:
    sys.exit(
        f"{kept['user']} does not get {kept['file']} back with their first password at https://{name}: HTTP {status}"
    )
folder, (disk, point) = data_folder()
if folder != f"{MOUNTS}/{data_id}/{FOLDER}" or point != f"{MOUNTS}/{data_id}":
    sys.exit(f"AIO keeps the staff's files in {folder}, on {disk} at {point}")
print(
    f"{kept['user']} gets {kept['file']} back at https://{name} with their first password from the first server; "
    f"AIO keeps the staff's files in {folder}, on {disk} at {point}"
)

# The address container came with Caddy, with this server's own claim, and the name follows this server.
if (
    machine(
        "sudo docker inspect --format '{{.State.Running}}' nextcloud-aio-address"
    ).strip()
    != "true"
):
    sys.exit("the restored server's address container is not running")
# The wizard publishes the address too: only the container's own log says that the container does.
published.wait(lambda: machine("sudo docker logs nextcloud-aio-address 2>&1"))
nameserver = subprocess.run(
    ["dig", "+short", "NS", "apsconecta.cl"], capture_output=True, text=True, check=True
).stdout.split()[0]
deadline = time.monotonic() + ADDRESS_WITHIN * 60
while (
    subprocess.run(
        ["dig", "+short", "A", name, f"@{nameserver}"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    != os.environ["ADDRESS"]
):
    if time.monotonic() > deadline:
        sys.exit(
            f"{name} does not answer this server's address {os.environ['ADDRESS']}"
        )
    time.sleep(5)
print(f"the address container runs, and {name} holds {os.environ['ADDRESS']}")

# v1.4.0's back-up.py leaves both as its install set them, with no note of them.
night, copied = notes.night(), kept.get("night", ["06:00", ""])
if night != copied:
    sys.exit(f"AIO's nightly job is at {night}, not {copied} as the copy had it")
print(f"AIO's nightly job is at {night}, as the copy had it")

# The night's backup, which goes on during the pause, finds the first server's copies there and adds its own beside them.
machine(NIGHT)
archives = backup_archives()
if kept["archive"] not in archives or len(archives) != notes.copies(kept) + 1:
    sys.exit(f"after a backup AIO lists these copies: {archives}")
print(f"AIO's backup went on beside {kept['archive']}")
