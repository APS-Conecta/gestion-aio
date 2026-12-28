# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Qué conservar»: where the staff's files and the backups are, what they take, and where each is set aside or that it
is deleted, as the person says. The files are where Nextcloud's container has them, a folder on a disk or a volume of
Docker's; the backups are AIO's repository, where its settings say, and any that the suite left before in a place of its
own or that is in a folder that goes whole. Nothing here changes the server, but for the suite's disks: one that is not
mounted is mounted, if it can be."""

from __future__ import annotations

import json
import os
import re
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import added
import before
import borg
import copies
import machine
import names
import suite
from steps.backups import BACKUP_FOLDER

DU_SECONDS = 60  # what counting the staff's files may take
FILES_VOLUME = "nextcloud_aio_nextcloud_data"
DATABASE_VOLUME = "nextcloud_aio_database"
DATABASE_FOLDER = "base-de-datos"  # what is kept of it as it is, by its name
EXPORT = (
    "database-dump.sql"  # AIO's own, each time the database stops (postgresql/start.sh)
)
# Where Nextcloud's container has the staff's files on this server, and the volume that holds them, if one does.
MOUNT = '{{range .Mounts}}{{if eq .Destination "/mnt/ncdata"}}{{.Source}}{{end}}{{end}}'
UNREAD = (
    "No se pudo leer la configuración de la suite, que dice dónde están las copias."
)
GONE = "No se encuentra {}, donde están {}. Revisa que su disco esté conectado."
OPTIONS = "El volumen {} de Docker usa opciones propias, y así sus archivos no se pueden mover."
WHOLE_DISK = (
    "{} ocupa un disco entero, y lo que conservas en ese disco se eliminaría también. Para desinstalar la suite hay "
    "que eliminar los archivos y las copias de seguridad."
)
FILES, BACKUPS = "files", "backups"  # what the person may ask to delete
EARLIER = "copias anteriores"  # those that AIO does not list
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
    as_it_is: list | None = (
        None  # what is kept of one that gives no copy, maybe nothing
    )
    home: Path | None = None  # the place of the database's copy and the notes
    gone_files: Path | None = None  # the staff's files, to delete
    gone_backups: list = field(default_factory=list)  # the repositories to delete
    gone_remote: str = ""  # the repository on another computer, to delete
    others: list = field(default_factory=list)  # another server's repositories, left
    own: str = ""  # the repository that AIO uses on this server, empty without one
    # what earlier uninstalls kept in a folder that goes whole, which stays
    earlier: list = field(default_factory=list)
    docker: str = ""  # why Docker stays, empty when it goes (added.why_docker_stays)

    def things(self):
        """What is moved."""
        files = [self.files] if self.files else []
        return [*files, *(self.as_it_is or ()), *self.backups]

    def old(self, repositories):
        """Those that are not the one that AIO uses, which are named by their path."""
        return [folder for folder in repositories if str(folder) != self.own]

    def kept(self):
        """Whether anything is kept."""
        return bool(
            self.files or self.database or self.as_it_is or self.backups or self.remote
        )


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


def there(folder, what):
    """The path of a folder of this server, without links."""
    source = Path(os.path.realpath(folder))
    if not source.is_dir():
        raise machine.Stop(GONE.format(folder, what))
    return source


def thing(folder, name, what):
    """The Thing that a folder of this server is."""
    source = there(folder, what)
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


def database_as_it_is(zone):
    """What is kept of a database that gives no copy: the last export that the suite made of it, by its date, and its own
    folder."""
    volumes, found = machine.volumes(), []
    if suite.DUMP_VOLUME in volumes:
        export = Path(os.path.realpath(volume_folder(suite.DUMP_VOLUME)), EXPORT)
        if export.is_file() and export.stat().st_size:
            made = datetime.fromtimestamp(export.stat().st_mtime, zone)
            found.append((export, f"{DATABASE_FOLDER}-{made:%Y-%m-%d}.sql"))
    if DATABASE_VOLUME in volumes:
        folder = Path(os.path.realpath(volume_folder(DATABASE_VOLUME)))
        if folder.is_dir() and os.listdir(folder):
            found.append((folder, DATABASE_FOLDER))
    return [Thing(source, machine.place_for(source), name) for source, name in found]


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


def inside(files):
    """What must not be lost in the folders that the uninstall removes whole (machine.not_to_lose): the repositories, and
    what earlier uninstalls kept; and why Docker stays, whose folders go with it. The staff's files, in the folder
    `files`, have an answer of their own; and what Docker holds goes or stays by its own name."""
    record = before.known(machine.installed) or {}
    going, besides = [*names.FOLDERS], [os.path.realpath(files)] if files else []
    docker = added.why_docker_stays(record)
    if not docker:
        with_docker = added.folders(record)
        going += with_docker
        # where Docker and containerd have what the images and the containers hold
        driver = machine.docker("info", "--format", "{{.Driver}}").strip()
        layers = (driver, f"io.containerd.snapshotter.v1.{driver}")
        besides += [f"{one}/{held}" for one in with_docker for held in layers]
        listed = machine.listed("volume", "ls", "--format", "{{.Name}}")
        besides += [f"{with_docker[0]}/volumes/{name}" for name in listed]
    found, earlier = [], []
    for folder in going:
        held, kept = machine.not_to_lose(folder, besides)
        found += held
        earlier += kept
    return found, earlier, docker


def repositories(place, inside):
    """The folders with a Borg repository: the backup destination's, always the first, those in the suite's own places,
    on each disk that it mounted too, and those `inside` a folder that goes whole."""
    own = [*machine.numbered(BACKUP_FOLDER), *machine.copies_folders()]
    places = [place, *own]
    found = [f"{os.path.realpath(p)}/{copies.BORG}" for p in places if p]
    return [f for f in dict.fromkeys([*found, *inside]) if os.path.isdir(f)]


def elsewhere(held):
    """The repository on another computer, empty without one."""
    remote = held.get("borg_remote_repo", "")
    return remote if copies.elsewhere(remote) else ""


def set_backups_aside(made, found):
    """The backups' Things in the plan, those of one disk side by side."""
    places = []
    for repository in dict.fromkeys(map(os.path.realpath, found)):
        backup = thing(repository, "copias/borg", "las copias de seguridad")
        if backup.place in places:  # another repository on the same disk
            backup.name = f"copias-{places.count(backup.place) + 1}/borg"
        places.append(backup.place)
        made.backups.append(backup)


