#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A new install that fails, or that somebody cuts, leaves the server as it was (aps/bootstrap/install.sh, `undo`). The
installer, the mastercontainer's start and the uninstall's packages.sh run whole on a stand-in for the server: a folder
that holds what it has on its disk, in Docker, in apt and in systemd, with commands that change it as the real ones do.
Each of its calls can fail before or after its work, or have the person's Ctrl-C or a closed session with it."""

import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

APS = Path(__file__).resolve().parents[1]
TAG = "v1.0.1"
MASTER = "ghcr.io/aps-conecta/gestion-mastercontainer"
PINNED = f"{MASTER}@sha256:{'a' * 64}"
ENTRANCE = f"ghcr.io/aps-conecta/gestion-entrance@sha256:{'b' * 64}"
# what a server with a release that this one updates has besides its bundle's version or its wizard's state
STORED = {
    "var/lib/aps-conecta/installed": "docker=present\n",
    "var/lib/aps-conecta/ports": "page=8081\n",
}
PINS = {**STORED, "opt/aps-conecta/gestion/images.lock": f"{ENTRANCE}\n"}
TRIAL = "docker run --name aps-conecta-entrance-trial"
SUITE = "docker run --init "  # the master container
AS_IT_WAS = "El servidor quedó como estaba."
LINK = "https://192.0.2.1:8081/#one-time"
# the folders of the server that the scripts name, each of them in the stand-in's own
ROOTS = ("/etc/", "/opt/", "/proc/", "/run/", "/usr/local/", "/var/lib/")
# the server's own commands that count as a step of the install; the rest of its commands are the host's
STEPS = ("cp", "curl", "install", "mv", "tar")
FAKES = (
    *("apt-get", "df", "docker", "dpkg-query", "ctr", "getent", "groupdel", "id"),
    *("ip", "logger", "openssl", "python3", "qrencode", "ss", "systemctl"),
)
BRINGS = {
    "docker-ce": ["iptables", "containerd.io", "docker-ce-cli", "docker-ce"],
    "qrencode": ["libqrencode4", "qrencode"],
}
COMMANDS = {"docker-ce-cli": "docker", "containerd.io": "ctr", "qrencode": "qrencode"}

