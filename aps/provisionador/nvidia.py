# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What an NVIDIA card lacks for «IA» to use it, its driver and the NVIDIA Container Toolkit: what «Revisar» says of it,
and what installs it once the person accepts (ADR 0006). It is no step of the install: it comes before «Instalar», so
that the Model is chosen with the card in sight, and the install waits for no restart.

The driver comes from the system's own repositories and the toolkit from NVIDIA's, whose key is the file nvidia.asc:
  https://wiki.debian.org/NvidiaGraphicsDrivers
  https://documentation.ubuntu.com/server/how-to/graphics/install-nvidia-drivers/
  https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html
Each thing is in the Installed record before it is added (ADR 0009), a package that is asked for by its name as `card`
and one that apt brings with it as `added`. What fails takes back all of it."""

import contextlib
import json
import os
import re
import shutil
import time
import traceback
from pathlib import Path

from suite import Unreachable, host, kernel_text, nvidia_ready

HERE = Path(__file__).resolve().parent
RECORD = Path("/var/lib/aps-conecta/installed")
INSTALLER = HERE.parent / "bootstrap/install.sh"
PACKAGES = HERE.parent / "uninstall/packages.sh"
RUNTIME_OUT = HERE.parent / "uninstall/runtime.py"
KEY = HERE / "nvidia.asc"  # C95B 321B 61E8 8C18 09C4 F759 DDCA E044 F796 ECB0

LOADED = Path("/proc/driver/nvidia/version")  # there while the driver is loaded
NOUVEAU = Path(
    "/sys/module/nouveau"
)  # the free driver, which holds the card until a restart
BOOT = Path("/proc/sys/kernel/random/boot_id")
SECURE_BOOT = Path(
    "/sys/firmware/efi/efivars/SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c"
)
UNFINISHED = Path("/var/lib/dpkg/updates")  # not empty when dpkg was cut
APT = Path("/etc/apt")
DAEMON = Path("/etc/docker/daemon.json")

# The lines of the Installed record that name no package, which the uninstall knows too (uninstall/names.py).
SOURCE, COMPONENTS, RUNTIME = "nvidia-source", "nvidia-components", "nvidia-runtime"
TOOLKIT = ("nvidia-container-toolkit",)
# The oldest driver the engine works with, and the oldest for a card of compute capability 6.2 or less
# (https://github.com/ollama/ollama/blob/v0.40.16/docs/gpu.mdx).
OLDEST, OLDEST_FOR_OLD_CARDS = 550, 570
WAIT = 5 * 60  # seconds Docker may take to reach the card once it started
QUICK, SLOW = (
    10 * 60,
    60 * 60,
)  # seconds for what asks or downloads lists, and for what installs or builds

TOOLKIT_SOURCE = """# NVIDIA Container Toolkit, para «IA» de APS Conecta Gestión
Types: deb
URIs: https://nvidia.github.io/libnvidia-container/stable/deb/$(ARCH)
Suites: /
Signed-By: {}
"""
# NVIDIA's repository gives these packages and no other.
TOOLKIT_ONLY = """Package: *
Pin: origin nvidia.github.io
Pin-Priority: -1

