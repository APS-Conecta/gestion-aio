#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""allow_local_remote_servers has Nextcloud's default, on a clean machine and on an upgraded server, and keeps it over a
restart of Nextcloud's container; a value an administrator sets is kept over one too. Nextcloud reaches the push server
with the default. On a clean machine the checks before this one ran the suite's services with it. The check leaves the
default."""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from browser import NEXTCLOUD, machine, occ, server_setting

SETTING = "allow_local_remote_servers"
CONTAINER = "nextcloud-aio-nextcloud"
WITHIN = 10  # minutes for Nextcloud's container to be healthy again


def restart():
    machine(f"sudo docker restart {CONTAINER}")
    health = f"sudo docker inspect --format '{{{{.State.Health.Status}}}}' {CONTAINER}"
    deadline = time.monotonic() + WITHIN * 60
    while machine(health).strip() != "healthy":
        if time.monotonic() > deadline:
            sys.exit(f"{CONTAINER} is not healthy {WITHIN} minutes after its restart")
        time.sleep(10)


def expect(value, when):
    if (held := server_setting(SETTING)) != value:
        sys.exit(f"{when}, {SETTING} is {held!r}, not {value!r} (None is the default)")


expect(None, "after the install")
restart()
expect(None, "after a restart")
# On a test build the self-test's later steps fail: the push server refuses the staging certificate.
tested = machine(f"{NEXTCLOUD} php occ --no-ansi notify_push:self-test || true")
print(tested)
if "push server is receiving redis messages" not in tested:
    sys.exit("Nextcloud does not reach the push server at the suite's address")
occ(f"config:system:set {SETTING} --type=bool --value=true")
restart()
expect(True, "set by an administrator and after a restart")
occ(f"config:system:delete {SETTING}")
print(f"{SETTING} has Nextcloud's default over restarts, and keeps what is set")
