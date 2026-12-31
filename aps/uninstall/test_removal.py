# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The uninstall itself, through the page's HTTP API (seam 4): over a fake Docker that keeps what a server's keeps, a fake
systemctl, a name service that answers what each test says and folders of the test's own. Another program's container,
volume, network and image are there all along. No command of the host's own that changes it is ever reached: apt, dpkg,
containerd and the groups are fakes too."""

import functools
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "provisionador")]
import added
import before
import keep
import machine
import names
import run
import suite
import test_uninstall
from stages import last_backup, set_aside
from test_suite import Answer, refusal
from test_uninstall import NAME, Noon, PageTest

import uninstall

MASTER = "nextcloud-aio-mastercontainer"
KEY = "la-clave-de-las-copias"
OLLAMA = names.PINNED_IMAGES["ollama/ollama"][0]
FOLDER = "aps-conecta/conservado-2026-12-27-cesfam-los-aromos"
REMOTE = "ssh://aps@10.0.0.9:22/copias"
DISK = keep.disk  # the real one, which setUp replaces
TABLES = "-- Name: oc_appconfig; Type: TABLE; Schema: public; Owner: oc_nextcloud"
RELEASE = "Liberar la dirección"
RETRY, GO_ON = "Reintentar", "Seguir sin liberarla"
CANCEL = "Cancelar y volver a abrir la suite"
OURS = "ghcr.io/aps-conecta/gestion-"
# Docker, as far as the uninstall asks it, over `docker.json`; every call is recorded, and `stuck` names what it refuses
# to remove, or `start`; `tables` is what the database answers of its tables alone. `docker exec` runs the mastercontainer's script for real, over the repo's suite-back.sh.
# `docker run` is AIO's CreateBackup.php, which stops the suite and makes another backup container: `borg` is the one there
# is and how it ended, and `next` how the next one ends and what it does (None: there is no next one), as
# Containers/borgbackup/start.sh leaves it. It stops the front too, as AIO does when the front's image has a newer one. The
# front runs its script over `maintenance`, which test_front.py makes, a stop empties its memory, `shm`, and with `mute` it
# never answers.
DOCKER = r"""#!/usr/bin/env python3
import json, os, signal, sys
here, args = "@HERE@", sys.argv[1:]
with open(f"{here}/calls", "a") as calls:
    calls.write("docker " + " ".join(args) + "\n")
if os.path.exists(f"{here}/silent"):
    sys.exit(1)
with open(f"{here}/docker.json") as file:
    held = json.load(file)
stuck, BORG, FRONT = held["stuck"], "nextcloud-aio-borgbackup", "nextcloud-aio-caddy"
def refuse(why):
    sys.exit(f"Error response from daemon: {why}")
def remove(kind, name):
    if name in stuck:
        refuse(f"{name} is in use")
    del held[kind][name]
verb = " ".join(args[:2]) if args[0] in ("volume", "network", "image") else args[0]
last = args[-1]
if verb == "ps":
    asked = [arg[7:] for arg in args if arg.startswith("volume=")]  # those that have that volume alone
    for name, (image, state) in held["containers"].items():
        if asked and name not in held["anonymous"].get(asked[0], []):
            continue
        if "--all" in args or state == "running":
            shown = last if "--format" in args else "{{.Names}}"
            for field, value in (("Names", name), ("Image", image), ("State", state), ("Status", "Up"),
                    ("ID", held["borg"][0] if name == BORG else held["ids"].get(name, name))):
                shown = shown.replace("{{.%s}}" % field, value)
            print(shown)
elif verb == "inspect":
    if "{{.HostConfig.RestartPolicy.Name}}" in args:
        print(held["policies"].get(last, "unless-stopped"))
    elif last == "nextcloud-aio-nextcloud":
        print(held["files"])
    elif "{{.State.Status}} {{.State.ExitCode}}" in args:
        print(held["borg"][1] if last == held["borg"][0] else "")
    elif "{{.Image}}" in args:
        print(held["containers"][last][0])
    elif "{{.HostConfig.Runtime}} {{.HostConfig.DeviceRequests}}" in args:
        print("runc [{nvidia -1 [] [[gpu]] map[]}]" if last in held.get("card", []) else "runc []")
    else:
        print(0)
elif verb == "update":
    if verb in stuck:
        refuse(f"cannot {verb}")
    held["policies"].update({name: args[2] for name in args[3:]})
elif verb == "run" and "/opt/entrance" in args:  # what takes the Entrance's rules out of the kernel
    pass
elif verb == "run":
    if "/var/www/docker-aio/php/src/Cron/CreateBackup.php" not in args:
        refuse("no such script")
    if verb in stuck:
        refuse("no such image")
    for name in held["containers"]:
        if name.startswith("nextcloud-aio-") and name != "nextcloud-aio-mastercontainer":
            held["containers"][name][1] = "exited"
    if held["next"]:
        held["borg"] = [held["borg"][0] + "+", held["next"]["ends"]]
        held["containers"][BORG][1] = "running"
        if held["next"]["ends"] == "exited 0":
            with open(f"{here}/volume/data/backup_archives.list", "a") as archives:
                archives.write("ultima-nextcloud-aio,2026-12-27 15:00:00\n")
        else:
            for path in held["next"]["leaves"]:
                open(f"{here}/{path}", "w").close()
            with open(f"{here}/volume/data/backup_archives.list", "w") as archives:
                archives.write("\n")
elif verb == "wait":
    if last != held["borg"][0]:
        refuse("no such container")
    held["containers"][BORG][1] = "exited"
elif verb == "logs":
    print(held["next"]["log"], file=sys.stderr)
elif verb in ("stop", "start"):
    if verb in stuck:
        refuse(f"cannot {verb}")
    for name in args[1:]:
        if verb == "stop" and name == "aps-conecta-page":  # made with --rm
            del held["containers"][name]
        elif name in held["containers"]:
            held["containers"][name][1] = "exited" if verb == "stop" else "running"
        elif name.startswith("aps-conecta-"):
            refuse(f"No such container: {name}")
elif verb == "rm":
    remove("containers", last)
elif verb == "volume ls":
    print("\n".join(held["volumes"]))
elif verb == "volume inspect":
    if last not in held["volumes"]:
        refuse("no such volume")
    print(json.dumps(held["volumes"][last]) if "{{json .Options}}" in args else f"{here}/docker/volumes/{last}/_data")
elif verb == "volume rm":
    if not os.path.isdir(f"{here}/docker/volumes/{last}/_data"):
        refuse(f"{last} has no folder")
    remove("volumes", last)
    os.system(f"rm -r '{here}/docker/volumes/{last}'")
elif verb == "network ls":
    own = {"bridge"} if "type=custom" in args else set()  # Docker's own
    print("\n".join(name for name in held["networks"] if name not in own))
elif verb == "info":
    print(held.get("driver", "overlay2") if "{{.Driver}}" in args else held.get("root", f"{here}/docker"))
elif verb == "network rm":
    remove("networks", last)
elif verb == "image ls":
    for ref, (image, digest) in held["images"].items():
        repository, _, tag = ref.partition(":")
        if "--quiet" in args:
            if last in (ref, f"{repository}@{digest}"):
                print(image)
        else:
            print(repository, tag or "<none>", digest or "<none>", f"sha256:{image}")
elif verb == "image rm":
    found = [ref for ref, (_, digest) in held["images"].items() if last in (ref, f"{ref.split(':')[0]}@{digest}")]
    if not found or last in stuck:
        refuse(f"{last} is in use")
    del held["images"][found[0]]
elif verb == "exec" and any("entrance" in arg for arg in args):  # what tells the Entrance how long to wait
    if held["containers"][args[1]][1] != "running":
        refuse("the container is not running")