Package: nvidia-container-toolkit nvidia-container-toolkit-base libnvidia-container-tools libnvidia-container1
Pin: origin nvidia.github.io
Pin-Priority: 500
"""

DRIVER_NAME, TOOLKIT_NAME = "su controlador", "el NVIDIA Container Toolkit"
RUNTIME_NAME = "que Docker la conozca"
OFFER = (
    "A la tarjeta NVIDIA le falta {}. Si aceptas, el asistente lo instala desde los repositorios de {} y de NVIDIA. "
    "Puede tardar varios minutos y pedirte que reinicies el servidor. Si no, no cambia nada y «IA» usa el procesador."
)
STOPS = "Docker puede reiniciarse, y entonces se detienen un momento estos contenedores de otros programas: {}."
SECURE = (
    "A la tarjeta NVIDIA le falta {}. El servidor tiene activado el arranque seguro (Secure Boot), que puede rechazar el "
    "controlador, así que el asistente no instala nada. Para usar la tarjeta: 1) reinicia el servidor y entra a la "
    "configuración de su BIOS o UEFI; 2) desactiva «Secure Boot» y guarda; 3) vuelve a esta página, que te ofrecerá "
    "instalar lo que falta. Si prefieres dejarlo activado, «IA» usa el procesador."
)
OLD_SYSTEM = (
    "El controlador NVIDIA de este sistema es anterior al que «IA» necesita (versión {}), así que el asistente no lo "
    "instala: «IA» usa el procesador. Debian 13 y las versiones LTS de Ubuntu desde la 22.04 sí lo traen."
)
OLD_DRIVER = (
    "El controlador NVIDIA de este servidor es la versión {}, y «IA» necesita la {} o una posterior. El asistente no "
    "cambia un controlador que ya estaba: actualízalo y vuelve a esta página. Mientras tanto, «IA» usa el procesador."
)
UNKNOWN_SYSTEM = "El asistente solo instala lo que le falta a una tarjeta NVIDIA en Debian y Ubuntu: aquí «IA» usa el procesador."
INSTALLING = "El asistente está instalando lo que le falta a la tarjeta NVIDIA. Espera a que termine para «Instalar»."
RESTART = (
    "Lo que le faltaba a la tarjeta NVIDIA está instalado y falta reiniciar el servidor: hazlo ahora con «sudo reboot» "
    "y vuelve a abrir esta página. Si presionas «Instalar» sin reiniciar, «IA» usa el procesador."
)
FAILED = "No se pudo preparar la tarjeta NVIDIA: {} El servidor quedó sin lo que se alcanzó a instalar y «IA» usa el procesador."
STAYED = "No se pudo preparar la tarjeta NVIDIA: {} Tampoco se pudo quitar todo lo que se alcanzó a instalar: lo quita la desinstalación de la suite. «IA» usa el procesador."

NOT_OFFERED = (
    "El asistente no tiene nada que instalar para una tarjeta NVIDIA en este servidor."
)
BUSY = "Espera a que termine la instalación de lo que le falta a la tarjeta NVIDIA."

BEGUN = "Tarjeta NVIDIA: se instala lo que le falta."
RESUMED = "Tarjeta NVIDIA: se retoma la instalación de lo que le falta."
BRINGS = "Tarjeta NVIDIA: se instala {}."
NEEDS_RESTART = "Tarjeta NVIDIA: falta reiniciar el servidor."
READY = "Tarjeta NVIDIA: lista para «IA»."

NO_LISTS = "no se pudieron actualizar las listas de paquetes."
NOT_FOUND = "los repositorios no tienen todos los paquetes."
NO_DRIVER = "el sistema no tiene un controlador para esta tarjeta."
TOO_OLD = "el controlador de este sistema es la versión {}, y «IA» necesita la {} o una posterior con esta tarjeta."
OLD_KERNEL = (
    "el núcleo de este servidor ({}) no es el último de su sistema. Actualiza el sistema, reinicia y vuelve a "
    "intentarlo."
)
CONFLICT = "habría que quitar paquetes que otro programa puede estar usando ({})."
NOT_INSTALLED = "apt no pudo instalar los paquetes."
NO_RUNTIME = "no se pudo agregar la tarjeta a la configuración de Docker."
NO_DOCKER = "Docker no respondió."
NO_ANSWER = "el controlador no encontró la tarjeta después de reiniciar."
NO_REACH = "Docker no llegó a la tarjeta."
UNEXPECTED = (
    "hubo un error inesperado; el detalle está en «journalctl -u aps-provisionador»."
)
NOT_REMOVED = "No se pudo quitar lo que se alcanzó a instalar."


# --- The server


def run(*command, failed, timeout=QUICK):
    """What a fixed command printed, which the journal gets too, but for the password of a repository or proxy."""
    print(f"$ {' '.join(command)}", flush=True)
    said = host(
        *("env", "LC_ALL=C", "DEBIAN_FRONTEND=noninteractive", "NEEDRESTART_SUSPEND=1"),
        *command,
        failed=failed,
        timeout=timeout,
    )
    print(re.sub(r"//[^/@\s]+@", "//", said[-4000:]), flush=True)
    return said


def apt_get(*words, failed, timeout=QUICK):
    options = ("-q", "-y", "-o", "DPkg::Lock::Timeout=300")
    return run("apt-get", *options, *words, failed=failed, timeout=timeout)


def known(package):
    """The version of the package that apt would install, or None."""
    shown = host("env", "LC_ALL=C", "apt-cache", "policy", package, failed=NOT_FOUND)
    candidate = re.search(r"Candidate: (\d\S*)", shown)
    return candidate and candidate[1]


def major(version):
    """The branch of a driver's version, without its package's epoch."""
    return int(re.match(r"(?:\d+:)?(\d+)", version)[1])


def loaded():
    """The version of the driver that is loaded, or None."""
    found = re.search(r"\s(\d{3,}(?:\.\d+)+)\s", kernel_text(LOADED))
    return found and found[1]


def secure_boot():
    """Whether the server started with Secure Boot on, by the last byte of the firmware's own variable."""
    with contextlib.suppress(OSError):
        return SECURE_BOOT.read_bytes()[-1:] == b"\1"
    return False


