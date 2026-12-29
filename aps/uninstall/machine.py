# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the uninstall does to this server, as root: it moves what is kept, within one filesystem, and removes one thing
at a time, by its exact name (names.py). A thing that cannot go raises why, in Spanish, and stays."""

import contextlib
import itertools
import os
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

import names
import suite
from steps.backups import COPIES
from steps.storage import FOLDER as FILES

MOUNTINFO = Path("/proc/self/mountinfo")
SRV = Path("/srv")  # where data of the system's own filesystem is set aside
HOME = Path.home()  # root's, for the report when nothing is kept on this server
KEPT = (
    "aps-conecta"  # the folder that holds each uninstall's, at the root of a filesystem
)
# The same where KEPT would be one of the suite's own folders; the wizard finds both (copies.KEPT).
KEPT_APART = f"{KEPT}-conservado"
SET_ASIDE = "conservado"  # how the name of one with something kept starts
SILENT = "Docker no responde."
HELD = "Docker no dejó quitarlo: puede que otro programa de este servidor lo use."
UNSAFE = "Se dejó, porque lo que se conserva no quedó a salvo."
FULL = "Todavía tiene datos, así que se dejó."
LINKED = "Es un enlace a otra carpeta, así que se dejó."
MOUNTED = "Tiene un disco montado dentro, así que se dejó."
OTHERS = "No está vacía, así que se dejó."
UNKNOWN_DATA = "No tiene la marca de los datos de la suite, así que se dejó."
HELD_DISK = "No se pudo desconectar."
PART = (
    "Una parte no se pudo eliminar. Revisa el registro con: journalctl -u aps-uninstall"
)
INSIDE = "{} tiene otro disco montado dentro, en {}."
UNSEEN = "No se pudo revisar qué hay en {}."
HOLDS = "Se queda, porque guarda lo que no se elimina: {}."
REPOSITORY = b"[repository]"  # how the file `config` of a Borg repository starts
WAITS = 3600  # seconds that the Entrance waits for the other program's open connections
# What an Entrance that was killed leaves in the kernel goes, with its own code (aps/images/entrance/entrance.py).
CLEAR = "import entrance; entrance.clear(); entrance.clear_firewall(lambda port: True)"


class Stop(Exception):
    """Why the suite is not uninstalled, for the person."""


class Stays(Exception):
    """Why a thing is not removed, for the person."""


class Spared(Exception):
    """Why a thing is left on purpose, for the person: somebody else needs it, or it holds what must not be lost."""


def docker(*command, failed=SILENT, timeout=120):
    return suite.host("docker", *command, failed=failed, timeout=timeout)


def installed():
    """What the one command added to this server (CONTEXT.md, «Installed record»), empty from a release without it."""
    record = names.STATE / "installed"
    lines = record.read_text(encoding="utf-8").split() if record.exists() else []
    return dict(line.split("=", 1) for line in lines)


# --- What is kept


def mounts():
    """Where something is mounted, a folder of the same filesystem too."""
    listed = MOUNTINFO.read_text(encoding="utf-8").splitlines()
    return [
        re.sub(r"\\([0-7]{3})", lambda code: chr(int(code[1], 8)), line.split()[4])
        for line in listed
    ]


def within(path, folder):
    return f"{path}/".startswith(f"{str(folder).rstrip('/')}/")


def mount_of(path):
    """The mount point of the filesystem a path without links is on."""
    return max((point for point in mounts() if within(path, point)), key=len)


def nothing_inside(folder):
    """Raises Stop when another disk is mounted inside the folder."""
    for point in mounts():
        if within(point, folder) and point != str(folder):
            raise Stop(INSIDE.format(folder, point))


def normal(place):
    """The place where the uninstall makes its folder, unless something that is no folder of root's is there."""
    if place.is_symlink() or (place.exists() and not place.is_dir()):
        raise Stop(f"{place} no es una carpeta normal.")
    if place.exists() and place.stat().st_uid != os.geteuid():
        raise Stop(f"{place} es de otro usuario de este servidor.")
    return place


