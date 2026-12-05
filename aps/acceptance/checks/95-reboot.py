#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The staff's files come back after a reboot: a staff member stores a file in their own files, which lands in AIO's
data folder (on the second disk when «Almacenamiento» moved it there), AIO's backup runs as its nightly job would and
leaves an archive in the backup destination, the machine reboots, and once it answers again that folder is mounted from
the same disk as before, the suite answers at its name and the file comes back, the same bytes. «IA local»'s containers,
Ollama's and the Speech model's, come back with the suite when the operator ticked it (17-install). The archive holds
that file and AIO's database dump but nothing of the home of «IA»'s Recordings account, where a Piece's Recording and
Transcript were placed before the backup (APS-Conecta/ia ADR 0005), while it holds the same Piece placed in a home
whose name only begins like it. It runs last: the reboot ends hardware.sh's sampler, whose peaks cover every stage
before it."""

import os
import posixpath
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
from browser import (NEXTCLOUD, aio_config, aio_file, as_person, data_folder, machine, person,  # noqa: E402
                     provisionador_state, suite_name)

USER, FILE = "prueba.reinicio", "reinicio.txt"
BODY = "Guardado antes de reiniciar el servidor.\n".encode()
BACK = 15 * 60  # seconds the machine, then the suite, may take to answer again
BOOT_ID = "/proc/sys/kernel/random/boot_id"  # new at every boot
RECORDINGS = "ia-grabaciones"  # «IA»'s Recordings account, whose home the backup skips
PIECE = ("files/1/1.wav", "files/1/1.txt")  # a Piece's Recording and Transcript in a home, Meeting 1's first Piece
NEIGHBOUR = f"{RECORDINGS}2"  # a home whose name only begins like the Recordings account's, which the backup keeps
ARCHIVED = "nextcloud_aio_volumes/nextcloud_aio_nextcloud_data"  # AIO's data folder as AIO's archive names it
DUMP = "nextcloud_aio_volumes/nextcloud_aio_database_dump/database-dump.sql"  # the database dump AIO's backup requires


def stored():
    """Whether the suite hands the staff member back the file they stored; False while it does not answer at all."""
    try:
        return as_person(USER, password, "GET", url) == (200, BODY)
    except OSError:
        return False


def rebooted():
    """Whether the machine runs a new boot, not the one before the reboot, and its Docker answers."""
    answer = subprocess.run([os.environ["MACHINE"], f"cat {BOOT_ID} && sudo docker info > /dev/null"],
                            capture_output=True, text=True, check=False)
    return answer.returncode == 0 and answer.stdout.strip() != boot


def until(answers, what):
    deadline = time.monotonic() + BACK
    while not answers():
        if time.monotonic() > deadline:
            sys.exit(f"{what} did not come back within {BACK // 60} minutes of the reboot")
        time.sleep(10)


suite = f"https://{suite_name()}"
url = f"{suite}/remote.php/dav/files/{USER}/{FILE}"
password = person(USER, "Prueba Reinicio")
status, _ = as_person(USER, password, "PUT", url, BODY)
if status not in (201, 204):
    sys.exit(f"{USER} could not store {FILE} in their own files: HTTP {status}")
folder, held = data_folder()
placed = [f"{home}/{path}" for home in (RECORDINGS, NEIGHBOUR) for path in PIECE]
for path in placed:  # as Nextcloud writes a home's files, in its data folder
    machine(f"{NEXTCLOUD} sh -c 'mkdir -p /mnt/ncdata/{posixpath.dirname(path)} && cat > /mnt/ncdata/{path}'",
            "Una pieza de una reunión.\n")
print(f"placed a Piece's Recording and Transcript in the homes {RECORDINGS} and {NEIGHBOUR}")

config = aio_config()
destination = config["borg_backup_host_location"]
print(f"running AIO's backup to {destination}, as its nightly job does, then starting the suite again")
machine("sudo docker exec --env DAILY_BACKUP=1 --env START_CONTAINERS=1 nextcloud-aio-mastercontainer /daily-backup.sh")
# AIO's archive list, written after each borg run: "<date>_<time>-nextcloud-aio,<when>" per suite archive
archives = [line for line in aio_file("backup_archives.list").splitlines() if "-nextcloud-aio," in line]
machine(f"sudo test -f {destination}/borg/config")
if not archives:
    sys.exit(f"AIO's backup to {destination} left no archive")
archive = archives[-1].split(",")[0]
print(f"AIO's backup left the archive {archive} in the Borg repository at {destination}/borg")
# The archive's paths under AIO's data folder and its database dump, listed by Borg from the image AIO's backup ran,
# with AIO's backup encryption password on stdin only
image = machine("sudo docker inspect --format '{{.Config.Image}}' nextcloud-aio-borgbackup").strip()
listed = machine(f"sudo sh -c 'IFS= read -r BORG_PASSPHRASE && export BORG_PASSPHRASE && exec docker run --rm "
                 f"--env BORG_PASSPHRASE --volume {destination}:/mnt/borgbackup --entrypoint borg {image} "
                 f"list --short /mnt/borgbackup/borg::{archive} {ARCHIVED} {DUMP}'",
                 config["secrets"]["BORGBACKUP_PASSWORD"] + "\n")
held_back = {line.removeprefix(f"{ARCHIVED}/") for line in listed.splitlines()}
recorded = sorted(path for path in held_back if path.startswith(f"{RECORDINGS}/"))
kept = [f"{USER}/files/{FILE}", *(path for path in placed if path.startswith(f"{NEIGHBOUR}/")), DUMP]
if recorded or not set(kept) <= held_back:
    sys.exit(f"the archive {archive} ({image}) holds {len(recorded)} paths in {RECORDINGS}'s home, {recorded}, and "
             f"lacks {sorted(set(kept) - held_back)}: it must hold none of the first and all of {kept}")
print(f"the archive {archive} ({image}) holds nothing in {RECORDINGS}'s home and holds {kept}")

boot = machine(f"cat {BOOT_ID}").strip()
machine(f"sudo test -f {folder}/{USER}/files/{FILE}")
print(f"{FILE} lies in AIO's data folder {folder}, on {held[0]} mounted at {held[1]}; rebooting")

subprocess.run([os.environ["MACHINE"], "sudo systemctl reboot"], capture_output=True, check=False)
until(rebooted, "The machine, rebooted, with Docker,")
now = data_folder()
if now != (folder, held):
    sys.exit(f"after the reboot AIO's data folder is {now[0]} on {now[1]}, not {folder} on {held}")
until(stored, f"{FILE}, from the suite at {suite},")
print(f"after the reboot {held[0]} is mounted at {held[1]} again, the suite answers at {suite} and {FILE} is there")
if provisionador_state().get("ai"):  # «IA local», on since «Revisar» (17-install), comes back as the suite does
    for container in ("nextcloud-aio-ollama", "nextcloud-aio-speech"):
        back = machine(f"sudo docker inspect -f '{{{{.State.Status}}}}' {container}").strip()
        if back != "running":
            sys.exit(f"{container} is {back} after the reboot, not running: «IA local» must come back with the suite")
    print("«IA local»'s containers, the Speech model's among them, came back with the suite")
