# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Restaurar una copia»: what the wizard says of the copies AIO's Borg made, or why it cannot open them or restore one.
The suite port brings them within reach without writing on their disk; this module looks at the folder, reads the
repository with Borg's own code in the thin Borg image, tells its failures apart, and has AIO restore the copy chosen.
Copies on another computer are read there over SSH, as an ssh:// repository: the look downloads the list of the copies
and the newest one's list of files up to its configuration.json, and of the files that one alone.

The dates, the sizes and the establishment come from the repository itself. Borg keeps each copy's size in the copy's
own record, and the newest copy's configuration.json holds the suite's address and, in the credential of that address,
the DEIS code. AIO's own list has only the dates, and `borg info`, the command that prints sizes, walks every file of
every copy. The copy to restore also gives its Nextcloud version and the Suite release that made it, from the code it
holds."""

import json
import re
import sys
from pathlib import Path
from xml.etree import ElementTree

BORG = "borg"  # AIO's repository, in the backup destination's folder
# Who writes to a repository: Borg's exclusive lock, and the file AIO's backup container obeys (backupscript.sh).
LOCKS = ("lock.exclusive", "aio-lockfile")
NAME = re.compile(
    r"([0-9]{4})([0-9]{2})([0-9]{2})_([0-9]{2})([0-9]{2})([0-9]{2})-nextcloud-aio"
)  # in UTC
ADDRESS = re.compile(r"[a-z0-9.-]{1,253}")
MOST = 366  # copies listed, newest first: more than AIO's retention keeps
# What an uninstall leaves on this server (CONTEXT.md, «Kept data»): each folder with copies, at the root of a disk or in
# /srv, and beside it their key and the note, whose second line says the centre and the date. The first folder has more to
# its name on a disk where the suite's own has that one (place_for, aps/uninstall/machine.py).
KEPT, KEPT_KEY_FILE, KEPT_NOTE = (
    f"aps-conecta*/conservado-*/copias*/{BORG}/config",
    "clave-de-las-copias.txt",
    "LEEME.txt",
)

NO_PLACE = "Elige dónde están las copias: un disco, una carpeta de este servidor, escrita desde «/», u otro computador."
DISK_GONE = "Ese disco ya no está en el servidor. Conéctalo y presiona «Volver a buscar discos»."
UNFIT = "Ese disco no se puede leer aquí: {}."
NO_KEY = "Escribe la clave de las copias, que está en la hoja de recuperación."
KEPT_GONE = "Esas copias ya no están en este servidor. Conecta su disco y presiona «Volver a buscar discos»."
KEPT_KEY = (
    "La clave guardada junto a estas copias falta o no las abre. Elige «Una carpeta de este servidor», escribe {} y la "
    "clave que está en la hoja de recuperación."
)
BUSY = "El asistente está abriendo unas copias. Espera a que termine."
STARTED = "Este servidor ya tiene su dirección: las copias se abren y se restauran antes, en un servidor sin instalar."
EMPTY = (
    "Ahí no hay ninguna copia: la carpeta no existe, está vacía o nunca se completó una copia en ella. Revisa en la hoja "
    "de recuperación dónde están, y que el disco o el computador sea el de las copias."
)
OTHER = (
    "Ahí hay archivos, pero no son copias de APS Conecta Gestión: los guardó otro programa u otro sistema. Revisa en la "
    "hoja de recuperación dónde están las copias."
)
WRONG_KEY = (
    "La clave no abre estas copias. Escríbela tal como está en la hoja de recuperación, y revisa que la hoja y las copias "
    "sean de la misma instalación."
)
LOCKED = (
    "Las copias están en uso: otro servidor está guardando una copia en ellas, o la última se cortó antes de terminar. "
    "Si el servidor anterior sigue encendido, espera a que termine y vuelve a intentarlo; si ya no funciona, contacta a "
    "APS Conecta. El asistente no quita ese bloqueo."
)
BY_HAND = "La página de AIO de este servidor ya abrió o restauró unas copias. Usa otro servidor, o contacta a APS Conecta."
NOT_OPENED = (
    "Este servidor no pudo abrir las copias. Revisa que el disco o el otro computador siga conectado, que haya internet y "
    "que Docker esté en marcha, y vuelve a intentarlo; si vuelve a ocurrir, contacta a APS Conecta."
)
RESTORING = "El asistente está restaurando una copia. Espera a que termine."
UNFINISHED = "La restauración de la copia no terminó. Repítela antes de seguir."
CONFIRM_LOST = "Marca que entiendes lo que se pierde al restaurar esa copia."
NOT_LISTED = "Esa copia ya no está entre las que hay ahí. Presiona «Buscar las copias» y elige una de la lista."
FILES_DISK = "Elige el disco para los archivos del personal."
FILES_DISK_GONE = "El disco elegido para los archivos del personal ya no está en el servidor. Conéctalo o elige otro."
SAME_DRIVE = (
    "Ese disco guarda las copias, y restaurar en él las pondría en riesgo. Elige otro disco para los archivos del "
    "personal."
)
NO_ROOM = (
    "No hay espacio para restaurar esa copia, que ocupa {} GB: el disco de los archivos del personal debe tener ese "
    "espacio libre, y el disco del sistema, otros {} GB para la suite. Libera espacio o elige otro disco."
)
NO_SIZE = "No se pudo leer cuánto espacio ocupa esa copia, y sin eso no se restaura. Elige otra fecha."
KEEP_DISK = (
    "La restauración que se cortó ya escribió en otro disco: elige el mismo, {}."
)
KEPT_DISK_GONE = (
    "El disco en que empezó la restauración ya no está en el servidor. Vuelve a conectarlo y presiona "
    "«Volver a buscar discos»."
)
TOO_OLD = (
    "Esa copia es de una versión anterior, con Nextcloud {}, y este asistente restaura copias desde Nextcloud {}: "
    "instala primero una versión de APS Conecta Gestión con el Nextcloud de la copia, restáurala ahí y después actualiza."
)
TOO_NEW = (
    "Esa copia es de una versión más nueva, con Nextcloud {}, y este asistente restaura copias hasta Nextcloud {}: "
    "instala primero la última versión de APS Conecta Gestión y restáurala ahí."
)
NEWER_RELEASE = (
    "Esa copia la hizo la versión {} de APS Conecta Gestión, y este asistente es de la {}, anterior: instala primero la "
    "versión de la copia, o una más nueva, y restáurala ahí."
)
BEFORE_ENTRANCE = (
    "Esa copia es de una versión anterior de APS Conecta Gestión, que este asistente no puede restaurar. Sigue con una "
    "instalación nueva, y si necesitas algo de la copia, contacta a APS Conecta."
)
NOT_OURS = "Las copias son de {}, una dirección que este asistente no puede entregar. Contacta a APS Conecta."
FILES_THERE = (
    "Ahí ya hay archivos de otra instalación de APS Conecta Gestión, y restaurar los borraría. Elige otro disco para "
    "los archivos del personal, o usa un servidor sin instalar."
)
CUT = (
    "La restauración se cortó antes de terminar. La copia sigue intacta: revisa que el disco o el computador de "
    "las copias esté conectado y repítela. Si vuelve a cortarse, contacta a APS Conecta."
)
UNREADABLE = (
    "Son copias hechas con Borg, pero no se pudieron leer: el disco o las copias pueden estar dañados. Revisa la "
    "conexión del disco o del otro computador y vuelve a intentarlo; si vuelve a ocurrir, contacta a APS Conecta."
)
# Borg's exit codes, as its errors name them (exit_mcode), and what each means for the operator: the wrong passphrase; a
# lock held on another computer; another program's repository (an Attic one, none at all, a format AIO's Borg does not
# read); and a key kept outside the repository, where AIO never keeps it.
WHY = {52: WRONG_KEY, 73: LOCKED, 11: OTHER, 15: OTHER, 16: OTHER, 42: OTHER}

# In the thin Borg image, with the passphrase in BORG_PASSPHRASE and, for an ssh:// repository, SSH's command in BORG_RSH:
# the repository $argv[1]'s copies with their sizes, from the newest one the suite's address and DEIS code and, from the
# chosen one, when there is one, its Nextcloud version and its Suite app's, as JSON. The rest of configuration.json,
# secrets all of it, stays in the container. It reads those two copies' file lists up to the last file it needs, the
# whole list when one is missing, and one record of every other copy.
READ = r"""
import json, re, sys
from argparse import Namespace
from borg.archive import Archive
from borg.helpers import Error, Location, Manifest
from borg.logger import setup_logging
from borg.remote import RemoteRepository
from borg.repository import Repository