def whole_folders():
    """The folders of the suite's that go with all they hold."""
    return names.FOLDERS + names.DOCKER_FOLDERS + names.CONTAINERD_FOLDERS


def goes(place):
    """Whether that place, there or not, is a folder that the uninstall removes, by another path too."""
    above = place.parent
    return above.is_dir() and any(
        folder.name == place.name
        and folder.parent.is_dir()
        and folder.parent.samefile(above)
        for folder in (*whole_folders(), *names.EMPTIED)
    )


def place_for(source):
    """The folder where what is at `source` can be set aside with a move: KEPT, at the root of its filesystem or, on
    the system's own, under SRV; KEPT_APART where the uninstall removes that one. No other that it removes can hold it:
    one with a filesystem mounted inside stays (remove_folder). It raises Stop when no move can take it there. Nothing is
    made."""
    source = str(source)
    if source in mounts():
        raise Stop(f"{source} es un disco montado ahí mismo, y así no se puede mover.")
    nothing_inside(source)
    root = mount_of(source)
    srv = os.path.realpath(SRV)
    if root == "/" and mount_of(srv) == "/":
        root = srv
    place = Path(root, KEPT)
    place = normal(Path(root, KEPT_APART) if goes(place) else place)
    there = next(folder for folder in (place, *place.parents) if folder.exists())
    if there.stat().st_dev != os.stat(source).st_dev:
        raise Stop(f"{source} y {place} están en discos distintos.")
    return place


def free_names(place, name):
    """The paths a folder of that name may take there: the name and then, with a number, the ones after it."""
    return (
        place / (name if n == 1 else f"{name}-{n}")
        for n in itertools.count(1)
        if not os.path.lexists(place / (name if n == 1 else f"{name}-{n}"))
    )


def new_folder(folder):
    """A folder that was not there, which only root opens until all is in it."""
    folder.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    folder.mkdir(mode=0o700)


# --- What goes


def listed(*command):
    return [line for line in docker(*command).splitlines() if line]


def only(wanted, there):
    """The suite's names among those that are there, in the lists' order."""
    there = set(there)
    return [name for name in wanted if name in there]


def containers():
    return only(names.CONTAINERS, listed("ps", "--all", "--format", "{{.Names}}"))


def ids():
    """The id of each of the server's containers, by its name: one that is made anew has another."""
    shown = listed("ps", "--all", "--no-trunc", "--format", "{{.Names}} {{.ID}}")
    return dict(line.split(" ", 1) for line in shown)


def running():
    """The suite's containers that run."""
    return only(names.CONTAINERS, listed("ps", "--format", "{{.Names}}"))


def volumes():
    return only(names.VOLUMES, listed("volume", "ls", "--format", "{{.Name}}"))


def networks():
    return only(names.NETWORKS, listed("network", "ls", "--format", "{{.Name}}"))


def seen_images():
    """What Docker calls each image, its tag or, without one, its digest, and whether it is the suite's."""
    fields = "{{.Repository}} {{.Tag}} {{.Digest}} {{.ID}}"
    for line in listed("image", "ls", "--digests", "--no-trunc", "--format", fields):
        repository, tag, digest, image = line.split(" ")
        ours = (
            repository in names.IMAGES
            or (
                repository in names.PINNED_IMAGES
                and (
                    digest in names.PINNED_IMAGES[repository]
                    # as Containers/mastercontainer/release-before.sh tags the images it keeps
                    or tag == f"release-before-{image.removeprefix('sha256:')[:12]}"
                )
            )
        )
        if ours and repository in names.PINNED_IMAGES and digest != "<none>":
            yield f"{repository}@{digest}", ours
        elif tag != "<none>":
            yield f"{repository}:{tag}", ours
        elif digest != "<none>":
            yield f"{repository}@{digest}", ours
        elif not ours:
            yield image, ours


def images():
    return list(dict.fromkeys(name for name, ours in seen_images() if ours))


def mountpoint(volume):
    return Path(
        docker("volume", "inspect", "--format", "{{.Mountpoint}}", volume).strip()
    )


def of_entrance(name):
    return re.split("[:@]", name)[0] in names.ENTRANCE


