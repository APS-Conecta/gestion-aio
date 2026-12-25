#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«sudo aps-conecta disco» on the installed server, with disks connected while it runs, as a person plugs them in:
a blank one and a Windows one that holds a file. The system disk and the files disk are never listed, and are refused
when named by hand. The blank disk is erased after its name is typed, and AIO's next backup lands on it; from then on it
is refused as the current backup disk. The Windows disk shows its file: with a wrong name typed the file stays, and with
its own name the disk is erased and takes the backups, while the blank disk, still mounted, is refused. The copies in the
Backup destination the Recovery sheet names, and those on the blank disk, are the same files as before. 95-reboot
makes the next backup, on the disk that was Windows's, and finds it mounted after a reboot."""

import json
import os
import socket
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
import recovery
from browser import NIGHT, SHEET, aio_config, data_folder, machine
from suite import MOUNTS

from command import COMMAND, MASTER, expect, run

DISCO = f"{COMMAND} disco"
QUESTION = (
    "Escribe el nombre del disco"  # what is printed before it is the list of free disks
)
FILE = "informe.docx"  # the file on the Windows disk
SIZE = 20 * 10**9  # bytes of each disk, sparse on the runner
SEEN_WITHIN = 60  # seconds for the machine to list a disk just connected


def connect(serial):
    """A blank disk with that serial number connected to the running machine: its name there."""
    image = Path(os.environ["RUNNER_TEMP"], f"{serial}.img")
    with image.open("wb") as disk:
        disk.truncate(SIZE)
    file = {"driver": "file", "filename": str(image)}
    drive = {"driver": "raw", "node-name": serial, "file": file}
    device = {"driver": "virtio-blk-pci", "drive": serial, "serial": serial}
    host, port = os.environ["QMP"].split(":")
    with (
        socket.create_connection((host, int(port)), timeout=30) as control,
        control.makefile("rw") as qmp,
    ):
        for command, arguments in (
            ("qmp_capabilities", {}),
            ("blockdev-add", drive),
            ("device_add", device),
        ):
            qmp.write(json.dumps({"execute": command, "arguments": arguments}) + "\n")
            qmp.flush()
            answer = {}
            while not {"return", "error"} & answer.keys():  # greeting, events
                answer = json.loads(qmp.readline())
            if "error" in answer:
                sys.exit(f"QEMU refused {command}: {answer['error']}")
    deadline = time.monotonic() + SEEN_WITHIN
    while time.monotonic() < deadline:
        for line in machine(
            "lsblk --nodeps --noheadings --output NAME,SERIAL"
        ).splitlines():
            if line.split()[1:] == [serial]:
                return line.split()[0]
        time.sleep(2)
    sys.exit(f"the machine does not list the disk {serial}")


def refused(name, why):
    """The disk is not listed, and naming it by hand changes nothing."""
    code, out = run(DISCO, f"{name}\n")
    expect(code, out, 1, why, "No se cambió nada.")
    if f"  {name}: " in out.split(QUESTION)[0]:
        sys.exit(f"{name} is listed among the free disks")


def destination():
    return aio_config()["borg_backup_host_location"]


def copies(folder):
    """Every file of the copies in the folder, with its checksum."""
    found = machine(f"sudo find {folder}/borg -type f -exec sha256sum {{}} + | sort")
    if not found:
        sys.exit(f"{folder} holds no copies")
    return found


def moved():
    """The backups' new folder, on a disk mounted for good."""
    folder = destination()
    if not folder.startswith(f"{MOUNTS}/"):
        sys.exit(f"AIO keeps the backups in {folder}, on no disk the command prepared")
    machine(f"mountpoint --quiet {folder.removesuffix('/aps-conecta/copias')}")
    return folder


first = destination()
sheet = recovery.fields(machine(f"sudo cat {SHEET}"))  # holds the key: never printed
if sheet["Carpeta"] != first:
    sys.exit(f"the Recovery sheet names {sheet['Carpeta']}, not the backup's {first}")
old = copies(first)
blank, windows = connect("vacio"), connect("windows")
image = machine(f"sudo docker inspect --format '{{{{.Image}}}}' {MASTER}").strip()
machine(f"echo type=7 | sudo sfdisk --quiet /dev/{windows}")
machine(
    f"sudo docker run --rm --privileged --entrypoint sh {image} -c 'mkntfs --quick --label RESPALDO /dev/{windows}1 && "
    f"echo Informe > /tmp/{FILE} && ntfscp /dev/{windows}1 /tmp/{FILE} {FILE}'"
)
# The container has its own /dev, where the server's udev does not see that the partition changed.
machine(f"sudo udevadm trigger --action=change --settle /dev/{windows}1")

system = machine(
    "lsblk --noheadings --output PKNAME $(findmnt --noheadings --output SOURCE /)"
).strip()
files = Path(data_folder()[1][0]).name
refused(system, "Es el disco del sistema.")
refused(files, "Guarda los archivos del personal.")

expect(*run(DISCO, f"{blank}\n{blank}\ns\n"), 0, "Sin formato", first)
second = moved()
machine(NIGHT)
kept = copies(second)
print(f"AIO's backup landed on the disk that was blank, in {second}")
machine(  # the suite answers again before the next check asks for it
    f"timeout 600 sh -c 'until echo n | {COMMAND} > /dev/null; do sleep 10; done'"
)
refused(blank, "Guarda las copias de seguridad actuales.")

expect(*run(DISCO, f"{windows}\n{blank}\n"), 1, FILE, "No se cambió nada.")
code, out = run(DISCO, f"{windows}\n{windows}\ns\n")
expect(code, out, 0, FILE, "RESPALDO", second)
if out.index(FILE) > out.index("Se borrará TODO"):
    sys.exit("the disk's file was shown only after its name was asked for")
if moved() == second:
    sys.exit("the backups did not move to the disk that was Windows's")
connect("libre")  # with no free disk the command asks for no name
refused(blank, "El servidor lo está usando")
if (copies(first), copies(second)) != (old, kept):
    sys.exit(f"the old copies in {first} and {second} are not the same files as before")
print(f"the backups go to {destination()}, and the old copies stay where they were")
