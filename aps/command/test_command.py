# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«sudo aps-conecta», driven through its command line: the launcher on the server and what it runs in the
mastercontainer's image, with `docker`, `php`, `curl`, `df`, `id` and `sleep` faked first on PATH, and for «disco» the
server's own disk tools too. The fake server is one JSON file the fakes read and change; its disks are plain files. The
mastercontainer runs AIO's stop and start of the suite, and its own boot service beside them. «abrir» and «cerrar» run
the real thing on this machine: the page's own container, with the image's Caddy, in front of a stand-in for AIO's
page."""

import contextlib
import fcntl
import http.client
import http.server
import inspect
import json
import os
import re
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import ClassVar
from urllib.parse import urlsplit

COMMAND = Path(__file__).resolve().parent
PROVISIONADOR = COMMAND.parent / "provisionador"
REPO = COMMAND.parents[1]
MASTERCONTAINER = REPO / "Containers/mastercontainer"
sys.path[:0] = [str(PROVISIONADOR), str(REPO / "aps/gates")]
import page as one_time_page
import tunnel
from terminal import run_at_terminal

MASTER = "nextcloud-aio-mastercontainer"
NEXTCLOUD = "nextcloud-aio-nextcloud"
NIGHT = "la copia de seguridad y la actualización nocturnas"  # as whoever asks for the suite reads it
SUITE = ["nextcloud-aio-apache", NEXTCLOUD]
ENTRANCE = "nextcloud-aio-entrance"
CRON = "php /var/www/docker-aio/php/src/Cron/"


def write_server(path, server):
    """The server's file, whole at every moment for whoever reads it meanwhile. The fakes carry this function's text."""
    new = f"{path}.{os.getpid()}"
    with open(new, "w") as file:
        json.dump(server, file)
    os.replace(new, path)


WRITE_SERVER = inspect.getsource(write_server)
FAKE = """#!{python} -IS
import fcntl, json, os, signal, subprocess, sys, time
{write_server}
path = os.environ["SERVER"]
name, args = os.path.basename(sys.argv[0]), sys.argv[1:]
real = os.environ["PATH"].split(":", 1)[1]
if name == "php" and not args[0].endswith(("facts.php", "Containers.php")):  # beside a fake that writes the server's file
    os.environ["PATH"] = real
    os.execvp("php", ["php", *args])
server = json.load(open(path))
call = " ".join([name, *args])
def power_cut():
    write_server(path, server | {{"cut": None}})
    os.killpg(0, signal.SIGKILL)
server["calls"].append(call)
out, code = "", 0
containers = server["containers"]
if server.get("cut") and server["cut"] in call and server["cut"] != "BORG_MODE=restore":  # that one half way
    power_cut()
if name == "id":
    out = server["uid"]
elif name == "php" and args[0].endswith("StopContainers.php"):
    for c in server["suite"]:
        containers[c] = "exited "
    if server.get("boots"):  # the mastercontainer's boot service begins now, and says what it does
        with open(os.environ["BOOT_LOG"], "w") as log:
            subprocess.Popen(server["boots"], stdout=log, stderr=log)
        deadline = time.monotonic() + 30
        while not os.path.getsize(os.environ["BOOT_LOG"]) and time.monotonic() < deadline:
            time.sleep(0.01)
elif name == "php" and args[0].endswith("StartContainers.php"):
    for c in server["suite"]:
        containers[c] = "running healthy"
    containers.update(server.get("stays", {{}}))
elif name == "curl" and "--unix-socket" in args:  # Docker makes the container the script describes
    made = json.load(sys.stdin)
    containers[args[-1].split("name=")[1]] = "created "
    server["returning"] = server["tags"][made["Image"]]
elif "page" in server and (name == "curl" or name == "docker" and "aps-conecta-page" in " ".join(args)):
    write_server(path, server)
    os.environ["PATH"] = real
    args = [a.replace("aps-conecta-page", server["page"]["name"]) for a in args]
    if args[0] == "create":  # the image's Caddy and its configuration, without the rest of the image
        args[args.index("sha256:running")] = server["page"]["image"]
        args[args.index("www-data")] = "33:33"
        args[1:1] = ["--memory", "256m", "--volume", server["page"]["caddyfile"] + ":/aps/page.Caddyfile:ro"]
    os.execvp(name, [name, *args])
elif name == "php":
    code = 1 if server.get("php_fails") else 0
    out = "".join(f"{{k}}={{v}}\\n" for k, v in server["facts"]) + "".join(f"container={{c}}\\n" for c in server["suite"])
elif name == "curl":
    server["curls_left"] = server.get("curls_left", 1000) - 1
    inside = "--connect-to" in args  # through the suite's front, without the Entrance
    asked = [c for c in server["suite"] if not (inside and c == "nextcloud-aio-entrance")]
    broken = server["stuck"] or server.get("breaks") == server["master_image"] or any(containers.get(c) != "running healthy" for c in asked)
    broken = broken or not inside and server.get("ports_lost", False)
    broken = broken or server["curls_left"] < 0
    out, code = ("", 7) if broken else ('{{"installed":true,"maintenance":false}}', 0)
elif name == "df":
    free = server["free"].get(args[-1])
    out, code = ("", 1) if free is None else (f"head\\nfs 0 0 {{free * 1048576}} 0% /", 0)
elif name == "ip":
    out = "2: eth0    inet 192.0.2.7/24 brd 192.0.2.255 scope global eth0"
elif name == "getent":
    code = 2
    containers.update(server.get("starts_after_diagnosis", {{}}))
elif name == "docker":
    if args[0] == "run" and "aps-conecta-copy" in args:  # Borg, over the suite's data and its repository
        task, others = " ".join(args), open(os.environ["SUITE_BACK"])
        try:
            fcntl.flock(others, fcntl.LOCK_EX | fcntl.LOCK_NB)
            server["free_during"] += [] if "list --short" in task else [task]
        except BlockingIOError:
            pass
        ran = [c for c in containers if c in server["suite"] and containers[c].startswith("running")]
        if "list --short" in task:
            code = 0 if args[-1] in server["copies"] else 1
        elif "borg create" in task:
            code = 1 if ran or server.get("no_safety") else 0
            if not code:
                server["copies"][args[-2]] = server["data"]
        elif "BORG_MODE=restore" in task:
            wanted = [a for a in args if a.startswith("SELECTED_RESTORE_TIME=")][0].split("=")[1]
            configuration = os.environ["CONFIG"] + "/data/configuration.json"
            code = 1 if ran or server.get("restore_fails") or not os.path.getsize(configuration) else 0
            if server.get("cut") == "BORG_MODE=restore" and not code:
                server["data"] = "half"
                open(configuration, "w").close()
                power_cut()
            if not code:
                server["data"] = server["copies"][wanted]
    elif args[0] == "run" and "nextcloud_aio_mastercontainer:/mnt/docker-aio-config" in args:
        os.environ["PATH"] = real
        write_server(path, server)
        script = args[args.index("-c") + 1].replace("/suite-back.sh", os.environ["SUITE_BACK"])
        script = script.replace("/release-before.sh", os.environ["RELEASE_BEFORE"])
        sys.exit(subprocess.run(["bash", "-c", script, *args[args.index("-c") + 2 :]]).returncode)
    elif args[0] == "tag":
        server["tags"][args[2]] = args[1]
    elif args[0] == "rm":
        code = 0 if containers.pop(args[-1], None) else 1
        if args[-1] == "nextcloud-aio-mastercontainer":  # its lock goes with it: the next one has a file of its own
            own = open(os.environ["SUITE_BACK"]).read()
            open(os.environ["SUITE_BACK"] + ".new", "w").write(own)
            os.replace(os.environ["SUITE_BACK"] + ".new", os.environ["SUITE_BACK"])
    elif args[0] == "rename":
        containers[args[2]], server["master_image"] = containers.pop(args[1]), server["returning"]
    elif args[0] == "exec" and "--interactive" in args and "take_suite" in args[-1]:  # who holds the suite's lock
        write_server(path, server)
        inside = args[args.index("nextcloud-aio-mastercontainer") + 1 :]
        os.execvp(inside[0], [a.replace("/suite-back.sh", os.environ["SUITE_BACK"]) for a in inside])
    elif args[0] == "ps":
        named = [a[6:-1] for a in args if a.startswith("name=^")]
        out = "\\n".join(n for n, s in containers.items() if s.startswith("running") and n in (named or containers))
    elif args[0] == "info":
        out, code = ("", 1) if server.get("no_docker") else ("/var/lib/docker", 0)
    elif args[0] == "inspect" and args[2] == "{{{{.Image}}}}":
        master = args[-1] == "nextcloud-aio-mastercontainer"
        out = server["master_image"] if master else "sha256:running"
        out, code = ("", 1) if master and args[-1] not in containers else (out, 0)
    elif args[0] == "inspect" and args[2] == "{{{{.Config.Image}}}}":
        out = "ours/mastercontainer:stable"
    elif args[0] == "inspect" and "/mnt/borgbackup" in args[2]:
        out = "" if server.get("remote") else "/mnt/copias/borg"
    elif args[0] == "inspect" and args[1] != "-f":
        out = json.dumps([{{"Config": {{"Image": "ours/mastercontainer:stable", "Env": ["OWN=1", "V=2"], "ExposedPorts": {{}}}},
            "HostConfig": {{}}}}, {{"Config": {{"Env": ["V=2"]}}}}])
    elif args[0] == "inspect" and ("Networks" in args[2] or ".Config.Env" in args[2]):
        pass
    elif args[0] == "inspect":
        if args[-1] not in containers:
            print()  # as Docker's CLI does: an empty line, then the failure
            code = 1
        else:
            out = str(server.get("exit_code", 0)) if "ExitCode" in args[2] else containers[args[-1]]
    elif args[0] in ("start", "restart"):
        code = 1 if server.get("start_fails") else 0
        if not code:
            containers[args[-1]] = "running healthy"
            containers.update(server.get("stays", {{}}))
            server["ports_lost"] = False
    elif args[0] == "unpause":
        code = 0 if containers.get(args[-1], "").startswith("paused") else 1
    elif args[0] == "stop":
        for c in {{*args}} & {{*containers}}:
            containers[c] = "exited "
    elif args[0] == "run" and "aps-conecta-disk" in args:
        asked = args[args.index("-c") + 4 :]  # after on-server.sh's own script and the name of the one it runs
        containers.update(server.get("starts_with", {{}}).get(asked[0], {{}}))
        write_server(path, server)
        if server.get("run_fails") == asked[0]:
            sys.exit(125)
        disk = [sys.executable, "-I", "-B", os.environ["DISK_PY"], *asked]
        done = subprocess.run(disk, stdout=subprocess.PIPE, text=True)
        server, out, code = json.load(open(path)), done.stdout.rstrip("\\n"), done.returncode
    elif args[0] == "exec" and "nextcloud-aio-nextcloud" in args and "pgrep" not in args:  # the mark of the Accounts review
        if "aps_suite:open" in args:
            code = 1 if server.get("app_broken") else 0
        elif "rm -rf" in args[-1]:
            code = 1 if server.get("stuck_mark") else 0
        elif not server.get("review"):
            code = 1
        if "test -e" not in args[-1] and not code:
            server["review"] = False
    elif args[0] == "exec" and "pgrep" in args:  # an update that has run for so many seconds, once asked so many times
        server["asked"] = server.get("asked", 0) + 1
        since = server.get("updating", -1) if server["asked"] > server.get("updates_after", 0) else -1
        code = int(since < (int(args[args.index("-O") + 1]) if "-O" in args else 0))
    elif args[0] == "exec" and "/certificate?server_name=cesfam.example" in args[-1]:
        out = server.get("certificate", "")
    elif args[0] == "exec" and args[-1].endswith("daily_backup_time"):
        out = "06:00"
    elif args[0] == "exec" and args[-1].endswith("configuration.json"):
        out, code = json.dumps(server["aio"]), 1 if server.get("aio_silent") else 0
    elif args[0] == "exec" and "destination" in args[-1]:
        if not server.get("aio_refuses"):
            given = json.load(sys.stdin)
            remote = given["destination"].startswith("ssh://")
            server["aio"] = {{"borg_remote_repo" if remote else "borg_backup_host_location": given["destination"]}}
            server["kept"] = given["kept"]
        server["aio_silent"] = server.get("aio_dies")
        code = 1 if server.get("aio_fails") else 0
    elif args[0] == "exec" and "BORGBACKUP_PASSWORD" in args[-1]:
        out = "this server's key"
    elif args[0] == "exec" and args[-1].endswith("echo night"):
        server["nights"] = server.get("nights", 0) + 1
        out = "night" if server["nights"] == server.get("night") else ""
    elif args[0] == "exec" and "id_borg" in args[-1]:
        out = "ssh-ed25519 AAAA aio" if args[-1].endswith(".pub") else "held"
    elif args[0] == "run" and "--entrypoint" in args and args[args.index("--entrypoint") + 1] == "borg":
        if server.get("borg_hangs"):
            time.sleep(60)
        server["borg_images"] = sorted({{*server.get("borg_images", []), args[args.index("--entrypoint") + 2]}})
        repo, asked = os.environ["BORG_REPO"], set(args)
        if repo == "/copies/borg":  # a folder's copies, whose key is in a file
            volume = args[len(args) - 1 - args[::-1].index("--volume") + 1]
            key = os.path.join(volume.removesuffix(":/copies:ro"), "borg", "key")
            opens = os.path.exists(key) and open(key).read() == os.environ["BORG_PASSPHRASE"].strip()
            why = "Passphrase supplied in BORG_PASSPHRASE is incorrect." if os.path.exists(key) else repo + " is not a valid repository."
            out, code = (server["borg_says"], 2) if server.get("borg_says") else ("", 0) if opens else (why, 2)
        elif server.get("borg_says"):
            out, code = server["borg_says"], 2
        elif "init" in asked:
            server["repositories"].append(repo)
        elif repo not in server["repositories"]:
            out, code = f"Repository {{repo}} does not exist.", 2
        elif "delete" in asked:
            server["repositories"].remove(repo)
    elif args[0] == "container" and args[-1] == "nextcloud-aio-borgbackup":
        out = server.get("last_backup_image", "")
        code = 0 if out else 1
    elif args[0] == "container" and "Env" in args[3]:
        out = f"NEXTCLOUD_DATADIR={{dict(server['facts'])['files']}}"
    elif args[0] == "exec":  # in the mastercontainer, whose files are the test's
        if "StopContainers.php" in args[-1] and server.get("hangs_up"):
            os.kill(os.getppid(), signal.SIGHUP)
        if "StopContainers.php" in args[-1] and server.get("others_start"):
            others = open(os.environ["SUITE_BACK"])
            fcntl.flock(others, fcntl.LOCK_EX)
        write_server(path, server)
        inside = [a.replace("/suite-back.sh", os.environ["SUITE_BACK"]) for a in args[args.index("nextcloud-aio-mastercontainer") + 1 :]]
        code = subprocess.run(inside).returncode
        server = json.load(open(path))
    elif args[0] == "container" and args[3] == "{{{{.Config.Image}}}}":
        ours = "ghcr.io/aps-conecta/gestion-mastercontainer:stable"
        out, code = (server.get("runs", ours), 0) if MASTER in containers else ("", 1)
    elif args[0] == "run" and args[args.index("--entrypoint") + 1] == "tar":  # what the image ships in /aps
        write_server(path, server)
        os.environ["PATH"] = real
        os.execvp("tar", ["tar", *args[args.index("-C") :]])
    elif args[0] == "container":
        out, code = (server["master_image"], 0) if MASTER in containers else ("", 1)
    elif args[:2] == ["image", "ls"]:
        out = "" if server.get("no_image") else "sha256:tagged"
    elif args[:2] == ["image", "inspect"] and "RepoDigests" in args[3]:
        out = "" if server.get("no_digest") else "ours/mastercontainer@sha256:served"
    elif args[:2] == ["image", "inspect"] and args[2] != "-f":
        code = 1 if server.get("image_gone") in args else 0
    elif args[:2] == ["image", "inspect"]:
        out = server.get("version", "v1.2.3")
    elif args[0] != "run":
        out, code = f"fake: unexpected call: {{args}}", 99
