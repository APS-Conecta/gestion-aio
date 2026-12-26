#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The installed suite holds the centre the operator chose in the wizard as the apps read it: Estadística's DEIS code,
type and comuna's CUT, and the short name of Recursos Humanos and of Farmacia, each equal to the Provisionador's state."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from browser import occ, provisionador_state

centre = provisionador_state()["centre"]
for app, key, expected in (
    ("estadistica", "deis_code", centre["code"]),
    ("estadistica", "establishment_type", centre["type"]),
    ("estadistica", "comuna_cut", centre["comuna_code"]),
    ("recursos_humanos", "establishment", centre["short_name"]),
    ("farmacia", "establishment", centre["short_name"]),
):
    found = occ(f"config:app:get {app} {key}").strip()
    if found != expected:
        sys.exit(f"{app}.{key} is {found!r}, not the centre's {expected!r}")
