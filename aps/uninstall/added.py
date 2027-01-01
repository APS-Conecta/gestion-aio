# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the one command added to this server besides the suite, by the Installed record (CONTEXT.md): what of it can go
without taking anything from anybody, and what removes it. The record says what is the suite's; the rest is asked of the
server: apt's own simulation, Docker and containerd."""

import functools
import grp
import os
import re
from pathlib import Path

import machine
import names
import runtime
import suite

SCRIPT = Path(__file__).resolve().parent / "packages.sh"
# the state of a package that the wizard asked for by its name (provisionador/nvidia.py)
CARD = "card"
BRANCH = "nvidia-headless-no-dkms-"  # how the name of Ubuntu's driver starts
PAGE = {"python3", "openssl", "qrencode"}  # what the page itself runs on
MOBY = {"moby", "moby_history", "plugins.moby"}  # Docker's own namespaces in containerd
SECONDS = 1800  # what apt may take: to cut it would leave a package half removed

SILENT = "apt no responde."
GONE = "Quitado"
GOES = "Se quita: lo instaló la suite y ningún otro programa lo usa."
KEPT_ITS = "Se queda: ya estaba en este servidor."
UNRECORDED = "Se queda: no hay un registro de quién lo instaló."
ANOTHER = "Se queda: ya no es el que instaló la suite."
ELSEWHERE = "Se queda: alguien puso sus datos en otra carpeta o en otro disco."
USED = "Se queda, porque tiene algo más: {}."
NEEDED = "Se queda: lo necesitan otros programas: {}."
STUCK = "Se queda: apt no pudo quitarlo."

PACKAGES = "Los paquetes que agregó el comando de instalación"
NOT_REMOVED = (
    "apt no pudo quitarlos. Revisa el registro con: journalctl -u aps-uninstall."
)
NOT_GONE = "El sistema no dejó quitarlo."
SOURCE_USED = "Hay otros paquetes de Docker en este servidor, así que se dejó."
KEY_USED = "Otra lista de paquetes de este servidor la usa, así que se dejó."
MEMBERS = "Alguien le agregó cuentas, así que se dejó."
GROUP = "El grupo {}"
RUNTIME = "La tarjeta NVIDIA en la configuración de Docker"
RUNTIME_USED = "Otros programas la usan, así que se dejó: {}."
FOR_THE_CARD = "Quedan paquetes que vienen de ahí, así que se dejó."


# --- Packages


def packages(status="${db:Status-Status}"):
    """Each package on this server, with what `status` asks of it."""
    shown = suite.host(
        "dpkg-query", "-W", "-f", "${Package} " + status + "\n", failed=SILENT
    )
    return dict(line.split(" ", 1) for line in shown.splitlines())


def for_the_card(record):
    """The packages that the wizard asked apt for by their name, for an NVIDIA card."""
    return {name for name, state in (record or {}).items() if state == CARD}


def here(record):
    """The packages that the record names and are on this server yet."""
    named = {n for n, state in (record or {}).items() if state in ("added", CARD)}
    if "docker" in named:  # the command, which these two bring
        named = named - {"docker"} | {"docker-ce", "docker-ce-cli"}
    if not named:
        return set()
    gone = ("not-installed", "config-files")
    there = {name for name, state in packages().items() if state not in gone}
    # an update of the driver or the kernel brings packages of another name for the same branch
    for driver in for_the_card(record):
        if not driver.startswith(BRANCH):
            continue
        branch = driver.removeprefix(BRANCH)
        kernels = rf"linux-(?:modules|objects|signatures)-nvidia-{re.escape(branch)}-"
        firmware = rf"nvidia-firmware-{re.escape(branch.removesuffix('-open'))}-"
        named |= {name for name in there if re.match(f"{kernels}|{firmware}", name)}
    return named & there


def came_back(work):
    """The packages that apt purged before a cut and are here once more: somebody put them, so they are not the suite's."""
    return work.purged & here(work.installed) if work.purged else set()