write_server(path, server)
if out:
    print(out)
sys.exit(code)
""".replace("MASTER in containers", f"{MASTER!r} in containers")

# The server's disk tools, over the disks in the server's file: a tree as lsblk prints it, whose devices are plain files.
# A mounted filesystem's files are copied to where it is mounted, and gone once it is unmounted.
FAKE_DISKS = """#!{python} -IS
import json, os, shutil, sys
{write_server}
path = os.environ["SERVER"]
server = json.load(open(path))
name, args = os.path.basename(sys.argv[0]), sys.argv[1:]
server["calls"].append(" ".join([name, *args]))
out, code = "", 0
def every(devices):
    return [found for one in devices for found in (one, *every(one.get("children", [])))]
held = {{one["path"]: one for one in every(server["disks"])}}
if name == "lsblk":
    out = json.dumps({{"blockdevices": server["disks"]}})
elif name == "findmnt":
    system = {{"source": server["system"], "target": "/", "fstype": "ext4", "uuid": "system"}}
    out = json.dumps({{"filesystems": server["fstab"] if "--fstab" in args else [system]}})
elif name == "blkid":
    one = held[args[-1]]
    if "value" in args:
        out = one["uuid"]
    else:
        out, code = (f"TYPE={{one['fstype']}}", 0) if one["fstype"] else ("", one.get("blkid", 2))
elif name == "chroot":
    files = held[args[-1]].get("files")
    out, code = "\\n".join(sorted({{f[: f.index("/") + 1] if "/" in f else f for f in files or []}})), int(files is None)
elif name == "wipefs":
    if server.get("wipefs_fails"):
        code = 1
    for device in args[1:]:
        held[device].update(fstype=None, uuid=None, label=None, files=[], children=[])
elif name == "mkfs.ext4":
    code = 1 if server.get("mkfs_fails") else 0
    held[args[-1]].update(fstype="ext4", uuid="new-uuid")
elif name == "mount":
    if "-t" in args:
        one, folder = held[args[-2]], args[-1]
        code = 0 if args[1] in server["mounts"] else 32
    else:
        folder = args[-1]
        one = next(one for one in held.values() if one["uuid"] == os.path.basename(folder))
        code = 32 if server.get("mount_fails") else 0
        one["mountpoint"] = None if code else folder
    for file in one.get("files", []) if code == 0 else []:
        target = os.path.join(folder, file)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        open(target, "w").close()
elif name == "umount" and server.get("stuck_mount") and "/mounts/" in args[0]:
    code = 1
elif name == "umount":
    for entry in os.scandir(args[0]):
        shutil.rmtree(entry) if entry.is_dir() else os.unlink(entry)
    for one in held.values():
        if one["mountpoint"] == args[0]:
            one["mountpoint"] = None
write_server(path, server)
if out:
    print(out)
sys.exit(code)
"""
DISK_TOOLS = (
    "lsblk",
    "findmnt",
    "blkid",
    "chroot",
    "wipefs",
    "mkfs.ext4",
    "mount",
    "umount",
    "chattr",
    "systemctl",
    "udevadm",
)
# disk.py as the server runs it, with the fake server's folders in place of its own.
DRIVER = """import errno, json, os, sys
sys.path[:0] = [{command!r}, {provisionador!r}]
import disk, suite
from pathlib import Path
opened = os.open
def hold(path, flags, *more, **named):
    if flags & os.O_EXCL and path in json.loads(Path(os.environ["SERVER"]).read_text()).get("held", []):
        raise OSError(errno.EBUSY, "held")  # as the kernel refuses a disk something uses
    return opened(path, flags, *more, **named)
disk.os.open = hold
suite.MOUNTS, suite.FSTAB = {folder!r} + "/mounts", Path({folder!r}, "fstab")
suite.os.path.ismount = lambda point: point in [
    disk["mountpoint"] for disk in json.loads(Path(os.environ["SERVER"]).read_text())["disks"]
]
space = suite.space
suite.space = lambda folder: space(folder) | json.loads(Path(os.environ["SERVER"]).read_text()).get("space", {{}})
disk.SERVICES = Path({folder!r}, "services.json")
sys.exit(disk.main(sys.argv[1:]))
"""


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.dir / "bin").mkdir()
        for name in ("docker", "php", "curl", "df", "getent", "id", "ip"):
            (self.dir / "bin" / name).write_text(
                FAKE.format(python=sys.executable, write_server=WRITE_SERVER)
            )
            (self.dir / "bin" / name).chmod(0o755)
        (self.dir / "bin" / "sleep").write_text("#!/bin/sh\n")
        (self.dir / "bin" / "sleep").chmod(0o755)
        self.server = {
            "uid": "0",
            "calls": [],
            "master_image": "sha256:running",
            "containers": dict.fromkeys([MASTER, *SUITE], "running healthy"),
            "suite": SUITE,
            "stuck": False,
            "facts": [
                ["domain", "cesfam.example"],
                ["files", "/mnt/datos/files"],
                ["backup", "/mnt/copias/borg"],
                ["backup_time", "2026-12-24 04:00:00"],
                ["backup_age_hours", "5"],
                ["timezone", "America/Santiago"],
            ],
        }
        host = self.dir / "host"
        self.server["free"] = {
            f"{host}{path}": 100
            for path in ("/var/lib/docker", "/mnt/datos/files", "/mnt/copias/borg")
        }
        state = host / "var/lib/aps-conecta/provisionador"
        state.mkdir(parents=True)
        self.state = state / "state.json"
        self.state.write_text(json.dumps({"closed": True}, indent=1))
        (self.dir / "data").mkdir()
        for name in ("suite-back.sh", "release-before.sh"):
            text = (MASTERCONTAINER / name).read_text(encoding="utf-8")
            text = text.replace("/mnt/docker-aio-config", str(self.dir))
            (self.dir / name).write_text(text, encoding="utf-8")

    def script(self, name, replaced=()):
        text = (COMMAND / name).read_text(encoding="utf-8")
        for old, new in replaced:
            self.assertEqual(text.count(old), 1, old)
            text = text.replace(old, new)
        path = self.dir / name
        path.write_text(text, encoding="utf-8")
        return path

    typed = None  # what somebody types at the server's terminal; None without one

    def run_script(self, path, answer="", args=()):
        """The exit code, the output, and what changed or started on the fake server."""
        self.server["calls"] = []
        write_server(self.dir / "server.json", self.server)
        r, self.shown = (
            run_at_terminal(  # and a power cut ends its session, not the tests
                self.typed,
                [shutil.which("bash"), str(path), *args],
                input=answer,
                capture_output=True,
                encoding="utf-8",
                env={
                    "PATH": f"{self.dir / 'bin'}:{os.environ['PATH']}",
                    "SERVER": str(self.dir / "server.json"),
                    "APS_VERSION": self.server.get("version", "v1.2.3"),
                    "DISK_PY": str(self.dir / "driver.py"),
                    "SUITE_BACK": str(self.dir / "suite-back.sh"),
                    "RELEASE_BEFORE": str(self.dir / "release-before.sh"),
                    "CONFIG": str(self.dir),
                    "BOOT_LOG": str(self.dir / "boot.log"),
                    "PYTHONIOENCODING": "utf-8",
                },
            )
        )
        self.server = json.loads((self.dir / "server.json").read_text())
        changes = [
            c
            for c in self.server["calls"]
            if c.startswith(
                ("docker start", "docker restart", "docker exec", "docker run", CRON)
            )
            and not re.match(
                rf"docker exec (.*{MASTER} (php|bash)|{NEXTCLOUD} (pgrep|sh -c test)) ",
                c,
            )
        ]
        return r.returncode, r.stdout + r.stderr, changes

    def command(self, answer="", args=(), replaced=()):
        script = self.script(
            "aps-conecta.sh",
            (
                ("\nHOST=/host\n", f"\nHOST={self.dir}/host\n"),
                ("\nDATA=/mnt/docker-aio-config/data\n", f"\nDATA={self.dir}/data\n"),
                ("\nsource /suite-back.sh ", f"\nsource {self.dir}/suite-back.sh "),
                (
                    "\nsource /release-before.sh ",
                    f"\nsource {self.dir}/release-before.sh ",
                ),
                ("\nsource /aps/go-back.sh\n", f"\nsource {COMMAND}/go-back.sh\n"),
                (" /aps/on-server.sh ", f" {COMMAND}/on-server.sh "),
                *replaced,
            ),
        )
        return self.run_script(script, answer, args)


class Diagnosis(Case):
    def test_a_healthy_server_is_said_to_be_well_and_nothing_changes(self):
        code, out, changes = self.command()
        self.assertEqual((code, changes), (0, []), out)
        for said in (
            "APS Conecta Gestión v1.2.3",
            "La suite funciona.",
            "https://cesfam.example responde",
            "Discos: con espacio.",
            "Última copia de seguridad: 2026-12-24 04:00:00 UTC.",
        ):
            self.assertIn(said, out)
        # the Entrance leaves 127.0.0.1 alone, and there is another program's
        asked = [c for c in self.server["calls"] if c.startswith("curl ")]
        self.assertIn("--resolve cesfam.example:443:192.0.2.7 ", asked[0])

    def test_a_stopped_nextcloud_is_named_and_restarted_after_a_yes(self):
        self.server["containers"]["nextcloud-aio-nextcloud"] = "exited "
        code, out, changes = self.command("s\n")
        self.assertEqual(code, 0, out)
        self.assertIn("- nextcloud está detenido.", out)
        self.assertIn("La suite volvió a responder.", out)
        self.assertEqual(
            changes, [f"{CRON}StopContainers.php", f"{CRON}StartContainers.php"]
        )
        inside = [
            c for c in self.server["calls"] if re.match(f"docker exec .*{MASTER}", c)
        ]
        self.assertTrue(all("--user www-data" in c for c in inside), inside)

    LOST = "La puerta de entrada de la suite no está funcionando"

    def test_a_working_entrance_is_not_spoken_of(self):
        self.server["suite"] = [*SUITE, ENTRANCE]
        self.server["containers"][ENTRANCE] = "running healthy"
        code, out, changes = self.command()
        self.assertEqual((code, changes), (0, []), out)
        self.assertNotIn("puerta de entrada", out)

    def test_an_entrance_that_does_not_work_beside_a_good_suite_is_restarted_alone(
        self,
    ):
        self.server["suite"] = [*SUITE, ENTRANCE]
        for state, lost in (
            ("exited ", False),
            ("paused healthy", False),
            ("running unhealthy", False),
            ("running healthy", True),
        ):
            with self.subTest(state):
                self.server["containers"][ENTRANCE] = state
                self.server["ports_lost"] = lost
                code, out, changes = self.command("n\n")
                self.assertEqual((code, changes), (1, []), out)
                self.assertIn(self.LOST, out)
                for more in ("La suite tiene problemas", "entrance", "no responde", "¿Reiniciar ahora?"):  # fmt: skip
                    self.assertNotIn(more, out)
                code, out, changes = self.command("s\n")
                self.assertEqual(
                    (code, changes), (0, [f"docker restart {ENTRANCE}"]), out
                )
                self.assertIn("La suite volvió a responder.", out)

    def test_an_entrance_that_its_own_restart_does_not_mend_goes_with_the_suites(self):
        self.server["suite"] = [*SUITE, ENTRANCE]
        self.server["containers"][ENTRANCE] = "running unhealthy"
        self.server["stays"] = {ENTRANCE: "running unhealthy"}
        code, out, changes = self.command("s\ns\n")
        self.assertEqual(code, 1, out)
        self.assertEqual(
            changes,
            [f"docker restart {ENTRANCE}"]
            + [f"{CRON}{done}Containers.php" for done in ("Stop", "Start")],
        )
        self.assertIn(f"- {self.LOST}.", out.split("La suite sigue sin responder.")[1])

    def test_an_entrance_that_is_missing_or_not_alone_goes_with_the_suites_restart(
        self,
    ):
        self.server["suite"] = [*SUITE, ENTRANCE]
        for down in (
            {NEXTCLOUD: "exited ", ENTRANCE: "exited "},
            {MASTER: "exited ", ENTRANCE: "exited "},
            {ENTRANCE: None},
        ):
            with self.subTest(down):
                running = dict.fromkeys([MASTER, *SUITE], "running healthy") | down
                self.server["containers"] = {c: s for c, s in running.items() if s}
                code, out, changes = self.command("s\n")
                self.assertEqual(code, 0, out)
                self.assertIn(f"- {self.LOST}.", out)
                self.assertIn("¿Reiniciar ahora?", out)
                self.assertEqual(changes[-1], f"{CRON}StartContainers.php")

    def test_whoever_loses_the_suite_to_the_other_program_is_told(self):
        self.assertNotIn("puertos", self.command()[1])
        shares = "Este servidor comparte sus puertos con Nginx. Quien entra por una VPN"
        self.server["facts"].append(["apart", shares])
        code, out, _changes = self.command()
        self.assertEqual(code, 0, out)
        self.assertIn(f"\nAviso: {shares}\n", out)

    def test_a_terminal_that_closes_during_the_restart_does_not_leave_the_suite_stopped(
        self,
    ):
        self.server["containers"]["nextcloud-aio-nextcloud"] = "exited "
        self.server["hangs_up"] = True
        code, out, changes = self.command("s\n")
        self.assertEqual(code, 0, out)
        self.assertIn("StartContainers.php", changes[-1])
        self.assertEqual(
            self.server["containers"]["nextcloud-aio-nextcloud"], "running healthy"
        )

    def test_a_stopped_mastercontainer_alone_is_started_and_the_suite_left_running(
        self,
    ):
        self.server["containers"][MASTER] = "exited "
        code, out, changes = self.command("s\n")
        self.assertEqual((code, changes), (0, [f"docker restart {MASTER}"]), out)
        self.assertIn("- El contenedor maestro está detenido.", out)

    def test_without_a_yes_nothing_changes(self):
        for answer in ("n\n", "\n", ""):
            self.server["containers"]["nextcloud-aio-nextcloud"] = "exited "
            code, out, changes = self.command(answer)
            self.assertEqual((code, changes), (1, []), out)
            self.assertIn("No se cambió nada.", out)

    def test_an_unhealthy_container_counts_as_down(self):
        self.server["containers"]["nextcloud-aio-apache"] = "running unhealthy"
        _code, out, _changes = self.command("n\n")
        self.assertIn("- apache está con problemas.", out)

    def test_a_missing_container_is_said_not_to_exist(self):
        del self.server["containers"]["nextcloud-aio-apache"]
        _code, out, _changes = self.command("n\n")
        self.assertIn("- apache no existe.", out)

    def test_a_container_still_down_after_the_restart_is_named_with_its_state(self):
        self.server["containers"]["nextcloud-aio-apache"] = "exited "
        self.server["stays"] = {"nextcloud-aio-apache": "running unhealthy"}
        code, out, _changes = self.command("s\n")
        self.assertEqual(code, 1, out)
        self.assertIn(
            "- apache está con problemas.", out.split("sigue sin responder.")[1]
        )

    def test_the_suite_is_asked_once_so_the_answer_cannot_contradict_itself(self):
        self.server["curls_left"] = 1
        code, out, changes = self.command("s\n")
        self.assertEqual((code, changes), (0, []), out)
        self.assertIn("La suite funciona.", out)
        self.assertIn("No se cambió nada.", out)
        self.assertNotIn("¿Reiniciar ahora?", out)
        self.assertNotIn("no responde en este servidor", out)

    def test_a_suite_that_stays_down_is_said_so(self):
        self.server["stuck"] = True
        code, out, _changes = self.command("s\n")
        self.assertEqual(code, 1, out)
        self.assertIn("La suite sigue sin responder.", out)

    def test_a_disk_below_the_floor_or_missing_is_named(self):
        files = f"{self.dir}/host/mnt/datos/files"
        for free, said in (
            (5, None),
            (4, "Queda menos de 5 GB en el disco de los archivos (/mnt/datos/files)."),
            (None, "No se encuentra el disco de los archivos (/mnt/datos/files)."),
        ):
            self.server["free"][files] = free
            code, out, changes = self.command()
            self.assertEqual((code, changes), (0, []), out)
            if said:
                self.assertIn(said, out)
            else:
                self.assertIn("Discos: con espacio.", out)
            self.assertNotIn("sudo aps-conecta disco", out)

    def test_each_disk_below_the_floor_is_named_in_correct_spanish(self):
        self.server["free"] = dict.fromkeys(self.server["free"], 4)
        _code, out, _changes = self.command()
        for whose in (
            "del sistema (/var/lib/docker)",
            "de los archivos (/mnt/datos/files)",
            "de la copia de seguridad (/mnt/copias/borg)",
        ):
            self.assertIn(f"- Queda menos de 5 GB en el disco {whose}.", out)
        self.assertIn("en otro disco: sudo aps-conecta disco", out)

    def test_an_old_or_missing_backup_is_said(self):
        facts = dict(self.server["facts"])
        for changed, said in (
            ({"backup_age_hours": "47"}, None),
            ({"backup_age_hours": "48"}, "Tiene 48 horas o más."),
            ({"backup_age_hours": "", "backup_time": ""}, "todavía no hay ninguna."),
            ({"backup": ""}, "no hay un destino configurado."),
        ):
            self.server["facts"] = list({**facts, **changed}.items())
            code, out, _changes = self.command()
            self.assertEqual(code, 0, out)
            if said:
                self.assertIn(said, out)
            else:
                self.assertNotIn("48 horas", out)

    def test_a_failed_last_backup_operation_is_said(self):
        self.server["containers"]["nextcloud-aio-borgbackup"] = "exited "
        facts = dict(self.server["facts"])
        said = "- La última operación de copia terminó con un error."
        for exit_code, when in (
            (0, "2026-12-24 04:00:00"),
            (2, "2026-12-24 04:00:00"),
            (2, ""),
        ):
            self.server["exit_code"] = exit_code
            self.server["facts"] = list({**facts, "backup_time": when}.items())
            code, out, changes = self.command()
            self.assertEqual((code, changes), (0, []), out)
            self.assertEqual(said in out, exit_code > 0, out)

    def test_a_remote_backup_destination_has_no_disk_to_check(self):
        facts = {
            **dict(self.server["facts"]),
            "backup": "ssh://borg@copias.example/./repo",
        }
        self.server["facts"] = list(facts.items())
        code, out, _changes = self.command()
        self.assertEqual(code, 0, out)
        self.assertIn("Discos: con espacio.", out)
        self.assertNotIn("disco de la copia", out)


class AccountsReview(Case):
    WAITS = "Se restauró una copia de seguridad"

    def test_it_says_that_only_administrators_enter_until_the_review(self):
        self.assertNotIn(self.WAITS, self.command()[1])
        self.server.update(review=True)
        code, out, _ = self.command()
        self.assertEqual(code, 0)
        self.assertIn(self.WAITS, out)
        self.assertIn("sudo aps-conecta cuentas", out)

    def test_after_a_yes_the_suite_opens_to_everyone_though_its_app_is_broken(self):
        for broken in (False, True):
            with self.subTest(broken=broken):
                self.server.update(review=True, app_broken=broken)
                code, out, _ = self.command("s\n", args=("cuentas",))
                self.assertEqual(code, 0)
                self.assertIn("La suite está abierta para todos.", out)
                self.assertFalse(self.server["review"])

    def test_it_stays_closed_without_a_yes_or_when_the_mark_cannot_go(self):
        for answer, said, more in (
            ("\n", "sigue abierta solo para los administradores", {}),
            ("s\n", "No se pudo abrir", {"app_broken": True, "stuck_mark": True}),
        ):
            self.server.update(review=True, **more)
            code, out, _ = self.command(answer, args=("cuentas",))
            self.assertEqual(code, 1)
            self.assertIn(said, out)
            self.assertTrue(self.server["review"])

    def test_without_a_review_or_with_nextcloud_stopped_there_is_nothing_to_open(self):
        code, out, _ = self.command("s\n", args=("cuentas",))
        self.assertEqual(code, 1)
        self.assertIn("no espera una revisión", out)
        self.server["review"] = True
        self.server["containers"][NEXTCLOUD] = "exited "
        code, out, _ = self.command("s\n", args=("cuentas",))
        self.assertEqual(code, 1)
        self.assertIn("está detenido", out)


class HungNight(Case):
    """«sudo aps-conecta destrabar», which AIO's page and the command name for a night that hangs."""

    ASKED = ("destrabar",)

    def setUp(self):
        super().setUp()
        self.lock = self.dir / "data" / "daily_backup_running"
        self.lock.touch()
        self.server["containers"]["nextcloud-aio-borgbackup"] = "running "

    def test_after_a_yes_the_night_ends_and_the_page_and_the_command_are_free(self):
        code, out, changes = self.command("s\n", self.ASKED)
        self.assertEqual(code, 0, out)
        self.assertFalse(self.lock.exists())
        stop, *_, start = [c for c in self.server["calls"] if re.match("docker st", c)]
        self.assertEqual(
            stop, f"docker stop {MASTER}"
        )  # or it would go on once Borg ends
        self.assertEqual(start, f"docker start {MASTER}")
        self.assertEqual(
            changes[-1], start
        )  # its cron.sh would run a night over the lock file
        containers = self.server["containers"]
        self.assertEqual(containers[MASTER], "running healthy")
        self.assertEqual(containers["nextcloud-aio-borgbackup"], "exited ")
        code, out, _changes = self.command()
        self.assertEqual(code, 0, out)
        self.assertIn("La suite funciona.", out)

    def test_a_night_without_its_lock_file_ends_too(self):
        """As after a failed backup, while it starts the suite."""
        self.lock.unlink()
        del self.server["containers"]["nextcloud-aio-borgbackup"]
        (self.dir / "data/suite-holder").write_text(f"{NIGHT}\n")
        with (self.dir / "suite-back.sh").open() as night:
            fcntl.flock(night, fcntl.LOCK_EX)
            code, out, _changes = self.command("s\n", self.ASKED)
        self.assertEqual(code, 0, out)
        self.assertIn(f"docker stop {MASTER}", self.server["calls"])

    def test_without_a_yes_the_night_goes_on(self):
        code, out, changes = self.command("\n", self.ASKED)
        self.assertEqual((code, changes), (1, []), out)
        self.assertIn("No se cambió nada.", out)
        self.assertTrue(self.lock.exists())
        self.assertNotIn(f"docker stop {MASTER}", self.server["calls"])

    def test_with_no_night_under_way_nothing_is_cut(self):
        self.lock.unlink()
        for others in ("running ", "exited "):  # a restore of the page's, or nothing
            with self.subTest(others):
                self.server["containers"]["nextcloud-aio-borgbackup"] = others
                code, out, changes = self.command("s\n", self.ASKED)
                self.assertEqual((code, changes), (1, []), out)
                self.assertIn("No hay una copia nocturna en curso.", out)
                self.assertNotIn(f"docker stop {MASTER}", self.server["calls"])

    def test_a_night_that_ends_while_the_question_waits_is_not_cut(self):
        """Nor the restore the page began after it, whose container the night's backup also uses."""
        asked = '\n  read -r REPLY || REPLY=""\n'
        code, out, changes = self.command(
            "s\n", self.ASKED, [(asked, f"\n  rm '{self.lock}'{asked}")]
        )
        self.assertEqual((code, changes), (1, []), out)
        self.assertIn("¿Cortarla ahora?", out)
        self.assertIn("No hay una copia nocturna en curso.", out)
        self.assertFalse(
            [c for c in self.server["calls"] if c.startswith("docker stop")]
        )
        self.assertEqual(
            self.server["containers"]["nextcloud-aio-borgbackup"], "running "
        )

    def test_a_mastercontainer_that_does_not_start_again_is_said(self):
        self.server["start_fails"] = True
        code, out, _changes = self.command("s\n", self.ASKED)
        self.assertEqual(code, 1, out)
        self.assertIn("No se pudo destrabar", out)