def system():
    """The distribution whose packages this server takes and its codename, as the installer tells them; two empty words
    for another one."""
    script = 'eval "$(sed -n "/^docker_repo() (/,/^)/p" "$1")" && docker_repo'
    said = host("bash", "-c", script, "bash", str(INSTALLER), failed=UNKNOWN_SYSTEM)
    return (said.split() + ["", ""])[:2]


def runtimes():
    """The runtimes in Docker's settings, {} without any."""
    try:
        return json.loads(DAEMON.read_text(encoding="utf-8")).get("runtimes", {})
    except (OSError, ValueError, AttributeError):
        return {}


def lacks():
    """What the card lacks, in the words of the offer."""
    missing = [] if loaded() else [DRIVER_NAME]
    if not shutil.which("nvidia-ctk"):
        missing.append(TOOLKIT_NAME)
    return " y ".join(missing) or RUNTIME_NAME


def containers():
    return host("docker", "ps", "--format", "{{.Names}}", failed=NO_DOCKER).split()


def others():
    """The containers of other programs that run in this Docker."""
    with contextlib.suppress(Unreachable):
        suites = ("nextcloud-aio-", "aps-conecta-")
        return sorted(name for name in containers() if not name.startswith(suites))
    return []


# --- What «Revisar» says


def shown(card, gpu, begun):
    """What «Revisar» says beside what it found: a text, and whether the person can accept. `card` is what the state
    keeps of it and `begun` whether «Instalar» was pressed. None when there is nothing to say."""
    status = card.get("status")
    if status == "installing":
        return {"status": status, "text": INSTALLING, "offer": False}
    if (gpu or {}).get("vendor") != "nvidia-unready":
        return None
    if status == "restart":
        return {"status": status, "text": RESTART, "offer": False}
    if begun:
        return None
    told = {"status": status, "offer": False}
    lacking = lacks()
    distribution, codename = system()
    if secure_boot():
        return told | {"text": SECURE.format(lacking)}
    if (version := loaded()) and major(version) < OLDEST:
        return told | {"text": OLD_DRIVER.format(version, OLDEST)}
    if not distribution:
        return told | {"text": UNKNOWN_SYSTEM}
    if not version and codename in ("bullseye", "bookworm"):
        return told | {"text": OLD_SYSTEM.format(OLDEST)}
    texts = [card["reason"]] if status == "failed" else []
    texts.append(OFFER.format(lacking, distribution.capitalize()))
    if names := others():
        texts.append(STOPS.format(", ".join(names)))
    return told | {"text": " ".join(texts), "offer": True}


# --- The driver's packages