FAKE = r"""
import os, sys
from pathlib import Path

ROOT, BIN = Path(@ROOT@), Path(@BIN@)
BRINGS, COMMANDS, STEPS = @BRINGS@, @COMMANDS@, @STEPS@
name, args = Path(sys.argv[0]).name, sys.argv[1:]
line = " ".join([name, *args])
with open(BIN.parent / "calls", "a+") as calls:
    calls.write(line + "\n")
    calls.seek(0)
    count = len(calls.readlines())
at, how = os.environ.get("AT"), os.environ.get("HOW")
hit = at == str(count)
if hit and how == "before" or line == os.environ.get("FAILS"):
    sys.exit(1)
trial = "/bootstrap/entrance_trial.py" in line and args[-1] != "clear"
if trial:  # what it writes in the kernel stays when it is killed
    (ROOT / "network-rules").touch()
    (ROOT / "docker/container").mkdir(exist_ok=True)
    (ROOT / "docker/container" / args[args.index("--name") + 1]).touch()
if hit and how in ("INT", "HUP"):
    os.killpg(0, {"HUP": 1, "INT": 2}[how])


def there(kind):
    folder = ROOT / kind
    folder.mkdir(exist_ok=True)
    return folder


def end(code=0, said=""):
    if said:
        print(said)
    sys.exit(1 if hit and how == "after" else code)


def held(kind):
    return sorted(p.name.replace("|", "/") for p in there("docker/" + kind).iterdir())


def docker_has(kind, one):
    return there("docker/" + kind) / one.replace("/", "|")


def last_of(option):
    return [args[i + 1] for i, a in enumerate(args) if a == option]


if name == "cp" and os.environ.get("CUT") in args:
    os.spawnv(os.P_WAIT, "@HOST@/cp", [name, *args])
    copy = Path(args[-1] + args[-2] if "--parents" in args else args[-1])
    if copy.is_file():
        copy.write_bytes(copy.read_bytes()[:3])
    sys.exit(1)
if name in STEPS:
    end(os.spawnv(os.P_WAIT, "@HOST@/" + name, [name, *args]))
if name == "id":
    end(said="0")
if name == "df":
    end(said="Avail\n1000000000000")
if name == "dpkg-query" and "${Version}" in line:
    end(said=(there("apt") / args[-1]).read_text())
if name == "dpkg-query":
    end(0 if (there("apt") / args[-1]).exists() else 1, "installed" if (there("apt") / args[-1]).exists() else "")
if name == "apt-get":
    simulated = "-s" in args or "-qq -s" in line
    if "update" in args:
        end()
    if "install" in args:
        come = [p for asked in args if asked in BRINGS for p in BRINGS[asked]]
        come = [p for p in come if not (there("apt") / p).exists()]
        newer = os.environ.get("NEWER", "").split()
        gone = [p for p in os.environ.get("REMOVES", "").split() if (there("apt") / p).exists()]
        if simulated:
            said = [f"Remv {p} [1]" for p in gone] + [f"Inst {p} [1] (2 Debian [amd64])" for p in newer]
            end(said="\n".join([*said, *(f"Inst {p} (1 Debian [amd64])" for p in come)]))
        for package in gone:
            (there("apt") / package).unlink()
        for package in newer:
            (there("apt") / package).write_text("2")
        for package in come:
            (there("apt") / package).touch()
            if package in COMMANDS:
                os.link(BIN / "id", BIN / COMMANDS[package])
            if package == "docker-ce":
                for folder in ("var/lib/docker", "etc/docker", "var/lib/containerd", "opt/containerd"):
                    (ROOT / folder).mkdir(parents=True, exist_ok=True)
                (ROOT / "group-docker").touch()
                (ROOT / "docker0").touch()
        end()
    asked = [p for p in args[args.index("purge") + 1:]]
    needed = [os.environ["NEEDED"]] if "iptables" in asked and "NEEDED" in os.environ else []
    going = [p for p in [*asked, *needed] if (there("apt") / p).exists()]
    if simulated:
        end(said="\n".join(f"Purg {p}" for p in going))
    for package in going:
        (there("apt") / package).unlink()
        if package in COMMANDS:
            (BIN / COMMANDS[package]).unlink()
    end()
if name == "ctr":
    end(said="moby\n" + os.environ.get("SPACES", ""))
if name == "getent":
    group = ROOT / "group-docker"
    end(0 if group.exists() else 2, "docker:x:990:" + os.environ.get("MEMBERS", "") if group.exists() else "")
if name == "groupdel":
    (ROOT / "group-docker").unlink()
    end()
if name == "ip":
    (ROOT / "docker0").unlink()
    end()
if name == "systemctl":
    wants = there("enabled")
    if "enable" in args:
        assert (ROOT / "etc/systemd/system" / args[-1]).exists(), line
        (wants / args[-1]).touch()
    if "disable" in args:
        (wants / args[-1]).unlink(missing_ok=True)
    end()
if name == "python3":
    state = ROOT / "var/lib/aps-conecta"
    if args[0].endswith("ports.py"):
        state.mkdir(parents=True, exist_ok=True)
        (state / "ports").write_text("page=8081\naio=8080\ncalls=3478\n")
        end()
    (state / "provisionador").mkdir(parents=True, exist_ok=True)
    (state / "provisionador/state.json").write_text("{}")
    end(said="@LINK@")
if name == "docker":
    if os.environ.get("SILENT") or (ROOT / "docker-is-gone").exists():
        end(1)
    what, how_to = args[0], args[1]
    if what == "pull":
        docker_has("image", args[-1]).touch()
        end()
    if what == "tag":
        docker_has("image", args[-1]).touch()
        end()
    if trial:
        if not hit:
            (ROOT / "network-rules").unlink()
        end(1 if "REFUSED" in os.environ else 0, os.environ.get("REFUSED", os.environ.get("HELD", "")))
    if "entrance_trial.py" in line:
        (ROOT / "network-rules").unlink(missing_ok=True)
        end()
    if what == "stop":
        end()
    if what == "run":
        docker_has("container", last_of("--name")[0]).touch()
        for volume in last_of("--volume"):
            if not volume.startswith("/"):
                docker_has("volume", volume.split(":")[0]).touch()
        if os.environ.get("GOES"):
            (ROOT / "docker-is-gone").touch()
        if os.environ.get("ADDS"):
            (ROOT / os.environ["ADDS"]).touch()
        if os.environ.get("MEANWHILE"):
            docker_has("container", os.environ["MEANWHILE"]).touch()
        end()
    if what == "rm":
        docker_has("container", args[-1]).unlink(missing_ok=True)
        end()
    if how_to == "ls" and "--filter" in args and "publish=" in line:
        port = line.split("publish=")[1].split("/")[0]
        end(said=os.environ.get("CONTAINER_" + port, ""))
    if how_to == "ls":
        end(said="\n".join(f"{what} {one}" for one in held(what)))
    if how_to == "inspect":
        found = docker_has(what, args[-1])
        end(0 if found.exists() else 1, "@MASTER@:stable @TAG@" if found.exists() else "")
    if how_to == "rm":
        found = docker_has(what, args[-1])
        if not found.exists() or args[-1] == os.environ.get("STUCK"):
            end(1)
        found.unlink()
        end()
if name == "ss":
    end(said=os.environ.get("PROGRAM_" + line.split(":")[-1], ""))
if name in ("logger", "openssl", "qrencode"):
    end()
sys.exit(f"fake: unexpected call: {line}")
"""


