#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The server runs the Nextcloud version the thin image ships, on a clean machine and on an upgraded server, and
Nextcloud finds no file of its core changed, added or missing."""

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "gates")]
from browser import occ
from store import nextcloud_version

ships = nextcloud_version(REPO)
status = json.loads(occ("status --output=json"))
if status["versionstring"] != ships:
    sys.exit(f"Nextcloud is {status['versionstring']}, not the image's {ships}")
if found := occ("integrity:check-core || true").strip():
    sys.exit(f"Nextcloud finds its core changed:\n{found}")
print(f"Nextcloud is {ships}, its core as released")
