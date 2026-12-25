#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The restore run's last server when the copy was an older release's (run.sh restore <older-release>), after AIO's own
night (night.sh). The night made its backup beside the others. Every account of the older server is there, and the staff
member still signs in and has their file, the one in the shared folder and their calendar's event. Each own and fork app
runs the version aps/pins.json pins, the Suite app this build's, and every default app is enabled."""

import json
import os
import sys
from pathlib import Path
from urllib.parse import quote

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
import notes
from browser import aio_file, occ
from steps.apps import MANIFEST, OPTIONAL

kept = notes.read()
wrong = []
listed = aio_file("backup_archives.list")
made = notes.copies(kept) + 2  # restored.py's backup and the night's
if kept["archive"] not in listed or listed.count("-nextcloud-aio,") != made:
    wrong.append(f"after the night AIO lists these copies, not {made}:\n{listed}")

for path, mark in {
    f"files/{kept['user']}/{quote(kept['file'])}": kept["text"],
    **kept["data"],
}.items():
    status, body = notes.dav(kept, os.environ["RESTORE_PASSWORD"], "GET", path)
    if status != 200 or mark not in body.decode("utf-8", "replace"):
        wrong.append(f"{kept['user']} does not get {path} back: HTTP {status}")
if gone := set(kept["users"]) - set(json.loads(occ("user:list --output=json"))):
    wrong.append(f"these accounts of the older server are gone: {sorted(gone)}")

enabled = json.loads(occ("app:list --output=json"))["enabled"]
pins = json.loads((REPO / "aps" / "pins.json").read_text(encoding="utf-8"))
runs = {app["id"]: pins[app["repo"]] for app in MANIFEST if app["source"] != "store"}
runs["aps_suite"] = os.environ["TAG"]
for app in {*runs, *(app["id"] for app in MANIFEST)}:
    if app not in enabled:
        if app not in OPTIONAL:
            wrong.append(f"{app} is not enabled")
    elif app in runs and runs[app] != f"v{enabled[app]}":
        wrong.append(f"{app} runs {enabled[app]}, not {runs[app]}")
if wrong:
    sys.exit("\n".join(wrong))
print(
    f"the night backed up beside {kept['archive']}; the older server's {len(kept['users'])} accounts and its data are "
    f"there, and every app is on {os.environ['TAG']}'s version"
)
