# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The part of «sudo aps-conecta disco» that touches the server's disks. aps-conecta.sh asks the questions and runs this
on the server itself, with its own Python and tools, one command at a time:

  list                 the free disks, one line each; nothing when there is none
  show <disk>          `use <uuid>` for a disk with a compatible format or `erase <seal>` for any other; then what it holds
  erase <disk> <seal>  erases the disk and formats it, unless anything of what `show` sealed changed; its new UUID
  use <disk> <uuid>    mounts the disk for good, tests it and sends AIO's backup there

A disk is a whole drive, by its name (sdb). The Provisionador's suite port says which one is the system disk, what a
compatible format is and how a disk is mounted for good. The rest is refused: a disk in use, one that belongs to an
array, an encrypted volume or a pool, and one that cannot be read whole. It answers in Spanish; the exit code is 0,
UNCHANGED when it refused and left everything as it was, or 1 when a change stopped half-way."""

import contextlib
import errno
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "provisionador")]
import disks
import suite
from steps.backups import COPIES

UNCHANGED = 10
SERVICES = Path("/opt/aps-conecta/gestion/services.json")  # the installed bundle's
COLUMNS = "NAME,PATH,TYPE,SIZE,RO,TRAN,MODEL,SERIAL,WWN,FSTYPE,LABEL,UUID,PTUUID,PARTUUID,MOUNTPOINT"
# This container's image, seen from the server, for the one tool a server may lack.
IMAGE = os.environ.get("APS_IMAGE", "/")
# The filesystems mounted read-only to show their files; NTFS's are listed by the image's ntfsls, because Debian's kernel
# does not read them.
MOUNTED = {**suite.READ_ONLY, "exfat": "ro", "vfat": "ro"}
# What a disk of an array, an encrypted volume or a pool carries, whether the server has it open or not; swap is none.
MEMBERS = (suite.NOT_FILESYSTEMS - {"swap"}) | {"BitLocker", "bcache", "drbd"}
SHOWN = 15  # the names shown of each partition
EDGE = 2**20  # the bytes read at each end of a disk and of each of its partitions
FORMATTING = 60 * 60  # seconds mkfs may take on a big, slow disk

UNKNOWN = "No hay un disco con ese nombre en este servidor."
SYSTEM = "Es el disco del sistema."
FILES = "Guarda los archivos del personal."
BACKUP = "Guarda las copias de seguridad actuales."
IN_USE = "El servidor lo está usando, o lo monta en cada inicio."
WRITE_PROTECTED = "Está protegido contra escritura."
MEMBER = "Es parte de un conjunto de discos o de un volumen cifrado."
SMALL = "Es demasiado pequeño: se necesitan {} GB."
UNREAD = "No se pudo leer entero. Desconéctalo, vuelve a conectarlo y prueba de nuevo."
NO_ROOM = (
    "Tiene un formato compatible, así que no se borra, pero necesita {} GB libres."
)
TWIN = "Es una copia exacta de otro disco de este servidor. Desconecta uno de los dos."
FAILED = "No se pudieron leer los discos de este servidor o los ajustes de la suite."
CHANGED = "El disco cambió desde que se mostró su contenido."
HALF = (
    "El disco quedó a medio borrar: lo que tenía se perdió. Revisa que siga conectado y vuelve a ejecutar: "
    "sudo aps-conecta disco"
)
NOT_WRITTEN = "No se pudo montar el disco o escribir en él."
NOT_MOVED = "El contenedor maestro no aceptó el lugar nuevo."
STAY = "Las copias siguen donde estaban."
UNSURE = (
    "El contenedor maestro no responde y no se sabe si aceptó {}. El disco queda montado. Ejecuta: sudo "
    "aps-conecta"
)
MOVED = "Desde la próxima noche, las copias de seguridad se guardan en {}."
KEPT = "Las copias anteriores siguen en {}."
SHEET = "Anota el lugar nuevo en tu hoja de recuperación. La clave es la misma."


class Refused(Exception):
    """The reason, in Spanish, why a disk is left as it is."""


def clean(text):
    """A name read from a disk, without what could move a terminal's cursor."""
    return "".join(c if c.isprintable() else "?" for c in text)


def size(count):
    count = int(count)
    amount, unit = (count / 10**12, "TB") if count >= 10**12 else (count / 10**9, "GB")
    return f"{amount:.1f} {unit}".replace(".", ",")


def label(drive):
    usb = " (USB)" if drive["tran"] == "usb" else ""
    model = clean((drive["model"] or "Disco").strip())
    return f"{drive['name']}: {model}, {size(drive['size'])}{usb}"