path, name, config, most, code, suite, chosen = sys.argv[1:]

def text(copy, *wanted):
    "Each wanted file's text, in one reading of the copy's list of files, which another computer sends."
    held = {}
    for item in copy.iter_items(lambda item: item.path in wanted):
        held[item.path] = b"".join(copy.pipeline.fetch_many([chunk.id for chunk in item.chunks]))
        if len(held) == len(wanted):
            break
    return [held.get(path, b"{}") for path in wanted]

setup_logging()
where = Location(path)
options = Namespace(rsh=None, remote_path=None, debug_topics=[], upload_ratelimit=None, upload_buffer=None)
try:
    # another computer's lock is waited for one second, as Borg's own commands do
    with RemoteRepository(where, lock_wait=1, args=options) if where.proto == "ssh" else Repository(path) as repository:
        manifest, key = Manifest.load(repository, Manifest.NO_OPERATION_CHECK)
        copies = {
            found: Archive(repository, key, manifest, found)
            for found in sorted(
                (found for found in manifest.archives if re.fullmatch(name, found)),
                reverse=True,
            )[: int(most)]
        }
        held = json.loads(text(next(iter(copies.values())), config)[0]) if copies else {}
        php, info = text(copies[chosen], code, suite) if chosen in copies else (b"", b"")
        version = re.search(rb"OC_VersionString = '([0-9]+[.][0-9.]+)'", php)
        release = re.search(rb"<version>([^<]+)</version>", info)
        print(json.dumps({
            "archives": len(manifest.archives),
            "copies": [[found, copy.metadata.get("size")] for found, copy in copies.items()],
            "address": held.get("domain"),
            "code": held.get("secrets", {}).get("ACMEDNS_USERNAME"),
            "version": version[1].decode() if version else None,
            "release": release[1].decode() if release else None,
        }))
