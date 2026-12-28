# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What is on the machine, seen from outside the uninstall: its own lists are never asked. The checks of run.sh's
uninstall path compare it before the suite came and after it went."""

import json
import os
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
    # what the Entrance writes in the kernel (aps/images/entrance/entrance.py), whose table 16720 is there only with it
    "network rules": "ip rule; ip -6 rule; sudo tc qdisc show dev lo; sudo tc filter show dev lo egress 2> /dev/null; "
    "{ ip route show table 16720; ip -6 route show table 16720; "
    "sudo iptables-save | grep aps-entrance; sudo ip6tables-save | grep aps-entrance; "
    "sudo nft list tables | grep aps_entrance; } 2> /dev/null || true",
}


def look():
    return {
        what: sorted(set(machine(command).splitlines()))
        for what, command in LOOKS.items()
    }


def machine_before():
    """What `look` saw before the suite came."""
    return json.loads(Path(os.environ["MACHINE_BEFORE"]).read_text(encoding="utf-8"))


def as_before(kept_on=None):
    """Fails the check unless the machine is as it was before the suite, Docker included, but for the lines that `kept_on`
    allows for what is kept: a look's name to what says whether a line is of that."""
    before = machine_before()
    for what, found in look().items():
        allowed = (kept_on or {}).get(what, lambda line: False)
        now = {line for line in found if line.strip() and not allowed(line)}
        wanted = {line for line in before[what] if line.strip()}
        if now != wanted:
            sys.exit(
                f"the machine's {what} are not as before the suite.\n"
                f"Gone: {wanted - now}\nNew: {now - wanted}"
            )
    print(
        "the machine is as it was before the suite, with any other program running since then"
    )
