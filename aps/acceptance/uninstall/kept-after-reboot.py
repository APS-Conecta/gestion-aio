#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""After remove.py kept everything, the machine reboots: the disk with the staff's files and the earlier backup disk are
mounted at the same places, and every folder with what was kept has the same files. The copies on the earlier disk are
there with their key beside them, and nothing of the suite came back to Docker or to the kernel."""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
from browser import machine
from server import look, machine_before
from suite import MOUNTS
from wizard import data_disk

from command import reboot

# Each kept file with its sum, and the filesystem of each of the suite's mount points.
KEPT = f"sudo sh -c 'find /srv/aps-conecta {MOUNTS}/*/aps-conecta -type f -exec sha256sum {{}} + | sort -k 2'"
MOUNTED = (
    "findmnt --real --raw --noheadings --output TARGET,UUID | grep '^/mnt/' | sort"
)

files = f"{MOUNTS}/{data_disk()}"
mounted, kept = machine(MOUNTED), machine(KEPT)
points = [line.split()[0] for line in mounted.splitlines()]
if len(points) != 2 or files not in points:
    sys.exit(
        f"the disks mounted are not that of the files and an earlier one: {points}"
    )
[earlier] = {*points} - {files}
for name in ("copias/borg/config", "clave-de-las-copias.txt"):
    machine(f"sudo sh -c 'ls {earlier}/aps-conecta/conservado-*/{name}'")
reboot()
if (now := machine(MOUNTED)) != mounted:
    sys.exit(f"after the reboot the disks are mounted as\n{now}not as\n{mounted}")
if machine(KEPT) != kept:
    sys.exit("after the reboot what was kept is not the same files")
now, before = look(), machine_before()
for what in ("containers", "volumes", "images", "network rules"):
    if now[what] != before[what]:
        sys.exit(f"after the reboot the {what} are {now[what]}, not {before[what]}")
print(f"after the reboot {files} and {earlier} are mounted, with what was kept on them")