except Error as error:
    print(error.get_message(), file=sys.stderr)
    sys.exit(error.exit_mcode)
"""
CONFIG = "nextcloud_aio_volumes/nextcloud_aio_mastercontainer/data/configuration.json"
CODE = "nextcloud_aio_volumes/nextcloud_aio_nextcloud/version.php"
# The Suite app's version is its release's (aps/images/nextcloud/Dockerfile).
SUITE_APP = (
    "nextcloud_aio_volumes/nextcloud_aio_nextcloud/apps/aps_suite/appinfo/info.xml"
)
# A Suite release, as its tag or as the Suite app names it: a test build's prefix, and its number.
RELEASE = re.compile(r"v?(0\.0\.0-ci\.)?([0-9]+(?:\.[0-9]+)*)")


class Unopened(Exception):
    """The copies cannot be opened; the Spanish message says why."""


def nothing(seen):
    """Unopened, for a place that holds no copy, once the journal has where the look ended and the names there."""
    print(f"copies: no copy found: {seen}", file=sys.stderr)
    return Unopened(EMPTY)


def elsewhere(place):
    """Whether the place is a repository on another computer, ssh://user@host:port/folder."""
    return isinstance(place, str) and place.startswith("ssh://")


def opened(suite, place, folders, key, chosen=""):
    """The copies the place holds, as `found` gives them, with the version and the release of the `chosen` archive, once
    Borg read them with the key and AIO's own test opened them too; Unopened, or Unreachable when this server could not
    look. For copies on another computer AIO's test, which downloads every copy's list of files, waits for the restore."""
    with suite.copies_view(place, folders) as folder:
        if elsewhere(place):
            return found(*suite.read_copies(folder, key, chosen))
        try:
            look(folder)
        except OSError as error:
            print(f"copies: {error}", file=sys.stderr)
            raise Unopened(UNREADABLE) from error
        read = found(*suite.read_copies(folder, key, chosen))
        suite.test_copies(folder, key)
    return read


def restore(suite, place, folders, key, archive, begin):
    """AIO's own restore of that archive, once nobody writes to the copies and AIO's test opened them; `begin` is called
    right before anything on this server is overwritten. AIO's community containers and its night (`suite.night`), as the
    copy has them."""
    with suite.copies_view(place, folders) as folder:
        if elsewhere(place):
            found(*suite.read_copies(folder, key))
        else:
            look(folder)
        suite.test_copies(folder, key)
        begin()
        return suite.restore(archive), suite.night()