def parts(drive):
    """The drive and everything on it, the drive last."""
    return [part for child in drive.get("children") or [] for part in parts(child)] + [
        drive
    ]


def kind(part):
    """The format the part's own bytes show, None for none; Refused when they show more than one, or another one than
    the system knows of."""
    probe = subprocess.run(
        ["blkid", "--probe", "--output", "export", part["path"]],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    found = dict(line.split("=", 1) for line in probe.stdout.splitlines())
    if probe.returncode not in (0, 2) or found.get("TYPE") != (part["fstype"] or None):
        raise Refused(UNREAD)
    return part["fstype"]


def edges(part):
    """The first and last bytes of the part, opened as only a part nobody uses can be: the kernel refuses it to a disk
    that is mounted, or that swap, LVM, RAID or encryption hold."""
    try:
        with open(
            os.open(part["path"], os.O_RDONLY | os.O_EXCL), "rb", buffering=0
        ) as device:
            first = device.read(EDGE)
            end = device.seek(0, os.SEEK_END)
            device.seek(max(0, end - EDGE))
            return first + device.read(EDGE)
    except OSError as error:
        raise Refused(IN_USE if error.errno == errno.EBUSY else UNREAD) from error


class Server:
    """The server's disks, as one command finds them."""

    def __init__(self):
        self.port = suite.Suite(SERVICES)
        self.backup = self.port.backup_settings()[0]
        self.filesystems = self.port.disks()
        self.roles = {
            found["drive"]: SYSTEM for found in self.filesystems if found["system"]
        }
        for folder, role in ((self.port.files_folder(), FILES), (self.backup, BACKUP)):
            if (folder or "").startswith("/"):
                self.roles.setdefault(
                    disks.holder(self.filesystems, f"{folder}/"), role
                )
        listed = suite.host(
            "lsblk", "--json", "--bytes", "--output", COLUMNS, failed=UNREAD
        )
        self.drives = {
            drive["name"]: drive
            for drive in json.loads(listed)["blockdevices"]
            if drive["type"] == "disk" and not drive["path"].startswith("/dev/zram")
        }

    def free(self, name):
        """The drive, once everything on it was found unused and readable; Refused otherwise."""
        drive = self.drives.get(name)
        if drive is None:
            raise Refused(UNKNOWN)
        if drive["path"] in self.roles:
            raise Refused(self.roles[drive["path"]])
        held = parts(drive)
        if any(
            part["mountpoint"] or part["type"] not in ("disk", "part") for part in held
        ) or any(found["at_boot"] for found in self.on(drive)):
            raise Refused(IN_USE)
        if any(part["ro"] in (True, "1") for part in held):
            raise Refused(WRITE_PROTECTED)
        if int(drive["size"]) < disks.FLOORS["backup"]:
            raise Refused(SMALL.format(disks.FLOORS["backup"] // 10**9))
        for part in held:
            edges(part)
            if kind(part) in MEMBERS:
                raise Refused(MEMBER)
        return drive

    def on(self, drive):
        """The filesystems on the drive, as the port lists them."""
        return [found for found in self.filesystems if found["drive"] == drive["path"]]

    def compatible(self, drive):
        """The filesystem that takes the backup as it is, the one with the most free space; None when none on the drive
        has a compatible format. Refused when one has it and cannot take the backup: it is not erased either."""
        found = [one for one in self.on(drive) if one["filesystem"] in disks.LINUX]
        if any(one["free"] is None for one in found):
            raise Refused(UNREAD)
        best = disks.most_free(found)
        if best and best["free"] < disks.FLOORS["backup"]:
            raise Refused(NO_ROOM.format(disks.FLOORS["backup"] // 10**9))
        if best and sum(best["id"] == one["id"] for one in self.filesystems) > 1:
            raise Refused(TWIN)
        return best


def names(part):
    """The names at the top of the part's filesystem, folders with a slash; None when they cannot be read."""
    path, filesystem = part["path"], part["fstype"]
    if filesystem == "ntfs":
        listed = subprocess.run(
            ["chroot", IMAGE, "ntfsls", "--force", "--classify", path],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=60,
            check=False,
        )
        return None if listed.returncode else listed.stdout.splitlines()
    if filesystem not in MOUNTED:
        return None
    with suite.read_only(path, filesystem, MOUNTED[filesystem]) as folder:
        return folder and [
            entry.name + ("/" if entry.is_dir() else "") for entry in os.scandir(folder)
        ]


def contents(part):
    """What the part holds, as lines to show."""
    if not part["fstype"]:
        return (
            ["No se reconoce lo que contiene: puede tener datos."]
            if any(edges(part))
            else ["Sin formato y sin archivos a la vista."]
        )
    found = names(part)
    if found is None:
        return ["No se pudieron leer sus archivos: puede tener datos."]
    lines = sorted(clean(name) for name in found) or ["Sin archivos."]
    more = len(lines) - SHOWN
    return lines[:SHOWN] + ([f"… y {more} más"] if more > 0 else [])


def shown(drive):
    """The disk's size, its partitions and the files that can be read."""
    lines = [label(drive)]
    for part in parts(drive):
        if part is drive and drive.get("children"):
            continue
        name = f" «{clean(part['label'])}»" if part["label"] else ""
        lines.append(
            f"  {part['name']}: {size(part['size'])}, {part['fstype'] or 'sin formato'}{name}"
        )
        lines += [f"    {line}" for line in contents(part)]
    return "\n".join(lines)


def seal(drive):
    """What tells this disk, with what it holds, from any other and from itself after a change: its identity, the kernel's
    number of this connection where it gives one, its partitions, what `show` printed and the bytes at every edge."""
    connection = Path("/sys/class/block", drive["name"], "diskseq")
    mark = hashlib.sha256(json.dumps(drive, sort_keys=True).encode())
    mark.update(connection.read_bytes() if connection.exists() else b"")
    mark.update(shown(drive).encode())
    for part in parts(drive):
        mark.update(edges(part))
    return mark.hexdigest()


def list_free():
    server = Server()
    for name in server.drives:
        try:
            drive = server.free(name)
            found = server.compatible(drive)
        except Refused:
            continue
        print(
            f"  {label(drive)}.",
            f"Formato {found['filesystem']}: se usa sin borrar nada."
            if found
            else "Hay que borrarlo para usarlo.",
        )


def show(name):
    server = Server()
    drive = server.free(name)
    found = server.compatible(drive)
    print(f"use {found['id']}" if found else f"erase {seal(drive)}")
    print(shown(drive))


def udev(*command):
    """Have udev, and so lsblk, catch up with what changed on the disk; without it the next reading refuses the disk."""
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        subprocess.run(["udevadm", *command], timeout=120, check=False)


def erase(name, sealed):
    # Held open while it is checked again and erased, the name stays this disk's: one connected in its place gets another.
    with open(Server().free(name)["path"], "rb"):
        server = Server()
        drive = server.free(name)
        if seal(drive) != sealed:
            raise Refused(CHANGED)
        path, every = drive["path"], [part["path"] for part in parts(drive)]
        uuid = ("blkid", "--probe", "--match-tag", "UUID", "--output", "value", path)
        try:
            suite.host("wipefs", "--all", *every, failed=HALF)
            udev("settle")
            suite.host("mkfs.ext4", "-q", path, failed=HALF, timeout=FORMATTING)
            print(suite.host(*uuid, failed=HALF).strip())
        except suite.Unreachable as failed:
            print(failed)
            return 1
    udev("trigger", "--action=change", "--settle", path)
    return 0


def use(name, uuid):
    server = Server()
    disk = server.compatible(server.free(name))
    if disk is None or disk["id"] != uuid:
        raise Refused(CHANGED)
    port, point = server.port, f"{suite.MOUNTS}/{uuid}"
    try:
        port.mount(disk)
        folder, more = f"{point}/{COPIES}", 1
        while os.path.exists(f"{folder}/borg"):  # older copies, or another server's
            more += 1
            folder = f"{point}/{COPIES}-{more}"
        port.writable(folder)
    except suite.Unreachable:
        return undo(port, disk, point, NOT_WRITTEN)
    with contextlib.suppress(suite.Unreachable):  # what AIO holds says if it took it
        port.back_up(folder)
    try:
        held = port.backup_settings()[0]
    except suite.Unreachable:
        print(UNSURE.format(folder))
        return 1
    if held != folder:
        return undo(port, disk, point, NOT_MOVED)
    print(MOVED.format(folder))
    if server.backup:
        print(KEPT.format(server.backup))
    print(SHEET)
    return 0


def undo(port, disk, point, reason):
    """The disk as it was before `use` mounted it, then `reason`."""
    try:
        port.unmount(disk, point)
    except suite.Unreachable as failed:
        print(reason, STAY, failed, sep="\n")
        return 1
    raise Refused(reason)


def main(arguments):
    command, *rest = arguments
    try:
        return {"list": list_free, "show": show, "erase": erase, "use": use}[command](
            *rest
        )
    except Refused as refused:
        reason = refused
    except (
        suite.Unreachable,
        OSError,
        ValueError,
        subprocess.SubprocessError,
    ) as error:
        print(f"{command}: {error}", file=sys.stderr)
        reason = FAILED
    print(reason, *([STAY] if command == "use" else []), sep="\n")
    return UNCHANGED


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