elif verb == "exec":
    if FRONT in args and held["containers"][FRONT][1] != "running":
        refuse("the container is not running")
    if FRONT in args and os.path.exists(f"{here}/mute"):
        signal.pause()
    if "nextcloud-aio-database" in args:
        if held["containers"]["nextcloud-aio-database"][1] != "running":
            refuse("the container is not running")
        if "pg_isready" in args and os.path.exists(f"{here}/slow"):
            os.unlink(f"{here}/slow")
            refuse("no response")
        print(held["tables" if "--schema-only" in last else "dump"])
    elif "pgrep" in args:
        os.execvp("pgrep", args[args.index("pgrep"):])
    else:
        script = last.replace("/mnt/docker-aio-config", f"{here}/volume").replace("/suite-back.sh", f"{here}/suite-back.sh")
        script = script.replace("/maintenance/", f"{here}/maintenance/")
        os.execvp("bash", ["bash", "-c", script])
else:
    sys.exit(f"fake: {args}")
if verb in ("update", "stop", "start", "run", "wait", "rm", "volume rm", "network rm", "image rm"):
    if held["containers"].get(FRONT, ["", ""])[1] != "running":
        os.system(f"rm -f '{here}/shm/'*")
    with open(f"{here}/docker.new", "w") as file:
        json.dump(held, file)
    os.replace(f"{here}/docker.new", f"{here}/docker.json")
"""
SYSTEMCTL = r"""#!/bin/bash
echo "systemctl $*" >> "@HERE@/calls"
unit="${!#}" state=inactive
# one that does not start with the server is in `disabled`
case "$1 $2" in
  disable*) echo "$unit" >> "@HERE@/disabled" ;;
  enable*) sed -i "/^$unit$/d" "@HERE@/disabled" ;;
  "show --property=UnitFileState")
    [ -e "@HERE@/units/$unit" ] || exit 0
    ! grep -qx "$unit" "@HERE@/disabled" && echo enabled || echo disabled
    exit ;;
esac
[[ "$1" = show || "$1" = is-active ]] || exit 0
[ ! -e "@HERE@/units/$unit" ] || state=active
[ ! -e "@HERE@/state-$unit" ] || state="$(cat "@HERE@/state-$unit")" || exit 1
echo "$state"
[[ "$1" = show || "$state" = active ]]
"""
# The server's packages, over `packages.json`: each with what it `needs` and who made it, whether somebody `asked` apt for
# it, and the names that apt fails to remove (`stuck`). Without docker-ce-cli no `docker` answers. `ctr` tells `spaces`.
PACKAGES = r"""#!/usr/bin/env python3
import json, os, sys
here, name, args = "@HERE@", os.path.basename(sys.argv[0]), sys.argv[1:]
with open(f"{here}/calls", "a") as calls:
    calls.write(" ".join([name, *args]) + "\n")
with open(f"{here}/packages.json") as file:
    held = json.load(file)
there = held["packages"]
if name in held["silent"]:
    sys.exit(100)
if name == "dpkg-query":
    for package, about in there.items():
        fields = {"${Package}": package, "${Maintainer}": about["maker"], "${db:Status-Status}": "installed"}
        shown = args[-1]
        for field, value in fields.items():
            shown = shown.replace(field, value)
        print(shown, end="")
elif name == "apt-mark":
    print("\n".join(package for package, about in there.items() if about["asked"]))
elif name == "ctr":
    print("\n".join(held["spaces"]))
elif name == "groupdel":
    held["members"] = None
elif name == "apt-get" and "purge" in args:
    going = {*args[args.index("purge") + 1:]} & {*there}
    while more := {p for p, about in there.items() if {*about["needs"]} & going} - going:
        going |= more
    if "-s" in args:
        print("\n".join(f"Purg {package} [1.0]" for package in sorted(going)))
        sys.exit()
    if going & {*held["stuck"]}:
        sys.exit("dpkg: error processing package")
    held["packages"] = {package: about for package, about in there.items() if package not in going}
    if "docker-ce-cli" in going:
        with open(f"{here}/bin/docker", "w") as docker:
            docker.write(f"#!/bin/sh\necho \"docker $*\" >> {here}/calls\nexit 127\n")
else:
    sys.exit(f"fake: {name} {args}")
with open(f"{here}/packages.json", "w") as file:
    json.dump(held, file)
