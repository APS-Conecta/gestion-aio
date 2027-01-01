# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What an NVIDIA card lacks, installed from «Revisar» through the wizard's HTTP API, over a server whose commands are
fakes that keep its packages, its Docker and its driver in one file."""

import contextlib
import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import nvidia
import suite
from test_provisionador import InstallTest

HERE = Path(__file__).resolve().parent
RELEASES = {
    "debian 13": "ID=debian\nVERSION_CODENAME=trixie\n",
    "debian 12": "ID=debian\nVERSION_CODENAME=bookworm\n",
    "ubuntu 22.04": "ID=ubuntu\nVERSION_CODENAME=jammy\nUBUNTU_CODENAME=jammy\n",
    "ubuntu 24.04": "ID=ubuntu\nVERSION_CODENAME=noble\nUBUNTU_CODENAME=noble\n",
    "ubuntu 26.04": "ID=ubuntu\nVERSION_CODENAME=resolute\nUBUNTU_CODENAME=resolute\n",
    "fedora": "ID=fedora\n",
}
KERNEL = {"debian": "6.12.57+deb13-amd64", "ubuntu": "6.8.0-155-generic"}
TOOLKIT = {
    "nvidia-container-toolkit": ("1.20.3-1", "nvidia", ["libnvidia-container1"]),
    "libnvidia-container1": ("1.20.3-1", "nvidia", []),
}
# What each distribution's repositories hold: the version, the part of them it is in and what it needs.
ARCHIVE = {
    "debian": {
        "nvidia-kernel-dkms": ("550.163.01-2", "non-free", ["dkms"]),
        "firmware-nvidia-gsp": ("550.163.01-2", "non-free-firmware", []),
        "nvidia-smi": ("550.163.01-2", "non-free", []),
        "libcuda1": ("550.163.01-2", "non-free", []),
        "nvidia-persistenced": ("550.163.01-1", "contrib", []),
        "nvidia-modprobe": ("550.163.01-1", "contrib", []),
        "dkms": ("3.2.0-1", "main", []),
        "linux-headers-6.12.57+deb13-amd64": ("6.12.57-1", "main", []),
        "linux-headers-amd64": ("6.12.57-1", "main", []),
        **TOOLKIT,
    },
    "ubuntu": {
        "ubuntu-drivers-common": ("1:0.9.7", "main", []),
        "nvidia-headless-no-dkms-595-server-open": (
            "595.112.13-0ubuntu1",
            "main",
            ["nvidia-firmware-595-server-595.112.13"],
        ),
        "nvidia-firmware-595-server-595.112.13": ("595.112.13-0ubuntu1", "main", []),
        "nvidia-utils-595-server": ("595.112.13-0ubuntu1", "main", []),
        "linux-modules-nvidia-595-server-open-generic": ("6.8.0-155.1", "main", []),
        "nvidia-dkms-595-server-open": ("595.112.13-0ubuntu1", "main", ["dkms"]),
        "dkms": ("3.0.11", "main", []),
        "linux-image-6.8.0-163-generic": ("6.8.0-163.1", "main", []),
        "linux-headers-6.8.0-155-generic": ("6.8.0-155.1", "main", []),
        "linux-headers-generic": ("6.8.0-163.1", "main", []),
        **TOOLKIT,
    },
}
# What Debian's apt says of its lists: contrib is on, non-free and its firmware are off.
TARGETS = """\
Debian|http://deb.debian.org/debian/|trixie|/usr/share/keyrings/debian-archive-keyring.pgp|main
Debian|http://deb.debian.org/debian/|trixie|/usr/share/keyrings/debian-archive-keyring.pgp|contrib
Docker|https://download.docker.com/linux/debian/|trixie|/etc/apt/keyrings/docker.asc|stable"""
DRIVERS = {"nvidia-kernel-dkms", "nvidia-headless-no-dkms-595-server-open"}
UBUNTU_TOLD = (
    "nvidia-driver-595-server-open, (kernel modules provided by linux-modules-nvidia-595-server-open-generic)\n"
    "nvidia-driver-620-server-open, (kernel modules provided by linux-modules-nvidia-620-server-open-generic)\n"
    "nvidia-driver-595, (kernel modules provided by linux-modules-nvidia-595-generic)\n"
)