def ours(record):
    """Those that nobody asked apt for since: what came with another package is marked by apt as asked for then."""
    asked = suite.host("apt-mark", "showmanual", failed=SILENT).split()
    by_name = PAGE | {*names.DOCKER_PACKAGES} | for_the_card(record)
    return here(record) - ({*asked} - by_name)


def takes(wanted):
    command = ("bash", str(SCRIPT), "takes", *sorted(wanted))
    return {*suite.host(*command, failed=SILENT).split()}


def removable(may, going=frozenset()):
    """`going` and each package of `may` that apt removes without another that is not in `may`; and what keeps the rest."""
    stays = {}
    for name in sorted(may - going):
        if name not in going:
            taken = takes(going | {name})
            if taken <= may:
                going = going | taken
            else:
                stays[name] = sorted(taken - may)
    return going, stays


def plan(record, docker_goes):
    """The packages that go now, those that go with the page, which needs them, and those that stay, with what needs
    each: nothing, for one that somebody asked for."""
    may = ours(record) if record else set()
    card = for_the_card(record) & may
    users = with_the_card() if card and not docker_goes else []
    if users:
        may -= card
    if not docker_goes:
        may -= {*names.DOCKER_PACKAGES}
    now, _ = removable(may - PAGE)
    whole, stays = removable(may, now)
    asked = here(record) - may - {*names.DOCKER_PACKAGES}
    who = {name: users if name in card else [] for name in asked}
    return now, whole - now, {**stays, **who}


def purge(wanted):
    command = ("bash", str(SCRIPT), "purge", *sorted(wanted))
    suite.host(*command, failed=NOT_REMOVED, timeout=SECONDS)


# --- Docker


def of_the_suite(name):
    """Whether it is a volume without a name of its own that only containers of the suite have: it goes with them."""
    if not re.fullmatch("[0-9a-f]{64}", name):
        return False
    having = ("ps", "--all", "--filter", f"volume={name}", "--format", "{{.Names}}")
    users = machine.listed(*having)
    return bool(users) and {*users} <= {*names.CONTAINERS}


def another(alone):
    """Something in Docker or containerd that is not the suite's; `alone`, with the suite gone, whatever there is."""
    # what an application that the suite never installs keeps in its volumes stays (machine.remove_volume)
    volumes = {*names.VOLUMES} - {*names.COMMUNITY_VOLUMES}
    networks = ("network", "ls", "--filter", "type=custom", "--format", "{{.Name}}")
    for what, command, suites in (
        ("el contenedor", ("ps", "--all", "--format", "{{.Names}}"), names.CONTAINERS),
        ("el volumen", ("volume", "ls", "--format", "{{.Name}}"), volumes),
        ("la red", networks, names.NETWORKS),
    ):
        for name in machine.listed(*command):
            if alone or not (name in suites or of_the_suite(name)):
                return f"{what} {name}"
    for name, is_ours in machine.seen_images():
        if alone or not is_ours:
            return f"la imagen {name}"
    return ""


def why_docker_stays(record, alone=False):
    """Why Docker is not removed, empty when it is: the suite brought it, and nobody else has anything in it."""
    who = (record or {}).get("docker")
    if who != "added":
        return KEPT_ITS if who else UNRECORDED
    try:
        wanted = here(record) & {*names.DOCKER_PACKAGES}
        if "docker-ce" not in wanted:
            return ANOTHER
        folder = names.DOCKER_FOLDERS[0]
        root = machine.docker("info", "--format", "{{.DockerRootDir}}").strip()
        if any(
            os.path.realpath(path) != str(path) or str(path) in machine.mounts()
            for path in (root, folder, names.CONTAINERD_FOLDERS[0])
        ) or root != str(folder):
            return ELSEWHERE
        if found := another(alone):
            return USED.format(found)
        if names.CONTAINERD in wanted:
            spaces = suite.host(
                "ctr", "namespaces", "ls", "--quiet", failed="containerd no responde."
            )
            if others := sorted({*spaces.split()} - MOBY):
                return USED.format(f"«{others[0]}», en containerd")
        if needed := takes(wanted) - ours(record):
            return NEEDED.format(", ".join(sorted(needed)))
    except suite.Unreachable as error:
        return f"Se queda: no se pudo saber si otro programa lo usa. {error}"
    return ""