def foreign(repository, own, opened_by):
    """Whether it is another server's: neither `own`, the one that AIO uses, nor one that its key opens."""
    return repository != own and not borg.opens(repository, opened_by)


def delete_backups(made, found, opened_by):
    """In the plan, the repositories to delete. Another server's stay."""
    for repository in found:
        machine.nothing_inside(repository)
        others = foreign(repository, made.own, opened_by)
        (made.others if others else made.gone_backups).append(Path(repository))


def plan(delete=(), exports=True, named=None):
    """What is set aside and where, and what is deleted: `delete`, of FILES and BACKUPS; `exports`, whether the database
    gives a copy; `named`, the centre and its address, when they were asked before the address was released. machine.Stop says why something cannot be, and then nothing is uninstalled."""
    held = settings()
    centre, address = named or before.named(before.known(before.read, before.WIZARD))
    zone = before.zone(held)
    made = Plan(centre or "", address or "", zone, "")
    folder = files()
    if folder and FILES in delete:
        made.gone_files = there(folder, "los archivos del personal")
        machine.nothing_inside(made.gone_files)
    elif folder:
        made.files = thing(folder, "archivos", "los archivos del personal")
    place = destination(held)
    made.count = listed()
    check_there(place, made.count)
    made.own = place and f"{os.path.realpath(place)}/{copies.BORG}"
    held_inside, made.earlier, made.docker = inside(folder)
    found = repositories(place, held_inside)
    if BACKUPS in delete:
        made.gone_remote = elsewhere(held)
        delete_backups(made, found, key(held))
    else:
        made.remote = elsewhere(held)
        # one that nobody can tell whose it is now is kept with the rest
        made.others = [
            Path(repository)
            for repository in held_inside
            if before.known(foreign, repository, made.own, key(held))
        ]
        set_backups_aside(made, [f for f in found if Path(f) not in made.others])
        if (made.backups or made.remote) and not key(held):
            raise machine.Stop(NO_KEY)
    made.database = FILES not in delete and (
        bool(folder) or suite.NEXTCLOUD in machine.containers()
    )
    if made.database and not exports:
        made.database, made.as_it_is = False, database_as_it_is(zone)
    if made.files:
        made.home = made.files.place
    elif made.database or made.as_it_is:
        made.home = machine.place_for(os.path.realpath(before.aio_data().parent.parent))
    elif made.backups:
        made.home = made.backups[0].place
    else:
        made.home = machine.normal(machine.HOME / machine.KEPT)
    places = [made.home, *(backup.place for backup in made.backups)]
    for gone in filter(None, (made.gone_files, *made.gone_backups)):
        if any(machine.within(place, gone) for place in places):
            raise machine.Stop(WHOLE_DISK.format(gone))
    slug = re.fullmatch(r"([a-z0-9-]+)\..+", address or "")
    made.folder = "-".join(
        [
            machine.SET_ASIDE if made.kept() else "desinstalacion",
            f"{datetime.now(zone):%Y-%m-%d}",
            *(slug.groups() if slug else ()),
        ]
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
    """What the page tells of what is there, and what the person answered; the sizes and the disks are asked once."""

    TOLD = ("sizes", "disks", "last", "delete")  # what outlives a cut

    def __init__(self):
        self.sizes, self.disks = {}, {}
        self.last = None  # whether to make a last backup, once the person said
        self.delete = ()  # what the person asked to delete, of FILES and BACKUPS
        self.connecting, self.connected = threading.Lock(), False

    def told(self):
        # another page may be asking meanwhile
        return {
            name: dict(held) if isinstance(held := getattr(self, name), dict) else held
            for name in self.TOLD
        }

    def connect_disks(self):
        """Before the first look at what is there, and never after it: a disk's copies get the answer that the page
        told."""
        with self.connecting:
            if not self.connected:
                machine.connect_disks()
                self.connected = True

    def size(self, folder):
        if folder not in self.sizes:
            self.sizes[folder] = before.known(size, folder) or ""
        return self.sizes[folder]

    def on(self, folder):
        """The disk of a folder, or the folder when this server does not tell."""
        if folder not in self.disks:
            self.disks[folder] = before.known(disk, folder) or str(folder)
        return self.disks[folder]

    def suite_disks(self):
        """The disks that the suite mounted, each with its name."""
        return [
            (
                disk,
                self.on(disk.folder)
                if disk.mounted
                else f"el disco con identificador {disk.id}",
            )
            for disk in machine.suite_disks()
        ]

    def files(self, folder):
        """The staff's files, by what they take and their disk."""
        return f"{self.size(folder) or 'Están'} en {self.on(folder)}"

    def backups(self, count, remote, repositories):
        """The backups, by their number and where they are; empty without any."""
        here = " y en ".join(dict.fromkeys(self.on(folder) for folder in repositories))
        if remote:
            also = f"; también hay copias en {here}" if here else ""
            return f"{counted(count)} en otro computador, {remote}{also}"
        return f"{counted(count) if count else EARLIER} en {here}" if here else ""

    def offers_last(self):
        """Whether a last backup can be made: AIO has where to put it, and the suite works and is whole."""
        if suite.MASTERCONTAINER not in machine.containers():
            return False
        held = settings()
        address = before.named(before.known(before.read, before.WIZARD))[1]
        place = destination(held) or held.get("borg_remote_repo")
        return bool(place) and before.works(address)

    def choose(self, last, delete):
        """The person's answers; anything but a list of what may be deleted deletes nothing."""
        given = delete if isinstance(delete, list) else []
        self.delete = tuple(what for what in (FILES, BACKUPS) if what in given)
        offered = BACKUPS not in self.delete and before.known(self.offers_last)
        self.last = last is True if offered else None
        return {"ok": True}

    def facts(self):
        """«Qué conservar»: what there is of each, and what keeps the page from telling it."""
        self.connect_disks()
        try:
            held, folder = settings(), files()
            if folder:
                folder = there(folder, "los archivos del personal")
            place, count = destination(held), listed()
            check_there(place, count)
            remote = elsewhere(held)
            found = repositories(place, inside(folder)[0])
            backups = self.backups(count, remote, found)
            # whether it is offered while the backups are kept, for the page to show it as the person chooses
            last = self.last is not False if self.offers_last() else None
        except (machine.Stop, suite.Unreachable) as error:
            return {"refused": str(error)}
        return {
            "files": self.files(folder) if folder else "No hay archivos",
            "backups": backups or "No hay ninguna copia",
            "remote": bool(remote),
            "last": last,
            "delete": self.delete,
        }
