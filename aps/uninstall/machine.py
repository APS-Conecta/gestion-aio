# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the uninstall does to this server, as root: it moves what is kept, within one filesystem, and removes one thing
at a time, by its exact name (names.py). A thing that cannot go raises why, in Spanish, and stays."""

import itertools
import os
import re
import shutil
from pathlib import Path

import names
import suite
from steps.backups import COPIES

MOUNTINFO = Path("/proc/self/mountinfo")
SRV = Path("/srv")  # where data of the system's own filesystem is set aside
KEPT = (
    "aps-conecta"  # the folder that holds each uninstall's, at the root of a filesystem
)
SILENT = "Docker no responde."
HELD = "Docker no dejó quitarlo: puede que otro programa de este servidor lo use."
UNSAFE = "Se dejó, porque lo que se conserva no quedó a salvo."
FULL = "Todavía tiene datos, así que se dejó."
LINKED = "Es un enlace a otra carpeta, así que se dejó."
MOUNTED = "Tiene un disco montado dentro, así que se dejó."
OTHERS = "No está vacía, así que se dejó."


class Stop(Exception):
    """Why the suite is not uninstalled, for the person."""


class Stays(Exception):
    """Why a thing is not removed, for the person."""


class Spared(Exception):
    """Why a thing is left on purpose, as somebody else needs it, for the person."""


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


def place_for(source):
    """The folder where what is at `source` can be set aside with a move: KEPT, at the root of its filesystem or, on
    the system's own, under SRV. It raises Stop when no move can take it there. Nothing is made."""
    source = str(source)
    inside = [point for point in mounts() if within(point, source)]
    if source in inside:
        raise Stop(f"{source} es un disco montado ahí mismo, y así no se puede mover.")
    if inside:
        raise Stop(f"{source} tiene otro disco montado dentro, en {inside[0]}.")
    root = mount_of(source)
    srv = os.path.realpath(SRV)
    if root == "/" and mount_of(srv) == "/":
        root = srv
    place = Path(root, KEPT)
    if place.is_symlink() or (place.exists() and not place.is_dir()):
        raise Stop(f"{place} no es una carpeta normal.")
    there = next(folder for folder in (place, *place.parents) if folder.exists())
    if place.exists() and there.stat().st_uid != os.geteuid():
        raise Stop(f"{place} es de otro usuario de este servidor.")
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


def new_folder(place, name):
    """A folder that was not there, which only root opens until all is in it."""
    place.mkdir(mode=0o755, parents=True, exist_ok=True)
    folder = next(free_names(place, name))
    folder.mkdir(mode=0o700)
    return folder


# --- What goes


def listed(*command):
    return [line for line in docker(*command).splitlines() if line]


def only(wanted, there):
    """The suite's names among those that are there, in the lists' order."""
    there = set(there)
    return [name for name in wanted if name in there]


def containers():
    return only(names.CONTAINERS, listed("ps", "--all", "--format", "{{.Names}}"))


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


def remove_folder(path):
    """A folder of the suite's with all it holds: never through a link, nor into another filesystem."""
    ours = names.FOLDERS + names.DOCKER_FOLDERS + names.CONTAINERD_FOLDERS
    if path not in map(str, ours):
        raise ValueError(path)
    if os.path.islink(path):
        raise Stays(LINKED)
    if any(within(point, os.path.realpath(path)) for point in mounts()):
        raise Stays(MOUNTED)
    shutil.rmtree(path)


def copies_folders():
    """Where the suite puts the backups on each disk mounted under suite.MOUNTS, whether the folder is there or not."""
    points = [point for point in mounts() if within(point, suite.MOUNTS)]
    return [f"{point}/{COPIES}" for point in dict.fromkeys(points)]


def emptied():
    """The folders where what is kept was, which are still there; a disk's own stays with the disk."""
    return [
        str(folder)
        for folder in (*copies_folders(), *names.EMPTIED)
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


# Each kind of thing: how the report calls one, which are there, and what removes one.
KINDS = {
    "containers": (
        "El contenedor {}",
        containers,
        lambda name: docker("rm", "--force", "--volumes", name, failed=HELD),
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
