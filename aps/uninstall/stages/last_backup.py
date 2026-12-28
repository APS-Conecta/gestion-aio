# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Makes one last backup, when the person asked for it, with the suite closed and before anything else. AIO's own
CreateBackup.php makes it, in a container of its own from the mastercontainer's image: the mastercontainer has the suite's
turn or, from a release without one, is stopped, so that its night does not start. A backup takes the hours it takes: no
time limit ends one, and the person may stop one that hangs. When it fails, the uninstall waits for the person."""

import contextlib
import os
import re
import time
from pathlib import Path

import before
import front
import keep
import machine
import suite
import undo
from borg import LIMITED, unlock

from .close import DATABASE, SECONDS

NAME = "Hacer la última copia"
GO_ON = "Seguir sin la última copia"
CREATE = "/var/www/docker-aio/php/src/Cron/CreateBackup.php"
MAKER = "aps-conecta-last-backup"  # the container that runs it
SOCKET = "/var/run/docker.sock"
ANSWERS = 300  # seconds the database may take to answer once it starts again
STOPPING = 60  # and Borg's container to end: Borg is not told, but killed with it, and its lock stays
LOOK = 2  # seconds between two questions to it
NEVER_RAN = (
    "La copia no llegó a empezar. Revisa el registro con: journalctl -u aps-uninstall"
)
FAILED = f"La copia terminó con un error. Revisa su registro en el servidor con: sudo docker logs {suite.BORGBACKUP}"
STOPPED = "Detuviste la copia."
FULL = "No hay espacio suficiente para la copia. Libera espacio donde se guardan las copias."
UNWRITABLE = "No se pudo escribir en {}, donde se guardan las copias. Revisa su disco y sus permisos."
# What Borg says when there is no room and when the destination, as its container sees it, takes no file.
NO_ROOM = re.compile(
    r"insufficient free space|no space left on device|quota.* exceeded", re.IGNORECASE
)
NOT_WRITTEN = re.compile(
    r"(not permitted|permission denied|read-only file system|input/output error): '/mnt/borgbackup",
    re.IGNORECASE,
)


def last_good():
    """The last good backup, in a sentence; empty when nothing tells."""
    when = (before.known(before.last_backup) or (None,))[0]
    if when is None:
        return ""
    if not when:
        return "Todavía no hay ninguna copia."
    return f"Última copia: {when[0].lower()}{when[1:]}."


def borg():
    """The id of AIO's backup container, empty without one. Each run makes another, so it tells one run from the next."""
    shown = machine.listed(
        "ps", "--all", "--no-trunc", "--format", "{{.Names}} {{.ID}}"
    )
    return dict(line.split(" ", 1) for line in shown).get(suite.BORGBACKUP, "")


def create():
    """AIO stops the database, which leaves its export for the backup, and starts the backup container. Within the
    container a time limit ends a download that hangs."""
    image = machine.docker(
        "inspect", "--format", "{{.Image}}", suite.MASTERCONTAINER
    ).strip()
    group = str(os.stat(SOCKET).st_gid)  # AIO's web user reaches Docker through it
    machine.docker(
        *("run", "--rm", "--name", MAKER, "--pull", "never", "--no-healthcheck"),
        *("--volumes-from", suite.MASTERCONTAINER),
        *("--user", "www-data", "--group-add", group),
        *("--entrypoint", "sh", image, "-c", LIMITED, str(2 * SECONDS), "php", CREATE),
        timeout=None,
    )


def missing(place, remote, count):
    """Docker would make a missing folder, on whatever disk is there. `count` is how many backups AIO listed before the
    run, for one that fails empties the list."""
    if not remote and not os.path.isdir(place):
        raise machine.Stop(keep.GONE.format(place, "las copias de seguridad"))
    keep.check_there(place, count)


def stop(work):
    """Ends the backup under way, for the person who asked for it: the step then waits for what else they say."""
    work.copying = False
    # AIO's script is there only at the start
    with contextlib.suppress(suite.Unreachable):
        machine.docker("rm", "--force", MAKER)
    with contextlib.suppress(suite.Unreachable):
        machine.docker("stop", "--time", str(STOPPING), suite.BORGBACKUP)


