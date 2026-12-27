#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""An earlier backup disk on the suite that install.py left: a disk is connected, «sudo aps-conecta disco» sends the
backups to it and AIO makes one there; then the administrator changes the destination in the suite, and AIO makes the
next one there while the disk stays mounted with its old copies. On Debian the backups go back to the backup folder, for
remove.py to keep everything. For the second installation on Ubuntu they go to the runner, another computer, once it
takes the key that the suite gives with its refusal, for delete-all.py."""

import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
from browser import NIGHT, aio_config, as_person, backup_archives, machine, suite_name
from steps.backups import BACKUP_FOLDER, remote
from suite import MOUNTS
from wizard import SSH, authorize

from command import DISCO, connect, copies, expect, run, until_back

DESTINATION = (
    f"https://{suite_name()}/ocs/v2.php/apps/aps_suite/api/v1/backup-destination"
)


def back_up():
    """AIO's backup, as its nightly job makes it, and the suite open again."""
    machine(NIGHT)
    until_back()
    return backup_archives()[-1]


def move(place):
    """The suite's answer to the administrator who changes the destination."""
    status, answer = as_person(
        "admin",
        aio_config()["secrets"]["NEXTCLOUD_PASSWORD"],
        "PUT",
        DESTINATION,
        json.dumps(place).encode(),
        {"Content-Type": "application/json", "Accept": "application/json"},
    )
    return status, json.loads(answer)["ocs"]["data"]


disk = connect("anterior")
expect(*run(DISCO, f"{disk}\n{disk}\ns\n"), 0, "Sin formato", BACKUP_FOLDER)
earlier = aio_config()["borg_backup_host_location"]
if not earlier.startswith(f"{MOUNTS}/"):
    sys.exit(f"the backups go to {earlier}, not to the disk just connected")
back_up()
old = copies(earlier)

if os.environ["JOB"] == "uninstall-again":
    computer = {**SSH, "port": 22}
    place, destination = {"ssh": computer}, remote(computer)
    status, answer = move(place)
    if status != 400 or not answer.get("key"):
        sys.exit(f"the runner is taken before it has the key: HTTP {status}")
    authorize(answer["key"].strip())
else:
    place, destination = {"folder": BACKUP_FOLDER}, BACKUP_FOLDER
status, answer = move(place)
if status != 200 or answer["destination"] != destination:
    sys.exit(f"the backups do not go to {destination}: HTTP {status}, {answer}")
made = back_up()
if copies(earlier) != old:
    sys.exit(f"the old copies in {earlier} are not the same files as before")
print(f"AIO made {made} in {destination}, and the old copies stay in {earlier}")
