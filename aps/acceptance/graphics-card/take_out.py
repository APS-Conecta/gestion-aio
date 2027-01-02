# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Takes the NVIDIA driver, the NVIDIA Container Toolkit and Docker's runtime out of the card's machine, which comes with
them, so that the wizard has them to install (#777). First it says the four facts that tell whether the wizard could
install a driver here without a restart. When one is against it, or something holds the driver, the driver stays and the
rest goes: that is no failure, and it says that the driver's install was not tried. A removal that fails half way is one.
It runs as root, on a disposable machine alone (run.sh), and writes to a file what it took for asks.py to have back:
"driver toolkit", "toolkit" or nothing. What the server has and lacks is the wizard's own reading (provisionador/nvidia.py).
Usage: take_out.py <file>"""

import contextlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

APS = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(APS / "acceptance"), str(APS / "provisionador")]
import graphics_card
import nvidia
from graphics_card import say
from suite import Unreachable, host

TOOLKIT = re.compile(r"(lib)?nvidia-container|nvidia-docker")
DRIVER = re.compile(r".*nvidia|cuda-drivers")
UNINSTALL = "nvidia-uninstall"  # which NVIDIA's own installer leaves
FINDER = "ubuntu-drivers-common"  # Ubuntu's tool, which the wizard installs to find the card's driver
NO_LIST = "the packages could not be listed"
NO_ANSWER = "apt did not say what the repositories have: its reason is in the log"
STATUS = Path("/var/lib/dpkg/status")  # dpkg's list of packages, which apt reads
CDI = (
    "/etc/cdi",
    "/var/run/cdi",
)  # where the toolkit writes how a container gets the card


def packages():
    command = ("dpkg-query", "-W", "-f", "${binary:Package} ${db:Status-Status}\n")
    rows = [line.split() for line in host(*command, failed=NO_LIST).splitlines()]
    return [name for name, status in rows if status not in ("not-installed", "config-files")]  # fmt: skip


def installed(toolkit):
    """The toolkit's packages, or the driver's."""
    return [
        name
        for name in packages()
        if (TOOLKIT if toolkit else DRIVER).match(name)
        and bool(TOOLKIT.match(name)) == toolkit
    ]


def answers(*command):
    """Whether the command says yes."""
    try:
        host(*command, failed="")
    except Unreachable:
        return False
    return True


def purge(names, *options, failed):
    """Held ones too, as the machine's image holds most of its driver."""
    return nvidia.apt_get("purge", "--allow-change-held-packages", *options, *names, failed=failed)  # fmt: skip


@contextlib.contextmanager
def without_driver():
    """Meanwhile apt, and what reads the packages through it, take the server as one whose driver is purged: with it
    there, apt refuses another."""
    said = purge(installed(toolkit=False), "-s", failed=NO_ANSWER)
    gone = set(re.findall(r"(?m)^Purg ([^\s:]+)", said))
    listed = STATUS.read_text(encoding="utf-8").split("\n\n")
    kept = [each for each in listed if each.split("\n")[0].removeprefix("Package: ") not in gone]  # fmt: skip
    with tempfile.TemporaryDirectory() as folder:
        status, settings = Path(folder, "status"), Path(folder, "apt.conf")
        status.write_text("\n\n".join(kept), encoding="utf-8")
        settings.write_text(f'Dir::State::status "{status}";\n', encoding="utf-8")
        os.environ["APT_CONFIG"] = str(settings)
        try:
            yield
        finally:
            del os.environ["APT_CONFIG"]


def offered():
    """The packages of the driver that the wizard would take for this kernel and card once the present one is out, or
    why none."""
    distribution, _ = nvidia.system()
    if distribution != "ubuntu":
        return [], "this test reads Ubuntu's alone"
    brought, drivers = [], nvidia.ubuntu_driver()
    try:
        brought, _ = nvidia.simulated(next(drivers))  # FINDER
        if brought:
            nvidia.apt_get("install", "--no-install-recommends", FINDER, failed=NO_ANSWER)  # fmt: skip
        with without_driver():
            return next(drivers), ""
    except Unreachable as refused:
        if str(refused) in (NO_ANSWER, nvidia.NOT_FOUND):
            return [], NO_ANSWER
        return [], f"the wizard finds none in the repositories for this card and kernel: {refused}"  # fmt: skip
    finally:
        if brought:
            nvidia.apt_get("purge", *brought, failed=f"{FINDER} was not removed")


def facts():
    smi, source = shutil.which("nvidia-smi"), None
    if smi and answers("dpkg", "-S", str(Path(smi).resolve())):
        source = "packages"
    elif shutil.which(UNINSTALL):
        source = "NVIDIA's own installer"
    settings = host("modprobe", "--showconfig", failed="modprobe did not answer")
    off = r"(?m)^(blacklist nouveau|alias nouveau off|install nouveau \S*/(true|false))\b"  # fmt: skip
    names, refused = offered()
    return {
        "source": source,
        "secure_boot": nvidia.secure_boot(),
        "nouveau": {
            "built": answers("modinfo", "nouveau"),
            "blacklisted": bool(re.search(off, settings)),
        },
        "offered": names,
        "refused": refused,
    }


def modules():
    """The driver's modules in the kernel, each before those it uses."""
    loaded = Path("/proc/modules").read_text(encoding="ascii").splitlines()
    return [line.split()[0] for line in loaded if line.startswith("nvidia")]


def services():
    """The driver's running services, and before them the toolkit's watcher, whose service loads the driver again."""
    command = ("systemctl", "list-units", "--state=active,activating", "--plain", "--no-legend")  # fmt: skip
    said = host(*command, "nvidia*.path", "nvidia*.service", "*dcgm*.service", failed="systemd did not answer")  # fmt: skip
    return [line.split()[0] for line in said.splitlines()]


def unload():
    """Whether the driver left the kernel. One that something holds is put back as it was."""
    held, running = modules(), services()
    try:
        nvidia.run("nvidia-smi", "-pm", "0", failed="the card's driver did not answer")
        for name in running:
            nvidia.run("systemctl", "stop", name, failed=f"{name} did not stop")
        for name in held:
            nvidia.run("rmmod", name, failed=f"{name} is in use")
    except Unreachable as refused:
        print(refused, flush=True)
        for name in reversed(held):
            nvidia.run("modprobe", name, failed=f"{name} did not come back")
        for name in running:
            nvidia.run("systemctl", "start", name, failed=f"{name} did not come back")
        nvidia.run("nvidia-smi", "-L", failed="the driver that stays does not find the card")  # fmt: skip
        return False
    return True


def unload_again(since):
    """Takes out what was loaded again while the packages went: without its files nothing can load it once more. What
    does not let go of it in some seconds is for left() to tell."""
    if not modules():
        return
    say("the driver was loaded again while its packages went")
    with contextlib.suppress(Unreachable):  # it may tell who loaded it
        asked = ("--since", f"@{since}", "--grep", "nvidia", "--lines", "+20")
        nvidia.run("journalctl", "--no-pager", *asked, failed="the journal says nothing of it")  # fmt: skip
    for _ in range(5):
        with contextlib.suppress(Unreachable):
            for name in modules():
                nvidia.run("rmmod", name, failed=f"{name} is in use")
            return
        time.sleep(5)


def take_driver():
    since = int(time.time())
    if own := shutil.which(UNINSTALL):
        nvidia.run(own, "--silent", failed="NVIDIA's own uninstall")  # fmt: skip
    if names := installed(toolkit=False):
        purge(names, failed="purging the driver")
    unload_again(since)


def take_toolkit():
    """The toolkit, Docker's runtime and NVIDIA's package lists, without which a fresh server is."""
    daemon = nvidia.DAEMON
    if daemon.exists():
        settings = json.loads(daemon.read_text(encoding="utf-8"))
        if (
            settings.get("default-runtime") == "nvidia"
        ):  # Docker would not start without it
            del settings["default-runtime"]
            nvidia.write(daemon, json.dumps(settings))
    command = ("python3", "-I", str(nvidia.RUNTIME_OUT), "created", str(daemon))
    nvidia.run(*command, failed="taking the runtime out of Docker's settings")
    if names := installed(toolkit=True):
        purge(names, failed="purging the toolkit")
    for folder in ("sources.list.d", "preferences.d"):
        for path in (nvidia.APT / folder).glob("*"):
            if "nvidia" in path.read_text(encoding="utf-8").lower():
                path.unlink()
    for folder in CDI:
        for path in Path(folder).glob("nvidia*"):
            path.unlink()
    nvidia.apt_get("update", failed="updating the package lists")
    nvidia.run("systemctl", "restart", "docker", failed="restarting Docker")


def left(driver):
    """What is still there of what should be out."""
    found = installed(toolkit=True)
    if shutil.which("nvidia-ctk"):
        found.append("nvidia-ctk")
    told = ("docker", "info", "--format", "{{json .Runtimes}}")
    if "nvidia" in nvidia.runtimes() or '"nvidia"' in host(*told, failed="Docker did not answer"):  # fmt: skip
        found.append("Docker's nvidia runtime")
    if driver:
        found += installed(toolkit=False)
        if shutil.which("nvidia-smi"):
            found.append("nvidia-smi")
        for name, path in (("the driver", nvidia.LOADED), ("nouveau", nvidia.NOUVEAU)):
            if path.exists():
                found.append(f"{name} in the kernel")
    return found


def main(taken):
    try:
        known = facts()
        say(graphics_card.told(**known))
        why = graphics_card.stays(**known)
        if not why and not unload():
            why = "it is in use and could not be unloaded"
    except (Unreachable, OSError) as failure:
        say(f"the card's machine could not be read or put back: {failure}")
        sys.exit(1)
    if why:
        say(f"the driver's install was not tried on this machine: {why}")
    if known["secure_boot"]:
        say("nor was the toolkit's: with Secure Boot on the wizard installs nothing")
        taken.write_text("")
        return
    failed = False
    try:
        if not why:
            take_driver()
        take_toolkit()
    except (Unreachable, OSError, ValueError) as failure:
        say(f"the removal failed: {failure}")
        failed = True
    try:
        remain = left(driver=not why)
    except Unreachable as failure:
        remain = [f"unknown: {failure}"]
    if failed or remain:
        say(f"left on the machine: {', '.join(remain) or 'nothing of the card'}")
        sys.exit(1)
    say(f"{'' if why else 'the driver, '}the toolkit and Docker's runtime are out of the machine")  # fmt: skip
    taken.write_text("toolkit" if why else "driver toolkit")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
