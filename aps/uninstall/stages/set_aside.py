# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sets aside what is kept: it exports the database, moves the staff's files and the backups to the uninstall's folder
on the disk that holds each, and leaves the backups' key and a note beside them. Of a database that gives no copy it
moves the last export that the suite made and the database's own folder. Nothing is copied and nothing is deleted.
When nothing is kept on this server, its folder is in root's home, for the report. The step before it, which cannot be
taken back, first asks `check` whether it can be done."""

import os
import stat
import subprocess

import keep
import machine
import notes
import suite
import undo

from . import last_backup
from .close import DATABASE

NAME = "Apartar lo que conservas"
DUMP = 'pg_dump {} --username "$POSTGRES_USER" "$POSTGRES_DB"'
# A row of a Nextcloud's database, which AIO looks for in its own export (Containers/postgresql/start.sh).
MARK = b"Name: oc_appconfig; Type: TABLE; Schema: public; Owner:"
SILENT = "La base de datos no se pudo copiar: se conserva como está."
NOT_PRIVATE = "{} no quedó cerrado para los otros usuarios del servidor."
MISSING = "{} no está donde se dejó, así que no se quitó nada."


def check(work):
    """What is kept and where, in `work.plan`; it raises why something cannot be set aside."""
    named = (work.centre, work.address)
    work.plan = keep.plan(work.delete, named=named)
    if work.plan.database and not answers(work):
        work.plan = keep.plan(work.delete, exports=False, named=named)


def emptied():
    """Whether the database's container would empty its folder as it starts (Containers/postgresql/start.sh)."""
    export, folder = map(machine.mountpoint, (suite.DUMP_VOLUME, keep.DATABASE_VOLUME))
    marks = (export / "initial-cleanup-done", folder / "PG_VERSION")
    return not all(mark.exists() for mark in marks)


def answers(work):
    """Whether the database gives a copy; one that is stopped is started for it."""
    dump = ("exec", DATABASE, "bash", "-c", DUMP.format("--schema-only"))
    try:
        if DATABASE not in machine.running():
            if emptied():
                return False
            work.undo(undo.stop, DATABASE)
            last_backup.open_database()
        return MARK.decode() in machine.docker(*dump, failed=SILENT)
    except suite.Unreachable:
        return False


def export(work, file):
    """The database's copy, as pg_dump writes it, in a file that only root reads; whether it is whole."""
    work.undo(undo.unlink, file)
    file.unlink(missing_ok=True)  # one that was cut
    with open(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as copy:
        run = subprocess.run(
            ["docker", "exec", DATABASE, "bash", "-c", DUMP.format("")],
            stdout=copy,
            stderr=subprocess.PIPE,
            check=False,
        )
    with open(file, "rb") as copy:
        whole = run.returncode == 0 and any(MARK in line for line in copy)
    if not whole:
        print(f"pg_dump: {run.stderr[-2000:]!r}")
        file.unlink()
    return whole


def moved(work, thing):
    """Whether it is where it is set aside."""
    folder = work.places.get(thing.place)
    return bool(folder) and os.path.lexists(folder / thing.name)


def move(work, thing, folder):
    """One move, never a copy: across filesystems the kernel refuses it. An empty folder takes the place of a volume's,
    which Docker needs to remove the volume or to start the suite again. One that was cut goes on where it was."""
    target = folder / thing.name
    if target.parent != folder and not target.parent.exists():
        work.undo(undo.rmdir, target.parent)
        target.parent.mkdir(mode=0o700)
    if not moved(work, thing):
        mode = stat.S_IMODE(os.stat(thing.source).st_mode)
        work.undo(undo.move, target, thing.source, mode)
        os.rename(thing.source, target)
    if thing.source.name == "_data":
        thing.source.mkdir(exist_ok=True)
    # its folder closed it to the server's other users
    os.chmod(target, stat.S_IMODE(os.stat(target).st_mode) & 0o770)
    return target


def write(work, file, text):
    work.undo(undo.unlink, file)
    suite.write_root_only(file, text)
    held = file.stat()
    if held.st_mode & 0o077 or held.st_uid != os.geteuid():
        raise machine.Stop(NOT_PRIVATE.format(file))


def run(work):
    plan = work.plan
    work.things = []

    def folder(place):
        made = work.places.get(place)
        if not made or not made.exists():
            if not place.exists():
                work.undo(undo.rmdir, place)
            made = made or next(machine.free_names(place, plan.folder))
            work.places[place] = made
            work.undo(undo.rmdir, made)
            machine.new_folder(made)
        return made

    folder(plan.home)  # the report's, whatever is kept
    if plan.database:
        work.say("Haciendo una copia de la base de datos.")
        # one that was cut finds it stopped
        there = not work.resumed or answers(work)
        plan.database = there and export(work, folder(plan.home) / notes.DATABASE)
        if not plan.database:
            plan.as_it_is = []
    as_it_is = plan.as_it_is is not None
    if (plan.database or as_it_is) and DATABASE in machine.running():
        work.undo(undo.start, DATABASE)
        undo.stop(DATABASE)
    if as_it_is and not any(moved(work, thing) for thing in plan.as_it_is):
        work.say(SILENT)
        # looked at once it is stopped: AIO may have made another export then
        plan.as_it_is = keep.database_as_it_is(plan.zone)
        work.remember()
    if plan.files:
        size = work.kept.size(plan.files.source)
        target = move(work, plan.files, folder(plan.files.place))
        work.keep(target, "Archivos del personal", size)
    if plan.database:
        work.keep(folder(plan.home) / notes.DATABASE, "Copia de la base de datos")
    for thing in plan.as_it_is or ():
        target = move(work, thing, folder(thing.place))
        work.keep(target, notes.database(target, plan.zone))
    for number, thing in enumerate(plan.backups):
        target = move(work, thing, folder(thing.place))
        others = number or plan.remote  # AIO's list counts the other computer's
        count = "" if others else str(plan.count)
        name = "Otras copias de seguridad" if others else "Copias de seguridad"
        work.keep(target.parent, name, count)
    keyed = [thing.place for thing in plan.backups]
    keyed += [plan.home] if plan.remote else []
    for place in dict.fromkeys(keyed):
        file = folder(place) / notes.KEY
        write(work, file, f"{keep.key(keep.settings())}\n")
        work.keep(file, "Clave de las copias")
    for made in work.folders if plan.kept() else ():
        write(work, made / notes.NOTE, notes.note(work, made))
        work.keep(made / notes.NOTE, "Qué es cada cosa")
        made.chmod(0o755)
        (made / notes.NOTE).chmod(0o644)
    os.sync()
    for kept in work.things:
        if not kept["path"].exists():
            raise machine.Stop(MISSING.format(kept["path"]))
    work.safe = True
    for made in work.folders if plan.kept() else ():
        work.say(f"Lo que se conserva quedó en {made}.")