class Refusals(Case):
    def refused(self, said):
        code, out, changes = self.command("s\n")
        self.assertEqual((code, changes), (1, []), out)
        self.assertIn(said, out)
        self.assertIn("No se cambió nada.", out)

    def test_an_unfinished_wizard_points_to_the_installers_link(self):
        for state in ({"closed": False}, {}):
            self.state.write_text(json.dumps(state, indent=1))
            self.refused("releases/latest/download/install.sh | sudo bash")

    def test_a_night_under_way_is_refused(self):
        lock = self.dir / "data" / "daily_backup_running"
        lock.touch()
        self.refused("en curso")
        lock.unlink()  # as after a failed backup, while the night starts the suite
        self.server["containers"][NEXTCLOUD] = "exited "
        with (self.dir / "suite-back.sh").open() as night:
            fcntl.flock(night, fcntl.LOCK_EX)
            self.refused("en curso")

    HUNG = "Si la copia nocturna quedó atascada, ejecuta «sudo aps-conecta destrabar» en el servidor"

    def test_whoever_has_the_suite_is_named(self):
        self.server["containers"][NEXTCLOUD] = "exited "
        with (self.dir / "suite-back.sh").open() as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            for who, hung in (("la página de AIO", False), (NIGHT, True)):
                with self.subTest(who):
                    (self.dir / "data/suite-holder").write_text(f"{who}\n")
                    self.refused(f"Hay otra tarea en curso: {who}.")
                    self.assertEqual(self.HUNG in self.command("s\n")[1], hung)

    def test_the_night_s_lock_file_alone_names_it_and_says_what_frees_a_hung_one(self):
        (self.dir / "data" / "daily_backup_running").touch()
        self.refused(f"Hay otra tarea en curso: {NIGHT}. {self.HUNG}")

    def test_a_backup_restore_or_update_container_is_refused(self):
        for name in ("nextcloud-aio-borgbackup", "nextcloud-aio-watchtower"):
            self.server["containers"][name] = "running "
            self.refused("en curso")
            del self.server["containers"][name]

    def test_a_night_that_starts_while_the_question_waits_is_refused(self):
        self.server["containers"]["nextcloud-aio-nextcloud"] = "exited "
        self.server["starts_after_diagnosis"] = {"nextcloud-aio-borgbackup": "running "}
        self.refused("en curso")

    def test_a_night_the_mastercontainer_resumes_keeps_the_suite(self):
        (self.dir / "data" / "daily_backup_running").touch()
        for name in (MASTER, "nextcloud-aio-nextcloud"):
            self.server["containers"][name] = "exited "
        code, out, changes = self.command("s\n")
        self.assertEqual((code, changes), (1, [f"docker restart {MASTER}"]), out)
        self.assertIn("en curso", out)
        self.assertIn("La suite queda a cargo de esa tarea", out)
        self.assertNotIn("No se cambió nada", out)

    def test_a_missing_mastercontainer_points_to_the_installer(self):
        del self.server["containers"][MASTER]
        self.refused("El contenedor maestro no existe. Con internet")
        _code, out, _changes = self.command("s\n")
        self.assertIn("releases/latest/download/install.sh | sudo bash", out)

    def test_an_unreadable_configuration_is_said(self):
        self.server["php_fails"] = True
        self.refused("No se pudo leer la configuración de la suite.")

    def test_a_lock_left_with_the_mastercontainer_stopped_does_not_block(self):
        (self.dir / "data" / "daily_backup_running").touch()
        self.server["containers"][MASTER] = "exited "
        code, out, _changes = self.command("s\n")
        self.assertEqual(code, 0, out)

    def updating(self, seconds):
        """Nextcloud has updated itself for so many seconds, and Apache waits for it."""
        self.server["containers"]["nextcloud-aio-apache"] = "running unhealthy"
        self.server["updating"] = seconds

    def test_an_update_of_nextcloud_is_left_to_end_for_an_hour(self):
        self.updating(3599)
        self.refused("La suite se está actualizando")
        code, out, _changes = self.command("s\n")
        self.assertIn("Espera unos minutos y vuelve a ejecutar: sudo aps-conecta", out)
        self.assertNotIn("¿Reiniciar ahora?", out)
        self.updating(3600)
        code, out, _changes = self.command("s\n")
        self.assertEqual(code, 0, out)
        self.assertIn("La suite volvió a responder.", out)

    def test_an_update_that_begins_while_the_question_waits_is_left_to_end(self):
        self.updating(5)
        self.server["updates_after"] = 1  # the diagnosis asks once, and finds none
        code, out, changes = self.command("s\n")
        self.assertEqual((code, changes), (1, []), out)
        self.assertLess(
            out.index("¿Reiniciar ahora?"), out.index("La suite se está actualizando")
        )

    def test_an_app_that_updates_beside_a_healthy_suite_keeps_the_diagnosis(self):
        self.server["updating"] = 5
        code, out, changes = self.command()
        self.assertEqual((code, changes), (0, []), out)
        self.assertIn("La suite funciona.", out)

    def test_an_unknown_action_is_refused(self):
        code, out, changes = self.command(args=("borrar",))
        self.assertEqual((code, changes), (2, []), out)
        self.assertIn("aps-conecta", out)


