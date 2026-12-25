#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The installed suite runs on the timezone of the centre the operator chose in the wizard: Nextcloud's default
timezone and its log timezone both equal the one the Provisionador's state holds."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from browser import occ, provisionador_state

zone = provisionador_state()["centre"]["timezone"]
for key in ("default_timezone", "logtimezone"):
    found = occ(f"config:system:get {key}").strip()
    if found != zone:
        sys.exit(f"{key} is {found!r}, not the centre's {zone!r}")
