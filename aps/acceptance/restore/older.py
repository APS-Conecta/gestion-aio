#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The restore run's first server when an older release installed it (run.sh restore <older-release>), right after that
release's own back-up.py. The staff member puts a file in their sector's shared folder and an event in their calendar,
so the copy holds data of the apps, and AIO's backup, as that release makes it, leaves one more archive in the runner's
repository. The notes then name that archive, how many there are, the accounts and where the data is."""

import json
import sys
import time
from pathlib import Path
from urllib.parse import quote

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
import notes
from browser import (
    NIGHT,
    backup_archives,
    first_password,
    machine,
    occ,
    provisionador_file,
)
from steps.passwords import FILE

NOTE = "Acta del sector guardada antes de la restauración."
EVENT = "SUMMARY:Reunión anterior a la restauración"
CALENDAR = f"""BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//APS Conecta//Acceptance//ES
BEGIN:VEVENT
UID:antes-de-la-restauracion
DTSTAMP:20261103T120000Z
DTSTART:20261104T120000Z
DTEND:20261104T130000Z
{EVENT}
END:VEVENT
END:VCALENDAR
""".replace("\n", "\r\n")

OVER_WITHIN = 30  # minutes for a night to end

kept = notes.read()
# back-up.py moves the night's hour and starts a backup at once. AIO's cron starts anew for an hour that changed, and when
# that backup runs already it takes it for one that was cut, and makes another, which stops the suite.
deadline = time.monotonic() + OVER_WITHIN * 60
while machine(
    "sudo docker exec nextcloud-aio-mastercontainer pgrep -f /daily-backup.sh || true"
):
    if time.monotonic() > deadline:
        sys.exit(f"a night still runs after {OVER_WITHIN} minutes")
    time.sleep(5)
before = backup_archives()
user = kept["user"]
password = first_password(provisionador_file(FILE), user) or sys.exit(
    f"the passwords file does not list {user}"
)
folder = f"files/{user}/{quote('Sectores/Sector Norte')}"  # as the wizard's checks declare it (wizard.py)
data = {}
for path, text, mark in (
    (f"{folder}/{quote('Acta del sector.txt')}", NOTE, NOTE),
    (f"calendars/{user}/personal/antes-de-la-restauracion.ics", CALENDAR, EVENT),
):
    status, _ = notes.dav(kept, password, "PUT", path, text.encode())
    if status not in (201, 204):  # 204: a retry of a PUT that was stored
        sys.exit(f"{user} does not save {path}: HTTP {status}")
    data[path] = mark
users = sorted(json.loads(occ("user:list --output=json")))

machine(NIGHT)
archives = backup_archives()
if len(archives) != len(before) + 1 or kept["archive"] not in before:
    sys.exit(
        f"AIO listed these copies: {before}, and after one more backup: {archives}"
    )
notes.keep(
    {
        **kept,
        "archive": archives[-1],
        "copies": len(archives),
        "users": users,
        "data": data,
    }
)
print(f"{user}'s data in the apps and {len(users)} accounts are in {archives[-1]}")