class Server:
    """The stand-in, without Docker and without qrencode unless `packages` has them. `files` are on its disk, `links`
    too, each with what it names, and `docker` in its Docker, as «<kind>/<name>»."""

    def __init__(self, folder, host, packages=(), files=None, links=None, docker=()):
        self.dir, self.root, self.bin = folder, folder / "server", folder / "bin"
        self.host = host
        for made in (self.root, self.bin, folder / "release", folder / "tmp"):
            made.mkdir()
        for kind in ("apt", "docker", "enabled", "etc/apt/sources.list.d", "opt"):
            (self.root / kind).mkdir(parents=True)
        for kind in ("etc/systemd/system", "run", "usr/local/sbin", "var/lib"):
            (self.root / kind).mkdir(parents=True)
        values = {
            "@ROOT@": repr(str(self.root)),
            "@BIN@": repr(str(self.bin)),
            "@HOST@": str(host),
            "@BRINGS@": repr(BRINGS),
            "@COMMANDS@": repr(COMMANDS),
            "@STEPS@": repr(STEPS),
            "@LINK@": LINK,
            "@MASTER@": MASTER,
            "@TAG@": TAG,
        }
        fake = FAKE
        for old, new in values.items():
            fake = fake.replace(old, new)
        for name in (*FAKES, *STEPS):
            if name not in COMMANDS.values():
                (self.bin / name).write_text(f"#!{sys.executable} -ISB\n{fake}")
                (self.bin / name).chmod(0o755)
        for package in packages:
            for one in BRINGS[package]:
                (self.root / "apt" / one).touch()
                if one in COMMANDS:
                    shutil.copy(self.bin / "id", self.bin / COMMANDS[one])
        for name, text in (files or {}).items():
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text(text, encoding="utf-8")
        for name, target in (links or {}).items():
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).symlink_to(self.root / target)
        for thing in docker:
            kind, name = thing.split("/", 1)
            (self.root / "docker" / kind).mkdir(exist_ok=True)
            (self.root / "docker" / kind / name.replace("/", "|")).touch()
        self.publish()

    def script(self, name):
        """One of the scripts, whose folders are the stand-in's."""
        text = (APS / name).read_text(encoding="utf-8")
        for folder in ROOTS:
            text = text.replace(folder, f"{self.root}{folder}")
        text = text.replace("/sys/class/net/", f"{self.root}/")
        return text.replace("https://download.docker.com/", f"file://{self.dir}/keys/")

    def publish(self):
        bundle = self.dir / "bundle"
        for name, text in {
            "VERSION": f"{TAG}\n",
            "images.lock": f"{PINNED}\n{ENTRANCE}\n",
            "bootstrap/mastercontainer.sh": self.script("bootstrap/mastercontainer.sh"),
            "uninstall/packages.sh": self.script("uninstall/packages.sh"),
            "command/launcher.sh": "",
            "provisionador/provisionador.py": "",
        }.items():
            (bundle / name).parent.mkdir(parents=True, exist_ok=True)
            (bundle / name).write_text(text, encoding="utf-8")
        for system in ("debian", "ubuntu"):
            key = self.dir / f"keys/linux/{system}/gpg"
            key.parent.mkdir(parents=True)
            key.write_text("Docker's key\n")
        packed = self.dir / f"release/gestion-aio-{TAG}.tar.gz"
        with tarfile.open(packed, "w:gz") as tar:
            tar.add(bundle, arcname=".")
        script = self.script("bootstrap/install.sh")
        for old, new in (
            ('\nRELEASE_TAG=""\n', f'\nRELEASE_TAG="{TAG}"\n'),
            (
                '\nBUNDLE_SHA256=""\n',
                f'\nBUNDLE_SHA256="{hashlib.sha256(packed.read_bytes()).hexdigest()}"\n',
            ),
        ):
            assert script.count(old) == 1, old
            script = script.replace(old, new)
        (self.dir / "install.sh").write_text(script, encoding="utf-8")

    def install(self, at=None, how=None, **env):
        """The one command; its exit code, its output and its calls. The call number `at` goes wrong as `how` says."""
        (self.dir / "calls").write_text("")
        release = self.root / "etc/os-release"
        ran = subprocess.run(
            [shutil.which("bash"), str(self.dir / "install.sh")],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            check=False,
            encoding="utf-8",
            start_new_session=True,
            env={
                "PATH": f"{self.bin}:{self.host}",
                "TMPDIR": str(self.dir / "tmp"),
                "OS_RELEASE": str(release),
                "GESTION_DOWNLOAD_URL": f"file://{self.dir}/release",
                **({"AT": str(at), "HOW": how} if at else {}),
                **env,
            },
        )
        return ran.returncode, ran.stdout, (self.dir / "calls").read_text().splitlines()

    def look(self):
        """Everything the server has: each file with its text and its mode, each folder, each link with what it names,
        and the installer's own."""
        found = {}
        for folder in (self.root, self.bin, self.dir / "tmp"):
            for path in sorted(folder.rglob("*")):
                if path.is_symlink():
                    text = path.readlink()
                else:
                    text = None if path.is_dir() else path.read_bytes()
                # the stand-in makes an empty folder for each kind of thing when it is asked for it
                if path.parent != self.root / "docker":
                    found[str(path.relative_to(self.dir))] = path.lstat().st_mode, text
        return found