COMMANDS = r"""#!/usr/bin/env python3
import json, os, sys
here, name, args = "@HERE@", os.path.basename(sys.argv[0]), sys.argv[1:]
with open(f"{here}/calls", "a") as calls:
    calls.write(" ".join([name, *args]) + "\n")
with open(f"{here}/server.json") as file:
    held = json.load(file)
said = " ".join([name, *args])
for part in held["fails"]:
    if part in said and "-s" not in args:
        sys.exit("fake: it fails")
packages, archive = held["packages"], held["archive"]
lists = "main contrib"
for path in os.scandir(f"{here}/apt/sources.list.d"):
    with open(path) as file:
        lists += " " + file.read()

def can(package):
    where = archive[package][1] if package in archive else None
    if where == "nvidia":
        return "nvidia.github.io" in lists
    return where in lists.split()

def load():
    if {*packages} & {*held["drivers"]}:
        with open(f"{here}/loaded", "w") as file:
            file.write(held["driver"])
        open(f"{here}/nvidia0", "w").close()

if name == "apt-get" and "indextargets" in args:
    print(held["targets"])
elif name == "apt-get" and "install" in args:
    asked = [arg for arg in args[args.index("install") + 1:] if not arg.startswith("-")]
    if not all(map(can, asked)):
        sys.exit("E: Unable to locate package")
    new = []
    while asked:
        package = asked.pop()
        if package in held["behind"] and "--no-upgrade" not in args:
            asked += archive[package][2]
        if package not in packages and package not in new:
            new.append(package)
            asked += archive[package][2]
    if "-s" in args:
        print("\n".join(f"Remv {package} [1]" for package in held["conflicts"]))
        print("\n".join(f"Inst {package} ({archive[package][0]} x [amd64])" for package in new))
        sys.exit()
    packages += new
    if "nvidia-container-toolkit" in new:
        os.symlink(f"{here}/bin/command", f"{here}/bin/nvidia-ctk")
elif name == "apt-get" and "purge" in args:
    going = args[args.index("purge") + 1:]
    if "-s" in args:
        print("\n".join(f"Purg {package} [1]" for package in going))
        sys.exit()
    held["packages"] = [package for package in packages if package not in going]
    if "nvidia-container-toolkit" in going:
        os.unlink(f"{here}/bin/nvidia-ctk")
elif name == "apt-cache":
    print(f"{args[-1]}:\n  Candidate: {archive[args[-1]][0] if can(args[-1]) else '(none)'}")
elif name == "dpkg-query":
    print("\n".join(f"{package} installed" for package in packages))
elif name == "ubuntu-drivers":
    print(held["told"])
elif name == "nvidia-ctk":
    path, settings = f"{here}/docker/daemon.json", {}
    if os.path.exists(path):
        with open(path) as file:
            settings = json.load(file)
    settings.setdefault("runtimes", {})["nvidia"] = {"args": [], "path": "nvidia-container-runtime"}
    with open(path, "w") as file:
        json.dump(settings, file)
elif name == "modprobe":
    load()
elif name == "nvidia-smi":
    if not os.path.exists(f"{here}/loaded") or held["dead"]:
        sys.exit("NVIDIA-SMI has failed")
    print({"-L": "GPU 0: NVIDIA", "--query-gpu=memory.total": "24564"}.get(args[0], held["capability"]))
elif said in ("systemctl restart docker", "systemctl reload docker") or name == "reboot":
    if name == "reboot":
        os.path.exists(f"{here}/nouveau") and os.unlink(f"{here}/nouveau")
        load()
        with open(f"{here}/boot", "w") as file:
            file.write("second")
    try:
        with open(f"{here}/docker/daemon.json") as file:
            held["runtimes"] = json.load(file).get("runtimes", {})
    except OSError:
        held["runtimes"] = {}
    if "reload" not in args:
        held["running"] = [each for each in held["running"] if held["containers"][each] == "always"]
elif name == "docker" and args[0] == "info":
    print(json.dumps(held["runtimes"]))
elif name == "docker" and args[0] == "ps":
    print("\n".join(held["running"]))
elif name == "docker" and args[0] == "start":
    held["running"].append(args[1])
elif name not in ("systemctl", "dpkg", "apt-get"):
    sys.exit(f"fake: {said}")
with open(f"{here}/server.json", "w") as file:
    json.dump(held, file)
"""