"""


def tree(folder):
    """Every path under the folder, with what each file holds."""
    return {
        str(path.relative_to(folder)): path.read_bytes() if path.is_file() else None
        for path in Path(folder).rglob("*")
    }


class Removal(PageTest):
    """A server whose staff's files are on a disk of their own and whose backups are on the system's."""

    def setUp(self):
        super().setUp()
        host = ("apt-get", "apt-mark", "dpkg-query", "ctr", "groupdel")
        for name, text in (
            ("docker", DOCKER),
            ("systemctl", SYSTEMCTL),
            *((name, PACKAGES) for name in host),
        ):
            fake = self.dir / "bin" / name
            fake.write_text(text.replace("@HERE@", str(self.dir)))
            fake.chmod(0o755)
        self.disk = self.dir / "disk"
        self.files = self.disk / "aps-conecta/archivos"
        self.backups = self.dir / "backups/aps-conecta"
        self.held = {
            "containers": {
                MASTER: [f"{OURS}mastercontainer:ci", "running"],
                "nextcloud-aio-caddy": [f"{OURS}caddy", "running"],
                "nextcloud-aio-entrance": [f"{OURS}entrance", "running"],
                "nextcloud-aio-database": ["ghcr.io/x/aio-postgresql", "running"],
                "nextcloud-aio-nextcloud": [f"{OURS}nextcloud", "running"],
                "nextcloud-aio-ollama": ["ollama/ollama", "running"],
                "nextcloud-aio-borgbackup": [f"{OURS}borgbackup", "exited"],
                "inventario": ["registro/inventario:1", "running"],
            },
            "volumes": {
                "nextcloud_aio_mastercontainer": None,
                "nextcloud_aio_database": None,
                "nextcloud_aio_entrance": None,
                "nextcloud_aio_nextcloud": None,
                "inventario_datos": None,
            },
            "networks": {"bridge": 1, "nextcloud-aio": 1, "inventario": 1},
            "images": {
                f"{OURS}mastercontainer:ci": ["a1" * 32, "sha256:01"],
                f"{OURS}nextcloud": ["a2" * 32, "sha256:02"],
                f"{OURS}entrance": ["a5" * 32, "sha256:05"],
                "ollama/ollama": ["a3" * 32, OLLAMA],
                f"ollama/ollama:release-before-{'a4' * 6}": ["a4" * 32, ""],
                "registro/inventario:1": ["b1" * 32, "sha256:09"],
                "ollama/ollama:latest": ["b2" * 32, "sha256:08"],
            },
            "files": str(self.files),
            "tables": TABLES,
            "dump": TABLES,
            "stuck": [],
            "policies": {  # when Docker starts each one by itself
                MASTER: "always",
                "nextcloud-aio-borgbackup": "no",
                "inventario": "always",
            },
            "ids": {},  # of a container that is not the one the test began with
            "anonymous": {},  # the containers that have each volume without a name
            "borg": ["noche", "exited 0"],
            "next": {"ends": "exited 0", "log": "", "leaves": []},
        }
        for path, text in (
            ("disk/aps-conecta/archivos/.ncdata", ""),
            ("disk/aps-conecta/archivos/rosa/files/turnos.odt", "turnos"),
            ("backups/aps-conecta/borg/config", "[repository]"),
            ("docker/volumes/nextcloud_aio_database/_data/pg", "tablas"),
            ("docker/volumes/nextcloud_aio_entrance/_data/state.json", "{}"),
            ("docker/volumes/nextcloud_aio_nextcloud/_data/version.php", "34"),
            ("docker/volumes/inventario_datos/_data/libro", "ajeno"),
            ("opt/aps-conecta/gestion/VERSION", "v0.0.0-ci.1"),
            ("lib/aps-conecta/installed", "docker=present\nqrencode=added\n"),
            ("lib/aps-conecta/provisionador/contrasenas.txt", "Clave1234"),
            ("sbin/aps-conecta", "launcher"),
            ("units/aps-model.service", "[Service]"),
            ("units/inventario.service", "[Service]"),
            ("srv/otra-cosa", "ajeno"),
        ):
            (self.dir / path).parent.mkdir(parents=True, exist_ok=True)
            self.write(path, text)
        self.files.chmod(0o755)
        # the mastercontainer's volume, where the page's own tests keep it
        (self.dir / "docker/volumes/nextcloud_aio_mastercontainer").mkdir()
        (self.dir / "docker/volumes/nextcloud_aio_mastercontainer/_data").symlink_to(
            self.dir / "volume"
        )
        claim = {"name": NAME, "username": "999009", "password": "SECRET"}
        self.write("claim.json", json.dumps(claim))
        self.names = lambda: None  # why the name service does not release the name
        self.asked = []  # what it was asked
        self.configure()
        self.mount("/", self.disk)
        self.write("calls", "")
        self.write("disabled", "")
        self.save()
        self.packages = {"packages": {}, "spaces": ["moby"], "silent": [], "stuck": []}
        self.packages["members"] = None  # of the group docker, when there is one
        self.save_packages()
        state = self.dir / "lib/aps-conecta"
        for patch in (
            mock.patch.multiple(
                names,
                UNITS_FOLDER=self.dir / "units",
                STATE=state,
                SECRETS=(
                    state / "provisionador/contrasenas.txt",
                    self.dir / "claim.json",
                ),
                FILES=(self.dir / "etc/fstab.aps-conecta",),
                FOLDERS=(self.dir / "opt/aps-conecta", state),
                EMPTIED=(self.backups,),
                DOCKER_FOLDERS=(self.dir / "docker", self.dir / "etc/docker"),
                CONTAINERD_FOLDERS=(
                    self.dir / "containerd",
                    self.dir / "opt/containerd",
                ),
                APT=self.dir / "apt",
                DOCKER_SOURCE=self.dir / "apt/sources.list.d/docker.sources",
                DOCKER_KEY=self.dir / "apt/keyrings/docker.asc",
            ),
            mock.patch.multiple(
                machine,
                MOUNTINFO=self.dir / "mountinfo",
                SRV=self.dir / "srv",
                HOME=self.dir / "root",
            ),
            mock.patch.multiple(
                keep,
                BACKUP_FOLDER=str(self.backups),
                datetime=Noon,
                disk=lambda folder: "el disco ST4000VN006 (sdb)",
            ),
            mock.patch.object(added.grp, "getgrnam", self.group),
            mock.patch.multiple(
                suite, MOUNTS=str(self.dir / "mnt"), FSTAB=self.dir / "fstab"
            ),
            mock.patch.object(suite, "FILES_FOLDER", state / "files-folder"),
            mock.patch("suite.urllib.request.urlopen", self.name_service),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def name_service(self, request, **_):
        self.asked.append(request)
        if refused := self.names():
            raise refused
        return Answer({"name": NAME})

    def configure(self, **changes):
        settings = {
            "timezone": "America/Santiago",
            "borg_backup_host_location": str(self.backups),
            "secrets": {"BORGBACKUP_PASSWORD": KEY},
            **changes,
        }
        self.write("volume/data/configuration.json", json.dumps(settings))

    def mount(self, *points):
        self.write("mountinfo", "".join(f"1 1 8:1 / {p} rw - x x\n" for p in points))

    def staffs_disk(self):
        """A disk that the suite mounted for the staff's files or the backups."""
        disk = self.dir / "mnt/x"
        self.mount("/", self.disk, disk)
        return disk

    def repository(self, folder, config):
        (folder / "borg").mkdir(parents=True)
        (folder / "borg/config").write_text(config)

    def save(self):
        self.write("docker.json", json.dumps(self.held))

    def save_packages(self):
        self.write("packages.json", json.dumps(self.packages))

    def group(self, name):
        """What the server's `getgrnam` answers of the group docker."""
        held = json.loads((self.dir / "packages.json").read_text(encoding="utf-8"))
        if name != "docker" or held["members"] is None:
            raise KeyError(name)
        return mock.Mock(gr_mem=held["members"])

    def docker(self):
        return json.loads((self.dir / "docker.json").read_text(encoding="utf-8"))

    def docker_through(self, hook):
        """While it lasts, `hook` stands for `machine.docker`: it gets the real function with the call in it, and the call's
        words, so that it can act before it, after it or raise in its place."""
        real = machine.docker

        def docker(*command, **named):
            return hook(functools.partial(real, *command, **named), *command)

        return mock.patch.object(machine, "docker", docker)

    def calls(self):
        return (self.dir / "calls").read_text(encoding="utf-8").splitlines()

    def begin(self, word="Desinstalar"):
        self.browser = self.person()
        return self.browser.request("POST", "/api/uninstall", {"word": word})

    def ended(self, status="done"):
        """What the page shows once the uninstall ended, as expected."""
        until = time.monotonic() + 60
        while time.monotonic() < until:
            shown = self.browser.get("/api/progress")[1]
            if shown["status"] not in ("running", "returning"):
                self.assertEqual(shown["status"], status, shown)
                return shown
            time.sleep(0.05)
        self.fail("the uninstall did not end")

    def remove(self):
        self.assertEqual(self.begin(), (200, {"ok": True}))
        return self.ended()

    def answer(self, given):
        return self.browser.request("POST", "/api/answer", {"answer": given})[0]

    def report(self):
        status, report = self.browser.get("/api/report")
        self.assertEqual(status, 200)
        return report

    def assert_nothing_changed(self, before):
        """Nor is anything remembered of an uninstall."""
        held = self.docker()
        for name in held["containers"]:  # as inspect answers it
            self.held["policies"].setdefault(name, "unless-stopped")
            held["policies"].setdefault(name, "unless-stopped")
        self.assertEqual(held, self.held)
        self.assertEqual((self.dir / "disabled").read_text(), "")
        self.assertFalse(names.HALF_WAY.exists())
        self.assertEqual(self.everything(), before)
        self.assert_nothing_removed()

    def assert_nothing_removed(self):
        goes = (" rm ", "disable --now", "apt-get", "groupdel")
        # but for the uninstall's own container, of a last backup that failed, and apt's simulation
        own = (last_backup.MAKER, " -s purge ")
        calls = [c for c in self.calls() if not any(word in c for word in own)]
        self.assertFalse([c for c in calls if any(word in c for word in goes)])

    def everything(self):
        ours = ("disk", "backups", "docker", "opt", "lib", "sbin", "units", "srv")
        return {folder: tree(self.dir / folder) for folder in ours}