def end_entrance():
    """Has the Entrance let go of 443 and 80 at once and end with the last connection of another program that goes through
    it, or after WAITS. The first that runs waits for the connections of the version before too, which need its rules.
    Then none of its rules is left, also of one that was killed."""
    there = only(names.ENTRANCE, containers())
    up = only(there, running())
    if up:
        # one that cannot take it ends as it does with any stop
        with contextlib.suppress(suite.Unreachable):
            wait = f"echo {WAITS} > /run/entrance.wait"
            docker("exec", up[0], "sh", "-c", wait)
        # it ends by itself: Docker's own limit, a minute later, would leave its rules
        limit = WAITS + 60
        docker("stop", "--time", str(limit), up[0], failed=HELD, timeout=limit + 60)
    if up[1:]:
        docker("stop", *up[1:], failed=HELD)
    if there:
        image = docker("inspect", "--format", "{{.Image}}", there[0]).strip()
        docker(
            *("run", "--rm", "--network", "host", "--cap-add", "NET_ADMIN"),
            *("--workdir", "/opt/entrance", "--entrypoint", "python3"),
            *(image, "-c", CLEAR),
            failed=HELD,
        )


def remove_container(name):
    docker("rm", "--force", "--volumes", name, failed=HELD)


def remove_volume(name):
    if name in names.DATA_VOLUMES:
        folder = mountpoint(name)
        if folder.is_dir() and any(folder.iterdir()):
            raise Stays(FULL)
    docker("volume", "rm", name, failed=HELD)


def units():
    return [name for name in names.UNITS if os.path.lexists(names.UNITS_FOLDER / name)]


def remove_unit(name):
    failed = "El sistema no dejó detenerlo."
    suite.host("systemctl", "disable", "--now", name, failed=failed)
    (names.UNITS_FOLDER / name).unlink()


def files():
    return [str(file) for file in names.SECRETS + names.FILES if os.path.lexists(file)]


def folders():
    return [str(folder) for folder in names.FOLDERS if os.path.lexists(folder)]


def kept_in(place):
    """What earlier uninstalls kept in that folder, when it is one of theirs."""
    if os.path.basename(place) not in (KEPT, KEPT_APART) or not os.path.isdir(place):
        return []
    held = (f"{place}/{name}" for name in sorted(os.listdir(place)))
    return [one for one in held if Path(one).name.startswith(f"{SET_ASIDE}-")]


def is_repository(folder):
    if not os.path.isfile(f"{folder}/config"):  # a pipe would never answer
        return False
    try:
        with open(f"{folder}/config", "rb") as config:
            return config.read(len(REPOSITORY)) == REPOSITORY
    except OSError as error:
        return unseen(error)


def unseen(error):
    """Nobody may take for empty what cannot be read; what went meanwhile, as while the suite runs, is not there."""
    if not isinstance(error, FileNotFoundError):
        raise Stop(UNSEEN.format(error.filename)) from error


def not_to_lose(folder, besides=()):
    """What a folder that goes with all it holds may not take with it: the Borg repositories in it and what earlier
    uninstalls kept. It looks neither into these, nor into what is `besides`, nor into another filesystem, which keeps
    the folder here."""
    repositories, kept, skipped = [], [], {*mounts(), *besides}
    for path, inside, _ in os.walk(os.path.realpath(folder), onerror=unseen):
        if is_repository(path):
            repositories.append(path)
            inside.clear()
            continue
        earlier = kept_in(path)
        kept += earlier
        skipped |= {*earlier}
        inside[:] = [name for name in inside if f"{path}/{name}" not in skipped]
    return sorted(repositories), sorted(kept)


def clear(path, held):
    """Removes what is there but for what is `held`, which stays with the folders above it."""
    if path in held:
        return
    if any(within(one, path) for one in held):
        for name in os.listdir(path):
            clear(f"{path}/{name}", held)
    elif os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    else:
        os.unlink(path)


