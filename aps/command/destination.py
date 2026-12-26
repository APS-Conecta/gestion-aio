# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where AIO's backup goes, for «Administración de la suite»: AIO's route for the suite app
(php/src/Controller/ApsSuiteController.php) runs this on the server itself (on-server.sh), and reads the JSON it prints.

  list  {"places": [...]}: the backup folder, then each backup disk the server mounts at boot, which the install or the
        repair command prepared, each with its free bytes and why it cannot take the backup, null when it can
  move  tests the destination that standard input names, {"folder": <one listed>} or {"ssh": {"host", "port", "user",
        "folder"}}, and then sends AIO's backup there: {"destination": <it>}, or {"refused": <why, in Spanish>} with
        everything as it was, and AIO's public "key" when the other computer refused

Standard input is what a person typed: the Provisionador's allow-list (steps/backups.py) reads it before any command
does. The Provisionador's suite port tests the destination and hands it to AIO, as at the install. Nothing moves the old
copies. It exits with 1, and prints nothing, when the server or AIO cannot be read."""

import contextlib
import json
import signal
import subprocess
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "provisionador")]
import copies
import disks
import suite
from steps.backups import BACKUP_FOLDER, COPIES, remote
from steps.storage import disk_name

BUNDLE = Path("/opt/aps-conecta/gestion")  # the installed one
TESTING = (
    240  # seconds a test may take; the suite app waits longer (aps/suite/lib/Aio.php)
)

NIGHT = "La ventana nocturna está en curso. Espera a que termine y vuelve a intentarlo."
GONE = "Ese destino ya no está en este servidor, o no tiene espacio. Elige otro."
NOT_WRITTEN = "No se pudo escribir en {}. Revisa que el disco siga conectado y vuelve a intentarlo."
NOT_TESTED = "No se pudo terminar de probar el destino nuevo. Vuelve a intentarlo en unos minutos."
NOT_MOVED = "AIO no guardó el destino nuevo. Vuelve a intentarlo en unos minutos."


class Refused(Exception):
    """The reason, in Spanish, why the backup's destination stays."""


class Server(suite.Suite):
    """The suite port, with the Borg image of AIO's last backup, which the server holds without internet."""

    def borg_image(self):
        held = subprocess.run(
            ["docker", "container", "inspect", "-f", "{{.Image}}", suite.BORGBACKUP],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        ).stdout.strip()
        return held or super().borg_image()


def places(port):
    listed = [
        (BACKUP_FOLDER, None, disk)
        if disk["system"]
        else (f"{disk['mounted']}/{COPIES}", disk_name(disk), disk)
        for disk in port.disks()
        if disk["system"]
        or (disk["mounted"] and disk["at_boot"])
        and Path(disk["mounted"], COPIES).is_dir()
    ]
    return [
        {
            "folder": folder,
            "disk": name,
            "free": disk["free"],
            "reason": disks.reasons(disk)["backups"]
            or (disks.NO_ROOM if disk["free"] < disks.FLOORS["backup"] else None),
        }
        for folder, name, disk in listed
    ]


def ours(port, folder):
    """Whether this server's key opens the copies in the folder; Unreachable when Borg could not say."""
    env = {
        "BORG_REPO": f"/copies/{copies.BORG}",
        "BORG_PASSPHRASE": port.mastercontainer("php", "-r", suite.BACKUP_ENCRYPTION),
    }
    said = port.borg(
        *("borg", "--bypass-lock", "list", "--short"),
        env=env,
        volumes=(f"{folder}:/copies:ro",),
    )
    if (
        said
        and "passphrase" not in said.lower()
        and suite.remote_failure(said) != "empty"
    ):
        print(f"borg list: {said[-2000:]}", file=sys.stderr)
        raise suite.Unreachable(NOT_TESTED)
    return said is None


def on_this_server(port, folder):
    """The folder, tested: with this server's own copies, which go on there, or beside another server's, which stay."""
    if folder not in [one["folder"] for one in places(port) if not one["reason"]]:
        raise Refused(GONE)
    target, more = folder, 1
    while Path(target, copies.BORG).exists() and not ours(port, target):
        more += 1
        target = f"{folder}-{more}"
    try:
        return target, port.writable(target)
    except suite.Unreachable as failed:
        raise Refused(NOT_WRITTEN.format(target)) from failed


def not_at_night(port):
    lock = f"{suite.AIO_DATA}/daily_backup_running"
    if port.mastercontainer("sh", "-c", f"[ ! -e {lock} ] || echo night"):
        raise Refused(NIGHT)


def late(*_):
    raise suite.Unreachable(NOT_TESTED)


def move(port, asked):
    not_at_night(port)
    signal.signal(signal.SIGALRM, late)
    signal.alarm(TESTING)
    if "ssh" in asked:
        try:
            target = remote(asked["ssh"])
        except ValueError as refused:
            raise Refused(str(refused)) from refused
        key = port.ssh_key()
        try:
            kept = port.reachable(target)
        except suite.RemoteRefusal as refused:
            return {"refused": str(refused), "key": key}
    else:
        target, kept = on_this_server(port, asked.get("folder"))
    signal.alarm(0)
    not_at_night(port)
    held = None
    with contextlib.suppress(suite.Unreachable):  # what AIO holds says if it took it
        port.back_up(target, kept)
        held = target  # AIO said it did, should what it holds not be read
    try:
        held = port.backup_settings()[0]
    except suite.Unreachable:
        if held is None:
            raise
    if held != target:
        raise Refused(NOT_MOVED)
    return {"destination": target}


def main(arguments):
    suite.IMAGES = BUNDLE / "images.lock"
    port = Server(BUNDLE / "services.json")
    try:
        if arguments == ["list"]:
            answer = {"places": places(port)}
        else:
            answer = move(port, json.load(sys.stdin))
    except Refused as refused:
        answer = {"refused": str(refused)}
    except suite.Unreachable as failed:
        print(f"{arguments[0]}: {failed}", file=sys.stderr)
        if arguments == ["list"]:
            return 1
        answer = {"refused": NOT_TESTED}
    print(json.dumps(answer))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
