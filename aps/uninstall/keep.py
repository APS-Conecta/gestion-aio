# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Qué conservar»: where the staff's files and the backups are, what they take and where each is set aside. The files
are where Nextcloud's container has them, a folder on a disk or a volume of Docker's; the backups are AIO's repository,
where its settings say, and any that the suite left before in a place of its own. Nothing here changes the server."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import before
import copies
import machine
import suite
from steps.backups import BACKUP_FOLDER

DU_SECONDS = 60  # what counting the staff's files may take
FILES_VOLUME = "nextcloud_aio_nextcloud_data"
# Where Nextcloud's container has the staff's files on this server, and the volume that holds them, if one does.
MOUNT = '{{range .Mounts}}{{if eq .Destination "/mnt/ncdata"}}{{.Source}}{{end}}{{end}}'
UNREAD = (
    "No se pudo leer la configuración de la suite, que dice dónde están las copias."
)
GONE = "No se encuentra {}, donde están {}. Revisa que su disco esté conectado."
OPTIONS = "El volumen {} de Docker usa opciones propias, y así sus archivos no se pueden mover."
NO_KEY = "No se encontró la clave de las copias de seguridad, y sin ella no se podrían abrir."


@dataclass
class Thing:
    """What is set aside with one move: `source` becomes `name` in the uninstall's folder at `place`."""

    source: Path
    place: Path
    name: str


@dataclass
class Plan:
    centre: str  # the centre's name, empty without one
    address: str  # the suite's, empty without one
    zone: object
    folder: str  # the name of the uninstall's folder, before any number
    files: Thing | None = None
    backups: list = field(default_factory=list)
    count: int = 0  # the backups AIO lists
    remote: str = ""  # the repository on another computer, which stays there
    database: bool = False  # whether there is one to export
    home: Path | None = None  # the place of the database's copy and the notes


def settings():
    """AIO's settings; none on a server where AIO never wrote them."""
    path = before.aio_data() / "configuration.json"
    try:
        return before.read(path) if path.exists() else {}
    except (OSError, ValueError) as error:
        raise machine.Stop(UNREAD) from error


def key(held):
    """What opens the backups, in AIO's settings. Only its own file ever says it."""
    return held.get("secrets", {}).get("BORGBACKUP_PASSWORD", "")


def destination(held):
    """The folder of this server where AIO keeps its backups, empty without one."""
    place = held.get("borg_backup_host_location", "")
    return volume_folder(place) if place and not place.startswith("/") else place


def volume_folder(name):
    options = machine.docker("volume", "inspect", "--format", "{{json .Options}}", name)
    if json.loads(options):
        raise machine.Stop(OPTIONS.format(name))
    return str(machine.mountpoint(name))


def thing(folder, name, what):
    """The Thing that a folder of this server is, its path without links."""
    source = Path(os.path.realpath(folder))
    if not source.is_dir():
        raise machine.Stop(GONE.format(folder, what))
    return Thing(source, machine.place_for(source), name)


def files():
    """The folder with the staff's files, empty when the suite never had any."""
    own = FILES_VOLUME in machine.volumes() and str(machine.mountpoint(FILES_VOLUME))
    if suite.NEXTCLOUD in machine.containers():
        folder = machine.docker("inspect", "--format", MOUNT, suite.NEXTCLOUD).strip()
    elif suite.FILES_FOLDER.exists():
        folder = suite.FILES_FOLDER.read_text(encoding="utf-8").strip()
    else:
        folder = own or ""
    if folder and folder == own:
        volume_folder(FILES_VOLUME)
    if os.path.isdir(folder) and not os.listdir(folder):
        return ""
    return folder


def listed():
    """How many backups AIO lists."""
    archives = before.aio_data() / "backup_archives.list"
    if not archives.exists():
        return 0
    lines = archives.read_text(encoding="utf-8").splitlines()
    return sum(1 for line in lines if line)


def check_there(place, count):
    """Raises when `count` backups are listed and the destination on this server has no repository: a disk that is
    disconnected can leave its mount point, an empty folder that takes files."""
    if place and count and not os.path.isfile(f"{place}/{copies.BORG}/config"):
        raise machine.Stop(GONE.format(place, "las copias de seguridad"))


def repositories(place):
    """The folders with a Borg repository: the backup destination's and the suite's own places."""
    places = [place, BACKUP_FOLDER, *machine.copies_folders()]
    found = [os.path.realpath(f"{p}/{copies.BORG}") for p in places if p]
    return [folder for folder in dict.fromkeys(found) if os.path.isdir(folder)]


