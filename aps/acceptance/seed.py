#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the upgrade's night must keep and going back must restore (run.sh, just before those nights): a jefatura's account,
who uses «IA» before and after the upgrade, a file it saves in its own files at the suite's name and a setting of
Nextcloud's. Prints, as JSON, what 18-upgrade and
18-go-back look for afterwards: the account's name, the file's name and text, the setting and every account the server
holds. The account's password is the run's TEST_PASSWORD, which run.sh masks."""

import json
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
import teams
from browser import as_person_when_up, occ, person, suite_name

USER = "noche.aio"
FILE = "antes-de-la-noche.txt"
TEXT = "Este archivo existía antes de la noche de AIO.\n"
SETTING = {"app": "aps_acceptance", "key": "marker", "value": "antes-de-la-noche"}
SAVED_WITHIN = 10  # minutes for the suite to answer at its name

password = person(
    USER, "Cuenta de la noche de AIO", "role-jefe-unidad", teams.JEFATURAS
)
status, _ = as_person_when_up(
    USER,
    password,
    "PUT",
    f"https://{suite_name()}/remote.php/dav/files/{USER}/{FILE}",
    TEXT.encode(),
    time.monotonic() + SAVED_WITHIN * 60,
)
if status not in (201, 204):
    sys.exit(f"{USER} does not save {FILE} at the suite's name: HTTP {status}")
occ(f"config:app:set {SETTING['app']} {SETTING['key']} --value={SETTING['value']}")
print(
    json.dumps(
        {
            "user": USER,
            "file": FILE,
            "text": TEXT,
            "setting": SETTING,
            "users": sorted(json.loads(occ("user:list --output=json"))),
        }
    )
)
