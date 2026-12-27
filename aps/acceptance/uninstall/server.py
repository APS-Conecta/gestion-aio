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
UNITS = "/etc/systemd/system"
WITH_DOCKER = "command -v docker > /dev/null || exit 0; "  # else there is none of it
# Each with the command that lists it, a thing a line. Docker makes its own networks anew when it starts.
LOOKS = {
    "docker": "command -v docker || true",
    "containers": WITH_DOCKER
    + "sudo docker ps --all --no-trunc --format '{{.ID}} {{.Names}} {{.Image}}'",
    "volumes": WITH_DOCKER + "sudo docker volume ls --format '{{.Name}}'",
    "networks": WITH_DOCKER
    + "sudo docker network ls --no-trunc --filter type=custom --format '{{.ID}} {{.Name}}'",
    "images": WITH_DOCKER
    + "sudo docker image ls --all --no-trunc --format '{{.ID}} {{.Repository}}:{{.Tag}}'",
    "other program": f"sudo docker container inspect {PROGRAM} > /dev/null 2>&1 || exit 0; "
    f"sudo docker inspect --format '{{{{.State.StartedAt}}}}' {PROGRAM}; "
    f"sudo docker exec {PROGRAM} /usr/bin/cat /datos/libro",
    "services": f"sudo find {UNITS}",
    "boot mounts": "cat /etc/fstab",
    "mounts": "findmnt --real --raw --noheadings --output TARGET,SOURCE",
    "folders": "sudo find /opt /srv /mnt -mindepth 1 -maxdepth 1; "
    "sudo find /etc /run /usr/local /var/backups /var/lib -maxdepth 2 -name '*aps*' "
    "-not -path '/var/lib/containerd/*'",  # its «snapshotter» folders
    # what the one command may bring besides the suite, Docker's folders, source, key and group among it
    "what comes with Docker": "sudo sh -c 'ls -d /var/lib/docker /var/lib/containerd /etc/docker /etc/containerd "
    "2> /dev/null; find /etc/apt/sources.list.d /etc/apt/keyrings'",
    "groups": "cut -d : -f 1 /etc/group",
    # but the kernels, which the system updates by itself
    "packages": "dpkg-query -W -f '${db:Status-Status} ${Package}\\n' | grep '^installed ' | grep -v ' linux-'",
    "ports": "sudo ss --no-header --listening --numeric --tcp --udp | awk '{print $1, $5}'",
}


def look():
    return {
        what: sorted(set(machine(command).splitlines()))
        for what, command in LOOKS.items()
    }