def debian_driver():
    """Debian's, built for the kernel that runs, without a desktop. What is off of the components that hold it is
    added from the same places that the server takes the rest from."""
    release = os.uname().release
    flavour = release.partition("-")[2]
    headers = [f"linux-headers-{release}", f"linux-headers-{flavour}"]
    if not known(headers[0]):
        raise Unreachable(OLD_KERNEL.format(release))
    names = ["nvidia-kernel-dkms", "firmware-nvidia-gsp", "nvidia-smi", "libcuda1"]
    names += ["nvidia-persistenced", "nvidia-modprobe"]
    if not all(known(name) for name in names):
        yield debian_components()
    version = known(names[0])
    if not version:
        raise Unreachable(NO_DRIVER)
    if major(version) < OLDEST:
        raise Unreachable(TOO_OLD.format(version, OLDEST))
    yield names + [name for name in headers if known(name)]


def debian_components():
    """The text of a list of packages with the components that the server's own Debian lists leave out."""
    fields = "$(ORIGIN)|$(REPO_URI)|$(RELEASE)|$(SIGNED_BY)|$(COMPONENT)"
    command = ("apt-get", "indextargets", "--format", fields, "Identifier: Packages")
    has = {}
    for line in host(*command, failed=NOT_FOUND).splitlines():
        origin, *place, component = line.split("|")
        if origin == "Debian" and len(place) == 3:
            has.setdefault(tuple(place), set()).add(component)
    parts = ["# El controlador NVIDIA, para «IA» de APS Conecta Gestión"]
    for (uri, release, key), components in has.items():
        off = [
            name
            for name in ("contrib", "non-free", "non-free-firmware")
            if name not in components
        ]
        if "main" in components and off:
            signed = f"Signed-By: {key}\n" if key else ""
            parts.append(
                f"Types: deb\nURIs: {uri}\nSuites: {release}\nComponents: {' '.join(off)}\n{signed}"
            )
    return "\n".join(parts)


def ubuntu_driver():
    """Ubuntu's, in its server variant and without a desktop: the branch that Ubuntu's own tool puts first for the card,
    with the modules that Ubuntu built and signed for the kernel, or built here when there are none for it."""
    yield ["ubuntu-drivers-common"]
    listed = run("ubuntu-drivers", "list", "--gpgpu", failed=NO_DRIVER)
    found = [
        (match[1], match[2])
        for match in re.finditer(
            r"(?m)^nvidia-driver-(\d+-server(?:-open)?), \(kernel modules provided by (\S+)\)$",
            listed,
        )
        if major(match[1]) >= OLDEST
    ]
    if not found:
        raise Unreachable(NO_DRIVER)
    branch, modules = found[0]
    names = [
        f"nvidia-headless-no-dkms-{branch}",
        f"nvidia-utils-{branch.removesuffix('-open')}",
    ]
    if modules.startswith("linux-modules-"):
        new, _ = simulated([*names, modules])
        # for a newer kernel than any that is here they would bring it
        if not any(map(is_kernel, new)):
            yield [*names, modules]
            return
    release = os.uname().release
    if not known(f"linux-headers-{release}"):
        raise Unreachable(OLD_KERNEL.format(release))
    headers = [f"linux-headers-{release}", f"linux-headers-{release.split('-', 2)[-1]}"]
    yield [
        *names,
        f"nvidia-dkms-{branch}",
        *(name for name in headers if known(name)),
    ]


def is_kernel(package):
    return package.startswith("linux-image-")


def simulated(packages):
    """What apt would bring for those packages, and what it would remove. One that is there stays at its version: with
    the kernel's headers Ubuntu's apt would upgrade the kernel too."""
    options = ("-s", "install", "--no-install-recommends", "--no-upgrade")
    said = apt_get(*options, *packages, failed=NOT_FOUND)
    rows = [line.split() for line in said.splitlines()]
    # a package that is only upgraded has its present version in brackets
    new = [row[1] for row in rows if row[:1] == ["Inst"] and row[2][:1] != "["]
    return new, [row[1] for row in rows if row[:1] == ["Remv"]]


# --- What is added, and what takes it back