def contents(folder):
    """The names in the folder, a Path, but the one a Linux filesystem makes in its own root."""
    return {path.name for path in folder.iterdir()} - {"lost+found"}


def look(folder):
    """Unopened unless the folder, a Path, holds a Borg repository that nobody is writing to. Borg alone cannot say it:
    every AIO signs its locks as the same host (BORG_HOST_ID), so AIO's Borg takes another server's lock for a dead one
    of its own and removes it."""
    held = contents(folder)
    repository = folder / BORG
    unused = repository.is_dir() and not any(repository.iterdir())
    if not held or held == {BORG} and unused:
        raise nothing(f"no repository in the folder, which holds {sorted(held)}")
    config = repository / "config"
    mark = b"[repository]"
    if not config.is_file():
        raise Unopened(OTHER)
    with config.open("rb") as text:
        if text.read(len(mark)) != mark:
            raise Unopened(OTHER)
    if any((repository / lock).exists() for lock in LOCKS):
        raise Unopened(LOCKED)


def runs_on():
    """The first and the last Nextcloud major a copy may bring. AIO starts a restored suite on the copy's own Nextcloud,
    and this release's Suite app, which goes into it then, runs on the ones its info.xml declares (aps/suite, or suite/
    in the bundle)."""
    info = Path(__file__).resolve().parents[1] / "suite/appinfo/info.xml"
    declared = ElementTree.parse(info).find("dependencies/nextcloud")
    return int(declared.get("min-version")), int(declared.get("max-version"))


def newer(made, own):
    """Whether the Suite release `made` is newer than `own`. Between a test build and a release neither is: a test build
    is numbered below every release and holds what the last one does. Nor is a name that is no release's."""
    made, own = RELEASE.fullmatch(made), RELEASE.fullmatch(own)
    if not (made and own) or made[1] != own[1]:
        return False
    made, own = ([int(part) for part in tag[2].split(".")] for tag in (made, own))
    return made > own


def carried_on(version, release, own):
    """Unopened unless this release, whose tag is `own`, carries on a copy with that Nextcloud version that the Suite
    release `release` made; None is one from before the Suite app, and so from before the Entrance."""
    if not version:
        raise Unopened(UNREADABLE)
    if release is None:
        raise Unopened(BEFORE_ENTRANCE)
    if newer(release, own):
        raise Unopened(NEWER_RELEASE.format(release, own.removeprefix("v")))
    major = int(version.partition(".")[0])
    first, last = runs_on()
    if major < first:
        raise Unopened(TOO_OLD.format(major, first))
    if major > last:
        raise Unopened(TOO_NEW.format(major, last))


def reading(repository, chosen=""):
    """The command that reads the repository in the thin Borg image, and the version and the release of the `chosen`
    archive."""
    return (
        "python3",
        "-c",
        READ,
        repository,
        NAME.pattern,
        CONFIG,
        str(MOST),
        CODE,
        SUITE_APP,
        chosen,
    )


def found(code, printed):
    """What `reading` found, by its exit code and what it printed: the copies, newest first, each with the archive's
    name, its time and the bytes it takes restored, the suite's address and DEIS code, and the chosen copy's Nextcloud
    version and Suite release, None without one; Unopened otherwise. Nothing of it is taken as ours before it looks like
    ours: any other text or type is another system's."""
    if code:
        raise Unopened(WHY.get(code, UNREADABLE))
    read = json.loads(printed)
    if not read["archives"]:
        raise nothing("Borg's repository holds no archive")
    address, code = read["address"], read["code"]
    if not (
        read["copies"]
        and isinstance(address, str)
        and ADDRESS.fullmatch(address)
        and isinstance(code, str)
    ):
        raise Unopened(OTHER)
    return {
        "copies": [
            {
                "archive": name,
                "time": "{}-{}-{}T{}:{}:{}Z".format(*NAME.fullmatch(name).groups()),
                "size": size if isinstance(size, int) else None,
            }
            for name, size in read["copies"]
        ],
        "address": address,
        "code": code,
        "version": read["version"],
        "release": read["release"],
    }
