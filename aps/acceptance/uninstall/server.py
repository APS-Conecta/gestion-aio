# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What is on the machine, seen from outside the uninstall: its own lists are never asked. The checks of run.sh's
uninstall path compare it before the suite came and after it went."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from browser import machine

PROGRAM = "inventario"  # the other program: its container, volume, network and image have this name
PERSON = "ana.rojas"  # the staff member whose file is kept
SAVED = "Antes de desinstalar.txt"
LATER = "Después de la copia.txt"  # which the last backup alone has
TEXT = f"{PERSON} guardó este archivo en la suite.\n"
# Each with the command that lists it, a thing a line. Docker makes its own networks anew when it starts.
LOOKS = {
    "containers": "sudo docker ps --all --no-trunc --format '{{.ID}} {{.Names}} {{.Image}}'",
    "volumes": "sudo docker volume ls --format '{{.Name}}'",
    "networks": "sudo docker network ls --no-trunc --filter type=custom --format '{{.ID}} {{.Name}}'",
    "images": "sudo docker image ls --all --no-trunc --format '{{.ID}} {{.Repository}}:{{.Tag}}'",
    "other program": f"sudo docker inspect --format '{{{{.State.StartedAt}}}}' {PROGRAM}; "
    f"sudo docker exec {PROGRAM} /usr/bin/cat /datos/libro",
    "services": "sudo find /etc/systemd/system",
    "boot mounts": "cat /etc/fstab",
    "mounts": "findmnt --real --raw --noheadings --output TARGET,SOURCE",
    "folders": "sudo find /opt /srv /mnt -mindepth 1 -maxdepth 1; "
    "sudo find /etc /run /usr/local /var/backups /var/lib -maxdepth 2 -name '*aps*'",
    "ports": "sudo ss --no-header --listening --numeric --tcp --udp | awk '{print $1, $5}'",
}


def look():
    return {
        what: sorted(set(machine(command).splitlines()))
        for what, command in LOOKS.items()
    }