def remove_folder(path):
    """A folder of the suite's with all it holds but for what must not be lost: never through a link, nor into another
    filesystem."""
    if path not in map(str, whole_folders()):
        raise ValueError(path)
    if os.path.islink(path):
        raise Stays(LINKED)
    if any(within(point, os.path.realpath(path)) for point in mounts()):
        raise Stays(MOUNTED)
    repositories, kept = not_to_lose(path)
    held = sorted([*repositories, *kept])
    clear(os.path.realpath(path), held)
    if held:
        raise Spared(HOLDS.format(" y ".join(held)))


def remove_own(folder):
    """The uninstall's own folder (memory.py), beside the name that it has while an uninstall is half way."""
    if folder.with_suffix("") != names.HALF_WAY or folder == names.HALF_WAY:
        raise ValueError(folder)
    if os.path.lexists(folder):
        shutil.rmtree(folder)


def remove_data(folder, marks):
    """The staff's files or a repository of the backups, a folder that the suite filled, known by one of its marks. They
    go last, so what a deletion that was cut leaves is still known. The folder of a volume or of a disk's own stays, empty;
    the suite's folders over the others go once they are empty, those of one that is gone already too."""
    path = str(folder)
    if os.path.lexists(path) and not empty_data(folder, marks):
        return
    above = list(folder.parents)[: 1 if folder.parent.name == KEPT else 2]
    if above[-1].name == KEPT:
        with contextlib.suppress(OSError):  # one with something else in it stays
            for own in above:
                own.rmdir()


def empty_data(folder, marks):
    """Whether the folder went too."""
    path = str(folder)
    if os.path.realpath(path) != path:
        raise Stays(LINKED)
    points = mounts()
    if any(within(point, path) and point != path for point in points):
        raise Stays(MOUNTED)
    held = sorted(os.scandir(path), key=lambda entry: entry.name in marks)
    if held and held[-1].name not in marks:
        raise Stays(UNKNOWN_DATA)
    failed = None
    for entry in held:
        if failed and entry.name in marks:
            break
        try:
            if entry.is_dir(follow_symlinks=False):
                shutil.rmtree(entry.path)
            else:
                os.unlink(entry.path)
        except OSError as error:
            # not the entry, which is the name of an account; an error's repr has no path
            print(f"{path}: {error!r}", file=sys.stderr)
            failed = error
    if failed:
        raise Stays(PART) from failed
    if folder.name == "_data" or path in points:
        return False
    folder.rmdir()
    return True


def numbered(folder):
    """A folder for the backups and those the suite made beside it, with a number, for it held another server's
    (aps/command/disk.py, aps/command/destination.py)."""
    above, name = os.path.split(folder)
    beside = os.listdir(above) if os.path.isdir(above) else []
    numbers = [re.fullmatch(rf"{re.escape(name)}-([0-9]+)", one) for one in beside]
    return [folder, *(f"{folder}-{n}" for n in sorted(int(m[1]) for m in numbers if m))]


def copies_folders():
    """Where the suite puts the backups on each disk mounted under suite.MOUNTS, whether the folder is there or not."""
    points = [p for p in mounts() if within(p, os.path.realpath(suite.MOUNTS))]
    return [
        folder
        for point in dict.fromkeys(points)
        for folder in numbered(f"{point}/{COPIES}")
    ]


def emptied():
    """The folders where what is kept was, which are still there; a disk's own stays with the disk."""
    return [
        str(folder)
        for folder in (
            *copies_folders(),
            *numbered(str(names.EMPTIED[0])),  # the backups folder
            *names.EMPTIED[1:],
        )
        if os.path.lexists(folder)
        and not any(within(point, os.path.realpath(folder)) for point in mounts())
    ]


def remove_empty(path):
    # on a disk, neither through a link on the way
    behind = path in copies_folders() and os.path.realpath(path) != path
    if os.path.islink(path) or behind:
        raise Stays(LINKED)
    try:
        os.rmdir(path)
    except OSError as error:
        raise Stays(OTHERS) from error


# --- The disks that the suite mounted


@dataclass(frozen=True)
class Disk:
    id: str  # its filesystem's UUID
    filesystem: str
    point: str  # its mount point, under suite.MOUNTS, as /etc/fstab has it
    folder: str  # the same without links, as the kernel has it
    mounted: bool