# --- What came for an NVIDIA card and is no package


def with_the_card():
    """The containers that are not the suite's and that Docker gives the card to: by its runtime, or by a request that
    names NVIDIA or, as `--gpus` does, only a `gpu`."""
    asks = "{{.HostConfig.Runtime}} {{.HostConfig.DeviceRequests}}"
    return [
        name
        for name in machine.listed("ps", "--all", "--format", "{{.Names}}")
        if name not in names.CONTAINERS
        and re.search("nvidia|gpu", machine.docker("inspect", "--format", asks, name))
    ]


def remove_runtime(state):
    if users := with_the_card():
        raise machine.Spared(RUNTIME_USED.format(", ".join(users)))
    runtime.remove(state, names.DOCKER_SETTINGS)
    # Docker reads its runtimes again without stopping anything
    suite.host("systemctl", "reload", "docker", failed=machine.SILENT)


def remove_card_file(path, record):
    if for_the_card(record) & here(record):
        raise machine.Spared(FOR_THE_CARD)
    os.unlink(path)


def card_files(record):
    """What each file that the wizard added for the card is called and what removes it."""
    return {
        f"El archivo {path}": functools.partial(remove_card_file, path, record)
        for name, paths in names.CARD_FILES.items()
        if name in (record or {})
        for path in paths
        if os.path.lexists(path)
    }


# --- What came with Docker and is no package


def remove_source(path):
    makers = packages("${Maintainer} ${db:Status-Status}").values()
    if any(made.endswith("@docker.com> installed") for made in makers):
        raise machine.Spared(SOURCE_USED)
    os.unlink(path)


def remove_key(path):
    sources = [names.APT / "sources.list", *names.DOCKER_SOURCE.parent.iterdir()]
    if any(
        str(path).encode() in source.read_bytes()
        for source in sources
        if source.is_file()
    ):
        raise machine.Spared(KEY_USED)
    os.unlink(path)


def group():
    try:
        return grp.getgrnam(names.DOCKER_GROUP)
    except KeyError:
        return None


def remove_group():
    if group().gr_mem:
        raise machine.Spared(MEMBERS)
    suite.host("groupdel", names.DOCKER_GROUP, failed=NOT_GONE)


def folders(record):
    """Those that go with Docker. containerd's are another program's when containerd was here before Docker."""
    if record.get(names.CONTAINERD) == "added":
        return names.DOCKER_FOLDERS + names.CONTAINERD_FOLDERS
    return names.DOCKER_FOLDERS


def with_docker(record):
    """What each thing here is called and what removes it, the source before the key that it names."""
    found = {
        f"La carpeta {path}": functools.partial(machine.remove_folder, str(path))
        for path in folders(record)
        if os.path.lexists(path)
    }
    for path, remove in (
        (names.DOCKER_SOURCE, remove_source),
        (names.DOCKER_KEY, remove_key),
    ):
        if os.path.lexists(path):
            found[f"El archivo {path}"] = functools.partial(remove, path)
    if group():
        found[GROUP.format(names.DOCKER_GROUP)] = remove_group
    return found


def left(work):
    """What should have gone and is still here."""
    found = {}
    if work.going is None:  # the step did not get to choose
        if here(work.installed):
            found[PACKAGES] = SILENT if work.safe else machine.UNSAFE
        return found
    if work.going & here(work.installed) - came_back(work):
        found[PACKAGES] = NOT_REMOVED
    there = card_files(work.installed)
    if not work.docker:
        there |= with_docker(work.installed)
    found |= dict.fromkeys(there, NOT_GONE)
    return found