class OneAtATime(Case):
    """The boot service and the command, over a suite whose Nextcloud lost the server's graphics card."""

    AGAIN = ("StopContainers.php", "StartContainers.php")

    def setUp(self):
        super().setUp()
        self.server["containers"]["nextcloud-aio-nextcloud"] = "exited "
        # Nextcloud keeps Docker's error until a start makes it again; the service's stop waits for $GO
        for name, body in (
            (
                "docker",
                f"""case "$1" in
ps) echo c ;;
container) echo sha256:running ;;
inspect) grep -qs '{CRON}StartContainers' {self.dir}/server.json {self.dir}/boot.steps || echo /dev/dri ;;
esac""",
            ),
            (
                "su-exec",
                f"""echo "${{3##*/}}" >> {self.dir}/boot.steps
until [ -e {self.dir}/go ]; do /bin/sleep 0.01; done""",
            ),
        ):
            path = self.dir / "boot" / name
            path.parent.mkdir(exist_ok=True)
            path.write_text(f"#!/bin/sh\n{body}\n")
            path.chmod(0o755)
        (self.dir / "made").touch()
        text = (MASTERCONTAINER / "lost-card.sh").read_text(encoding="utf-8")
        for own in ("made", "suite-back.sh"):
            text = text.replace(f"/{own}", f"{self.dir}/{own}")
        (self.dir / "lost-card.sh").write_text(text, encoding="utf-8")
        self.service = [
            "env",
            f"PATH={self.dir / 'boot'}:{os.environ['PATH']}",
            "bash",
            str(self.dir / "lost-card.sh"),
        ]
        (self.dir / "boot.steps").touch()

    def steps(self):
        return (self.dir / "boot.steps").read_text().split()

    def until(self, there):
        deadline = time.monotonic() + 30
        while not there():
            self.assertLess(time.monotonic(), deadline, "it did not happen")
            time.sleep(0.01)

    def boot(self):
        """The service, stopped half way: it is stopping the suite."""
        service = subprocess.Popen(
            self.service, stdout=subprocess.DEVNULL, start_new_session=True
        )
        self.addCleanup(service.wait)
        self.addCleanup((self.dir / "go").touch)
        self.until(self.steps)
        return service

    def test_the_command_leaves_the_suite_to_the_boot_service(self):
        service = self.boot()
        code, out, changes = self.command("s\n")
        self.assertEqual((code, changes), (1, []), out)
        self.assertIn("Hay otra tarea en curso: el arranque del servidor.", out)
        self.assertIn("vuelve a ejecutar: sudo aps-conecta", out)
        (self.dir / "go").touch()
        self.assertEqual(service.wait(30), 0)
        self.assertEqual(self.steps(), [*self.AGAIN])
        code, out, changes = self.command("s\n")
        self.assertEqual(
            (code, changes), (0, [f"{CRON}{name}" for name in self.AGAIN]), out
        )

    def test_a_start_that_begins_after_the_answer_keeps_the_suite(self):
        self.server["others_start"] = True
        code, out, changes = self.command("s\n")
        self.assertEqual((code, changes), (1, []), out)
        self.assertIn("La suite queda a cargo de esa tarea", out)
        self.assertNotIn("No se cambió nada", out)

    def test_the_boot_service_waits_for_the_command_and_leaves_a_suite_that_came_back(
        self,
    ):
        (self.dir / "go").touch()
        done = self.dir / "done"
        self.server["boots"] = ["sh", "-c", f'"$@"; touch {done}', "sh", *self.service]
        code, out, changes = self.command("s\n")
        self.assertEqual(
            (code, changes), (0, [f"{CRON}{name}" for name in self.AGAIN]), out
        )
        self.until(done.exists)
        log = self.dir / "boot.log"
        self.assertIn("Waiting for the suite's other start", log.read_text())
        self.assertEqual(self.steps(), [])

    def test_the_boot_service_leaves_a_suite_the_command_is_taking_back(self):
        (self.dir / "go").touch()
        going = self.dir / "release-before" / "going-back"
        going.parent.mkdir()
        for release, steps in (("running", []), ("other", [*self.AGAIN])):
            going.write_text(f"step=restoring\nfrom=sha256:{release}\n")
            subprocess.run(self.service, check=True)
            self.assertEqual(self.steps(), steps)

    def test_a_start_that_was_killed_half_way_holds_nobody(self):
        os.killpg(self.boot().pid, signal.SIGKILL)
        code, out, changes = self.command("s\n")
        self.assertEqual(
            (code, changes), (0, [f"{CRON}{name}" for name in self.AGAIN]), out
        )
        (self.dir / "server.json").unlink()
        (self.dir / "boot.steps").write_text("")
        (self.dir / "go").touch()
        subprocess.run(self.service, check=True, capture_output=True, timeout=30)
        self.assertEqual(self.steps(), [*self.AGAIN])


class GoBack(Case):
    """After an update that left the suite down: v1.2.3 took the place of v1.2.2, whose images and backup are here."""

    BACKUP = "20261225_040012-nextcloud-aio"
    CENTRE = "CESFAM Dr. Ñuñoa O'Higgins"
    ENTERS = f"{CENTRE}\n"
    OFFER = "Para volver, escribe el nombre del establecimiento"

    def setUp(self):
        super().setUp()
        self.folder = self.dir / "release-before"
        self.folder.mkdir()
        self.record = (
            f"release=v1.2.2\nbackup={self.BACKUP}\nupdating=yes\n"
            f"image=nextcloud-aio-apache ours/apache@sha256:a sha256:apache\n"
            f"image={MASTER} ours/mastercontainer:stable sha256:before\n"
        )
        (self.folder / "record").write_text(self.record)
        self.configuration = self.dir / "data" / "configuration.json"
        self.configuration.write_text("the server's own")
        self.state.write_text(
            json.dumps({"closed": True, "centre": {"name": self.CENTRE}}, indent=1)
        )
        self.server.update(
            breaks="sha256:running",
            data="after",
            copies={self.BACKUP: "before"},
            tags={"ours/mastercontainer:stable": "sha256:running"},
            free_during=[],
        )
        self.server["containers"]["nextcloud-aio-nextcloud"] = "exited "
        self.server["free"][f"{self.dir}/host/mnt/copias/borg"] = 100

    def noted(self, name):
        file = self.folder / name
        return file.read_text() if file.exists() else None

    def safety(self):
        return [name for name in self.server["copies"] if name != self.BACKUP]

    def assert_untouched(self):
        self.assertEqual(self.server["data"], "after")
        self.assertEqual(self.server["master_image"], "sha256:running")
        self.assertEqual(self.noted("record"), self.record)
        for name in ("going-back", "failed", "history", "configuration.json"):
            self.assertIsNone(self.noted(name))

    def assert_went_back(self, code, out):
        self.assertEqual(code, 0, out)
        self.assertIn("La suite volvió a responder.", out)
        self.assertIn("El servidor volvió a la versión v1.2.2", out)
        self.assertEqual(self.server["data"], "before")
        self.assertEqual(self.server["master_image"], "sha256:before")
        self.assertEqual(
            self.server["tags"], {"ours/mastercontainer:stable": "sha256:before"}
        )
        self.assertEqual(
            self.server["containers"],
            dict.fromkeys([MASTER, *SUITE], "running healthy"),
        )
        self.assertEqual(self.noted("failed"), "sha256:served\n")
        self.assertEqual(
            self.noted("record"), self.record.replace("updating=yes\n", "")
        )
        self.assertEqual(self.configuration.read_text(), "the server's own")
        self.assertIsNone(self.noted("going-back"))
        self.assertIsNone(self.noted("configuration.json"))
        self.assertEqual(self.server["free_during"], [])

    def test_the_centres_name_brings_back_last_nights_data_and_the_release_before(self):
        code, out, _changes = self.command(self.ENTERS)
        self.assert_went_back(code, out)
        for said in (
            "La actualización a la versión v1.2.3 falló",
            "con la copia de seguridad del 25-12-2026 a las 01:00",
            "Se perderá todo lo que se guardó en la suite después del 25-12-2026 a las 01:00.",
            "La versión v1.2.3 no se instalará de nuevo",
            "El personal ya puede entrar.",
        ):
            self.assertIn(said, out)
        (safety,) = self.safety()
        self.assertRegex(safety, r"^\d{8}_\d{6}-before-going-back$")
        self.assertEqual(self.server["copies"][safety], "after")
        code, out, changes = self.command()
        self.assertEqual((code, changes), (0, []), out)
        self.assertRegex(
            out,
            r"El \d\d-\d\d-\d{4} a las \d\d:\d\d este servidor volvió de la versión v1.2.3 a la versión v1.2.2, "
            r"con la copia del 25-12-2026 a las 01:00\.\n"
            rf"- Copia hecha antes de volver, el \d\d-\d\d-\d{{4}} a las \d\d:\d\d: {safety}\n",
        )
        self.assertIn("Última copia de seguridad: 2026-12-24 04:00:00 UTC.", out)

    def test_a_restored_server_whose_review_waits_is_not_said_to_be_open(self):
        self.server["review"] = True
        code, out, _changes = self.command(self.ENTERS)
        self.assert_went_back(code, out)
        self.assertNotIn("El personal ya puede entrar.", out)

    def test_the_name_may_lack_what_a_consoles_keyboard_lacks(self):
        code, out, _changes = self.command("  cesfam dr. nunoa  OHIGGINS \n")
        self.assert_went_back(code, out)

    def test_a_server_without_a_centre_is_named_by_its_address(self):
        self.state.write_text(json.dumps({"closed": True}, indent=1))
        code, out, _changes = self.command("cesfam.example\n")
        self.assertIn(f"{self.OFFER} (cesfam.example)", out)
        self.assert_went_back(code, out)

    def test_without_a_time_zone_the_hour_is_the_one_of_santiago(self):
        self.server["facts"] = [
            [key, "" if key == "timezone" else value]
            for key, value in self.server["facts"]
        ]
        _code, out, _changes = self.command("\nn\n")
        self.assertIn("con la copia de seguridad del 25-12-2026 a las 01:00", out)

    def test_a_wrong_name_changes_nothing(self):
        for name in ("CESFAM", "s", self.BACKUP):
            code, out, changes = self.command(f"{name}\n")
            self.assertEqual(code, 1, out)
            self.assertIn("El nombre no coincide.\nNo se cambió nada.", out)
            self.assert_untouched()
            self.assertFalse([c for c in changes if "aps-conecta-copy" not in c])

    def test_without_a_name_the_restart_is_offered(self):
        code, out, _changes = self.command("\nn\n")
        self.assertEqual(code, 1, out)
        self.assertLess(out.index(self.OFFER), out.index("¿Reiniciar ahora?"))
        self.assertIn("No se cambió nada.", out)
        self.assert_untouched()

    def assert_not_offered(self, *said):
        code, out, _changes = self.command(self.ENTERS)
        self.assertEqual(code, 1, out)
        self.assertNotIn(self.OFFER, out)
        self.assertIn("¿Reiniciar ahora?", out)
        for each in said:
            self.assertIn(each, out)
        self.assertEqual("falló" in out, bool(said), out)
        self.assertEqual(self.server["data"], "after")

    def test_without_a_failed_update_it_is_not_offered(self):
        ended = self.record.replace("updating=yes\n", "")
        for record in (ended, "", self.record.replace(":before", ":running")):
            (self.folder / "record").write_text(record)
            self.assert_not_offered()

    def test_a_suite_that_answers_is_not_taken_back(self):
        del self.server["breaks"]
        self.server["containers"]["nextcloud-aio-nextcloud"] = "running healthy"
        self.server["containers"]["nextcloud-aio-whiteboard"] = "exited "
        code, out, _changes = self.command(self.ENTERS)
        self.assertEqual(code, 0, out)
        self.assertNotIn(self.OFFER, out)

    def test_the_update_it_would_go_back_from_is_left_to_end_first(self):
        self.server["containers"][NEXTCLOUD] = "running starting"
        self.server["updating"] = 5
        for asked, offered in ((0, False), (1, True)):  # by then, or after the answer
            self.server.update(asked=0, updates_after=asked)
            code, out, _changes = self.command(self.ENTERS)
            self.assertEqual(code, 1, out)
            self.assertIn("La suite se está actualizando", out)
            self.assertEqual(self.OFFER in out, offered, out)
            self.assert_untouched()
        self.server["updating"] = 3600
        self.assert_went_back(*self.command(self.ENTERS)[:2])

    def test_a_cut_return_is_not_finished_over_an_update(self):
        self.server["cut"] = "StopContainers.php"
        self.command(self.ENTERS)
        self.server["containers"][NEXTCLOUD] = "running starting"
        self.server["updating"] = 5
        code, out, changes = self.command("s\n")
        self.assertEqual((code, changes), (1, []), out)
        self.assertIn("La suite se está actualizando", out)
        self.assertIn("step=copying\n", self.noted("going-back"))
        del self.server["updating"]
        self.assert_went_back(*self.command("s\n")[:2])

    def test_what_is_missing_to_go_back_is_said_and_it_is_not_offered(self):
        free = self.server["free"]
        copies = f"{self.dir}/host/mnt/copias/borg"
        for missing, said in (
            ({"image_gone": "sha256:apache"}, "Falta una parte de la versión v1.2.2"),
            ({"copies": {}}, "No se pudo abrir la copia de seguridad"),
            ({"free": {**free, copies: 4}}, "- Queda menos de 5 GB en el disco"),
            ({"no_digest": True}, "No se pudo reconocer la versión que falló"),
        ):
            with self.subTest(missing):
                kept = json.loads(json.dumps(self.server))
                self.server.update(missing)
                self.assert_not_offered("No se puede volver a la versión v1.2.2", said)
                self.server = kept
        self.server["free"] = {**free, copies: 5}
        self.assert_went_back(*self.command(self.ENTERS)[:2])

    def test_a_copy_on_another_computer_asks_for_no_room_here(self):
        self.server["remote"] = True
        self.server["free"][f"{self.dir}/host"] = 4
        self.server["free"][f"{self.dir}/host/mnt/copias/borg"] = 4
        self.assert_went_back(*self.command(self.ENTERS)[:2])

    def test_without_the_safety_copy_it_asks_again(self):
        self.server["no_safety"] = True
        code, out, changes = self.command(f"{self.ENTERS}n\n")
        self.assertEqual(code, 1, out)
        self.assertIn("No se pudo guardar una copia de cómo está ahora.", out)
        self.assertIn("No se restauró nada", out)
        self.assertEqual(changes[-1], f"{CRON}StartContainers.php")
        self.assert_untouched()
        self.server["containers"]["nextcloud-aio-nextcloud"] = "exited "
        self.assert_went_back(*self.command(f"{self.ENTERS}s\n")[:2])
        _code, out, _changes = self.command()
        self.assertIn("volvió de la versión v1.2.3", out)
        self.assertNotIn("Copia hecha antes de volver", out)

    def test_of_what_aio_leaves_running_the_front_stops_when_the_failed_release_changed_it(
        self,
    ):
        """AIO's stop leaves both up for the visitors, and without internet it takes any image of Caddy for the right one.
        AIO's start puts the Entrance of the release before in the place of the one that runs, which never stops."""
        caddy, entrance = "nextcloud-aio-caddy", "nextcloud-aio-entrance"
        for image, state in (("running", "running healthy"), ("before", "exited ")):
            with self.subTest(image):
                self.setUp()
                front = dict.fromkeys([caddy, entrance], "running healthy")
                self.server["containers"].update(front)
                self.record += f"image={caddy} ours/caddy@sha256:c sha256:{image}\n"
                self.record += (
                    f"image={entrance} ours/entrance@sha256:e sha256:before\n"
                )
                (self.folder / "record").write_text(self.record)
                code, out, _changes = self.command(self.ENTERS)
                self.assertNotIn("No se pudo detener la suite.", out)
                self.assertEqual(self.server["containers"].pop(caddy), state)
                left = self.server["containers"].pop(entrance)
                self.assertEqual(left, "running healthy")
                calls = self.server["calls"]
                stopped = [
                    n for n, c in enumerate(calls) if c == f"docker stop {caddy}"
                ]
                started = [n for n, c in enumerate(calls) if "StartContainers.php" in c]
                self.assertEqual(len(stopped), state == "exited ")
                self.assertTrue(all(n < started[-1] for n in stopped))
                self.assert_went_back(code, out)

    def test_a_suite_that_cannot_be_stopped_is_left_with_its_data(self):
        self.server["containers"]["nextcloud-aio-database"] = "running healthy"
        code, out, _changes = self.command(self.ENTERS)
        self.assertEqual(code, 1, out)
        self.assertIn("No se pudo detener la suite.", out)
        self.assert_untouched()

    def test_a_night_that_begins_after_the_answer_keeps_the_suite(self):
        with (self.dir / "suite-back.sh").open() as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            code, out, _changes = self.command(self.ENTERS)
        self.assertEqual(code, 1, out)
        self.assertIn("en curso", out)
        self.assert_untouched()

    def taken(self):
        """Whether the failed release's mastercontainer keeps everybody else from the suite."""
        script = f"source {self.dir}/suite-back.sh; take_suite now"
        code, _out, _changes = self.run_script("-c", args=(script,))
        return code != 0

    # Each step, cut just before the call that names it, but the restore, which is cut half way.
    CUTS = (
        ("StopContainers.php", "copying"),
        ("borg create", "copying"),
        ("BORG_MODE=restore", "restoring"),
        ("docker tag", "returning"),
        ("--unix-socket", "returning"),
        (f"rm --force {MASTER}", "returning"),
        ("docker rename", "returning"),
        (f"docker start {MASTER}", "returning"),
        ("StartContainers.php", "returning"),
    )

    def test_a_power_cut_at_any_step_leaves_what_the_command_finishes(self):
        kept = json.loads(json.dumps(self.server))
        for cut, step in self.CUTS:
            with self.subTest(cut):
                self.server = json.loads(json.dumps(kept))
                for file in self.folder.iterdir():
                    file.unlink()
                (self.folder / "record").write_text(self.record)
                self.configuration.write_text("the server's own")
                self.server["cut"] = cut
                code, out, _changes = self.command(self.ENTERS)
                self.assertEqual(code, -signal.SIGKILL, out)
                self.assertIn(f"step={step}\n", self.noted("going-back"))
                if MASTER in self.server["containers"]:
                    failed = self.server["master_image"] == "sha256:running"
                    self.assertEqual(self.taken(), failed)
                code, out, _changes = self.command("s\n")
                self.assertIn("no alcanzó a terminar", out)
                self.assert_went_back(code, out)
                self.assertEqual(self.noted("history").count("\n"), 1)
                self.assertEqual(self.server["copies"][self.safety()[-1]], "after")

    def test_a_cut_before_anything_was_replaced_can_be_undone(self):
        self.server["cut"] = "borg create"
        self.command(self.ENTERS)
        code, out, changes = self.command("n\n")
        self.assertEqual(code, 1, out)
        self.assertIn("No se restauró nada", out)
        self.assertEqual(changes[-1], f"{CRON}StartContainers.php")
        self.assert_untouched()
        self.assertFalse(self.taken())

    def test_a_restore_that_was_cut_can_only_be_finished(self):
        self.server["cut"] = "BORG_MODE=restore"
        self.command(self.ENTERS)
        for answer, args in (("n\n", ()), ("", ()), ("", ("disco",))):
            code, out, changes = self.command(answer, args)
            self.assertEqual(code, 1, out)
            self.assertFalse([c for c in changes if c.startswith(CRON)])
            self.assertTrue(self.taken())

    def test_a_restore_that_fails_says_so_and_nobody_starts_the_suite(self):
        self.server["restore_fails"] = True
        code, out, _changes = self.command(self.ENTERS)
        self.assertEqual(code, 1, out)
        self.assertIn("No se pudo terminar.", out)
        self.assertNotIn("No se cambió nada", out)
        self.assertTrue(self.taken())
        del self.server["restore_fails"]
        self.assert_went_back(*self.command("s\n")[:2])