def why(ran, place, remote):
    """Why that run of Borg failed, in our own words: its log is read here and goes nowhere."""
    log = suite.host(
        *("sh", "-c", 'docker logs --tail 500 "$1" 2>&1', "sh", ran), failed=FAILED
    )
    if NO_ROOM.search(log):
        return FULL
    if remote:
        reason = suite.remote_failure(log)
        return (
            FAILED if reason == "folder" else str(suite.remote_refusal(reason, remote))
        )
    return UNWRITABLE.format(place) if NOT_WRITTEN.search(log) else FAILED


def listed():
    return before.aio_data() / "backup_archives.list"


def mark(work):
    """Remembers how is, before a run, what take_back leaves as it was."""
    archives = listed().read_bytes() if listed().exists() else b""
    skip = Path(keep.files(), "skip.update")
    work.marks = (archives, None if skip.exists() else skip)
    work.remember()


def take_back(work):
    """Takes back what a run that failed leaves besides stopped containers: the mark that keeps the database waiting for
    it, the one that keeps Nextcloud from updating, and AIO's list of backups, which it empties when it cannot read
    them and which tells the uninstall that there are some."""
    archives, skip = work.marks
    if archives and not listed().read_bytes().strip():
        listed().write_bytes(archives)
    if skip:
        skip.unlink(missing_ok=True)
    dump = machine.mountpoint(suite.DUMP_VOLUME)
    (dump / "backup-is-running").unlink(missing_ok=True)
    work.marks = None


def clear(work):
    """What a backup that was cut or stopped left, for another to be made: its containers, its marks and Borg's lock,
    unless Borg is still there."""
    stop(work)
    # the step meets the same trouble, and tells it
    with contextlib.suppress(OSError, suite.Unreachable, machine.Stop):
        take_back(work)
        held = keep.settings()
        remote = held.get("borg_remote_repo", "")
        if suite.BORGBACKUP not in machine.running():
            unlock(keep.destination(held), remote, keep.key(held))


def open_database():
    """The database again: what is kept is exported from it. The step that needs it goes on without it if it stays
    silent."""
    machine.docker("start", DATABASE)
    until = time.monotonic() + ANSWERS
    while time.monotonic() < until:
        with contextlib.suppress(suite.Unreachable):
            return machine.docker("exec", DATABASE, "pg_isready", "--quiet")
        if DATABASE not in machine.running():
            return None  # it ended by itself
        time.sleep(LOOK)


def back_up(work):
    """It counts when a backup container that was not there before ran and ended well, whatever AIO's script says."""
    held = keep.settings()
    place, remote = keep.destination(held), held.get("borg_remote_repo", "")
    count = keep.listed()
    missing(place, remote, count)
    work.say("Haciendo la última copia de seguridad.")
    earlier = borg()
    mark(work)
    work.copying = True
    try:
        with contextlib.suppress(suite.Unreachable):  # the journal has what it said
            create()
        front.stay(work)
        ran = borg()
        if not work.copying:
            raise machine.Stop(STOPPED)
        if ran in ("", earlier):
            raise machine.Stop(NEVER_RAN)
        machine.docker("wait", ran, timeout=None)  # hours, with many files
        state = "{{.State.Status}} {{.State.ExitCode}}"
        ended = machine.docker("inspect", "--format", state, ran).strip()
        if not work.copying:
            raise machine.Stop(STOPPED)
        if ended.startswith("created"):
            raise machine.Stop(NEVER_RAN)
        if ended != "exited 0":
            missing(place, remote, count)
            raise machine.Stop(why(ran, place, remote))
    except Exception:
        if work.copying:
            take_back(work)
        else:  # the person stopped it
            clear(work)
        raise
    finally:
        work.copying = False
        open_database()
    work.marks = None
    work.say("La última copia terminó sin errores.")


def run(work):
    work.undo(undo.start, DATABASE)
    while NAME not in work.skipped:
        try:
            back_up(work)
            break
        except Exception as error:  # noqa: BLE001 whatever fails, the person decides
            text = f"{last_good()} Lo que no está en las copias queda solo en los archivos y en la copia de la base de datos."
            if work.pause(
                NAME, error, "Si sigues sin la última copia", text.strip(), GO_ON
            ):
                return
    work.still_closed()
