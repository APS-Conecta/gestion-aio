# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""AIO's own nightly backup, to the backup destination the operator chose on «Almacenamiento»: the backup folder on this
server, the aps-conecta/copias folder of the backup disk, which «Almacenamiento» mounted for good, or a repository on
another computer over SSH. The destination is tested first, so «Listo» never comes with a backup that cannot be made: a
file written in the folder and removed at once, or the other computer reached with AIO's key and Borg alone. A
repository of AIO's already there goes on, as the one a restored server's copy came from. After
«Listo» «Administración de la suite» owns the destination and the time: an upgrade keeps the ones AIO holds,
the destination untested.
AIO gets the time only once the install is done, as «Listo» comes: its nightly backup stops the suite, so at 06:00 UTC
during an install it would cut Nextcloud's first install short for good, or stop Nextcloud under the steps then running.
AIO's automatic updates are on too, unless an administrator paused them, here or on the server a restored copy is of,
whose time stays too: AIO's nightly job
(Containers/mastercontainer/daily-backup.sh) then keeps the containers on the release's pins, and the suite app
updates the store's apps (aps/suite/lib/BackgroundJob/UpdateStoreApps.php)."""

import re

from steps.storage import BACKUP_GONE, backup_disk, point

NAME = "Copias de seguridad"
NEEDS = ("storage",)
BACKUP_FOLDER = "/var/backups/aps-conecta"  # the backup folder: the backup destination on the system disk
BACKUP_TIME = "06:00"  # UTC, as AIO's clock runs: 02:00 or 03:00 in continental Chile
BACKUP_WINDOW_END = "06:30"  # UTC: the first backup has ended and the suite is back (aps/acceptance/backup_window.py waits for it)
COPIES = "aps-conecta/copias"  # the backup's folder on a backup disk, beside the staff's files folder
WRITTEN = "Copia de seguridad: se pudo escribir en {}."
REACHED = "Copia de seguridad: {} responde por SSH con Borg."
KEPT = "Copia de seguridad: sigue en {}, donde AIO la guarda."
NOT_A_COMPUTER = (
    "Indica el otro computador de la copia de seguridad: su nombre o dirección, su puerto SSH (de 1 a "
    "65535), el usuario y la carpeta del repositorio, sin espacios ni «..»."
)
HOST = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]*")  # a host's name or IPv4 address
USER = re.compile(r"[A-Za-z0-9._-]+")
REPOSITORY = re.compile(
    r"[A-Za-z0-9._/~-]+"
)  # /path, ./repo as hosting services name it, or ~/path
DIFFERS = (
    "AIO guarda la copia de seguridad en {} a las {} UTC, no en {} a las {} UTC. Presiona «Reintentar»; si vuelve "
    "a ocurrir, contacta a APS Conecta."
)


def remote(ssh):
    """The remote repository, ssh://user@host:port/folder, the other computer's fields make, as Borg names it; raises
    ValueError, NOT_A_COMPUTER, for fields that make none."""
    fields = ssh if isinstance(ssh, dict) else {}
    host, port, user, folder = (
        fields.get(key) for key in ("host", "port", "user", "folder")
    )
    if not (
        isinstance(host, str)
        and HOST.fullmatch(host)
        and type(port) is int
        and 0 < port < 65536
        and isinstance(user, str)
        and USER.fullmatch(user)
        and isinstance(folder, str)
        and REPOSITORY.fullmatch(folder)
        and ".." not in folder.split("/")
    ):
        raise ValueError(NOT_A_COMPUTER)
    folder = (
        folder if folder.startswith(("/", "./", "~")) else f"./{folder}"
    )  # a bare folder is in the user's home
    return f"ssh://{user}@{host}:{port}{folder if folder.startswith('/') else '/' + folder}"


def held_destination(suite, upgrade):
    """At an upgrade, the backup destination AIO holds, which «Administración de la suite» owns since «Listo»; None otherwise, and when AIO
    holds none."""
    return suite.backup_settings()[0] if upgrade else None


def destination(context):
    """Where the operator chose on «Almacenamiento» that AIO's nightly backup goes: a folder on this server or a remote
    repository; raises LookupError when the backup disk is gone."""
    ssh = (context.backups or {}).get("ssh")
    if ssh:
        return remote(ssh)
    disk = backup_disk(context)
    return f"{point(disk)}/{COPIES}" if disk else BACKUP_FOLDER


def run(context):
    if held := held_destination(context.suite, context.upgrade):
        context.log(KEPT.format(held))
        return None
    try:
        target = destination(context)
    except LookupError:
        return [BACKUP_GONE]
    kept = False
    if target.startswith("ssh://"):
        context.suite.ssh_key()  # made when AIO has none yet, so the test and AIO's backup use it
        kept = context.suite.reachable(target)
        context.log(REACHED.format(context.backups["ssh"]["host"]))
    else:
        kept = context.suite.writable(target)
        context.log(WRITTEN.format(target))
    context.suite.back_up(target, kept)
    return None


def finish(context):
    try:
        target = held_destination(context.suite, context.upgrade) or destination(
            context
        )
    except LookupError:
        return [BACKUP_GONE]
    # a window an administrator moved stays, here or on the server a copy is of
    night = context.night or {"time": BACKUP_TIME, "updates": True}
    wanted = target, context.suite.backup_settings()[1] or night["time"]
    context.suite.nightly_backup(wanted[1], night["updates"])
    held = context.suite.backup_settings()
    return [DIFFERS.format(*held, *wanted)] if held != wanted else None