class ReturningMaster(unittest.TestCase):
    """The mastercontainer's replacement on Docker itself, for what Docker makes of the container it is described."""

    RUN = f"aps-go-back-test-{os.getpid()}"

    def docker(self, *args, stdin=None):
        ran = subprocess.run(
            ["docker", *args], input=stdin, capture_output=True, text=True, check=False
        )
        self.assertEqual(ran.returncode, 0, ran.stderr)
        return ran.stdout.strip()

    def replace(self, before, failed):
        script = f"""source "$1"; MASTER={self.RUN} RETURNING={self.RUN}-returning from={failed}
            recorded() {{ echo "$MASTER {self.RUN}:stable {before}"; }}
            state_of() {{ docker container inspect "$1" > /dev/null 2>&1 || echo missing; }}
            wait_for_master() {{ :; }}
            replace_master"""
        ran = subprocess.run(
            ["bash", "-euo", "pipefail", "-c", script, "bash", COMMAND / "go-back.sh"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(ran.returncode, 0, ran.stderr)

    def facts(self):
        """What must stay, and the image and the environment, which become the release before's."""
        (container,) = json.loads(self.docker("inspect", self.RUN))
        config, networks = container["Config"], container["NetworkSettings"]["Networks"]
        mounts = [(m["Type"], m["Destination"], m["RW"]) for m in container["Mounts"]]
        kept = (
            config["Image"],
            container["HostConfig"],
            sorted(mounts),
            sorted(networks),
            container["State"]["Status"],
        )
        return kept, container["Image"], sorted(config["Env"])

    def test_the_release_before_takes_its_place_with_everything_it_had(self):
        base = re.search(
            r"^FROM (caddy:\S+) AS caddy$",
            (MASTERCONTAINER / "Dockerfile").read_text(),
            re.MULTILINE,
        )[1]
        name = self.RUN
        for what in (["volume", "rm"], ["network", "rm"], ["image", "rm", "-f"]):
            tags = [f"{name}:kept", f"{name}:stable"]
            things = tags if what[0] == "image" else [name]
            self.addCleanup(
                subprocess.run, ["docker", *what, *things], capture_output=True
            )
        for container in (name, f"{name}-returning"):
            self.addCleanup(
                subprocess.run, ["docker", "rm", "-f", container], capture_output=True
            )
        before, failed = (
            self.docker(
                *("build", "--quiet", "--tag", f"{name}:{tag}", "-"),
                stdin=f"FROM {base}\nENV RELEASE={release}\nCMD sleep 600\n",
            )
            for tag, release in (("kept", "before"), ("stable", "failed"))
        )
        self.docker("network", "create", name)
        self.docker(
            *("run", "--detach", "--name", name, "--memory", "64m", "--init"),
            *("--restart", "always", "--env", "OWN=1", "--publish", "127.0.0.1::8080"),
            *("--volume", f"{name}:/config", "--volume", "/etc/hostname:/host:ro"),
            f"{name}:stable",
        )
        self.docker("network", "connect", name, name)
        kept, image, env = self.facts()
        self.assertEqual(image, failed)
        for _again in range(2):  # the second finds it done
            self.replace(before, failed)
            self.assertEqual(
                self.facts(),
                (
                    kept,
                    before,
                    [e.replace("RELEASE=failed", "RELEASE=before") for e in env],
                ),
            )
        self.assertNotIn(
            "returning", self.docker("ps", "--all", "--filter", f"name={name}")
        )


class Disks(Case):
    """A server with a system disk (sda), the files' (sdb), the current backup's (sdc), and whatever disk each test
    connects as sdd."""

    def setUp(self):
        super().setUp()
        for tool in DISK_TOOLS:
            (self.dir / "bin" / tool).write_text(
                FAKE_DISKS.format(python=sys.executable, write_server=WRITE_SERVER)
            )
            (self.dir / "bin" / tool).chmod(0o755)
        folders = {
            "command": str(COMMAND),
            "provisionador": str(PROVISIONADOR),
            "folder": str(self.dir),
        }
        (self.dir / "driver.py").write_text(DRIVER.format(**folders))
        (self.dir / "services.json").write_text('{"suffix": "example"}')
        self.fstab = self.dir / "fstab"
        self.fstab.write_text("UUID=system / ext4 defaults 0 1")
        for name in ("dev", "files", "copies", "mounts"):
            (self.dir / name).mkdir()
        self.copies = f"{self.dir}/copies/aps-conecta/copias"
        self.server["facts"][1][1] = f"{self.dir}/files/aps-conecta/archivos"
        self.server |= {
            "aio": {"borg_backup_host_location": self.copies},
            "system": f"{self.dir}/dev/sda1",
            "fstab": [],
            "mounts": ["ext4", "vfat"],
            "disks": [
                self.device(
                    "sda", children=[self.device("sda1", fstype="ext4", mountpoint="/")]
                ),
                self.device("sdb", fstype="ext4", mountpoint=f"{self.dir}/files"),
                self.device("sdc", fstype="ext4", mountpoint=f"{self.dir}/copies"),
            ],
        }

    def device(self, name, content=b"", **fields):
        path = self.dir / "dev" / name
        path.write_bytes(content or bytes(4096))
        return {
            "name": name,
            "path": str(path),
            "type": "part" if name[-1].isdigit() else "disk",
            "size": 2 * 10**12,
            "ro": False,
            "tran": "usb",
            "model": "WD Elements",
            "serial": f"serial-{name}",
            "wwn": None,
            "fstype": None,
            "label": None,
            "uuid": f"uuid-{name}" if fields.get("fstype") else None,
            "ptuuid": None,
            "partuuid": None,
            "mountpoint": None,
        } | fields

    def connect(self, **fields):
        self.server["disks"].append(self.device("sdd", **fields))

    def destination(self):
        return self.server["aio"]["borg_backup_host_location"]


class Disk(Disks):
    """«disco» against that server."""

    ERASED = ("wipefs", "mkfs.ext4")

    def windows_disk(self):
        part = self.device(
            "sdd1",
            b"NTFS",
            fstype="ntfs",
            label="RESPALDO",
            files=["informe.docx", "Fotos/uno.jpg"],
        )
        self.connect(children=[part])

    def disco(self, *answers):
        """The exit code, what was said, and the commands that change a disk or the server's mounts."""
        code, out, _ = self.command("".join(f"{one}\n" for one in answers), ("disco",))
        changes = [
            c
            for c in self.server["calls"]
            if c.startswith((*self.ERASED, "chattr", f"mount {self.dir}"))
        ]
        return code, out, changes

    def left_alone(self, result, said, listed=True):
        code, out, changes = result
        self.assertEqual((code, changes), (1, []), out)
        self.assertIn(said, out)
        self.assertIn("No se cambió nada.", out)
        self.assertEqual("  sdd: " in out.split("Escribe el nombre")[0], listed, out)
        self.assertEqual(self.destination(), self.copies)

    def test_a_blank_disk_is_erased_after_its_name_and_takes_the_backups(self):
        self.connect()
        code, out, changes = self.disco("sdd", "sdd", "s")
        folder = f"{self.dir}/mounts/new-uuid/aps-conecta/copias"
        device, point = f"{self.dir}/dev/sdd", f"{self.dir}/mounts/new-uuid"
        self.assertEqual(code, 0, out)
        self.assertEqual(
            changes,
            [
                f"wipefs --all {device}",
                f"mkfs.ext4 -q {device}",
                f"chattr +i {point}",
                f"mount {point}",
            ],
        )
        self.assertEqual(self.destination(), folder)
        self.assertIn("sdd: WD Elements, 2,0 TB (USB)", out)
        self.assertIn("Sin formato y sin archivos a la vista.", out)
        self.assertIn(f"se guardan en {folder}.", out)
        self.assertIn(f"Las copias anteriores siguen en {self.copies}.", out)
        entries = self.fstab.read_text().splitlines()
        self.assertEqual(entries[0], "UUID=system / ext4 defaults 0 1")
        self.assertTrue(
            entries[1].startswith(f"UUID=new-uuid {point} ext4 defaults,nofail")
        )

    def test_a_windows_disk_shows_its_files_before_it_is_erased(self):
        self.windows_disk()
        code, out, changes = self.disco("/dev/sdd", "sdd", "s")
        self.assertEqual(code, 0, out)
        shown, _, _ = out.partition("escribe su nombre (sdd)")
        for said in ("sdd1: 2,0 TB, ntfs «RESPALDO»", "informe.docx", "Fotos/"):
            self.assertIn(said, shown)
        self.assertEqual(
            changes[0], f"wipefs --all {self.dir}/dev/sdd1 {self.dir}/dev/sdd"
        )

    def test_a_compatible_disk_is_used_with_nothing_erased(self):
        self.connect(fstype="ext4", files=["tesis.odt"])
        code, out, changes = self.disco("sdd", "s")
        self.assertEqual(code, 0, out)
        self.assertIn("tesis.odt", out)
        self.assertFalse([c for c in changes if c.startswith(self.ERASED)], changes)
        self.assertEqual(
            self.destination(), f"{self.dir}/mounts/uuid-sdd/aps-conecta/copias"
        )

    def test_copies_already_on_the_disk_stay_and_the_new_ones_go_beside_them(self):
        self.connect(fstype="ext4", files=["aps-conecta/copias/borg/config"])
        code, out, _ = self.disco("sdd", "s")
        self.assertEqual(code, 0, out)
        self.assertTrue(self.destination().endswith("/uuid-sdd/aps-conecta/copias-2"))

    def test_the_system_files_and_backup_disks_and_any_in_use_are_never_offered(self):
        part = {"children": [self.device("sdd1", fstype="ext4", mountpoint="/srv")]}
        self.connect(**part)
        for name, why in (
            ("sda", "Es el disco del sistema."),
            ("sdb", "Guarda los archivos del personal."),
            ("sdc", "Guarda las copias de seguridad actuales."),
            ("sdd", "El servidor lo está usando"),
            ("sdd1", "No hay un disco con ese nombre"),
        ):
            self.server["disks"].append(self.device("sde"))
            code, out, changes = self.disco(name)
            self.assertEqual((code, changes), (1, []), out)
            self.assertIn(why, out)
            listed = out.split("Escribe el nombre")[0]
            self.assertIn("  sde: ", listed)
            for never in ("sda", "sdb", "sdc", "sdd"):
                self.assertNotIn(f"  {never}: ", listed)
            self.server["disks"].pop()

    def test_a_disk_that_is_not_free_or_not_read_whole_is_refused(self):
        self.server["disks"].append(self.device("sde"))
        lvm = self.device("sdd1", fstype="LVM2_member")
        for fields, why in (
            ({"mountpoint": "[SWAP]", "fstype": "swap"}, "lo está usando"),
            (
                {"children": [lvm | {"children": [self.device("vg", type="lvm")]}]},
                "lo está usando",
            ),
            ({"children": [lvm]}, "un conjunto de discos"),
            ({"fstype": "linux_raid_member"}, "un conjunto de discos"),
            ({"fstype": "crypto_LUKS"}, "un volumen cifrado"),
            ({"blkid": 8}, "No se pudo leer entero"),
            ({"path": f"{self.dir}/dev/gone"}, "No se pudo leer entero"),
            ({"ro": True}, "protegido contra escritura"),
            ({"size": 5 * 10**9 - 1}, "Es demasiado pequeño: se necesitan 5 GB"),
            ({"fstype": "xfs"}, "No se pudo leer entero"),
            ({"fstype": "ext4", "uuid": "uuid-sdb"}, "una copia exacta"),
        ):
            with self.subTest(**fields):
                self.connect(**fields)
                self.left_alone(self.disco("sdd"), why, listed=False)
                self.server["disks"].pop()

    def test_a_disk_with_just_the_room_a_backup_needs_is_used(self):
        self.connect(fstype="ext4", size=5 * 10**9)
        self.server["space"] = {"free": 5 * 10**9}
        code, out, _ = self.disco("sdd", "s")
        self.assertEqual(code, 0, out)

    def test_a_compatible_disk_without_room_is_refused_and_not_erased(self):
        self.connect(fstype="ext4", files=["tesis.odt"])
        self.server["space"] = {"free": 5 * 10**9 - 1}
        self.server["disks"].append(self.device("sde"))
        self.left_alone(self.disco("sdd"), "necesita 5 GB libres", listed=False)

    def test_the_disks_keep_their_roles_when_their_names_change(self):
        system = self.device("sdc1", fstype="ext4", mountpoint="/")
        self.server["system"] = system["path"]
        self.server["disks"] = [
            self.device("sda", fstype="ext4", mountpoint=f"{self.dir}/files"),
            self.device("sdb", fstype="ext4", mountpoint=f"{self.dir}/copies"),
            self.device("sdc", children=[system]),
        ]
        self.connect()
        for name, why in (
            ("sda", "Guarda los archivos del personal."),
            ("sdb", "Guarda las copias de seguridad actuales."),
            ("sdc", "Es el disco del sistema."),
        ):
            self.left_alone(self.disco(name), why)

    def test_a_disk_the_kernel_holds_is_refused_though_nothing_shows_it_mounted(self):
        self.connect()
        self.server["held"] = [f"{self.dir}/dev/sdd"]
        self.server["disks"].append(self.device("sde"))
        self.left_alone(self.disco("sdd"), "lo está usando", listed=False)

    def test_a_disk_the_server_mounts_at_boot_is_refused_while_it_is_not_mounted(self):
        self.connect(fstype="ext4")
        self.server["fstab"] = [
            {"source": f"{self.dir}/dev/sdd", "target": "/x", "options": ""}
        ]
        self.server["disks"].append(self.device("sde"))
        self.left_alone(self.disco("sdd"), "lo monta en cada inicio", listed=False)

    def test_without_a_free_disk_it_says_so(self):
        self.left_alone(self.disco(), "No hay un disco libre", listed=False)

    def test_a_wrong_name_erases_nothing(self):
        self.windows_disk()
        for typed in ("sdc", "s"):
            self.left_alone(self.disco("sdd", typed), "El nombre no coincide.")
        self.left_alone(self.disco("sdd"), "El nombre no coincide.")
        self.left_alone(self.disco(""), "No se eligió un disco.")

    def change_before(self, command, change):
        """The server's disks change just before disk.py runs the command."""
        self.driver = getattr(self, "driver", (self.dir / "driver.py").read_text())
        (self.dir / "driver.py").write_text(
            f"""import json, os, sys
{WRITE_SERVER}
server = json.load(open(os.environ["SERVER"]))
if sys.argv[1] == {command!r}:
    disk = server["disks"][-1]
    {change}
    write_server(os.environ["SERVER"], server)
{self.driver}"""
        )

    def test_a_disk_that_changed_after_it_was_erased_does_not_take_the_backups(self):
        for changed, said in (
            ("disk['uuid'] = 'another'", "El disco cambió"),
            ("server['disks'].pop()", "No hay un disco"),
        ):
            with self.subTest(changed):
                self.connect()
                self.change_before("use", changed)
                code, out, changes = self.disco("sdd", "sdd", "s")
                self.assertEqual(code, 1, out)
                self.assertTrue(all(c.startswith(self.ERASED) for c in changes))
                self.assertIn(said, out)
                self.assertIn("Las copias siguen donde estaban.", out)
                self.assertNotIn("No se cambió nada", out)
                self.assertEqual(self.destination(), self.copies)
                self.server["disks"] = self.server["disks"][:3]

    def test_a_disk_that_changed_after_it_was_shown_is_refused(self):
        for changed in (
            "disk['serial'] = 'another'",
            "disk['children'][0]['files'].append('nuevo.docx')",
            "disk['children'][0]['uuid'] = 'another'",
            "open(disk['path'], 'wb').write(b'x' * 4096)",
            "disk['children'][0]['mountpoint'] = '/mnt'",
            "server['disks'].pop()",
        ):
            with self.subTest(changed):
                self.windows_disk()
                self.change_before("erase", changed)
                said = {"d": "El disco cambió", "o": "El disco cambió"}.get(
                    changed[0], "No hay un disco"
                )
                if "mountpoint" in changed:
                    said = "lo está usando"
                self.left_alone(self.disco("sdd", "sdd"), said)
                self.server["disks"] = self.server["disks"][:3]

    def test_a_night_that_starts_meanwhile_erases_and_moves_nothing(self):
        night = {"nextcloud-aio-borgbackup": "running "}
        self.windows_disk()
        self.server["starts_with"] = {"show": night}
        self.left_alone(self.disco("sdd", "sdd"), "en curso")
        del self.server["containers"]["nextcloud-aio-borgbackup"]
        self.server["starts_with"] = {"erase": night}
        code, out, changes = self.disco("sdd", "sdd", "s")
        self.assertEqual((code, len(changes)), (1, 2), out)
        self.assertIn("en curso", out)
        self.assertNotIn("No se cambió nada", out)
        self.assertEqual(self.destination(), self.copies)

    def test_an_erase_that_fails_half_way_says_the_disk_is_lost(self):
        for failure in ("wipefs_fails", "mkfs_fails"):
            self.windows_disk()
            self.server[failure] = True
            code, out, _ = self.disco("sdd", "sdd", "s")
            self.assertEqual(code, 1, out)
            self.assertIn("quedó a medio borrar", out)
            self.assertNotIn("No se cambió nada", out)
            self.assertEqual(self.destination(), self.copies)
            self.server["disks"].pop()

    def test_a_disk_that_fails_its_test_is_let_go_and_the_backups_stay(self):
        before = self.fstab.read_text()
        for failure, fields in (
            ("mount_fails", {}),
            ("not_writable", {"files": ["aps-conecta"]}),
            ("aio_refuses", {}),
        ):
            with self.subTest(failure):
                self.connect(fstype="ext4", **fields)
                self.server[failure] = True
                code, out, _ = self.disco("sdd", "s")
                self.assertEqual(code, 1, out)
                self.assertIn("Las copias siguen donde estaban.", out)
                self.assertEqual(self.destination(), self.copies)
                self.assertEqual(self.fstab.read_text().rstrip(), before)
                self.assertEqual(os.listdir(self.dir / "mounts"), [])
                self.assertIsNone(self.server["disks"].pop()["mountpoint"])
                self.server[failure] = False

    def test_a_disk_that_cannot_be_let_go_is_said_to_stay_mounted(self):
        self.connect(fstype="ext4")
        self.server |= {"aio_refuses": True, "stuck_mount": True}
        code, out, _ = self.disco("sdd", "s")
        self.assertEqual(code, 1, out)
        self.assertIn("Las copias siguen donde estaban.", out)
        self.assertIn("sigue montado en", out)
        self.assertEqual(self.destination(), self.copies)

    def test_settings_that_cannot_be_read_stop_it(self):
        self.connect()
        self.server["aio_silent"] = True
        self.left_alone(self.disco("sdd"), "o los ajustes de la suite.", listed=False)

    def test_a_mastercontainer_that_dies_on_the_change_leaves_the_disk_mounted(self):
        self.connect(fstype="ext4")
        self.server["aio_dies"] = True
        code, out, _ = self.disco("sdd", "s")
        self.assertEqual(code, 1, out)
        self.assertIn("no se sabe si aceptó", out)
        self.assertIn("uuid-sdd", self.fstab.read_text())

    def test_without_a_yes_the_backups_stay_and_the_disk_is_not_mounted(self):
        self.connect(fstype="ext4")
        code, out, changes = self.disco("sdd", "n")
        self.assertEqual((code, changes, self.destination()), (1, [], self.copies), out)

    def test_what_cannot_be_read_is_said_before_the_disk_is_erased(self):
        data = b"x" * 4096
        many = [f"foto-{n:02}.jpg" for n in range(16)]
        for fields, said in (
            ({"content": data}, "No se reconoce lo que contiene: puede tener datos."),
            ({"fstype": "hfsplus"}, "No se pudieron leer sus archivos: puede tener"),
            ({"fstype": "exfat"}, "No se pudieron leer sus archivos: puede tener"),
            ({"fstype": "ntfs"}, "No se pudieron leer sus archivos: puede tener"),
            ({"fstype": "vfat"}, "Sin archivos."),
            ({"fstype": "vfat", "files": many[:15]}, "foto-14.jpg\n\n"),
            ({"fstype": "vfat", "files": many}, "foto-14.jpg\n    … y 1 más"),
        ):
            with self.subTest(said, **fields):
                self.connect(**fields)
                self.left_alone(self.disco("sdd", "no"), "El nombre no coincide.")
                self.assertIn(said, self.disco("sdd", "no")[1])
                self.server["disks"].pop()

    def test_docker_that_fails_to_start_the_disks_part_is_said(self):
        self.connect()
        for command, said, unchanged in (
            ("list", "No se pudieron leer los discos de este servidor.", True),
            ("show", "No se pudieron leer los discos de este servidor.", True),
            ("erase", "puede haber quedado a medio borrar", False),
            ("use", "No se pudo usar el disco.", False),
        ):
            with self.subTest(command):
                self.server["run_fails"] = command
                code, out, _ = self.disco("sdd", "sdd", "s")
                self.assertEqual(code, 1, out)
                self.assertIn(said, out)
                self.assertEqual("No se cambió nada." in out, unchanged, out)
                self.assertEqual(self.destination(), self.copies)

    def test_a_disk_already_being_prepared_is_left_to_finish(self):
        self.connect()
        self.server["containers"]["aps-conecta-disk"] = "running "
        self.left_alone(self.disco("sdd"), "ya está preparando", listed=False)

    def test_names_on_a_disk_cannot_write_on_the_terminal(self):
        self.connect(fstype="ext4", label="\x1b[2J", files=["\x1b]0;x\x07"])
        _, out, _ = self.disco("sdd", "n")
        self.assertNotIn("\x1b", out)

    def test_it_needs_a_finished_wizard_and_the_mastercontainer(self):
        self.connect()
        self.server["containers"][MASTER] = "exited "
        self.left_alone(
            self.disco("sdd"), "El contenedor maestro está detenido.", listed=False
        )
        self.state.write_text(json.dumps({"closed": False}, indent=1))
        self.left_alone(
            self.disco("sdd"),
            "El asistente de instalación no ha terminado",
            listed=False,
        )

    def test_the_image_carries_every_file_that_runs_on_the_server_needs(self):
        dockerfile = MASTERCONTAINER / "Dockerfile"
        for copied in re.findall(
            r"^COPY (?:--\S+ )*(aps/.+)$", dockerfile.read_text(), re.MULTILINE
        ):
            *files, folder = copied.split()
            for file in files:
                if (REPO / file).is_dir():  # what is in it goes
                    into = self.dir / "image" / folder.strip("/")
                    shutil.copytree(REPO / file, into, dirs_exist_ok=True)
                    continue
                target = self.dir / "image" / folder.strip("/") / Path(file).name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(REPO / file, target)
        for used in re.findall(
            r"/aps/[\w/]+\.\w+", (COMMAND / "aps-conecta.sh").read_text()
        ):
            self.assertTrue((self.dir / "image" / used.strip("/")).is_file(), used)
        self.assertTrue((self.dir / "image/aps/on-server.sh").is_file())
        scripts = [
            str(self.dir / "image/aps" / script)
            for script in (
                "command/disk.py",
                "command/destination.py",
                "uninstall/uninstall.py",
            )
        ]
        load = f"import runpy; [runpy.run_path(script) for script in {scripts!r}]"
        loaded = subprocess.run(
            [sys.executable, "-I", "-B", "-c", load],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(loaded.returncode, 0, loaded.stderr)
        # who has the ports, which the night asks, on a server where nobody answers
        others = self.dir / "image/aps/provisionador/others.py"
        ask = f"""import runpy
told = runpy.run_path({str(others)!r})
told["main"].__globals__["answers"] = lambda address, connect: {{}}
told["main"]()
print(told["INSTALLER"].is_file())"""
        asked = subprocess.run(
            [sys.executable, "-I", "-B", "-c", ask],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual((asked.stdout, asked.stderr), ("True\n", ""))

    def test_only_the_disks_container_has_rights_over_the_server(self):
        self.connect()
        self.disco("sdd", "n")
        runs = [c for c in self.server["calls"] if c.startswith("docker run")]
        self.assertEqual(len(runs), 2, runs)
        for run in runs:
            self.assertIn("--rm --pull never", run)
            self.assertIn("--name aps-conecta-disk --privileged --pid host", run)
        self.assertNotIn("privileged", (COMMAND / "launcher.sh").read_text())


def certificate(folder, name, days=90):
    """A certificate for `name` that stands for `days` days, and its key, one PEM text each."""
    key, cert = folder / "key.pem", folder / "cert.pem"
    subprocess.run(
        [
            *("openssl", "req", "-x509", "-newkey", "ec", "-nodes"),
            *("-pkeyopt", "ec_paramgen_curve:prime256v1", "-subj", f"/CN={name}"),
            *("-addext", f"subjectAltName=DNS:{name}", "-days", str(days)),
            *("-keyout", key, "-out", cert),
        ],
        check=True,
        capture_output=True,
    )
    return cert.read_text(), key.read_text()


def free_port():
    with socket.create_server(("127.0.0.1", 0)) as held:
        return held.getsockname()[1]


class Destination(Disks):
    """The place's change of destination, as AIO's route runs it: on-server.sh with a JSON object on its standard input,
    against the same server and another computer that holds Borg repositories."""

    SSH: ClassVar = {"host": "copias.example", "port": 22, "user": "borg", "folder": "/srv/copias"}  # fmt: skip
    REPOSITORY = "ssh://borg@copias.example:22/srv/copias"

    def setUp(self):
        super().setUp()
        self.folder = f"{self.dir}/backups"  # the backup folder, on the system disk
        (self.dir / "images.lock").write_text("ours/gestion-borgbackup@sha256:pinned\n")
        driver = self.dir / "driver.py"
        runs = f"""import destination
destination.BACKUP_FOLDER, destination.BUNDLE = {self.folder!r}, Path({str(self.dir)!r})
sys.exit(destination.main("""
        driver.write_text(
            driver.read_text().replace("sys.exit(disk.main(", runs), encoding="utf-8"
        )
        self.held = (
            f"{self.dir}/copies"  # the backup disk, which the server mounts at boot
        )
        os.makedirs(self.copies)
        self.server |= {
            "repositories": [],
            "last_backup_image": "sha256:borg",
            "fstab": [
                {"source": f"{self.dir}/dev/{disk}", "target": target, "options": ""}
                for disk, target in (
                    ("sdb", f"{self.dir}/files"),
                    ("sdc", self.held),
                )
            ],
        }

    def asked(self, command, asked=""):
        """What on-server.sh answers, with the exit code."""
        code, out, _ = self.run_script(
            COMMAND / "on-server.sh",
            json.dumps(asked) if asked else "",
            ("destination.py", command),
        )
        answers = [line for line in out.splitlines() if line.startswith("{")]
        return code, json.loads(answers[0]) if answers else out

    def move(self, **asked):
        return self.asked("move", asked)[1]

    def copies_of(self, folder, key="this server's key"):
        """A repository in the folder, with its key."""
        os.makedirs(f"{folder}/borg")
        for name, text in (("config", ""), ("key", key)):
            Path(folder, "borg", name).write_text(text)

    def stays(self, answer, said):
        """The destination was refused with that reason, and AIO holds the one before."""
        self.assertIn(said, answer["refused"])
        self.assertEqual(self.server["aio"], {"borg_backup_host_location": self.copies})

    def test_it_lists_the_backup_folder_and_the_backup_disks_mounted_at_boot(self):
        other = {"fstype": "ext4", "mountpoint": f"{self.dir}/other"}  # no backup disk
        os.mkdir(other["mountpoint"])
        self.connect(**other)
        self.server["fstab"].append(
            {
                "source": f"{self.dir}/dev/sdd",
                "target": other["mountpoint"],
                "options": "",
            }
        )
        self.server["space"] = {"free": 5 * 10**9}
        listed = [
            {"folder": folder, "disk": name, "free": 5 * 10**9, "reason": None}
            for folder, name in (
                (self.folder, None),
                (self.copies, f"WD Elements ({self.dir}/dev/sdc)"),
            )
        ]
        self.assertEqual(self.asked("list"), (0, {"places": listed}))
        self.server["space"]["free"] -= 1
        _, answer = self.asked("list")
        self.assertEqual(
            {place["reason"] for place in answer["places"]}, {"sin espacio suficiente"}
        )
        self.stays(self.move(folder=self.folder), "no tiene espacio")

    def test_a_backup_disk_not_mounted_at_boot_is_not_listed(self):
        self.server["fstab"] = []
        _, answer = self.asked("list")
        self.assertEqual([place["folder"] for place in answer["places"]], [self.folder])

    def test_disks_that_cannot_be_read_are_no_empty_list(self):
        self.server["disks"] = [{}]
        code, _ = self.asked("list")
        self.assertNotEqual(code, 0)

    def test_the_backup_folder_takes_the_backups_and_the_old_copies_stay(self):
        self.copies_of(self.copies)
        self.assertEqual(self.move(folder=self.folder), {"destination": self.folder})
        self.assertEqual(self.destination(), self.folder)
        self.assertFalse(self.server["kept"])
        self.assertEqual(sorted(os.listdir(f"{self.copies}/borg")), ["config", "key"])
        self.assertEqual(os.listdir(self.folder), [])

    def test_the_servers_own_copies_go_on_and_another_servers_stay_beside_the_new_ones(
        self,
    ):
        self.copies_of(self.folder)
        self.assertEqual(self.move(folder=self.folder), {"destination": self.folder})
        self.assertTrue(self.server["kept"])
        self.assertEqual(self.server["borg_images"], ["sha256:borg"])
        key, beside = Path(self.folder, "borg", "key"), f"{self.folder}-2"
        key.write_text("another server's key")
        self.assertEqual(self.move(folder=self.folder), {"destination": beside})
        self.assertFalse(self.server["kept"])
        key.unlink()  # a folder named borg that holds no repository
        self.assertEqual(self.move(folder=self.folder), {"destination": beside})

    def test_copies_borg_cannot_read_now_change_nothing(self):
        self.copies_of(self.folder)
        self.server["borg_says"] = "Cannot connect to the Docker daemon"
        self.stays(self.move(folder=self.folder), "No se pudo terminar de probar")

    def test_another_computer_is_tested_and_then_takes_the_backups(self):
        self.assertEqual(self.move(ssh=self.SSH), {"destination": self.REPOSITORY})
        self.assertEqual(self.server["aio"], {"borg_remote_repo": self.REPOSITORY})
        self.assertFalse(self.server["kept"])
        self.assertEqual(self.server["repositories"], [])  # the test leaves none
        self.server["repositories"] = [self.REPOSITORY]
        self.assertEqual(self.move(ssh=self.SSH), {"destination": self.REPOSITORY})
        self.assertTrue(self.server["kept"])

    def test_a_computer_that_does_not_take_them_is_refused_with_the_reason_and_the_key(
        self,
    ):
        for says, said in (
            ("ssh: connect to host: Connection refused", "no responde por SSH"),
            ("Permission denied (publickey).", "no acepta la clave de este servidor"),
            ("Host key verification failed.", "no se identifica como antes"),
        ):
            with self.subTest(says):
                self.server["borg_says"] = says
                answer = self.move(ssh=self.SSH)
                self.stays(answer, said)
                self.assertEqual(answer["key"], "ssh-ed25519 AAAA aio")

    def test_what_a_person_typed_is_checked_before_any_command_sees_it(self):
        for wrong in (
            {"host": "copias.example;reboot"},
            {"host": "-oProxyCommand=reboot"},
            {"user": "borg$(reboot)"},
            {"folder": "/srv/`reboot`"},
            {"folder": "/srv/../root"},
            {"folder": "/srv/copias\nBORG_RSH=reboot"},
            {"port": "22"},
            {"port": 65536},
            {"host": None},
        ):
            with self.subTest(**wrong):
                self.stays(self.move(ssh=self.SSH | wrong), "Indica el otro computador")
                self.assertNotIn("borg_images", self.server)
                self.assertFalse(
                    [call for call in self.server["calls"] if "reboot" in call]
                )
        self.stays(self.move(ssh="copias.example"), "Indica el otro computador")

    def test_only_a_listed_place_is_taken(self):
        for folder in ("/etc", f"{self.dir}/files/aps-conecta/copias", None, ["/etc"]):
            with self.subTest(folder):
                self.stays(self.move(folder=folder), "Ese destino ya no está")

    def test_a_place_that_cannot_be_written_is_refused(self):
        Path(self.folder).write_text("a file in its place")
        self.stays(self.move(folder=self.folder), f"escribir en {self.folder}.")

    def test_nothing_changes_during_the_night_nor_in_one_that_begins_during_the_test(
        self,
    ):
        for asked in (1, 2):
            with self.subTest(asked):
                self.server |= {"nights": 0, "night": asked}
                self.stays(self.move(folder=self.folder), "La ventana nocturna está")

    def test_a_change_aio_does_not_keep_is_refused(self):
        self.server["aio_refuses"] = True
        self.stays(self.move(folder=self.folder), "AIO no guardó el destino nuevo.")

    def test_a_change_that_cannot_be_read_back_is_told_as_made(self):
        self.server["aio_dies"] = True
        self.assertEqual(self.move(ssh=self.SSH), {"destination": self.REPOSITORY})
        self.assertEqual(self.server["aio"], {"borg_remote_repo": self.REPOSITORY})

    def test_a_change_that_fails_and_cannot_be_read_back_is_refused(self):
        self.server |= {"aio_refuses": True, "aio_fails": True, "aio_dies": True}
        self.stays(self.move(ssh=self.SSH), "No se pudo terminar de probar")

    def test_a_test_that_takes_too_long_is_refused(self):
        driver = self.dir / "driver.py"
        runs = "sys.exit(destination.main("
        driver.write_text(
            driver.read_text().replace(runs, f"destination.TESTING = 1\n{runs}"),
            encoding="utf-8",
        )
        self.server["borg_hangs"] = True
        self.stays(self.move(ssh=self.SSH), "No se pudo terminar de probar")

    def test_before_the_first_backup_borg_comes_from_the_installs_pins(self):
        self.server["last_backup_image"] = ""
        self.move(ssh=self.SSH)
        self.assertEqual(
            self.server["borg_images"], ["ours/gestion-borgbackup@sha256:pinned"]
        )


class AioStandIn(http.server.BaseHTTPRequestHandler):
    """AIO's page as the way in meets it: its token opens the sign-in form for one session, with a redirect that is
    relative as AIO's is; without that session the form is refused. A request that no browser says a person made is refused."""

    TOKEN = "aio-token-of-the-test"

    def do_GET(self):
        url = urlsplit(self.path)
        session = "__Host-session=unblocked" in self.headers.get("Cookie", "")
        body = b""
        if self.headers.get("Sec-Fetch-Site") != "none":
            self.send_response(403)
        elif url.path == "/api/auth/getlogin":
            right = url.query == f"token={self.TOKEN}"
            self.send_response(302)
            self.send_header("Location", "../../login" if right else "../..")
            if right:
                self.send_header(
                    "Set-Cookie", "__Host-session=unblocked; Path=/; Secure"
                )
        else:
            self.send_response(200)
            body = b"AIO asks for its passphrase" if session else b"AIO is blocked"
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


class Page(Case):
    """«abrir» and «cerrar»: whoever has the link reaches AIO's sign-in, nobody else reaches anything, and it closes."""

    @classmethod
    def setUpClass(cls):
        cls.image = re.search(
            r"^FROM (caddy:\S+) AS caddy$",
            (MASTERCONTAINER / "Dockerfile").read_text(),
            re.MULTILINE,
        )[1]
        subprocess.run(["docker", "pull", "--quiet", cls.image], check=True)

    def setUp(self):
        super().setUp()
        (self.dir / "bin" / "sleep").unlink()
        self.name = f"aps-conecta-page-test-{os.getpid()}"
        self.addCleanup(self.docker, "rm", "-f", self.name)
        certificate(self.dir, "aio.internal")
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(self.dir / "cert.pem", self.dir / "key.pem")
        self.aio = http.server.ThreadingHTTPServer(("127.0.0.1", 0), AioStandIn)
        self.aio.socket = context.wrap_socket(self.aio.socket, server_side=True)
        threading.Thread(target=self.aio.serve_forever, daemon=True).start()
        self.addCleanup(self.aio.server_close)
        self.addCleanup(self.aio.shutdown)
        caddyfile = self.script("page.Caddyfile")
        self.ports = self.dir / "host/var/lib/aps-conecta/ports"
        self.ports.write_text(f"page=8081\naio={self.aio.server_port}\n")
        self.dir.chmod(0o755)  # the page's container reads the file as another user
        self.server["page"] = {
            "name": self.name,
            "image": self.image,
            "caddyfile": str(caddyfile),
        }
        (self.dir / "data" / "configuration.json").write_text(
            json.dumps({"AIO_TOKEN": AioStandIn.TOKEN})
        )
        self.cert, self.key = certificate(self.dir, "cesfam.example")
        self.server["certificate"] = self.cert + self.key

    def docker(self, *args):
        return subprocess.run(
            ["docker", *args], capture_output=True, text=True, check=False
        )

    def run_action(self, action, replaced=()):
        code, out, _changes = self.command(
            args=(action,),
            replaced=(
                ("php /aps/opening.php", f"php {COMMAND}/opening.php"),
                ("/aps/provisionador/tunnel.txt", f"{PROVISIONADOR}/tunnel.txt"),
                *replaced,
            ),
        )
        return code, out

    def open(self, replaced=()):
        """The links «abrir» printed, by their host, and all it said."""
        code, out = self.run_action("abrir", replaced)
        self.assertEqual(code, 0, out)
        links = [urlsplit(link) for link in re.findall(r"https://\S+", out)]
        return {link.hostname: link for link in links}, out

    def ask(self, link, path=None, cookies="", trusted=None, **headers):
        """What the page's port answers to a request for `path` (the link's own by default) under the link's name:
        the status, the headers and the body, or None when it hangs up without a word."""
        context = ssl.create_default_context(cadata=trusted)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        if not trusted:
            context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
        address = "127.0.0.1" if link.hostname == "cesfam.example" else link.hostname
        client = http.client.HTTPSConnection(link.hostname, link.port, context=context)
        with contextlib.closing(client):
            client.sock = context.wrap_socket(
                socket.create_connection((address, link.port), timeout=20),
                server_hostname=link.hostname,
            )
            try:
                sent = {"Sec-Fetch-Site": "none", "Cookie": cookies, **headers}
                client.request("GET", path or link.path, headers=sent)
                answer = client.getresponse()
                return answer.status, answer.headers, answer.read().decode()
            except http.client.RemoteDisconnected:
                return None

    def enters(self, link, trusted=None):
        """Whether a browser that opens the link lands on AIO's sign-in form."""
        status, headers, _body = self.ask(link, trusted=trusted)
        self.assertEqual((status, headers["Location"]), (302, "../../login"))
        cookies = [c.split(";")[0] for c in headers.get_all("Set-Cookie")]
        answer = self.ask(link, "/login", "; ".join(cookies), trusted)
        return answer is not None and answer[2] == "AIO asks for its passphrase"

    def closed(self, link):
        try:
            socket.create_connection(("127.0.0.1", link.port), timeout=5).close()
        except ConnectionRefusedError:
            return True
        return False

    def test_each_link_opens_aios_sign_in_and_the_suites_name_brings_no_warning(self):
        links, out = self.open()
        self.assertEqual(len(links), 3, out)
        self.assertTrue(self.enters(links["cesfam.example"], trusted=self.cert))
        for host in links.keys() - {"cesfam.example"}:
            self.assertTrue(self.enters(links[host]), host)
        link = links["localhost"]
        self.assertIn(tunnel.recipe(link.port, link.path), out)
        self.assertIn("30 minutos", out)
        (address,) = links.keys() - {"cesfam.example", "localhost"}
        served = ssl.get_server_certificate((address, link.port))
        self.assertIn(one_time_page.fingerprint(served), out)

    def test_a_server_that_chose_no_ports_has_aios_page_on_8080(self):
        self.ports.unlink()
        self.run_action("abrir", (("seq 15", "seq 1"),))
        self.assertIn("--env APS_AIO_PORT=8080 ", "\n".join(self.server["calls"]))

    def test_it_opens_with_the_suite_stopped_and_during_a_night_and_touches_neither(
        self,
    ):
        self.server["containers"].update(dict.fromkeys(SUITE, "exited "))
        (self.dir / "data" / "daily_backup_running").touch()
        links, _out = self.open()
        self.assertTrue(self.enters(links["cesfam.example"], trusted=self.cert))
        self.assertEqual(
            self.server["containers"],
            {MASTER: "running healthy", **dict.fromkeys(SUITE, "exited ")},
        )

    def test_without_the_secret_the_port_hangs_up_without_a_word(self):
        links, _out = self.open()
        link = links["localhost"]
        wrong = link.path[:-1] + ("A" if link.path[-1] != "A" else "B")
        for path in ("/", "/login", wrong, link.path + "/", "/api/auth/getlogin"):
            self.assertIsNone(self.ask(link, path), path)
        self.assertIsNone(self.ask(link, "/login", f"__Host-aps-pagina={wrong[1:]}"))
        self.assertIsNone(self.ask(link, "/", Host="other.example"))
        with self.assertRaises(ssl.SSLError):  # nor does it say its name to a stranger
            self.ask(link._replace(netloc=f"127.0.0.1:{link.port}"), "/")
        # what is not HTTPS gets the HTTP server's own refusal, which names nothing of what is behind it
        with socket.create_connection(("127.0.0.1", link.port), timeout=20) as plain:
            plain.sendall(b"GET / HTTP/1.1\r\nHost: localhost\r\n\r\n")
            answer = plain.makefile("rb").read().decode()
        self.assertTrue(answer.startswith("HTTP/1.0 400 Bad Request"), answer)
        for hidden in ("AIO", "cesfam.example", link.path[1:]):
            self.assertNotIn(hidden, answer)

    def test_the_secret_is_in_no_argument_log_or_process(self):
        links, _out = self.open()
        key = links["localhost"].path[1:]
        self.enters(links["localhost"])
        self.ask(links["localhost"], f"/{key}/x")
        self.aio.shutdown()
        self.aio.server_close()
        # an AIO that is gone is an error, which Caddy logs
        self.ask(links["localhost"])
        secrets = [key, AioStandIn.TOKEN, self.key.splitlines()[1]]
        for where, text in (
            ("calls", "\n".join(self.server["calls"])),
            ("the container", self.docker("inspect", self.name).stdout),
            ("the processes", self.docker("top", self.name, "-eo", "pid,args").stdout),
        ):
            self.assertFalse([s for s in secrets if s in text], where)
        self.assertEqual(
            self.docker(
                "inspect", "-f", "{{.HostConfig.LogConfig.Type}}", self.name
            ).stdout.strip(),
            "none",
        )

    def test_aios_own_caddy_keeps_the_token_out_of_its_log_when_php_is_down(self):
        page, private, names = (free_port() for _ in range(3))
        text = (MASTERCONTAINER / "internal.Caddyfile").read_text()
        for port, free in ((":8080", page), (":8081", private), (":9876", names)):
            self.assertIn(port, text)
            text = text.replace(port, f":{free}")
        caddyfile = self.dir / "internal.Caddyfile"
        caddyfile.write_text(text)
        validator = subprocess.Popen(
            ["php", "-S", f"127.0.0.1:{names}", REPO / "php/domain-validator.php"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.addCleanup(validator.wait)
        self.addCleanup(validator.kill)
        started = self.docker(
            *("run", "--detach", "--name", self.name, "--memory", "256m"),
            *("--network", "host", "--tmpfs", "/mnt", "--env", "CADDY_LOG_LEVEL=WARN"),
            *("--volume", f"{caddyfile}:/internal.Caddyfile:ro"),
            *("--volume", f"{MASTERCONTAINER}/headers.Caddyfile:/headers.Caddyfile:ro"),
            *("--volume", f"{REPO}/php/public:/var/www/docker-aio/php/public:ro"),
            *(self.image, "caddy", "run", "--config", "/internal.Caddyfile"),
        )
        self.assertEqual(started.returncode, 0, started.stderr)
        link = urlsplit(f"https://localhost:{page}/api/auth/getlogin")
        deadline = time.monotonic() + 30
        while True:
            try:
                status, _headers, _body = self.ask(link, f"{link.path}?token=its-token")
                break
            except OSError:  # Caddy or the validator is still starting
                self.assertLess(time.monotonic(), deadline, "Caddy does not answer")
                time.sleep(0.5)
        self.assertEqual(status, 502)
        log = self.docker("logs", self.name).stderr
        self.assertIn("/api/auth/getlogin?token=REDACTED", log)
        self.assertNotIn("its-token", log)

    def test_a_second_opening_closes_the_first(self):
        first, _out = self.open()
        second, _out = self.open()
        self.assertNotEqual(first["localhost"].path, second["localhost"].path)
        self.assertIsNone(self.ask(second["localhost"], first["localhost"].path))
        if first["localhost"].port != second["localhost"].port:
            self.assertTrue(self.closed(first["localhost"]))
        self.assertTrue(self.enters(second["localhost"]))

    def test_it_closes_when_told_and_closing_twice_is_no_error(self):
        links, _out = self.open()
        for _ in range(2):
            code, out = self.run_action("cerrar")
            self.assertEqual(code, 0, out)
            self.assertIn("La página de AIO está cerrada.", out)
            self.assertTrue(self.closed(links["localhost"]))

    def test_it_closes_by_itself_with_nobody_watching(self):
        links, _out = self.open([("seconds=$((PAGE_MINUTES * 60))", "seconds=5")])
        self.assertTrue(self.enters(links["localhost"]))
        deadline = time.monotonic() + 30
        while not self.closed(links["localhost"]):
            self.assertLess(time.monotonic(), deadline, "the page stays open")
            time.sleep(0.5)
        while self.docker("inspect", self.name).returncode == 0:
            self.assertLess(time.monotonic(), deadline, "its container stays")
            time.sleep(0.5)

    def test_it_lasts_30_minutes_and_docker_never_starts_it_again(self):
        self.open()
        kept = self.docker(
            "inspect",
            "-f",
            '{{join .Args " "}}|{{.HostConfig.RestartPolicy.Name}}|{{.HostConfig.AutoRemove}}',
            self.name,
        ).stdout.strip()
        self.assertRegex(kept, r"^-s KILL 1800 caddy run .*\|no\|true$")

    def test_without_a_certificate_that_stands_the_name_is_not_offered(self):
        cert, key = certificate(self.dir, "cesfam.example", days=1)
        two_days = [("seconds=$((PAGE_MINUTES * 60))", "seconds=172800")]
        for held, replaced in (("", ()), (cert + self.key, ()), (cert + key, two_days)):
            self.server["certificate"] = held
            links, out = self.open(replaced)
            self.assertNotIn("cesfam.example", links)
            self.assertIn("El certificado de cesfam.example no está vigente", out)
            self.assertEqual(len(links), 2, out)
            for link in links.values():
                self.assertTrue(self.enters(link))

    def test_a_page_that_does_not_open_leaves_nothing_behind(self):
        configuration = self.dir / "data" / "configuration.json"
        silent = "La página de AIO no respondió"
        for text, image, said in (
            ("{}", self.image, silent),  # AIO has no token yet
            (configuration.read_text(), "aps-no-such-image", silent),
            ("", self.image, "No se pudo preparar la página de AIO."),
        ):
            configuration.write_text(text)
            self.server["page"]["image"] = image
            code, out = self.run_action("abrir", [("seq 15", "seq 1")])
            self.assertEqual(code, 1, out)
            self.assertIn(said, out)
            self.assertNotIn("https://", out)
            self.assertNotEqual(self.docker("inspect", self.name).returncode, 0)

    def test_it_needs_a_finished_wizard_and_the_mastercontainer(self):
        self.server["containers"][MASTER] = "exited "
        code, out = self.run_action("abrir")
        self.assertEqual(code, 1, out)
        self.assertIn("El contenedor maestro está detenido.", out)
        self.state.write_text(json.dumps({"closed": False}, indent=1))
        code, out = self.run_action("abrir")
        self.assertEqual(code, 1, out)
        self.assertIn("El asistente de instalación no ha terminado", out)
        self.assertNotEqual(self.docker("inspect", self.name).returncode, 0)


class Launcher(Case):
    def launch(self, *args):
        """The launcher on a server whose installed bundle is the test's own folder and whose Python says what it runs."""
        python = self.dir / "bin/python3"
        python.write_text('#!/bin/sh\necho "python3 $*"\n')
        python.chmod(0o755)
        replaced = (
            ("=/opt/aps-conecta/gestion/", f"={self.dir}/gestion/"),
            (" /run/aps-conecta.", f" {self.dir}/copy."),
            (" -C /aps ", f" -C {self.dir}/aps "),
            ("PAGE=/run/aps-uninstall ", f"PAGE={self.dir}/page "),
            ("HALF_WAY=/var/lib/aps-uninstall ", f"HALF_WAY={self.dir}/half-way "),
        )
        return self.run_script(self.script("launcher.sh", replaced), args=args)

    def ship(self):
        """The server's image is a release with the uninstall, and somebody is at the terminal."""
        self.server["version"], self.typed = "v1.5.0", ""
        for folder in ("brand", "provisionador", "uninstall"):
            (self.dir / "aps" / folder).mkdir(parents=True)
        opens = self.dir / "aps/uninstall/open.sh"
        opens.write_text('echo "opened from $0"\n')

    def assert_nothing_opened(self, out):
        self.assertNotIn("opened from", out)
        self.assertEqual(list(self.dir.glob("copy.*")), [])

    def test_desinstalar_opens_the_page_from_a_copy_of_what_the_servers_image_ships(
        self,
    ):
        self.ship()
        self.server["containers"][MASTER] = "exited "
        code, out, (copied,) = self.launch("desinstalar")
        self.assertEqual(code, 0, out)
        self.assertRegex(
            out, rf"^opened from {self.dir}/copy\.\w+/uninstall/open\.sh\n$"
        )
        self.assertEqual(list(self.dir.glob("copy.*")), [])
        for rule in ("--pull never", "--network none", "--log-driver none"):
            self.assertIn(rule, copied)
        self.assertIn(" sha256:running -C ", copied)

    def test_while_the_suite_is_removed_every_action_gives_a_link_to_the_page(self):
        page = self.dir / "page/uninstall"
        page.mkdir(parents=True)
        (page / "open.sh").write_text('echo "opened from $0"\n')
        (self.dir / "page/removing").touch()
        for action in ((), ("desinstalar",), ("liberar",)):
            code, out, changes = self.launch(*action)
            self.assertEqual((code, changes), (0, []), out)
            self.assertEqual(out, f"opened from {page}/open.sh\n")

    def test_one_that_was_cut_goes_on_with_neither_docker_nor_internet(self):
        self.server["no_docker"] = True
        own = self.dir / "half-way/uninstall"
        own.mkdir(parents=True)
        (own / "open.sh").write_text('echo "opened from $0"\n')
        for action in ((), ("desinstalar",), ("liberar",), ("disco",)):
            self.server["calls"] = []
            code, out, changes = self.launch(*action)
            self.assertEqual((code, changes), (0, []), out)
            self.assertEqual(out, f"opened from {own}/open.sh\n")
            self.assertEqual(self.server["calls"], ["id -u"])

    def test_desinstalar_without_a_terminal_is_refused(self):
        self.ship()
        self.typed = None
        code, out, _changes = self.launch("desinstalar")
        self.assertEqual(code, 1, out)
        self.assertIn("se pide en un terminal del servidor", out)
        self.assertIn("No se cambió nada.", out)
        self.assert_nothing_opened(out)

    def test_desinstalar_leaves_another_aio_alone(self):
        self.ship()
        self.server["runs"] = "nextcloud/all-in-one:latest"
        code, out, changes = self.launch("desinstalar")
        self.assertEqual((code, changes), (1, []), out)
        self.assertIn("(imagen nextcloud/all-in-one:latest)", out)
        self.assertIn("No se cambió nada.", out)
        self.assert_nothing_opened(out)

    def test_an_image_that_gives_no_copy_is_said(self):
        self.ship()
        shutil.rmtree(self.dir / "aps/uninstall")
        code, out, (_copied,) = self.launch("desinstalar")
        self.assertEqual(code, 1, out)
        self.assertIn("No se pudo abrir la desinstalación", out)
        self.assertIn("No se cambió nada.", out)
        self.assert_nothing_opened(out)

    def test_liberar_is_the_installed_provisionadors_release_without_docker(self):
        self.server["no_docker"] = True
        bundled = self.dir / "gestion/provisionador/provisionador.py"
        code, out, _changes = self.launch("liberar")
        self.assertEqual((code, self.server["calls"]), (1, ["id -u"]), out)
        self.assertIn("No se encuentra la instalación", out)
        self.assertIn("No se cambió nada.", out)
        bundled.parent.mkdir(parents=True)
        bundled.touch()
        code, out, _changes = self.launch("liberar")
        self.assertEqual((code, self.server["calls"]), (0, ["id -u"]), out)
        self.assertEqual(out, f"python3 {bundled} release\n")

    def test_the_help_names_liberar_and_desinstalar(self):
        self.server["version"] = "v1.5.0"
        code, out, changes = self.command(args=("ayuda",))
        self.assertEqual((code, changes), (2, []), out)
        self.assertIn("sudo aps-conecta liberar ", out)
        self.assertIn("sudo aps-conecta desinstalar ", out)

    def test_docker_not_answering_is_said(self):
        self.server["no_docker"] = True
        code, out, changes = self.launch()
        self.assertEqual((code, changes), (1, []), out)
        self.assertIn("Docker no responde", out)

    def test_without_an_image_on_the_server_it_says_so(self):
        del self.server["containers"][MASTER]
        self.server["no_image"] = True
        code, out, changes = self.launch()
        self.assertEqual((code, changes), (1, []), out)
        self.assertIn("La imagen del contenedor maestro no está en este servidor", out)

    def test_without_root_it_explains_and_starts_nothing(self):
        self.server["uid"] = "1000"
        code, out, changes = self.launch()
        self.assertEqual((code, changes), (1, []), out)
        self.assertIn("sudo aps-conecta", out)

    def test_a_second_run_while_one_works_is_told_to_wait(self):
        self.server["containers"]["aps-conecta-command"] = "running "
        code, out, changes = self.launch()
        self.assertEqual((code, changes), (1, []), out)
        self.assertIn("Este comando ya se está ejecutando", out)

    def test_it_runs_the_mastercontainers_own_image_without_a_pull_even_stopped(self):
        self.server["containers"][MASTER] = "exited "
        code, out, (run,) = self.launch()
        self.assertEqual(code, 0, out)
        self.assertIn("--pull never", run)
        self.assertIn("--entrypoint /aps/aps-conecta.sh sha256:running", run)
        self.assertIn("--env APS_VERSION=v1.2.3", run)

    def test_docker_keeps_nothing_of_what_the_command_says(self):
        _code, _out, (run,) = self.launch()
        self.assertIn("--log-driver none", run)

    def test_without_the_mastercontainer_it_runs_the_image_the_server_holds(self):
        del self.server["containers"][MASTER]
        code, out, (run,) = self.launch()
        self.assertEqual(code, 0, out)
        self.assertIn("--entrypoint /aps/aps-conecta.sh sha256:tagged", run)


if __name__ == "__main__":
    unittest.main()
