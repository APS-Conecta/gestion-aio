#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The restore run's second server (run.sh restore), once 15-wizard chose the same centre and «Dirección» took its name
back: the Provisionador's journal says it freed the name with the credential the restore brought back before claiming
it. The operator walks on to «Listo»: «Equipos» as on the first server; «Almacenamiento», whose offer for the staff's
files the check records, the system disk already chosen for them, the others refused, and the backup folder; «Revisar»
with every optional app and «IA» left off. «Instalar» starts the restored suite. The staff member's file is back, their
first password from the first server still signs them in, and the suite answers at its name on this server."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import quote

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
import notes
from browser import as_person_when_up, data_folder, machine, suite_name
from playwright.sync_api import expect
from suite import FREED
from wizard import at_almacenamiento, install

ANSWERED_WITHIN = 10  # minutes for the suite to answer at its name once «Listo» shows
ADDRESS_WITHIN = 2  # minutes for the name's record to answer this server's address
CLAIM = "/var/lib/docker/volumes/nextcloud_aio_address/_data/claim.json"  # the address container's claim
STORAGE = "() => fetch('/api/storage').then(r => r.json())"  # what «Almacenamiento» offers, from the page's session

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
with at_almacenamiento() as page:
    offered = page.evaluate(STORAGE)
    (evidence / "almacenamiento.json").write_text(
        json.dumps(offered, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    page.screenshot(path=evidence / "almacenamiento.png")
    for disk in offered["disks"]:
        print(
            f"«Almacenamiento» offers the staff's files "
            f"{'the system disk' if disk['system'] else disk['device']}: "
            f"{disk['reasons'].get('files') or 'available'}"
            f"{', chosen' if offered['files'] == disk['id'] else ''}"
        )
    system = next(disk for disk in offered["disks"] if disk["system"])
    others = [disk["files"] for disk in offered["disks"] if not disk["system"]]
    if offered["files"] != system["id"] or True in others or not others:
        sys.exit("«Almacenamiento» does not hold the restored files to the system disk")
    expect(
        page.locator(f'#storage-files li[data-id="{system["id"]}"] span')
    ).to_have_text("Se usará")
    page.check('#storage-backups input[value="folder"]')
    expect(page.locator("#storage-continue")).to_be_enabled()
    page.click("#storage-continue")
    expect(page.get_by_role("heading", name="Revisar")).to_be_visible()
    page.screenshot(path=evidence / "revisar.png")
    install(page, evidence)
    expect(page.locator("#suite-address")).to_have_text(f"https://{name}")
    page.screenshot(path=evidence / "listo.png")

status, body = as_person_when_up(
    kept["user"],
    os.environ["RESTORE_PASSWORD"],
    "GET",
    f"https://{name}/remote.php/dav/files/{kept['user']}/{quote(kept['file'])}",
    None,
    time.monotonic() + ANSWERED_WITHIN * 60,
)
if status != 200 or body.decode("utf-8") != kept["text"]:
    sys.exit(
        f"{kept['user']} does not get {kept['file']} back with their first password at https://{name}: HTTP {status}"
    )
folder, (disk, point) = data_folder()
print(
    f"{kept['user']} gets {kept['file']} back at https://{name} with their first password from the first server; "
    f"AIO keeps the staff's files in {folder}, on {disk} at {point}"
)

# The restore brought the address container and its claim back, and the name follows this server.
if (
    machine(
        "sudo docker inspect --format '{{.State.Running}}' nextcloud-aio-address"
    ).strip()
    != "true"
):
    sys.exit("the restored server's address container is not running")
if machine(f"sudo stat -c '%U %a' {CLAIM}").strip() != "root 600":
    sys.exit("the claim in the restored address volume is not root-only")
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
print(
    f"the address container runs, its claim is root-only, and {name} holds {os.environ['ADDRESS']}"
)
