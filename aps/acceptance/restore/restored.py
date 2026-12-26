#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The restore run's last server (run.sh restore), once restore-copy restored the copy and «Dirección» took the first
server's name back: the Provisionador's journal says it freed the name with the credential the restore brought back
before claiming it. The operator walks on to «Listo» without «Equipos»: «Almacenamiento», where the second disk holds
the staff's files for good, and the backup folder, which holds the first server's copies; «Revisar», where «Instalar»
waits for their word that the old server is off. «Instalar» starts the restored suite. The staff member's file is back,
on the second disk, their first password from the first server still signs them in, the suite answers at its name on
this server, and AIO's next backup goes on in the same copies."""

import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import quote

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
import notes
from browser import (
    NIGHT,
    aio_config,
    as_person_when_up,
    backup_archives,
    data_folder,
    machine,
    suite_name,
)
from playwright.sync_api import expect
from steps.storage import FOLDER
from suite import FREED, MOUNTS
from wizard import at_fresh_link, data_disk, install

from provisionador import OLD_SERVER

ANSWERED_WITHIN = 10  # minutes for the suite to answer at its name once «Listo» shows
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
    expect(page.locator("#old-server")).to_be_visible()
    page.click("#install")
    expect(page.locator("#install-status")).to_have_text(OLD_SERVER)
    if aio_config().get("borg_backup_host_location"):
        sys.exit("AIO has a backup destination before the old server is said to be off")
    page.check("#old-server-off")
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
# The wizard publishes the address too: only the container's own log says that the container does.
published = machine("sudo docker logs nextcloud-aio-address 2>&1")
if "address not published" in published or "address published" not in published:
    sys.exit(f"the address container did not publish the address:\n{published}")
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