def plan():
    """What is set aside and where; machine.Stop says why something cannot be, and then nothing is uninstalled."""
    held = settings()
    centre, address = before.named(before.known(before.read, before.WIZARD))
    zone = before.zone(held)
    slug = re.fullmatch(r"([a-z0-9-]+)\..+", address or "")
    day = f"{datetime.now(zone):%Y-%m-%d}"
    made = Plan(
        centre or "",
        address or "",
        zone,
        "-".join(["conservado", day, *(slug.groups() if slug else ())]),
    )
    folder = files()
    if folder:
        made.files = thing(folder, "archivos", "los archivos del personal")
    place = destination(held)
    if copies.elsewhere(held.get("borg_remote_repo", "")):
        made.remote = held["borg_remote_repo"]
    made.count = listed()
    check_there(place, made.count)
    places = []
    for repository in repositories(place):
        found = thing(repository, "copias/borg", "las copias de seguridad")
        if found.place in places:  # another repository on the same disk
            found.name = f"copias-{places.count(found.place) + 1}/borg"
        places.append(found.place)
        made.backups.append(found)
    if (made.backups or made.remote) and not key(held):
        raise machine.Stop(NO_KEY)
    made.database = bool(folder) or suite.NEXTCLOUD in machine.containers()
    if made.files or made.database or made.backups or made.remote:
        made.home = (
            made.files.place
            if made.files
            else machine.place_for(os.path.realpath(before.aio_data().parent.parent))
        )
    return made


def size(folder):
    """What a folder takes, in words; empty when it is not counted in time."""
    counted = suite.host(
        *("du", "--summarize", "--block-size=1", "--one-file-system", str(folder)),
        failed="",
        timeout=DU_SECONDS,
    )
    count, unit = int(counted.split()[0]), "GB"
    whole = round(count / 1e9)
    if whole < 1:
        whole, unit = max(1, round(count / 1e6)), "MB"
    return f"{whole:,} {unit}".replace(",", ".")


def disk(folder):
    """The disk a folder of this server is on, as «el disco ST4000VN006 (sdb)»."""
    above = [
        disk
        for disk in suite.Suite.disks()
        if disk["mounted"] and machine.within(folder, disk["mounted"])
    ]
    held = max(above, key=lambda disk: len(disk["mounted"]))
    return " ".join(
        part
        for part in ("el disco", held["model"], f"({Path(held['drive']).name})")
        if part
    )


def counted(number):
    return f"{number} {'copia' if number == 1 else 'copias'}"


class Kept:
    """What the page tells of what is kept, and what the person answered; the sizes and the disks are asked once."""

    def __init__(self):
        self.sizes, self.disks = {}, {}
        self.last = None  # whether to make a last backup, once the person said

    def size(self, folder):
        if folder not in self.sizes:
            self.sizes[folder] = before.known(size, folder) or ""
        return self.sizes[folder]

    def on(self, folder):
        """The disk of a folder, or the folder when this server does not tell."""
        if folder not in self.disks:
            self.disks[folder] = before.known(disk, folder) or str(folder)
        return self.disks[folder]

    def offers_last(self):
        """Whether a last backup can be made: AIO has where to put it, and the suite works."""
        held = settings()
        address = before.named(before.known(before.read, before.WIZARD))[1]
        place = destination(held) or held.get("borg_remote_repo")
        return bool(place) and before.works(address)

    def choose(self, last):
        self.last = last is True if before.known(self.offers_last) else None
        return {"ok": True}

    def facts(self):
        """«Qué conservar»: what there is of each, and what keeps it from being set aside."""
        try:
            made = plan()
            last = self.last is not False if self.offers_last() else None
        except (machine.Stop, suite.Unreachable) as error:
            return {"refused": str(error)}
        files, backups = "No hay archivos", "No hay ninguna copia"
        if made.files:
            files = f"{self.size(made.files.source) or 'Están'} en {self.on(made.files.source)}"
        here = self.on(made.backups[0].source) if made.backups else ""
        if made.remote:
            backups = f"{counted(made.count)} en otro computador, {made.remote}"
            backups += f"; también hay copias en {here}" if here else ""
        elif here:
            backups = f"{counted(made.count)} en {here}"
        return {"files": files, "backups": backups, "last": last}