def write(path, text, mode=0o644):
    """The file, whole or not at all if the power fails."""
    path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    new = path.with_name(f".{path.name}.new")
    with open(new, "w", encoding="utf-8") as file:
        os.fchmod(file.fileno(), mode)
        file.write(text)
        file.flush()
        os.fsync(file.fileno())
    os.replace(new, path)


def rewrite_record(without, lines=()):
    """The Installed record without the lines of those names, and with those lines."""
    kept = RECORD.read_text(encoding="utf-8").split() if RECORD.exists() else []
    kept = [line for line in kept if line.partition("=")[0] not in without]
    write(RECORD, "".join(f"{line}\n" for line in (*kept, *lines)), 0o600)


def files():
    """The files of each line of the record, as this server has them: a key goes after the list that names it."""
    lists, keys = APT / "sources.list.d", APT / "keyrings"
    return {
        COMPONENTS: (lists / "aps-nvidia-driver.sources",),
        SOURCE: (
            lists / "aps-nvidia-toolkit.sources",
            APT / "preferences.d/aps-nvidia-toolkit",
            keys / "aps-nvidia-toolkit.asc",
        ),
    }


class Installation:
    """One go at it, over what an earlier one that was cut left. `state` is the wizard's and `say` adds a line to its
    log."""

    def __init__(self, state, say):
        self.state, self.say = state, say

    @property
    def card(self):
        return self.state.read()["nvidia"]

    def note(self, **changes):
        with self.state.change() as s:
            s["nvidia"].update(changes)

    def record(self, **lines):
        """The lines go to the state first: what fails takes back only what this wizard added."""
        self.note(added={**self.card.get("added", {}), **lines})
        rewrite_record(lines, [f"{name}={how}" for name, how in lines.items()])

    def bring(self, packages):
        """Installs those that the server lacks; the ones that it has stay as they are."""
        new, gone = simulated(packages)
        if gone:
            raise Unreachable(CONFLICT.format(", ".join(gone)))
        if any(map(is_kernel, new)):  # it would start next, and go with the suite
            raise Unreachable(OLD_KERNEL.format(os.uname().release))
        wanted = [name for name in packages if name in new]
        if not wanted:
            return
        self.record(**{name: "card" if name in wanted else "added" for name in new})
        self.say(BRINGS.format(", ".join(wanted)))
        apt_get(
            *("install", "--no-install-recommends", *wanted),
            failed=NOT_INSTALLED,
            timeout=SLOW,
        )

    def lists(self, name, *texts):
        self.record(**{name: "added"})
        for path, text in zip(files()[name], texts, strict=True):
            write(path, text)
        apt_get("update", failed=NO_LISTS)

    def driver(self):
        distribution, _ = system()
        for step in {"debian": debian_driver, "ubuntu": ubuntu_driver}[distribution]():
            if isinstance(step, str):
                self.lists(COMPONENTS, step)
            else:
                self.bring(step)

    def toolkit(self):
        if not known(*TOOLKIT):
            _, _, key = files()[SOURCE]
            self.lists(
                SOURCE,
                TOOLKIT_SOURCE.format(key),
                TOOLKIT_ONLY,
                KEY.read_text(encoding="ascii"),
            )
        self.bring(TOOLKIT)

    def runtime(self):
        if "nvidia" not in runtimes():
            self.record(**{RUNTIME: "added" if DAEMON.exists() else "created"})
            command = ("nvidia-ctk", "runtime", "configure", "--runtime=docker")
            run(*command, failed=NO_RUNTIME)

    def everything(self):
        if any(UNFINISHED.glob("*")):
            run("dpkg", "--configure", "-a", failed=NOT_INSTALLED, timeout=SLOW)
        apt_get("update", failed=NO_LISTS)
        added = self.card.get("added", {})
        if not loaded():
            self.driver()
        if not shutil.which("nvidia-ctk") or TOOLKIT[0] in added:
            self.toolkit()
        self.runtime()
        if self.answers():
            self.restart_docker()
            self.finish()
        else:
            self.note(status="restart", boot=kernel_text(BOOT))
            self.say(NEEDS_RESTART)

    def answers(self):
        """Whether the driver finds the card already; not while the free one holds it."""
        if not loaded():
            if NOUVEAU.exists():
                return False
            with contextlib.suppress(Unreachable):
                run("modprobe", "nvidia", failed=NO_ANSWER)
        with contextlib.suppress(Unreachable):
            return bool(run("nvidia-smi", "-L", failed=NO_ANSWER).strip())
        return False

    def restart_docker(self):
        """Docker looks for the toolkit only as it starts. What ran in it runs after it too."""
        ran = {*containers(), *self.card.get("ran", [])}
        self.note(ran=sorted(ran))
        try:
            run("systemctl", "restart", "docker", failed=NO_DOCKER)
        finally:
            self.start_what_ran()

    def start_what_ran(self):
        """Those that ran before Docker restarted and that it did not start by itself."""
        with contextlib.suppress(Unreachable):
            for name in sorted({*self.card.get("ran", [])} - {*containers()}):
                with contextlib.suppress(Unreachable):
                    run("docker", "start", name, failed=NO_DOCKER)

    def finish(self):
        """Docker reaches the card, with a driver that the engine works with."""
        deadline = time.monotonic() + WAIT
        while not nvidia_ready():
            if time.monotonic() > deadline:
                raise Unreachable(NO_REACH)
            time.sleep(1)
        query = ("nvidia-smi", "--query-gpu=compute_cap", "--format=csv,noheader")
        capability = [
            int(n) for n in run(*query, failed=NO_ANSWER).split()[0].split(".")
        ]
        oldest = OLDEST_FOR_OLD_CARDS if capability <= [6, 2] else OLDEST
        if major(loaded()) < oldest:
            raise Unreachable(TOO_OLD.format(loaded(), oldest))
        self.note(status="done", added={}, ran=[])
        self.say(READY)

    def after_restart(self):
        if not self.answers():
            raise Unreachable(NO_ANSWER)
        self.finish()

    def take_back(self):
        """Leaves the server as it was, by what this wizard added to it."""
        added = self.card.get("added", {})
        if RUNTIME in added:
            command = ("python3", "-I", str(RUNTIME_OUT), added[RUNTIME], str(DAEMON))
            run(*command, failed=NOT_REMOVED)
            with contextlib.suppress(Unreachable):  # its next start reads them
                if self.card.get("ran"):
                    self.restart_docker()
                else:
                    run("systemctl", "reload", "docker", failed=NO_DOCKER)
        packages = {*added} - {RUNTIME, *files()}
        command = ("dpkg-query", "-W", "-f", "${Package} ${db:Status-Status}\n")
        rows = [
            line.split() for line in host(*command, failed=NOT_REMOVED).splitlines()
        ]
        gone = ("not-installed", "config-files")
        if here := sorted(packages & {name for name, how in rows if how not in gone}):
            purge = ("bash", str(PACKAGES), "purge", *here)
            run(*purge, failed=NOT_REMOVED, timeout=SLOW)
        for name in (COMPONENTS, SOURCE):
            for path in files()[name] if name in added else ():
                path.unlink(missing_ok=True)
        rewrite_record(added)
        self.note(added={}, ran=[])

    def go(self):
        """Runs it to its end, whatever that is: nothing of it is left waiting."""
        card = self.card
        try:
            if card["status"] == "restart" or card.get("restarted"):
                self.note(status="installing", restarted=True)
                self.after_restart()
            else:
                self.everything()
        except Exception as failure:  # noqa: BLE001 the journal gets the traceback, the person a reason
            reason = str(failure)
            if not isinstance(failure, Unreachable):
                traceback.print_exc()
                reason = UNEXPECTED
            told = FAILED
            try:
                self.take_back()
            except (Unreachable, OSError, ValueError) as error:
                print(error, flush=True)
                told = STAYED
            self.note(status="failed", reason=told.format(reason), restarted=False)
            self.say(told.format(reason))


def left_by_a_restart(card):
    """Whether there is something to go on with as the wizard starts: what was cut, or what waited for this restart."""
    status = card.get("status")
    return status == "installing" or (
        status == "restart" and card.get("boot") != kernel_text(BOOT)
    )