class Nvidia(InstallTest):
    """A server with an NVIDIA card that lacks its driver and the toolkit, the free driver on the card, and another
    program in its Docker."""

    SYSTEM = "debian 13"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        for folder in ("bin", "apt/sources.list.d", "docker", "pci/a", "drm", "dpkg"):
            (self.dir / folder).mkdir(parents=True)
        command = self.dir / "bin/command"
        command.write_text(COMMANDS.replace("@HERE@", str(self.dir)), encoding="utf-8")
        command.chmod(0o755)
        for name in (
            *(
                "apt-get",
                "apt-cache",
                "dpkg-query",
                "dpkg",
                "ubuntu-drivers",
                "modprobe",
            ),
            *("nvidia-smi", "systemctl", "docker", "reboot"),
        ):
            (self.dir / "bin" / name).symlink_to(command)
        (self.dir / "pci/a/vendor").write_text("0x10de\n", encoding="ascii")
        (self.dir / "pci/a/class").write_text("0x030000\n", encoding="ascii")
        (self.dir / "nouveau").touch()
        (self.dir / "boot").write_text("first", encoding="ascii")
        (self.dir / "calls").touch()
        (self.dir / "installed").write_text(
            "docker=present\nqrencode=added\n", encoding="utf-8"
        )
        (self.dir / "docker/daemon.json").write_text(
            '{"log-driver": "local"}', encoding="utf-8"
        )
        self.held = {
            "packages": ["qrencode"],
            "containers": {
                "inventario": "no",
                "nextcloud-aio-mastercontainer": "always",
            },
            "running": ["inventario", "nextcloud-aio-mastercontainer"],
            "drivers": sorted(DRIVERS),
            "capability": "8.9",
            "told": UBUNTU_TOLD,
            "targets": TARGETS,
            "runtimes": {},
            "fails": [],
            "conflicts": [],
            "behind": [],
            "dead": False,
        }
        for patch in (
            mock.patch.multiple(
                nvidia,
                RECORD=self.dir / "installed",
                LOADED=self.dir / "loaded",
                NOUVEAU=self.dir / "nouveau",
                BOOT=self.dir / "boot",
                SECURE_BOOT=self.dir / "secure",
                UNFINISHED=self.dir / "dpkg",
                APT=self.dir / "apt",
                DAEMON=self.dir / "docker/daemon.json",
                WAIT=0,
            ),
            mock.patch.multiple(
                suite,
                NVIDIA_DEVICE=self.dir / "nvidia0",
                PCI=self.dir / "pci",
                DRM=self.dir / "drm",
            ),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.on(self.SYSTEM)
        super().setUp()
        self.suite.gpu = suite.Suite.gpu
        self.suite.machine |= {"memory_gib": 32, "cores": 8}
        self.claim()

    def on(self, system):
        """The server's distribution, with its kernel, its repositories and its driver."""
        kind = system.split()[0]
        (self.dir / "os-release").write_text(RELEASES[system], encoding="utf-8")
        environment = {
            "PATH": f"{self.dir}/bin:{os.environ['PATH']}",
            "OS_RELEASE": str(self.dir / "os-release"),
            "DEBIAN_VERSION": "/dev/null",
        }
        self.enterContext(mock.patch.dict(os.environ, environment))
        release = mock.Mock(release=KERNEL.get(kind, "6.1"))
        self.enterContext(mock.patch.object(nvidia.os, "uname", lambda: release))
        version = {"debian": "550.163.01"}.get(kind, "595.112.13")
        self.has(
            archive=ARCHIVE.get(kind, {}),
            driver=f"NVRM version: NVIDIA UNIX x86_64 Kernel Module  {version}  Release Build\n",
        )

    def has(self, **changes):
        with contextlib.suppress(FileNotFoundError):
            self.held = self.server_now()
        self.held |= changes
        (self.dir / "server.json").write_text(json.dumps(self.held), encoding="utf-8")

    def server_now(self):
        return json.loads((self.dir / "server.json").read_text(encoding="utf-8"))

    def calls(self):
        return (self.dir / "calls").read_text(encoding="utf-8").splitlines()

    def everything_there(self):
        """Every file of the server but the fakes' own, and its packages, runtimes and what runs."""
        now = self.server_now()
        kept = {name: now[name] for name in ("packages", "runtimes", "running")}
        files = {
            str(path): path.read_bytes()
            for folder in ("apt", "docker")
            for path in (self.dir / folder).rglob("*")
            if path.is_file()
        }
        return kept | files | {"record": self.record()}

    def record(self):
        lines = (self.dir / "installed").read_text(encoding="utf-8").split()
        return dict(line.split("=") for line in lines)

    def card(self):
        return self.browser.get("/api/state")[1]["ai"]["card"]

    def accept(self):
        answer = self.browser.request("POST", "/api/nvidia", {})
        self.done()
        return answer

    def done(self):
        if self.server.app.card_worker:
            self.server.app.card_worker.join(30)

    def boots(self):
        """The server restarts, and the wizard with it."""
        self.stop()
        subprocess.run([self.dir / "bin/reboot"], check=True)
        self.start()
        self.browser = self.operator()
        self.done()

    def log(self):
        state = self.server.app.state.read()
        return [line["text"] for line in state["nvidia"]["log"]]

    def nothing_changed_it(self):
        changes = ("install", "update", "configure", "restart", "start", "modprobe")
        for call in self.calls():
            self.assertFalse({*changes} & {*call.split()}, call)


class Offer(Nvidia):
    def test_revisar_says_what_is_missing_who_stops_and_that_a_restart_may_follow(self):
        card = self.card()
        self.assertTrue(card["offer"])
        for said in (
            "le falta su controlador y el NVIDIA Container Toolkit",
            "repositorios de Debian y de NVIDIA",
            "reinicies el servidor",
            "otros programas: inventario.",
        ):
            self.assertIn(said, card["text"])
        self.assertNotIn("mastercontainer", card["text"])

    def test_an_offer_nobody_accepts_changes_nothing_and_the_install_goes_on(self):
        before = self.everything_there()
        self.card()
        self.assertEqual(self.install()[0], 202)
        self.server.app.worker.join(30)
        self.assertEqual(self.everything_there(), before)
        self.nothing_changed_it()
        self.assertIsNone(self.card())  # after «Instalar» there is no offer
        self.assertEqual(self.accept()[0], 409)
        self.nothing_changed_it()

    def test_with_secure_boot_on_it_explains_the_steps_and_installs_nothing(self):
        (self.dir / "secure").write_bytes(b"\6\0\0\0\1")
        before = self.everything_there()
        card = self.card()
        self.assertFalse(card["offer"])
        self.assertIn("desactiva «Secure Boot»", card["text"])
        status, body = self.accept()
        self.assertEqual((status, body["error"]), (409, card["text"]))
        self.assertEqual(self.everything_there(), before)
        self.nothing_changed_it()

    def test_with_secure_boot_off_it_makes_the_offer(self):
        (self.dir / "secure").write_bytes(b"\6\0\0\0\0")
        self.assertTrue(self.card()["offer"])

    def test_a_system_whose_driver_is_too_old_or_that_the_suite_does_not_know_gets_no_offer(
        self,
    ):
        for system, said in (
            ("debian 12", "anterior al que «IA» necesita (versión 550)"),
            ("fedora", "solo instala lo que le falta a una tarjeta NVIDIA en Debian"),
        ):
            with self.subTest(system):
                self.on(system)
                self.assertFalse(self.card()["offer"])
                self.assertIn(said, self.card()["text"])
                self.assertEqual(self.accept()[0], 409)
        self.nothing_changed_it()

    def test_an_old_driver_that_was_already_loaded_is_left_alone(self):
        (self.dir / "loaded").write_text("NVRM version: x  535.261.03  R", "ascii")
        self.assertFalse(self.card()["offer"])
        self.assertIn("es la versión 535.261.03", self.card()["text"])

    def test_a_server_without_an_nvidia_card_or_with_one_that_works_hears_nothing(self):
        (self.dir / "pci/a/vendor").write_text("0x1002", encoding="ascii")
        self.assertIsNone(self.card())
        self.assertEqual(self.accept()[1]["error"], nvidia.NOT_OFFERED)


class OnDebian(Nvidia):
    DRIVER = (
        *("nvidia-kernel-dkms", "firmware-nvidia-gsp", "nvidia-smi", "libcuda1"),
        *("nvidia-persistenced", "nvidia-modprobe", "linux-headers-amd64"),
        "linux-headers-6.12.57+deb13-amd64",
    )

    def test_accepted_it_installs_the_driver_and_the_toolkit_and_asks_for_the_restart(
        self,
    ):
        self.assertEqual(self.accept()[0], 202)
        self.assertEqual(self.card()["status"], "restart")
        self.assertIn("sudo reboot", self.card()["text"])
        self.assertFalse(self.card()["offer"])
        record = self.record()
        for name in (*self.DRIVER, "nvidia-container-toolkit"):
            self.assertEqual(record[name], "card", name)
        for name in ("dkms", "libnvidia-container1", nvidia.SOURCE, nvidia.COMPONENTS):
            self.assertEqual(record[name], "added", name)
        self.assertEqual((record["docker"], record["qrencode"]), ("present", "added"))
        now = json.loads((self.dir / "docker/daemon.json").read_text("utf-8"))
        self.assertEqual(now.pop("runtimes").keys(), {"nvidia"})
        self.assertEqual(now, {"log-driver": "local"})
        # Docker takes the card in at the server's restart: nothing in it stops before
        self.assertNotIn("systemctl restart docker", self.calls())

    def test_only_the_components_that_were_off_are_added_from_the_servers_own_places(
        self,
    ):
        self.accept()
        text = (self.dir / "apt/sources.list.d/aps-nvidia-driver.sources").read_text()
        self.assertIn(
            "URIs: http://deb.debian.org/debian/\nSuites: trixie\nComponents: non-free non-free-firmware\n"
            "Signed-By: /usr/share/keyrings/debian-archive-keyring.pgp\n",
            text,
        )
        self.assertNotIn("docker.com", text)

    def test_after_the_restart_it_goes_on_and_the_card_is_ready(self):
        self.accept()
        self.boots()
        self.assertIsNone(self.card())
        state = self.browser.get("/api/state")[1]
        self.assertIn("GPU NVIDIA con su NVIDIA Container Toolkit", state["ai"]["gpu"])
        self.assertEqual(self.log()[-1], nvidia.READY)
        self.assertIn("nvidia-kernel-dkms", self.record())

    def test_the_wizard_starting_without_a_restart_of_the_server_keeps_asking_for_it(
        self,
    ):
        self.accept()
        self.stop()
        self.start()
        self.browser = self.operator()
        self.assertEqual(self.card()["status"], "restart")

    def test_who_never_restarts_installs_with_the_processor_and_the_log_tells(self):
        self.accept()
        self.assertEqual(self.install()[0], 202)
        self.server.app.worker.join(30)
        said = [line["text"] for line in self.progress()["log"]]
        self.assertEqual(said[0], nvidia.BEGUN)
        self.assertIn(nvidia.NEEDS_RESTART, said)
        self.assertEqual(self.progress()["status"], "done")

    def test_a_card_that_does_not_answer_after_the_restart_leaves_the_server_as_it_was(
        self,
    ):
        before = self.everything_there()
        self.accept()
        self.has(dead=True)
        self.boots()
        card = self.card()
        self.assertEqual((card["status"], card["offer"]), ("failed", True))
        self.assertIn(nvidia.NO_ANSWER, card["text"])
        after = self.everything_there()
        for key in before.keys() - {"runtimes", "running", str(nvidia.DAEMON)}:
            self.assertEqual(after[key], before[key], key)
        self.assertEqual(
            json.loads(nvidia.DAEMON.read_text("utf-8")), {"log-driver": "local"}
        )
        self.assertIn("systemctl reload docker", self.calls())

    def test_an_old_card_that_needs_a_newer_driver_says_so_and_takes_it_back(self):
        self.accept()
        self.has(capability="6.1")
        self.boots()
        self.assertIn("la 570 o una posterior con esta tarjeta", self.card()["text"])
        self.assertNotIn("nvidia-kernel-dkms", self.server_now()["packages"])

    def test_each_failure_leaves_the_server_as_it_was_and_says_why(self):
        for fails, said in (
            ({"fails": ["update"]}, nvidia.NO_LISTS),
            (
                {"fails": ["--no-install-recommends nvidia-kernel"]},
                nvidia.NOT_INSTALLED,
            ),
            ({"fails": ["install --no-install-recommends nvidia-c"]}, "apt no pudo"),
            ({"fails": ["nvidia-ctk"]}, nvidia.NO_RUNTIME),
            ({"conflicts": ["cuda-drivers"]}, "programa puede estar usando (cuda-dri"),
        ):
            with self.subTest(said=said):
                before = self.everything_there()
                self.has(**{"fails": [], "conflicts": []} | fails)
                self.assertEqual(self.accept()[0], 202)
                card = self.card()
                self.assertEqual((card["status"], card["offer"]), ("failed", True))
                self.assertIn(said, card["text"])
                self.assertIn("«IA» usa el procesador", self.log()[-1])
                self.assertEqual(self.everything_there(), before)

    def test_a_second_try_takes_back_what_the_first_could_not(self):
        before = self.everything_there()
        self.has(fails=["nvidia-ctk", "apt-get purge", " purge "])
        self.accept()
        self.assertIn("Tampoco se pudo quitar todo", self.card()["text"])
        self.assertIn("nvidia-kernel-dkms", self.record())
        self.has(fails=["nvidia-ctk"])
        self.assertEqual(self.accept()[0], 202)
        self.assertEqual(self.everything_there(), before)
        self.assertIn(nvidia.FAILED.format(nvidia.NO_RUNTIME), self.card()["text"])

    def test_a_second_try_starts_what_ran_before_docker_failed_to_restart(self):
        (self.dir / "nouveau").unlink()
        ran = self.server_now()["running"]
        self.has(fails=["systemctl restart docker", "docker start", " purge "])
        self.accept()
        self.assertIn("Tampoco se pudo quitar todo", self.card()["text"])
        self.has(fails=[], running=[])  # what a Docker that did not start leaves
        self.accept()
        self.assertEqual(self.log()[-1], nvidia.READY)
        self.assertEqual(sorted(self.server_now()["running"]), sorted(ran))

    def test_a_kernel_that_is_not_the_systems_last_asks_for_its_update_and_none_is_brought(
        self,
    ):
        without, newer = {**ARCHIVE["debian"]}, {**ARCHIVE["debian"]}
        del without["linux-headers-6.12.57+deb13-amd64"]
        image = "linux-image-6.12.123+deb13-amd64"
        newer["linux-headers-amd64"] = ("6.12.123-1", "main", [image])
        newer[image] = ("6.12.123-1", "main", [])
        for archive in (without, newer):
            self.has(archive=archive)
            before = self.everything_there()
            self.accept()
            self.assertIn("Actualiza el sistema, reinicia", self.card()["text"])
            self.assertEqual(self.everything_there(), before)

    def test_what_a_cut_left_goes_on_and_each_thing_was_recorded_before_it_came(self):
        seen, cuts = [], []
        real = nvidia.host

        def host(*command, **named):
            words = [*command]
            if "install" in words and "-s" not in words:
                asked = words[words.index("--no-install-recommends") + 1 :]
                seen.extend((name, self.record().get(name)) for name in asked)
                if "nvidia-container-toolkit" in asked and not cuts:
                    cuts.append(asked)
                    raise SystemExit  # the power goes
            return real(*command, **named)

        with mock.patch.object(nvidia, "host", host):
            self.accept()
            self.assertEqual(self.card()["status"], "installing")
            self.assertEqual(self.install()[1]["error"], nvidia.BUSY)
            self.stop()
            self.start()
            self.browser = self.operator()
            self.done()
        self.assertEqual({how for _, how in seen}, {"card"})
        self.assertEqual(self.card()["status"], "restart")
        self.assertIn(nvidia.RESUMED, self.log())

    def test_with_nothing_on_the_card_it_is_ready_at_once_and_what_ran_in_docker_runs(
        self,
    ):
        (self.dir / "nouveau").unlink()
        self.accept()
        self.assertIsNone(self.card())
        self.assertEqual(self.log()[-1], nvidia.READY)
        self.assertEqual(self.calls().count("systemctl restart docker"), 1)
        self.assertEqual(
            sorted(self.server_now()["running"]),
            ["inventario", "nextcloud-aio-mastercontainer"],
        )

    def test_a_docker_that_does_not_start_with_the_card_gets_its_settings_back(self):
        (self.dir / "nouveau").unlink()
        self.has(fails=["systemctl restart docker"])
        before = self.everything_there()
        self.accept()
        self.assertIn(nvidia.NO_DOCKER, self.card()["text"])
        after = self.everything_there()
        daemon = str(nvidia.DAEMON)
        self.assertEqual(json.loads(after.pop(daemon)), json.loads(before.pop(daemon)))
        self.assertEqual(after, before)

    def test_a_loaded_driver_stays_as_it_is_and_only_the_toolkit_comes(self):
        (self.dir / "loaded").write_text("NVRM version: x  580.95.05  R", "ascii")
        (self.dir / "nvidia0").touch()
        self.assertIn("le falta el NVIDIA Container Toolkit", self.card()["text"])
        self.accept()
        self.assertNotIn("nvidia-kernel-dkms", self.record())
        self.assertNotIn(nvidia.COMPONENTS, self.record())
        self.assertIn("nvidia-container-toolkit", self.record())

    def test_a_card_that_only_docker_does_not_know_gets_its_runtime_and_no_package(
        self,
    ):
        (self.dir / "loaded").write_text("NVRM version: x  580.95.05  R", "ascii")
        (self.dir / "nvidia0").touch()
        (self.dir / "bin/nvidia-ctk").symlink_to(self.dir / "bin/command")
        self.has(packages=["qrencode", *TOOLKIT])
        self.assertIn("le falta que Docker la conozca", self.card()["text"])
        self.accept()
        self.assertEqual(
            self.record(),
            {"docker": "present", "qrencode": "added", nvidia.RUNTIME: "added"},
        )

    def test_docker_settings_made_for_the_card_go_when_it_fails(self):
        nvidia.DAEMON.unlink()
        self.accept()
        self.assertEqual(self.record()[nvidia.RUNTIME], "created")
        self.has(dead=True)
        self.boots()
        self.assertFalse(nvidia.DAEMON.exists())


class OnUbuntu(Nvidia):
    SYSTEM = "ubuntu 24.04"

    def test_each_version_gets_the_server_driver_that_ubuntu_puts_first_for_the_card(
        self,
    ):
        self.accept()
        record = self.record()
        for name in (
            *("ubuntu-drivers-common", "nvidia-headless-no-dkms-595-server-open"),
            *("nvidia-utils-595-server", "nvidia-container-toolkit"),
            "linux-modules-nvidia-595-server-open-generic",
        ):
            self.assertEqual(record[name], "card", name)
        self.assertEqual(record["nvidia-firmware-595-server-595.112.13"], "added")
        self.assertNotIn("nvidia-dkms-595-server-open", record)
        self.assertNotIn(nvidia.COMPONENTS, record)
        self.boots()
        self.assertEqual(self.log()[-1], nvidia.READY)

    def test_modules_for_a_newer_kernel_give_way_to_ones_built_for_this_one(self):
        archive = {**ARCHIVE["ubuntu"]}
        modules = "linux-modules-nvidia-595-server-open-generic"
        archive[modules] = ("6.8", "main", ["linux-image-6.8.0-163-generic"])
        self.has(archive=archive)
        self.accept()
        record = self.record()
        self.assertEqual(record["nvidia-dkms-595-server-open"], "card")
        self.assertEqual(record["linux-headers-6.8.0-155-generic"], "card")
        self.assertNotIn("linux-image-6.8.0-163-generic", record)

    def test_headers_that_are_there_stay_and_bring_no_newer_kernel(self):
        """Ubuntu's apt upgrades the kernel's package along with that of its headers, as both are of one source."""
        archive, image = {**ARCHIVE["ubuntu"]}, "linux-image-6.8.0-163-generic"
        here = ["linux-headers-6.8.0-155-generic", "linux-headers-generic"]
        for name in ("linux-modules-nvidia-595-server-open-generic", here[1]):
            archive[name] = ("6.8.0-163.1", "main", [image])
        self.has(archive=archive, packages=["qrencode", *here], behind=here[1:])
        self.accept()
        record = self.record()
        self.assertEqual(record["nvidia-dkms-595-server-open"], "card")
        self.assertFalse({*here, image} & {*record})

    def test_a_card_that_ubuntu_has_no_driver_for_takes_everything_back(self):
        self.has(told="nvidia-driver-390, (kernel modules provided by nvidia-dkms-390)")
        before = self.everything_there()
        self.accept()
        self.assertIn(nvidia.NO_DRIVER, self.card()["text"])
        self.assertEqual(self.everything_there(), before)


class Key(unittest.TestCase):
    def test_it_is_nvidias_by_its_fingerprint(self):
        with tempfile.TemporaryDirectory() as home:
            command = ("gpg", "--homedir", home, "--show-keys", "--with-colons")
            told = subprocess.run(
                [*command, nvidia.KEY], capture_output=True, text=True, check=True
            )
        self.assertEqual(
            re.findall(r"(?m)^pub.*\nfpr:+([0-9A-F]{40}):$", told.stdout),
            ["C95B321B61E88C1809C4F759DDCAE044F796ECB0"],
        )

    def test_its_repository_gives_the_toolkits_four_packages_and_no_other(self):
        self.assertIn(
            "Package: *\nPin: origin nvidia.github.io\nPin-Priority: -1\n",
            nvidia.TOOLKIT_ONLY,
        )


del InstallTest, Nvidia
if __name__ == "__main__":
    unittest.main()