def suite_disks():
    """The disks with a line of the suite's in /etc/fstab, which tells its own by the disk and the mount point
    (suite.Suite.mount): somebody may have changed its options."""
    if not suite.FSTAB.exists():
        return []
    there = mounts()
    found = {}
    for line in suite.FSTAB.read_text(encoding="utf-8", errors="replace").splitlines():
        source, point, filesystem, *_ = [*line.split(), "", "", ""]
        disk = source.removeprefix("UUID=")
        if disk != source and point == f"{suite.MOUNTS}/{disk}":
            folder = os.path.realpath(point)
            found[point] = Disk(disk, filesystem, point, folder, folder in there)
    return list(found.values())


def connect_disks():
    """Tries to mount each disk of the suite's that is not mounted; one that cannot be stays as it is."""
    for disk in suite_disks():
        if not disk.mounted:
            with contextlib.suppress(suite.Unreachable):  # the journal has why
                suite.host("mount", disk.point, failed="")


def kept_before(disk):
    """Whether the disk holds what an earlier uninstall kept."""
    return any(kept_in(f"{disk.folder}/{name}") for name in (KEPT, KEPT_APART))


def release_disk(disk, name):
    """Lets go of a disk (suite.Suite.unmount), once the suite's own folders on it are gone if they are empty."""
    if disk.mounted:
        own = [f"{disk.folder}/{FILES}", *numbered(f"{disk.folder}/{COPIES}")]
        for folder in (*own, f"{disk.folder}/{KEPT}"):
            if os.path.realpath(folder) == folder:
                with contextlib.suppress(OSError):  # one with something in it stays
                    os.rmdir(folder)
    held = {"id": disk.id, "device": name.removeprefix("el disco ")}
    suite.Suite.unmount(held, disk.point)


# Each kind of thing: how the report calls one, which are there, and what removes one.
KINDS = {
    "containers": (
        "El contenedor {}",
        containers,
        remove_container,
    ),
    "networks": (
        "La red {}",
        networks,
        lambda name: docker("network", "rm", name, failed=HELD),
    ),
    "volumes": ("El volumen {}", volumes, remove_volume),
    "images": (
        "La imagen {}",
        images,
        lambda name: docker("image", "rm", name, failed=HELD),
    ),
    "units": ("El servicio {}", units, remove_unit),
    "files": ("El archivo {}", files, os.unlink),
    "folders": ("La carpeta {}", folders, remove_folder),
    "emptied": ("La carpeta {}", emptied, remove_empty),
}
IN_DOCKER = ("containers", "networks", "volumes", "images")


# --- What is on the server and in no list: it stays, and the report names it

UNKNOWN = "No está entre lo que crea la suite, así que se dejó."
SHARED = "La trajo una aplicación que no instala la suite, y otro programa puede usarla, así que se dejó."


def foreign_images():
    """The images that containers of the suite's names run and that are no image of the suite's."""
    ours = {*names.IMAGES, *names.PINNED_IMAGES}
    lines = [
        line.split(" ", 1)
        for line in listed("ps", "--all", "--format", "{{.Names}} {{.Image}}")
    ]
    used = [image for name, image in lines if name in names.CONTAINERS]
    return [ref for ref in used if re.sub(r"(@|:[^/]+$).*", "", ref) not in ours]


def unlisted(images):
    """What has a name like the suite's and is in no list, and which of these images is still here."""
    seen = {
        "El contenedor {}": (
            listed("ps", "--all", "--format", "{{.Names}}"),
            "nextcloud-aio-",
            names.CONTAINERS,
        ),
        "El volumen {}": (
            listed("volume", "ls", "--format", "{{.Name}}"),
            "nextcloud_aio_",
            names.VOLUMES,
        ),
    }
    found = {
        title.format(name): UNKNOWN
        for title, (there, start, known) in seen.items()
        for name in there
        if name.startswith(start) and name not in known
    }
    for image in images:
        if listed("image", "ls", "--quiet", image):
            found[f"La imagen {image}"] = SHARED
    return found