class Uninstalls(Removal):
    def test_the_button_waits_for_the_word(self):
        before = self.everything()
        for word in ("", "Eliminar", "Desinstala", None, ["Desinstalar"]):
            status, answer = self.begin(word)
            self.assertEqual((status, answer["error"][-11:]), (409, "Desinstalar"))
        self.assertEqual(self.browser.get("/api/progress")[0], 409)
        self.assert_nothing_changed(before)
        self.assertEqual(self.begin("  desinSTALAR ")[0], 200)
        self.ended()

    def test_what_the_person_keeps_is_set_aside_and_nothing_else_of_the_suite_is_left(
        self,
    ):
        others = {"inventario", "inventario_datos", "registro/inventario:1"}
        shown = self.remove()
        self.assertEqual({step["state"] for step in shown["steps"]}, {"green"})
        kept = self.disk / FOLDER
        self.assertEqual(
            tree(kept / "archivos"),
            {
                ".ncdata": b"",
                "rosa": None,
                "rosa/files": None,
                "rosa/files/turnos.odt": b"turnos",
            },
        )
        self.assertIn("oc_appconfig", (kept / "base-de-datos.sql").read_text())
        system = self.dir / "srv" / FOLDER
        self.assertEqual(
            tree(system / "copias"), {"borg": None, "borg/config": b"[repository]"}
        )
        self.assertEqual((system / "clave-de-las-copias.txt").read_text(), f"{KEY}\n")
        for closed in (kept / "base-de-datos.sql", system / "clave-de-las-copias.txt"):
            self.assertEqual(closed.stat().st_mode & 0o777, 0o600, closed)
        self.assertEqual((kept / "archivos").stat().st_mode & 0o007, 0)
        for folder in (kept, system):
            self.assertEqual(folder.stat().st_mode & 0o777, 0o755)
            self.assertIn(
                "Lo que no se pudo quitar: Nada", (folder / "informe.txt").read_text()
            )
            self.assertIn(
                "archivos: los archivos" if folder == kept else "copias: las copias",
                (folder / "LEEME.txt").read_text(),
            )
        left = self.docker()
        self.assertEqual(set(left["containers"]), {"inventario"})
        self.assertEqual(set(left["volumes"]), {"inventario_datos"})
        self.assertEqual(set(left["networks"]), {"bridge", "inventario"})
        self.assertEqual(
            set(left["images"]), {"registro/inventario:1", "ollama/ollama:latest"}
        )
        for name in others:
            self.assertFalse([c for c in self.calls() if c.endswith(f" {name}")])
        for gone in (
            "opt/aps-conecta",
            "lib/aps-conecta",
            "claim.json",
            "backups/aps-conecta",
            "units/aps-model.service",
        ):
            self.assertFalse((self.dir / gone).exists(), gone)
        self.assertTrue((self.dir / "units/inventario.service").exists())
        self.assertTrue((self.dir / "srv/otra-cosa").exists())
        self.assertFalse((self.dir / "removing").exists())

    def test_the_steps_run_in_the_order_of_the_spec(self):
        self.remove()
        marks = (
            "docker stop",
            "docker exec nextcloud-aio-database",
            f"docker rm --force --volumes {MASTER}",
            "docker network rm nextcloud-aio",
            "docker volume rm nextcloud_aio_database",
            "docker image rm",
            "systemctl disable --now aps-model.service",
        )
        calls = self.calls()
        at = [next(i for i, c in enumerate(calls) if c.startswith(m)) for m in marks]
        self.assertEqual(at, sorted(at), dict(zip(marks, at)))
        # the mastercontainer keeps the suite's turn, and the database answers, until all that is kept is safe
        self.assertNotIn(MASTER, calls[at[0]])
        self.assertNotIn("nextcloud-aio-database", calls[at[0]])
        self.assertEqual(
            [step.__name__.split(".")[1] for step in run.ORDER],
            [
                "close",
                "last_backup",
                "release",
                "set_aside",
                "delete",
                "remove_suite",
                "release_disks",
                "remove_services",
                "remove_entrance",
                "remove_added",
                "look_again",
            ],
        )

    def test_a_part_that_cannot_be_removed_is_in_the_report_and_the_rest_goes_on(self):
        self.held["stuck"] = ["nextcloud-aio", "nextcloud_aio_nextcloud"]
        self.save()
        shown = self.remove()
        self.assertEqual(
            {step["label"]: step["state"] for step in shown["steps"]},
            {
                RELEASE: "green",
                "Apartar lo que conservas": "green",
                "Quitar la suite": "failed",
                "Quitar los servicios y las carpetas": "green",
                "Quitar la puerta de entrada": "green",
                "Quitar lo que agregó la instalación": "green",
                "Revisar que no quede nada": "green",
            },
        )
        report = self.report()
        self.assertFalse(report["clean"])
        for thing in ("La red nextcloud-aio", "El volumen nextcloud_aio_nextcloud"):
            self.assertIn(f"{thing}: No se quitó\n  Docker no dejó", report["file"])
        self.assertEqual(set(self.docker()["containers"]), {"inventario"})
        self.assertFalse((self.dir / "opt/aps-conecta").exists())

    def test_what_has_the_suites_kind_of_name_and_is_in_no_list_stays_and_is_named(
        self,
    ):
        self.held["containers"]["nextcloud-aio-propio"] = ["otra/cosa", "running"]
        self.held["containers"]["nextcloud-aio-gitea"] = [
            "ghcr.io/go-gitea/gitea:1",
            "exited",
        ]
        self.held["images"]["ghcr.io/go-gitea/gitea:1"] = ["c1" * 32, "sha256:07"]
        self.held["volumes"] |= {
            "nextcloud_aio_propio": None,
            "nextcloud_aio_gitea": None,
        }
        (self.dir / "docker/volumes/nextcloud_aio_gitea/_data").mkdir(parents=True)
        self.write("docker/volumes/nextcloud_aio_gitea/_data/repo", "código")
        self.save()
        self.remove()
        left, report = self.docker(), self.report()["file"]
        self.assertIn("nextcloud-aio-propio", left["containers"])
        self.assertNotIn("nextcloud-aio-gitea", left["containers"])
        for thing in (
            "El contenedor nextcloud-aio-propio",
            "El volumen nextcloud_aio_propio",
            "El volumen nextcloud_aio_gitea",
            "La imagen ghcr.io/go-gitea/gitea:1",
        ):
            self.assertIn(f"{thing}: No se quitó", report)

    def test_a_folder_that_is_a_link_or_has_a_disk_inside_stays(self):
        outside = self.dir / "fuera"
        outside.mkdir()
        (outside / "ajeno").touch()
        opt = self.dir / "opt/aps-conecta"
        subprocess.run(["rm", "-r", opt], check=True)
        opt.symlink_to(outside)
        self.mount("/", self.disk, self.dir / "lib/aps-conecta/copies-view/from")
        self.remove()
        self.assertTrue((outside / "ajeno").exists())
        report = self.report()["file"]
        self.assertIn(f"La carpeta {opt}: No se quitó\n  Es un enlace", report)
        self.assertIn("lib/aps-conecta: No se quitó\n  Tiene un disco montado", report)
        # the passwords go first, so they go even then
        self.assertFalse(
            (self.dir / "lib/aps-conecta/provisionador/contrasenas.txt").exists()
        )

    def test_a_link_in_the_place_of_the_backups_folder_stays(self):
        outside = self.dir / "fuera"
        self.backups.rename(outside)
        self.backups.symlink_to(outside)
        self.remove()
        self.assertTrue(outside.is_dir())
        self.assertIn(
            f"{self.backups}: No se quitó\n  Es un enlace", self.report()["file"]
        )

    def test_files_in_a_volume_and_backups_on_the_same_disk_share_one_folder(self):
        volume = "nextcloud_aio_nextcloud_data"
        data = self.dir / "docker/volumes" / volume / "_data"
        data.mkdir(parents=True)
        (data / ".ncdata").touch()
        self.held["volumes"][volume] = None
        self.held["files"] = str(data)
        self.save()
        (self.dir / "srv" / FOLDER).mkdir(
            parents=True
        )  # an uninstall earlier the same day
        self.remove()
        kept = self.dir / "srv" / f"{FOLDER}-2"
        self.assertEqual(
            {path.name for path in kept.iterdir()},
            {
                "archivos",
                "base-de-datos.sql",
                "copias",
                "clave-de-las-copias.txt",
                "LEEME.txt",
                "informe.txt",
            },
        )
        self.assertNotIn(volume, self.docker()["volumes"])
        self.assertEqual(list((self.dir / "srv" / FOLDER).iterdir()), [])

    def test_backups_on_another_computer_stay_there_and_leave_their_key(self):
        self.configure(
            borg_backup_host_location="",
            borg_remote_repo=REMOTE,
        )
        subprocess.run(["rm", "-r", self.backups / "borg"], check=True)
        self.remove()
        kept = self.disk / FOLDER
        self.assertEqual((kept / "clave-de-las-copias.txt").read_text(), f"{KEY}\n")
        note = (kept / "LEEME.txt").read_text()
        self.assertIn(REMOTE, note)
        # the wizard finds none of these by itself
        self.assertIn("indica la carpeta de las copias y su clave", note)
        self.assertNotIn("Si llevas el disco", note)

    def test_backups_here_and_on_another_computer_each_have_their_key(self):
        self.configure(borg_backup_host_location="", borg_remote_repo=REMOTE)
        browser = self.person()
        disk = "el disco ST4000VN006 (sdb)"
        self.assertEqual(
            browser.get("/api/keep")[1]["backups"],
            f"2 copias en otro computador, {REMOTE}; también hay copias en {disk}",
        )
        rows = browser.get("/api/review")[1]["rows"]
        kept, system = self.disk / FOLDER, self.dir / "srv" / FOLDER
        self.assertIn(
            f"Siguen en otro computador, {REMOTE}. Su clave queda en {kept}. Las que hay en este servidor se conservan "
            f"con su clave en {disk}, carpeta {system}/copias. También las de {self.backups}/borg.",
            [row["value"] for row in rows],
        )
        self.remove()
        for folder in (kept, system):
            key = folder / "clave-de-las-copias.txt"
            self.assertEqual(key.read_text(), f"{KEY}\n")
            self.assertEqual(key.stat().st_mode & 0o777, 0o600)
        self.assertEqual((system / "copias/borg/config").read_text(), "[repository]")
        report = self.report()["file"]
        self.assertIn("- Otras copias de seguridad: copias\n", report)
        self.assertNotIn("- Copias de seguridad", report)
        self.assertIn(f"Siguen en {REMOTE}", report)
        self.assertIn("indica la carpeta de las copias y su clave", report)

    def test_two_repositories_on_one_disk_are_both_kept(self):
        disk = self.staffs_disk()
        self.repository(disk / "otras", "la configurada")
        self.repository(disk / "aps-conecta/copias", "la anterior")
        subprocess.run(["rm", "-r", self.backups / "borg"], check=True)
        self.configure(borg_backup_host_location=str(disk / "otras"))
        self.remove()
        kept = disk / FOLDER
        for name, config in (("copias", "la configurada"), ("copias-2", "la anterior")):
            self.assertEqual((kept / name / "borg/config").read_text(), config)
        self.assertEqual(
            [key.name for key in kept.glob("clave*")], ["clave-de-las-copias.txt"]
        )
        report = self.report()["file"]
        self.assertIn("- Copias de seguridad, 2: copias\n", report)
        self.assertIn("- Otras copias de seguridad: copias-2\n", report)

    def test_the_backups_folder_that_the_move_empties_on_a_disk_goes(self):
        disk = self.staffs_disk()
        copies = disk / "aps-conecta/copias"
        self.repository(copies, "[repository]")
        self.configure(borg_backup_host_location=str(copies))
        self.remove()
        self.assertFalse(copies.exists())
        self.assertTrue((disk / FOLDER / "copias/borg/config").exists())
        self.assertTrue(self.report()["clean"])

    def test_a_backups_folder_with_somebody_elses_file_stays(self):
        copies = self.staffs_disk() / "aps-conecta/copias"
        self.repository(copies, "[repository]")
        self.configure(borg_backup_host_location=str(copies))
        for folder in (copies, self.backups):
            (folder / "ajeno").write_text("de otro")
        self.remove()
        report = self.report()["file"]
        for folder in (copies, self.backups):
            self.assertEqual((folder / "ajeno").read_text(), "de otro")
            self.assertIn(
                f"La carpeta {folder}: No se quitó\n  No está vacía, así que se dejó.",
                report,
            )

    def test_an_empty_folder_behind_a_link_on_a_disk_stays(self):
        disk, outside = self.staffs_disk(), self.dir / "fuera"
        (outside / "copias").mkdir(parents=True)
        disk.mkdir(parents=True)
        (disk / "aps-conecta").symlink_to(outside)
        self.remove()
        self.assertTrue((outside / "copias").is_dir())
        self.assertIn(
            f"{disk}/aps-conecta/copias: No se quitó\n  Es un enlace",
            self.report()["file"],
        )

    def test_a_service_that_is_starting_is_stopped_before_the_export(self):
        self.write("state-aps-model.service", "activating")
        self.write("state-aps-apps.service", "reloading")
        self.remove()
        calls = self.calls()
        export = next(
            i for i, c in enumerate(calls) if "exec nextcloud-aio-database" in c
        )
        for unit in ("aps-model.service", "aps-apps.service"):
            self.assertLess(calls.index(f"systemctl stop {unit}"), export)
        self.assertNotIn("systemctl stop aps-address.service", calls)

    def test_a_server_that_never_had_files_or_backups_keeps_the_report_alone(self):
        """An installation that stopped early: Nextcloud's container was never made."""
        for name in ("nextcloud-aio-nextcloud", "nextcloud-aio-database"):
            del self.held["containers"][name]
        self.save()
        subprocess.run(["rm", "-r", self.backups / "borg"], check=True)
        self.archives()
        self.remove()
        self.assertFalse((self.dir / "srv/aps-conecta").exists())
        report = self.report()
        self.assertTrue(report["clean"])
        self.assertIn("empieza de cero", report["file"])
        [report] = (self.dir / "root/aps-conecta").rglob("*.txt")
        self.assertEqual(report.name, "informe.txt")

    def test_docker_going_silent_half_way_is_told_and_the_rest_goes(self):
        (self.dir / "claim.json").unlink()  # the first removal alone is for good
        real = machine.docker

        def docker(*command, **named):
            if command[:2] == ("volume", "ls") and self.app.work.final:
                self.write("silent", "")
            return real(*command, **named)

        with mock.patch.object(machine, "docker", docker):
            self.remove()
        self.assertIn("en Docker: No se quitó", self.report()["file"])
        self.assertFalse((self.dir / "opt/aps-conecta").exists())

    def test_a_release_without_the_turn_has_its_mastercontainer_stopped(self):
        (self.dir / "suite-back.sh").unlink()  # v1.4.0's image has none
        self.remove()
        stop = next(c for c in self.calls() if c.startswith("docker stop"))
        self.assertIn(MASTER, stop)

    def test_neither_the_log_nor_the_note_nor_the_report_tells_a_key_or_a_password(
        self,
    ):
        with mock.patch("sys.stdout") as out, mock.patch("sys.stderr") as err:
            shown = json.dumps(self.remove())
        told = [
            shown,
            json.dumps(self.report()),
            repr(out.mock_calls),
            repr(err.mock_calls),
        ]
        for folder in (self.disk / FOLDER, self.dir / "srv" / FOLDER):
            told += [
                (folder / name).read_text() for name in ("LEEME.txt", "informe.txt")
            ]
        for text in told:
            for secret in (KEY, "Clave1234", "SECRET"):
                self.assertNotIn(secret, text)