SYSTEM = {
    "etc/os-release": "ID=debian\nVERSION_CODENAME=bookworm\n",
    "proc/meminfo": f"MemTotal: {8 * 2**20} kB\n",
}
# what another program and an earlier uninstall left, some of it under the suite's own names
OTHERS = {
    "etc/apt/keyrings/docker.asc": "another key\n",
    "etc/apt/sources.list.d/docker.sources": "another source\n",
    "opt/aps-conecta/conservado-2026-01-02-un-centro/copias/config": "[repository]\n",
    "var/lib/aps-conecta/conservado-2026-01-02-un-centro/LEEME.txt": "lo conservado\n",
    "var/lib/docker/volumes/libro": "of another program\n",
}
IN_DOCKER = (
    "container/inventario",
    "volume/inventario",
    "volume/nextcloud_aio_caddy",
    "volume/nextcloud_aio_nextcloud_data",
    "network/nextcloud-aio",
    f"image/{MASTER}:stable",
    "image/inventario:1",
)


class FailedInstall(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """The host's own commands, less those that the stand-in answers."""
        cls.host = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        for path in os.get_exec_path():
            for tool in Path(path).glob("*"):
                link = cls.host / tool.name
                if tool.name not in FAKES and not link.is_symlink():
                    link.symlink_to(tool)

    def server(self, **having):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        files = SYSTEM | having.pop("files", {})
        return Server(folder, self.host, files=files, **having)

    def at_each_call(self, hows, **having):
        """Fails each call of the install in turn, on a server of its own for each; of those that it makes many times,
        the first and the last one. Those that do not stop the install
        leave it whole; after any other the server is as it was."""
        whole = self.server(**having)
        code, out, calls = whole.install()
        self.assertEqual(code, 0, out)
        self.assertIn(LINK, out)
        self.assertNotIn(AS_IT_WAS, out)
        installed = {*whole.look()}

        def one(at, how):
            server = self.server(**having)
            before = server.look()
            code, out, _ = server.install(at, how)
            what = f"{calls[at - 1]} ({how})\n{out}"
            if code == 0:
                return ({*server.look()} == installed and LINK in out), what, False
            after = server.look()
            differ = {k for k in {*before, *after} if before.get(k) != after.get(k)}
            # a call before the first change is refused without a word of what was undone
            started = "Descargando" in out
            good = not differ and (
                not started or out.rstrip().endswith("\n" + AS_IT_WAS)
            )
            return good, f"{what}\n{differ}", True

        with concurrent.futures.ThreadPoolExecutor(os.cpu_count()) as pool:
            tries = [
                pool.submit(one, at, how)
                for at, call in enumerate(calls, 1)
                for how in hows
                if call not in calls[: at - 1] or call not in calls[at:]
            ]
            results = [each.result() for each in tries]
        for good, what, _ in results:
            with self.subTest(call=what.splitlines()[0]):
                self.assertTrue(good, what)
        stopped = {what.split(" (")[0] for _, what, failed in results if failed}
        return calls, stopped

    def test_whichever_call_fails_a_server_without_docker_is_as_it_was(self):
        _calls, stopped = self.at_each_call(("before", "after"))
        steps = ("docker pull", SUITE, TRIAL, "systemctl enable --now", "tar")
        for step in steps:
            self.assertTrue(any(c.startswith(step) for c in stopped), step)

    def test_whichever_call_is_cut_a_server_without_docker_is_as_it_was(self):
        """By Ctrl-C, which reaches every process of the terminal."""
        calls, stopped = self.at_each_call(("INT",))
        self.assertEqual({c for c in calls if c not in stopped}, set())

    def test_after_a_closed_session_the_same_command_installs(self):
        server, before, code, out = self.failing("docker pull", "HUP")
        self.assertEqual((code, server.look()), (1, before), out)
        code, out, _ = server.install()
        self.assertEqual(code, 0, out)
        self.assertIn(LINK, out)

    def test_a_server_with_less_than_8_gib_is_refused_before_anything_changes(self):
        """Its memory counts rounded up, for the kernel keeps some of an 8 GiB server's: 1 kB over 7 GiB passes."""
        for kib, refused in ((7 * 2**20, True), (7 * 2**20 + 1, False)):
            with self.subTest(kib):
                server = self.server(files={"proc/meminfo": f"MemTotal: {kib} kB\n"})
                before = server.look()
                code, out, _ = server.install()
                self.assertEqual(code, int(refused), out)
                self.assertEqual(server.look() == before, refused, out)
                said = "tiene 7 GiB de memoria; se requieren al menos 8 GiB\n"
                self.assertEqual(said in out, refused, out)

    def test_what_another_program_and_an_earlier_uninstall_left_is_untouched(self):
        self.at_each_call(
            ("after",),
            packages=("docker-ce",),
            files=OTHERS,
            docker=IN_DOCKER,
        )

    def failing(self, start, how="before", env=None, **having):
        """An install whose first call that begins with that pattern fails: the server, what it had, the exit code and the
        output."""
        calls = self.server(**having).install(**(env or {}))[2]
        at = next(n for n, c in enumerate(calls, 1) if re.match(start, c))
        server = self.server(**having)
        before = server.look()
        code, out, _ = server.install(at, how, **(env or {}))
        return server, before, code, out

    def told(self, out):
        """What the installer names as still on the server."""
        return re.findall(r"(?m)^  - (.*)$", out)

    def test_docker_goes_but_not_what_an_earlier_docker_left_on_the_disk(self):
        server, before, code, out = self.failing(SUITE, "after", files=OTHERS)
        self.assertEqual((code, server.look()), (1, before), out)

    def test_docker_stays_when_another_program_uses_it_meanwhile_and_it_says_so(self):
        for env, said in (
            ({"MEANWHILE": "inventario"}, "inventario"),
            ({"SPACES": "k8s.io"}, "k8s.io"),
        ):
            with self.subTest(env=env):
                server, _, code, out = self.failing(
                    "systemctl enable --now", "after", env
                )
                self.assertEqual(code, 1, out)
                self.assertNotIn(AS_IT_WAS, out)
                self.assertIn(f"  - Docker: ya tiene algo más, {said}\n", out)
                held = server.look()
                self.assertIn("server/apt/docker-ce", held)
                self.assertIn("server/etc/apt/sources.list.d/docker.sources", held)
                self.assertNotIn("server/apt/qrencode", held)
                self.assertNotIn("server/opt/aps-conecta", held)
                record = held["server/var/lib/aps-conecta/installed"][1].decode()
                self.assertIn("docker=added\n", record)
                self.assertNotIn("qrencode", record)

    def test_a_package_that_another_one_needs_by_then_stays_and_is_told(self):
        needed = {"NEEDED": "ufw"}
        server, _, code, out = self.failing(
            "systemctl enable --now", "after", needed, files={"apt/ufw": ""}
        )
        self.assertEqual(code, 1, out)
        self.assertNotIn(AS_IT_WAS, out)
        self.assertIn("  - iptables\n", out)
        self.assertIn("server/apt/ufw", server.look())

    def test_what_does_not_go_is_told_and_the_rest_goes(self):
        """A volume that Docker does not remove and Docker that no longer answers, on a server where it was before and on
        one where the install brought it."""
        volume = "nextcloud_aio_caddy"
        for env, had, told in (
            ({"STUCK": volume}, True, [f"{volume}, en Docker"]),
            (
                {"STUCK": volume},
                False,
                [f"{volume}, en Docker", f"Docker: ya tiene algo más, {volume}"],
            ),
            ({"GOES": "yes"}, True, ["Lo que la suite creó en Docker"]),
            (
                {"GOES": "yes"},
                False,
                ["Lo que la suite creó en Docker", "Docker: no responde"],
            ),
        ):
            with self.subTest(env=env, had=had):
                server, _, code, out = self.failing(
                    "systemctl daemon-reload",
                    env=env,
                    packages=("docker-ce",) if had else (),
                )
                self.assertEqual(code, 1, out)
                said = self.told(out)
                folder = f"{server.root}/var/lib/aps-conecta"
                self.assertEqual(said, told if had else [*told, folder], out)
                held = server.look()
                self.assertEqual("server/apt/docker-ce" in held, True)
                self.assertNotIn("server/apt/qrencode", held)
                self.assertNotIn("server/opt/aps-conecta", held)

    def test_a_group_with_an_account_that_somebody_added_stays(self):
        server, _, _, out = self.failing("docker pull", env={"MEMBERS": "ana"})
        held = server.look()
        self.assertIn("server/group-docker", held, out)
        self.assertNotIn("server/apt/docker-ce", held)
        self.assertEqual(self.told(out), ["El grupo docker"], out)
        self.assertNotIn(AS_IT_WAS, out)

    def test_what_came_with_docker_and_stays_when_it_goes_is_told(self):
        key = "etc/apt/keyrings/otro.gpg"
        for env, stays, told in (
            ({"ADDS": key}, key, "{root}/etc/apt/keyrings"),
            (
                {"FAILS": "ip link delete docker0"},
                "docker0",
                "La tarjeta de red docker0",
            ),
        ):
            with self.subTest(told=told):
                server, _, _, out = self.failing(SUITE, "after", env)
                held = server.look()
                self.assertIn(f"server/{stays}", held, out)
                self.assertNotIn("server/apt/docker-ce", held)
                self.assertEqual(self.told(out), [told.format(root=server.root)], out)
                self.assertNotIn(AS_IT_WAS, out)

    def test_docker_that_still_holds_another_installation_is_refused(self):
        """Its command and its packages are gone, and its data is not."""
        volume = "nextcloud_aio_mastercontainer"
        container = "nextcloud-aio-mastercontainer"
        for docker, named in (
            ((f"container/{container}", f"volume/{volume}"), f"el volumen {volume}"),
            ((f"volume/{volume}",), f"el volumen {volume}"),
            ((f"container/{container}",), f"el contenedor {container}"),
        ):
            with self.subTest(docker=docker):
                server = self.server(docker=docker)
                before = server.look()
                code, out, calls = server.install()
                self.assertEqual((code, server.look()), (1, before), out)
                self.assertIn(f"Error: Docker conserva {named} de una", out)
                self.assertNotIn("No se modificó nada", out)
                self.assertTrue(out.rstrip().endswith("\n" + AS_IT_WAS), out)
                self.assertFalse([c for c in calls if c.startswith("docker pull")])

    def test_a_release_whose_docker_went_goes_on_with_its_volume(self):
        server = self.server(
            files={"opt/aps-conecta/gestion/VERSION": f"{TAG}\n", **PINS},
            docker=("volume/nextcloud_aio_mastercontainer",),
        )
        code, out, _ = server.install()
        self.assertEqual(code, 0, out)
        self.assertIn(LINK, out)

    def test_a_copy_that_was_cut_is_not_put_back(self):
        """As on a full disk."""
        unit = "etc/systemd/system/aps-model.service"
        server = self.server(files={unit: "of another program\n"})
        before = server.look()
        code, out, _ = server.install(CUT="--parents")
        self.assertEqual((code, server.look()), (1, before), out)
        self.assertTrue(out.rstrip().endswith("\n" + AS_IT_WAS), out)

    def test_what_cannot_be_put_back_is_told_with_where_its_copy_is(self):
        mine = "opt/aps-conecta/gestion/mine.txt"
        server, _, _, out = self.failing(
            SUITE, env={"CUT": "-aT"}, files={mine: "mine\n"}
        )
        (told,) = self.told(out)
        folder, copy = told.split(": lo que había ahí está en ")
        self.assertEqual(folder, f"{server.root}/opt/aps-conecta/gestion")
        self.assertEqual((Path(copy) / "mine.txt").read_text(), "mine\n")
        self.assertNotIn(AS_IT_WAS, out)

    def test_packages_that_apt_would_remove_stop_the_install(self):
        """For Docker, and for each other command that the server lacks."""
        there = {"apt/containerd": "1", "apt/runc": "1"}
        for packages, command in ((), "Docker"), (("docker-ce",), "qrencode"):
            with self.subTest(command=command):
                server = self.server(packages=packages, files=there)
                before = server.look()
                code, out, calls = server.install(REMOVES="containerd runc")
                self.assertEqual((code, server.look()), (1, before), out)
                self.assertIn(
                    f"No se puede instalar {command} en este servidor: habría que quitar paquetes que otro programa "
                    "puede estar usando (containerd, runc). Si nada los usa, quítalos con «apt-get remove containerd "
                    "runc» y vuelve a ejecutar el instalador.\n",
                    out,
                )
                self.assertTrue(out.rstrip().endswith("\n" + AS_IT_WAS), out)
                real = [c for c in calls if " install " in c and " -s " not in c]
                self.assertEqual([c for c in real if c.startswith("apt-get")], [])

    def test_a_package_that_apt_upgraded_is_told(self):
        for how, told in (
            ("after", ["libseccomp2: apt-get lo actualizó"]),
            ("before", []),
        ):
            with self.subTest(how=how):
                server, before, code, out = self.failing(
                    "apt-get .*Timeout=300 install",
                    how,
                    {"NEWER": "libseccomp2"},
                    files={"apt/libseccomp2": "1"},
                )
                self.assertEqual((code, self.told(out)), (1, told), out)
                self.assertEqual(AS_IT_WAS in out, not told, out)
                after = server.look()
                differ = {k for k in {*before, *after} if before.get(k) != after.get(k)}
                self.assertEqual(
                    differ, {"server/apt/libseccomp2"} if told else set(), out
                )

    def test_a_link_and_what_it_names_end_as_they_were(self):
        key, state = "etc/apt/keyrings/docker.asc", "var/lib/aps-conecta/provisionador"
        for link, target, files in (
            (key, "etc/apt/theirs.asc", {"etc/apt/theirs.asc": "another key\n"}),
            (key, "etc/apt/nothing-there.asc", {}),
            (state, "opt/theirs", {"opt/theirs/notes.txt": "mine\n"}),
        ):
            with self.subTest(link=link, target=target):
                server, before, code, out = self.failing(
                    "python3 .* link", "after", files=files, links={link: target}
                )
                self.assertEqual((code, server.look()), (1, before), out)
                self.assertTrue(out.rstrip().endswith("\n" + AS_IT_WAS), out)

    def test_a_folder_that_was_there_without_a_release_ends_with_what_it_had(self):
        for name in (
            "opt/aps-conecta/gestion/mine.txt",
            "opt/aps-conecta/gestion.new/mine.txt",
            "var/lib/aps-conecta/provisionador/mine.txt",
        ):
            with self.subTest(name=name):
                server, before, code, out = self.failing(
                    "python3 .* link", "after", files={name: "mine\n"}
                )
                self.assertEqual((code, server.look()), (1, before), out)
                self.assertTrue(out.rstrip().endswith("\n" + AS_IT_WAS), out)

    def test_docker_that_does_not_answer_is_told_before_anything_changes(self):
        server = self.server(packages=("docker-ce", "qrencode"))
        before = server.look()
        code, out, calls = server.install(SILENT="yes")
        self.assertEqual((code, server.look()), (1, before), out)
        self.assertIn("Docker no responde", out)
        self.assertTrue(out.rstrip().endswith("\n" + AS_IT_WAS), out)
        self.assertFalse([c for c in calls if c.startswith("docker pull")])

    def test_a_trial_that_fails_is_a_refusal_with_its_reason_and_downloads_no_suite(
        self,
    ):
        """On a server that has Docker and on one where the install brought it."""
        for why, told in (
            ("el firewall de este servidor lo impide", None),
            ("", "la prueba de la puerta de entrada de la suite no terminó"),
        ):
            for packages in ((), ("docker-ce",)):
                with self.subTest(why=why, packages=packages):
                    server = self.server(packages=packages)
                    before = server.look()
                    code, out, calls = server.install(REFUSED=why)
                    self.assertEqual((code, server.look()), (1, before), out)
                    self.assertIn(f"No se puede instalar aquí: {told or why}.\n", out)
                    self.assertTrue(out.rstrip().endswith("\n" + AS_IT_WAS), out)
                    self.assertEqual(
                        [c for c in calls if c.startswith("docker pull")],
                        [f"docker pull --quiet {ENTRANCE}"],
                    )
                    self.assertFalse([c for c in calls if "qrencode" in c])

    def test_the_trial_has_the_powers_that_aio_gives_the_entrance_and_no_other(self):
        services = json.loads(
            (APS.parent / "community-containers/caddy/caddy.json").read_text()
        )["aio_services_v1"]
        [entrance] = [s for s in services if s["image"] == ENTRANCE.split("@")[0]]
        given = [f"--cap-add {power}" for power in entrance["cap_add"]]
        [tried] = [c for c in self.server().install()[2] if c.startswith(TRIAL)]
        flags = tried.removeprefix(TRIAL).split(" --volume ")[0]
        self.assertEqual(flags, " ".join([" --network host", *given]))

    def test_the_ports_that_are_shared_are_told_with_the_name_of_who_has_them(self):
        """Before the suite's downloads. What `ss` prints is Debian 12's own, with the addresses that count."""

        def ss(program, where="0.0.0.0"):
            users = f'users:(("{program}",pid=812,fd=6),("{program}",pid=811,fd=6))'
            return f"LISTEN 0      511    {where}:443        0.0.0.0:*    {users}\n"

        shares = "La suite {} comparte y {} sigue igual."
        one, two = (
            "Este servidor ya usa el puerto ",
            "Este servidor ya usa los puertos ",
        )
        nginx, unknown = ss("nginx"), shares.format("lo", "ese programa")
        for held, env, told in (
            ("", {"PROGRAM_443": nginx}, None),
            (
                "443",
                {"PROGRAM_443": ss("cupsd", "127.0.0.1") + nginx},
                one + "443 con Nginx. " + shares.format("lo", "Nginx"),
            ),
            (
                "80",
                {"CONTAINER_80": "web-1\nweb-2", "PROGRAM_80": ss("docker-proxy")},
                one + "80 con web-1. " + shares.format("lo", "web-1"),
            ),
            (
                "80 443",
                {"PROGRAM_80": nginx, "PROGRAM_443": nginx},
                two + "80 y 443 con Nginx. " + shares.format("los", "Nginx"),
            ),
            (
                "80 443",
                {"PROGRAM_80": nginx, "CONTAINER_443": "traefik"},
                one
                + "80 con Nginx y el 443 con traefik. La suite los comparte y ambos siguen igual.",
            ),
            ("443", {}, one + "443 con otro programa. " + unknown),
            (
                "443",
                {"PROGRAM_443": ss("docker-proxy")},
                one + "443 con otro programa. " + unknown,
            ),
            (
                "443",
                {"PROGRAM_443": ss("\x1b[31mred")},
                one + "443 con otro programa. " + unknown,
            ),
            (
                "80 443",
                {"PROGRAM_80": nginx},
                one
                + "80 con Nginx y el 443 con otro programa. La suite los comparte y ambos siguen igual.",
            ),
        ):
            with self.subTest(held=held, env=env):
                code, out, _ = self.server().install(HELD=held, **env)
                self.assertEqual(code, 0, out)
                self.assertEqual("Este servidor ya usa" in out, told is not None, out)
                if told:
                    before, _, after = out.partition(told + "\n")
                    self.assertNotIn("Descargando el contenedor maestro", before)
                    self.assertIn("Descargando el contenedor maestro", after)

    def test_a_server_that_has_the_suite_never_enters_the_undo(self):
        """Nor does one where only its bundle or its wizard's state tells it, as with its mastercontainer gone, and while
        Docker does not answer its bundle stays too."""
        tools = ("docker-ce", "qrencode")
        for held in (
            {"opt/aps-conecta/gestion/VERSION": "v1.0.0\n", **PINS},
            {
                "var/lib/aps-conecta/provisionador/state.json": '{"closed": true}',
                **STORED,
            },
        ):
            for start, env in (("docker pull", {}), ("docker", {"SILENT": "yes"})):
                with self.subTest(held=held, env=env):
                    server, before, code, out = self.failing(
                        start, env=env, packages=tools, files=held, docker=IN_DOCKER
                    )
                    self.assertEqual(code, 1, out)
                    self.assertNotIn("Deshaciendo", out)
                    self.assertNotIn(AS_IT_WAS, out)
                    after = server.look()
                    gone = {k for k in before if after.get(k) != before[k]}
                    bundle = "server/opt/aps-conecta/gestion/"
                    self.assertFalse({k for k in gone if not k.startswith(bundle)})
                    self.assertTrue(not env or after == before, gone)

    def test_a_release_whose_folder_is_a_link_keeps_the_link(self):
        """No undo would put it back."""
        state = "var/lib/aps-conecta/provisionador"
        server, _, code, out = self.failing(
            "docker pull",
            files={
                "opt/theirs/state.json": '{"closed": true}',
                **STORED,
            },
            links={state: "opt/theirs"},
        )
        self.assertEqual(code, 1, out)
        self.assertEqual((server.root / state).readlink(), server.root / "opt/theirs")

    def test_a_failed_rerun_of_a_working_install_undoes_nothing(self):
        server = self.server()
        self.assertEqual(server.install()[0], 0)
        installed = server.look()
        code, out, _ = server.install(FAILS="systemctl enable aps-model.service")
        self.assertEqual(code, 1, out)
        self.assertNotIn("Deshaciendo", out)
        self.assertEqual({*installed}, {*server.look()}, out)


if __name__ == "__main__":
    unittest.main()
