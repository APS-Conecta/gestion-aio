#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""An audit log somebody switched off is back on after an update. The update is what Nextcloud's start runs when the
night brings a newer release: `occ upgrade`, which finds the Suite app newer than the version the server keeps."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from browser import occ


def audit_log(expected, when):
    held = occ("config:app:get admin_audit enabled").strip()
    if held != expected:
        sys.exit(f"{when}, the audit log's enabled is {held!r}, not {expected!r}")


occ("app:disable admin_audit")
audit_log("no", "switched off")
# A test build's version is 0.0.0-ci.<run>, which is older than 0.0.1.
occ("config:app:set aps_suite installed_version --value=0.0.0-ci.0")
print(occ("upgrade"))
audit_log("yes", "after an update")
print("the audit log, switched off, is back on after an update")