class NothingIsRemoved(Removal):
    """What stops the uninstall before its first removal leaves the server as it was."""

    def assert_stops(self, why):
        before = self.everything()
        self.assertEqual(self.begin()[0], 200)
        shown = self.ended("stopped")
        self.assertIn(why, shown["why"])
        self.assertIn("vuelve a quedar como estaba", shown["why"])
        self.assert_nothing_changed(before)
        self.assertEqual(self.asked, [])  # nor was the address released
        self.assertEqual(self.browser.get("/api/state")[1]["step"], "progress")
        self.assert_the_turn_is_free()
        return shown

    def without_a_name(self):
        """The server's name was released before, so nothing of the uninstall is for good until it removes something."""
        (self.dir / "claim.json").unlink()
        self.write("wizard.json", json.dumps({"address": {"name": NAME}}))

    def test_a_service_that_was_starting_starts_again_without_waiting_for_it(self):
        self.write("state-aps-model.service", "activating")
        self.configure(secrets={})
        self.assertIn(run.BACK, self.assert_stops("No se encontró la clave")["why"])
        self.assertIn("systemctl start --no-block aps-model.service", self.calls())

    def test_a_service_whose_state_is_not_known(self):
        (self.dir / "state-aps-model.service").mkdir()  # reading it fails
        self.assert_stops("No se pudo saber si aps-model.service está en marcha.")

    def test_a_change_that_cannot_be_taken_back_is_told_and_the_rest_goes_back(self):
        self.held["stuck"] = ["start"]
        self.save()
        self.configure(secrets={})
        self.begin()
        why = self.ended("stopped")["why"]
        self.assertIn(run.NOT_BACK, why)
        self.assertNotIn(run.BACK, why)
        self.assertIn("systemctl start --no-block aps-model.service", self.calls())
        self.assertFalse((self.disk / FOLDER).exists())
        self.assert_the_turn_is_free()
        self.assertFalse([c for c in self.calls() if " rm " in c])

    def test_a_move_that_fails_half_way(self):
        real, moved = os.rename, []

        def rename(source, target):
            if moved:
                moved.append(target)
                if len(moved) == 2:
                    raise OSError(18, "Invalid cross-device link")
            moved.append(target)
            return real(source, target)

        self.without_a_name()
        with mock.patch.object(os, "rename", rename):
            shown = self.assert_stops(
                "El servidor no pudo hacerlo. Revisa el registro con: journalctl -u aps-uninstall."
            )
        self.assertNotIn("Invalid cross-device link", json.dumps(shown))

    def test_files_that_no_move_can_take(self):
        for inside, why in (
            (self.files, "es un disco montado ahí mismo"),
            (self.files / "rosa", "tiene otro disco montado dentro"),
        ):
            self.mount("/", self.disk, inside)
            refused = self.person().get("/api/review")[1]["refused"]
            self.assertIn(why, refused)
            self.assert_stops(why)

    def test_files_on_another_disk_than_the_mounts_tell(self):
        with tempfile.TemporaryDirectory(dir="/dev/shm") as folder:
            (Path(folder) / ".ncdata").touch()
            self.held["files"] = folder
            self.save()
            self.assert_stops("están en discos distintos")

    def test_a_folder_of_another_user_where_the_kept_data_would_go(self):
        with mock.patch.object(os, "geteuid", return_value=os.geteuid() + 1):
            self.assert_stops("es de otro usuario")

    def test_a_key_that_others_could_read(self):
        def write(file, text):
            file.write_text(text)
            file.chmod(0o644)

        self.without_a_name()
        with mock.patch.object(suite, "write_root_only", write):
            self.assert_stops("no quedó cerrado para los otros usuarios")

    def test_something_kept_that_is_gone_before_the_first_removal(self):
        self.without_a_name()
        copy = self.disk / FOLDER / "base-de-datos.sql"

        def sync():
            copy.unlink(missing_ok=True)

        with mock.patch.object(os, "sync", sync):
            self.assert_stops(f"{copy} no está donde se dejó")

    def test_a_task_of_the_suite_in_course(self):
        with mock.patch.object(before, "task", return_value="Se hace una copia."):
            self.assert_stops("Se hace una copia.")

    def test_backups_whose_key_or_whose_disk_is_missing(self):
        self.configure(secrets={})
        self.assert_stops("No se encontró la clave")
        self.configure(borg_backup_host_location=str(self.dir / "ido"))
        self.assert_stops("Revisa que su disco esté conectado")

    def test_a_volume_with_options_of_its_own(self):
        self.held["volumes"]["nextcloud_aio_nextcloud_data"] = {"device": "/otra"}
        self.held["files"] = (
            f"{self.dir}/docker/volumes/nextcloud_aio_nextcloud_data/_data"
        )
        self.save()
        self.assert_stops("opciones propias")

    def test_a_link_where_the_folder_would_go(self):
        (self.dir / "srv/aps-conecta").symlink_to(self.dir / "opt")
        self.assert_stops("no es una carpeta normal")

    def test_the_suite_in_somebody_elses_hands(self):
        self.write("volume/data/suite-holder", "la reparación")
        with subprocess.Popen(
            ["flock", self.dir / "suite-back.sh", "sh", "-c", "echo held; read line"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        ) as holder:
            holder.stdout.readline()
            self.begin()
            self.assertIn("la reparación", self.ended("stopped")["why"])
            # taken between the question and the taking
            with mock.patch.object(before, "task", return_value=""):
                self.begin()
                self.assertIn("la reparación", self.ended("stopped")["why"])
            holder.communicate(b"\n")
        self.assertEqual(self.docker(), self.held)
        self.assertFalse([c for c in self.calls() if c.startswith("docker stop")])


class Address(Removal):
    """The centre's name is released once the suite is closed, before anything is moved."""

    DOWN = staticmethod(lambda: urllib.error.URLError("no route"))

    def pause(self):
        """An uninstall that waits because the name service does not answer."""
        self.names = self.DOWN
        self.before = self.everything()
        self.assertEqual(self.begin()[0], 200)
        return self.ended("paused")

    def step(self, label, state):
        return {"label": label, "state": state}

    def test_it_is_released_with_its_credential_before_anything_is_moved(self):
        seen = []
        self.names = lambda: seen.append((self.everything(), self.docker()))
        before = self.everything()
        shown = self.remove()
        [request], [(files, docker)] = self.asked, seen
        self.assertEqual(request.full_url, "https://nombres.example/release")
        self.assertEqual(json.loads(request.data), {"code": "999009"})
        self.assertEqual(request.get_header("X-api-key"), "SECRET")
        self.assertEqual(files, before)
        self.assertEqual(docker["containers"]["nextcloud-aio-caddy"][1], "exited")
        self.assertEqual(docker["volumes"], self.held["volumes"])
        self.assertIn(
            "Se liberó el nombre de CESFAM Los Aromos.",
            [line["text"] for line in shown["log"]],
        )
        report = self.report()["file"]
        self.assertIn(f"- La dirección {NAME}: Libre", report)
        for text in (report, (self.disk / FOLDER / "LEEME.txt").read_text()):
            self.assertNotIn("pide a APS Conecta", text)

    def test_a_credential_that_the_name_service_does_not_know_goes_on(self):
        self.names = lambda: refusal(401)
        self.assertEqual(self.remove()["steps"][0], self.step(RELEASE, "green"))
        self.assertEqual(len(self.asked), 1)
        self.assertIn(f"- La dirección {NAME}: Libre", self.report()["file"])
        self.assertFalse((self.dir / "claim.json").exists())

    def test_a_server_without_a_name_goes_on(self):
        (self.dir / "claim.json").unlink()
        self.assertEqual(self.remove()["steps"][0], self.step(RELEASE, "green"))
        self.assertEqual(self.asked, [])
        self.assertNotIn("La dirección", self.report()["file"])

    def test_with_the_name_service_down_it_waits_with_nothing_moved(self):
        shown = self.pause()
        self.assertEqual(
            shown["steps"][:2],
            [
                self.step(RELEASE, "failed"),
                self.step("Apartar lo que conservas", ""),
            ],
        )
        self.assertEqual(
            shown["question"],
            {
                "step": RELEASE,
                "why": "El servicio de nombres de APS Conecta no responde. Revisa la conexión a internet del servidor.",
                "title": "Si sigues sin liberarla",
                "text": f"{NAME} quedará ocupada y ninguna instalación podrá usarla, tampoco una nueva de este "
                "centro, hasta que APS Conecta la libere.",
                "answers": [RETRY, GO_ON, CANCEL],
            },
        )
        self.assertEqual(self.everything(), self.before)
        self.assertEqual(self.docker()["volumes"], self.held["volumes"])
        self.assertEqual(
            self.docker()["containers"]["nextcloud-aio-caddy"][1], "exited"
        )
        self.assert_nothing_removed()

    def test_a_refusal_of_the_name_service_is_told_as_it_is(self):
        self.names = lambda: refusal(403)
        self.begin()
        note = self.ended("paused")["question"]["why"]
        self.assertIn("rechazó la solicitud (HTTP 403)", note)

    def test_a_server_that_does_not_tell_its_name_service_waits_too(self):
        (self.dir / "services.json").unlink()
        self.begin()
        note = self.ended("paused")["question"]["why"]
        self.assertEqual(note, run.UNEXPECTED)

    def test_retrying_asks_again_until_it_is_released(self):
        self.pause()
        self.assertEqual(self.answer(RETRY), 200)
        self.assertEqual(self.ended("paused")["steps"][0]["state"], "failed")
        self.assertEqual(len(self.asked), 2)
        self.names = lambda: None
        self.assertEqual(self.answer(RETRY), 200)
        self.assertEqual(self.ended()["steps"][0], self.step(RELEASE, "green"))
        self.assertIn(f"- La dirección {NAME}: Libre", self.report()["file"])

    def test_going_on_without_it_leaves_it_taken_and_the_report_says_so(self):
        self.pause()
        self.assertEqual(self.answer(GO_ON), 200)
        self.assertEqual(self.ended()["steps"][0], self.step(RELEASE, "failed"))
        self.assertEqual(len(self.asked), 1)
        report = self.report()["file"]
        self.assertIn(
            f"- La dirección {NAME}: No se liberó: quedará ocupada y ninguna instalación podrá usarla",
            report,
        )
        self.assertNotIn("Libre", report)
        for text in (report, (self.disk / FOLDER / "LEEME.txt").read_text()):
            self.assertIn("Antes, pide a APS Conecta que libere la dirección.", text)
        self.assertFalse((self.dir / "claim.json").exists())

    def test_cancelling_opens_the_suite_again_and_keeps_its_address(self):
        self.pause()
        self.assertEqual(self.answer(CANCEL), 200)
        why = self.ended("stopped")["why"]
        self.assertEqual(why, f"Cancelaste la desinstalación. {run.BACK}")
        self.assert_nothing_changed(self.before)
        self.assertTrue((self.dir / "claim.json").exists())
        self.assertIn("systemctl start --no-block aps-model.service", self.calls())
        self.assert_the_turn_is_free()
        self.names = lambda: None
        self.remove()  # and the person may start again

    def test_cancelling_does_not_miss_aios_page_that_somebody_had_opened(self):
        """«sudo aps-conecta abrir» opens it for a while, in a container that goes when it stops."""
        self.held["containers"]["aps-conecta-page"] = [f"{OURS}mastercontainer:ci", "running"]  # fmt: skip
        self.save()
        self.pause()
        self.assertEqual(self.answer(CANCEL), 200)
        why = self.ended("stopped")["why"]
        self.assertEqual(why, f"Cancelaste la desinstalación. {run.BACK}")
        del self.held["containers"]["aps-conecta-page"]
        self.assertEqual(self.docker()["containers"], self.held["containers"])

    def test_while_a_cancelled_uninstall_opens_the_suite_the_page_says_so(self):
        go, real = threading.Event(), machine.docker

        def docker(*command, **named):
            if command[0] == "start":
                go.wait(60)
            return real(*command, **named)

        with mock.patch.object(machine, "docker", docker):
            self.pause()
            self.answer(CANCEL)
            shown = self.browser.get("/api/progress")[1]
            until = time.monotonic() + 30
            while shown["status"] == "running" and time.monotonic() < until:
                shown = self.browser.get("/api/progress")[1]
            self.assertEqual((shown["status"], shown["question"]), ("returning", None))
            go.set()
            self.ended("stopped")

    def test_going_on_and_then_failing_before_the_first_removal_puts_all_back(self):
        self.pause()
        with mock.patch("os.rename", side_effect=OSError(5, "Input/output error")):
            self.answer(GO_ON)
            self.assertIn(run.BACK, self.ended("stopped")["why"])
        self.assertEqual(self.everything(), self.before)
        self.assertTrue((self.dir / "claim.json").exists())

    def test_a_suite_that_nothing_kept_closed_during_the_pause_is_not_uninstalled(self):
        for given in (RETRY, GO_ON):
            self.pause()
            self.app.work.turn.kill()  # as when Docker starts again
            self.app.work.turn.wait(30)
            self.answer(given)
            why = self.ended("stopped")["why"]
            self.assertEqual(why, f"{run.REOPENED} {run.BACK}")
            self.assert_nothing_changed(self.before)

    def test_a_release_without_the_turn_waits_and_goes_on_too(self):
        (self.dir / "suite-back.sh").unlink()  # v1.4.0's image has none
        self.pause()
        self.names = lambda: None
        self.answer(RETRY)
        self.ended()

    def test_only_an_answer_of_the_question_is_taken_and_only_once(self):
        self.browser = self.person()
        self.assertEqual(self.answer(RETRY), 409)
        self.pause()
        for given in ("Seguir", None, [RETRY]):
            self.assertEqual(self.answer(given), 409)
        self.names = lambda: None
        self.assertEqual(self.answer(RETRY), 200)
        self.assertEqual(self.answer(CANCEL), 409)
        self.ended()

    def test_a_closed_page_or_half_an_hour_alone_neither_goes_on_nor_ends_it(self):
        with mock.patch.object(uninstall, "IDLE", 1):
            self.start()
            self.pause()
            self.assertTrue((self.dir / "removing").read_text())
            self.thread.join(4)  # nobody asks for four times the page's idle time
            self.assertTrue(self.thread.is_alive())
            self.browser = self.person()  # with the link that the same command gives
            self.assertEqual(self.browser.get("/api/state")[1]["step"], "progress")
            shown = self.browser.get("/api/progress")[1]
            self.assertEqual(shown["question"]["answers"], [RETRY, GO_ON, CANCEL])
            leave = self.browser.request("POST", "/api/leave", {})
            self.assertEqual(leave[0], 409)
            self.assertEqual(self.begin()[0], 409)
            self.assertEqual(len(self.asked), 1)
            self.answer(CANCEL)
            self.ended("stopped")
            self.browser.request("POST", "/api/leave", {})
            self.thread.join(20)

    def test_once_it_is_released_nothing_offers_to_cancel(self):
        go, inside = threading.Event(), threading.Event()

        def wait(work):
            inside.set()
            go.wait(60)
            raise machine.Stop("No hay espacio.")

        with mock.patch.object(set_aside, "run", wait):
            self.begin()
            self.assertTrue(inside.wait(60))
            shown = self.browser.get("/api/progress")[1]
            self.assertEqual((shown["status"], shown["question"]), ("running", None))
            self.assertEqual(self.answer(CANCEL), 409)
            self.assertEqual(self.browser.request("POST", "/api/leave", {})[0], 409)
            go.set()
            self.ended()
        self.assertFalse(self.report()["clean"])

    def test_what_cannot_be_set_aside_after_the_release_is_told_and_nothing_is_removed(
        self,
    ):
        real, moved = os.rename, []

        def rename(source, target):
            moved.append(target)
            if len(moved) == 2:
                raise OSError(28, "No space left on device")
            return real(source, target)

        held = {"centre": {"name": "CESFAM Los Aromos"}, "address": {"name": NAME}}
        self.write("wizard.json", json.dumps(held))
        before = self.everything()
        with mock.patch.object(os, "rename", rename):
            shown = self.remove()
        self.assertEqual(
            [step["state"] for step in shown["steps"]],
            ["green", *["failed"] * 5, "green"],
        )
        self.assertEqual(self.everything(), before)
        self.assertFalse((self.dir / "claim.json").exists())
        self.assert_nothing_removed()
        left = self.docker()
        self.assertEqual(left["volumes"], self.held["volumes"])
        self.assertEqual(left["containers"]["nextcloud-aio-caddy"][1], "exited")
        self.assertEqual(left["containers"]["nextcloud-aio-entrance"][1], "running")
        self.assertNotIn("puerta de entrada", str(shown["log"]))
        report = self.report()
        self.assertFalse(report["clean"])
        self.assertFalse(report["saved"])
        for text in (
            "Los archivos y las copias siguen donde estaban, y no se quitó nada",
            f"- La dirección {NAME}: Libre",
            "- La suite, sus aplicaciones y sus servicios: No se quitaron",
            f"nextcloud_aio_database: No se quitó\n  {machine.UNSAFE}",
        ):
            self.assertIn(text, report["file"])
        self.assertNotIn("Restaurar una copia", report["file"])
        # the next time the command is run
        self.start()
        self.remove()
        self.assertTrue(self.report()["clean"])
        self.assertTrue((self.disk / FOLDER / "archivos/.ncdata").exists())

    def test_what_does_not_go_back_after_the_release_is_told_with_its_place(self):
        real = os.rename

        def rename(source, target):
            if source == self.backups / "borg" or "conservado" in str(source):
                raise OSError(5, "Input/output error")
            return real(source, target)

        with mock.patch.object(os, "rename", rename):
            self.remove()
        report = self.report()
        self.assertIn("no volvió a su lugar", report["file"])
        self.assertIn(f"Carpeta {self.disk / FOLDER}", report["file"])
        self.assertIn("- Archivos del personal", report["file"])
        self.assertNotIn("Copia de la base de datos", report["file"])
        self.assertTrue((self.disk / FOLDER / "archivos/.ncdata").exists())
        self.assertTrue((self.disk / FOLDER / "informe.txt").exists())
        self.assert_nothing_removed()

    def test_neither_the_pause_nor_the_journal_tells_the_credential(self):
        with mock.patch("sys.stdout") as out, mock.patch("sys.stderr") as err:
            shown = self.pause()
        self.assertNotIn("SECRET", f"{shown} {out.mock_calls} {err.mock_calls}")


class Shown(Removal):
    """The page's four steps after «Antes de empezar»."""

    def test_what_is_kept_and_where(self):
        with mock.patch.object(keep, "size", lambda folder: "184 GB"):
            browser = self.person()
            self.assertEqual(
                browser.get("/api/keep"),
                (
                    200,
                    {
                        "files": "184 GB en el disco ST4000VN006 (sdb)",
                        "backups": "2 copias en el disco ST4000VN006 (sdb)",
                        "remote": False,
                        "last": True,
                        "delete": [],
                    },
                ),
            )
            answer = browser.get("/api/review")[1]
        rows = {row["label"]: row["value"] for row in answer["rows"]}
        self.assertIn(
            f"carpeta {self.disk}/{FOLDER}/archivos", rows["Archivos del personal"]
        )
        self.assertIn(
            f"carpeta {self.dir}/srv/{FOLDER}/copias", rows["Copias de seguridad"]
        )
        self.assertEqual(
            rows["Dirección"],
            f"{NAME} queda libre: otra instalación podrá usarla.",
        )
        self.assertEqual(rows["Docker"], "Se queda: ya estaba en este servidor.")
        self.assertNotIn("Disco", rows)  # the suite mounted neither

    def test_the_size_of_the_files_and_the_disk_of_each_thing(self):
        self.write("disk/aps-conecta/archivos/grande", "x" * 3_000_000)
        disks = [
            {"mounted": "/", "model": "SAMSUNG", "drive": "/dev/sda"},
            {
                "mounted": str(self.disk),
                "model": "ST4000VN006",
                "drive": "/dev/sdb",
            },
        ]
        with (
            mock.patch.object(keep, "disk", DISK),
            mock.patch.object(suite.Suite, "disks", lambda: disks),
        ):
            shown = self.person().get("/api/keep")[1]
        self.assertEqual(
            shown,
            {
                "files": "3 MB en el disco ST4000VN006 (sdb)",
                "backups": "2 copias en el disco SAMSUNG (sda)",
                "remote": False,
                "last": True,
                "delete": [],
            },
        )

    def test_the_report_says_that_docker_stays_and_the_address_is_free(self):
        self.remove()
        report = self.report()
        self.assertTrue(report["clean"])
        for text in (
            "- Docker: Se queda: ya estaba en este servidor.",
            f"- La dirección {NAME}: Libre",
            f"Carpeta {self.disk}/{FOLDER}, en el disco ST4000VN006 (sdb)",
        ):
            self.assertIn(text, report["file"])

    def test_a_new_link_opens_the_step_where_it_is(self):
        go, inside = threading.Event(), threading.Event()

        def wait(work):
            inside.set()
            go.wait(60)

        step = mock.Mock(NAME="Quitar la suite", run=wait, __name__="stages.slow")
        with mock.patch.object(run, "ORDER", (step,)):
            self.assertEqual(self.person().get("/api/state")[1]["step"], "before")
            self.begin()
            inside.wait(60)
            another = self.person()
            self.assertEqual(another.get("/api/state")[1]["step"], "progress")
            self.assertTrue((self.dir / "removing").exists())
            self.assertEqual(another.request("POST", "/api/leave", {})[0], 409)
            again = another.request("POST", "/api/uninstall", {"word": "Desinstalar"})
            self.assertEqual(again[0], 409)
            self.assertEqual(another.get("/api/report")[0], 409)
            go.set()
            self.ended()
        self.assertEqual(another.get("/api/state")[1]["step"], "done")

    def test_the_half_hour_never_ends_a_removal_and_ends_the_page_after_it(self):
        go = threading.Event()
        step = mock.Mock(NAME="", run=lambda work: go.wait(60), __name__="stages.slow")
        with (
            mock.patch.object(uninstall, "IDLE", 1),
            mock.patch.object(run, "ORDER", (step,)),
        ):
            self.start()
            self.begin()
            self.thread.join(4)  # nobody asks for four times the page's idle time
            self.assertTrue(self.thread.is_alive())
            go.set()
            self.thread.join(20)
        self.assertFalse(self.thread.is_alive())
        self.assertEqual(self.app.work.status, run.DONE)


if __name__ == "__main__":
    test_uninstall.unittest.main()
