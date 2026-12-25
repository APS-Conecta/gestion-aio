# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«sudo aps-conecta», driven through its command line: the launcher on the server and what it runs in the
mastercontainer's image, with `docker`, `php`, `curl`, `df`, `id` and `sleep` faked first on PATH, and for «disco» the
server's own disk tools too. The fake server is one JSON file the fakes read and change; its disks are plain files. The
mastercontainer runs AIO's stop and start of the suite, and its own boot service beside them."""

import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

COMMAND = Path(__file__).resolve().parent
PROVISIONADOR = COMMAND.parent / "provisionador"
MASTERCONTAINER = COMMAND.parents[1] / "Containers/mastercontainer"
MASTER = "nextcloud-aio-mastercontainer"
SUITE = ["nextcloud-aio-apache", "nextcloud-aio-nextcloud"]
CRON = "php /var/www/docker-aio/php/src/Cron/"

FAKE = """#!{python} -IS
import fcntl, json, os, signal, subprocess, sys, time
path = os.environ["SERVER"]
server = json.load(open(path))
name, args = os.path.basename(sys.argv[0]), sys.argv[1:]
server["calls"].append(" ".join([name, *args]))
out, code = "", 0
containers = server["containers"]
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
elif name == "php":
    code = 1 if server.get("php_fails") else 0
    out = "".join(f"{{k}}={{v}}\\n" for k, v in server["facts"]) + "".join(f"container={{c}}\\n" for c in server["suite"])
elif name == "curl":
    server["curls_left"] = server.get("curls_left", 1000) - 1
    broken = server["stuck"] or any(containers.get(c) != "running healthy" for c in server["suite"])
    broken = broken or server["curls_left"] < 0
    out, code = ("", 7) if broken else ('{{"installed":true,"maintenance":false}}', 0)
elif name == "df":
    free = server["free"].get(args[-1])
    out, code = ("", 1) if free is None else (f"head\\nfs 0 0 {{free * 1048576}} 0% /", 0)
elif name == "getent":
    code = 2
    containers.update(server.get("starts_after_diagnosis", {{}}))
elif name == "docker":
    if args[0] == "ps":
        named = [a[6:-1] for a in args if a.startswith("name=^")]
        out = "\\n".join(n for n, s in containers.items() if s.startswith("running") and n in (named or containers))
    elif args[0] == "info":
        out, code = ("", 1) if server.get("no_docker") else ("/var/lib/docker", 0)
    elif args[0] == "inspect" and args[2] == "{{{{.Image}}}}":
        out = "sha256:running"
    elif args[0] == "inspect":
        if args[-1] not in containers:
            print()  # as Docker's CLI does: an empty line, then the failure
            code = 1
        else:
            out = str(server.get("exit_code", 0)) if "ExitCode" in args[2] else containers[args[-1]]
    elif args[0] in ("start", "restart"):
        containers[args[-1]] = "running healthy"
    elif args[0] == "run" and "aps-conecta-disk" in args:
        containers.update(server.get("starts_with", {{}}).get(args[args.index("sh", -4) + 1], {{}}))
        json.dump(server, open(path, "w"))
        if server.get("run_fails") == args[args.index("sh", -4) + 1]:
            sys.exit(125)
        disk = [sys.executable, "-I", "-B", os.environ["DISK_PY"], *args[args.index("sh", -4) + 1 :]]
        done = subprocess.run(disk, stdout=subprocess.PIPE, text=True)
        server, out, code = json.load(open(path)), done.stdout.rstrip("\\n"), done.returncode
    elif args[0] == "exec" and args[-1].endswith("daily_backup_time"):
        out = "06:00"
    elif args[0] == "exec" and args[-1].endswith("configuration.json"):
        out, code = json.dumps(server["aio"]), 1 if server.get("aio_silent") else 0
    elif args[0] == "exec" and "destination" in args[-1]:
        if not server.get("aio_refuses"):
            server["aio"] = {{"borg_backup_host_location": json.load(sys.stdin)["destination"]}}
        server["aio_silent"] = server.get("aio_dies")
    elif args[0] == "container" and "Env" in args[3]:
        out = f"NEXTCLOUD_DATADIR={{dict(server['facts'])['files']}}"
    elif args[0] == "exec":  # in the mastercontainer, whose files are the test's
        if "StopContainers.php" in args[-1] and server.get("hangs_up"):
            os.kill(os.getppid(), signal.SIGHUP)
        if "StopContainers.php" in args[-1] and server.get("others_start"):
            others = open(os.environ["SUITE_BACK"])
            fcntl.flock(others, fcntl.LOCK_EX)
        json.dump(server, open(path, "w"))
        inside = [a.replace("/suite-back.sh", os.environ["SUITE_BACK"]) for a in args[args.index("nextcloud-aio-mastercontainer") + 1 :]]
        code = subprocess.run(inside).returncode
        server = json.load(open(path))
    elif args[0] == "container":
        out, code = ("sha256:running", 0) if MASTER in containers else ("", 1)
    elif args[:2] == ["image", "ls"]:
        out = "" if server.get("no_image") else "sha256:tagged"
    elif args[:2] == ["image", "inspect"]:
        out = "v1.2.3"
    elif args[0] != "run":
        out, code = f"fake: unexpected call: {{args}}", 99
json.dump(server, open(path, "w"))
if out:
    print(out)
sys.exit(code)
""".replace("MASTER in containers", f"{MASTER!r} in containers")

# The server's disk tools, over the disks in the server's file: a tree as lsblk prints it, whose devices are plain files.
# A mounted filesystem's files are copied to where it is mounted, and gone once it is unmounted.
FAKE_DISKS = """#!{python} -IS
import json, os, shutil, sys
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
json.dump(server, open(path, "w"))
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
        for name in ("docker", "php", "curl", "df", "getent", "id"):
            (self.dir / "bin" / name).write_text(FAKE.format(python=sys.executable))
            (self.dir / "bin" / name).chmod(0o755)
        (self.dir / "bin" / "sleep").write_text("#!/bin/sh\n")
        (self.dir / "bin" / "sleep").chmod(0o755)
        self.server = {
            "uid": "0",
            "calls": [],
            "containers": dict.fromkeys([MASTER, *SUITE], "running healthy"),
            "suite": SUITE,
            "stuck": False,
            "facts": [
                ["domain", "cesfam.example"],
                ["files", "/mnt/datos/files"],
                ["backup", "/mnt/copias/borg"],
                ["backup_time", "2026-12-24 04:00:00"],
                ["backup_age_hours", "5"],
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
        shutil.copy(MASTERCONTAINER / "suite-back.sh", self.dir)

    def script(self, name, replaced=()):
        text = (COMMAND / name).read_text(encoding="utf-8")
        for old, new in replaced:
            self.assertEqual(text.count(old), 1, old)
            text = text.replace(old, new)
        path = self.dir / name
        path.write_text(text, encoding="utf-8")
        return path

    def run_script(self, path, answer="", args=()):
        """The exit code, the output, and what changed or started on the fake server."""
        (self.dir / "server.json").write_text(json.dumps(self.server))
        r = subprocess.run(
            [shutil.which("bash"), str(path), *args],
            input=answer,
            capture_output=True,
            check=False,
            encoding="utf-8",
            env={
                "PATH": f"{self.dir / 'bin'}:{os.environ['PATH']}",
                "SERVER": str(self.dir / "server.json"),
                "APS_VERSION": "v1.2.3",
                "DISK_PY": str(self.dir / "driver.py"),
                "SUITE_BACK": str(self.dir / "suite-back.sh"),
                "BOOT_LOG": str(self.dir / "boot.log"),
                "PYTHONIOENCODING": "utf-8",
            },
        )
        self.server = json.loads((self.dir / "server.json").read_text())
        changes = [
            c
            for c in self.server["calls"]
            if c.startswith(
                ("docker start", "docker restart", "docker exec", "docker run", CRON)
            )
            and not re.match(rf"docker exec .*{MASTER} (php|bash) ", c)
        ]
        return r.returncode, r.stdout + r.stderr, changes

    def command(self, answer="", args=()):
        script = self.script(
            "aps-conecta.sh",
            (
                ("\nHOST=/host\n", f"\nHOST={self.dir}/host\n"),
                ("\nDATA=/mnt/docker-aio-config/data\n", f"\nDATA={self.dir}/data\n"),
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

    def test_a_stopped_nextcloud_is_named_and_restarted_after_a_yes(self):
        self.server["containers"]["nextcloud-aio-nextcloud"] = "exited "
        code, out, changes = self.command("s\n")
        self.assertEqual(code, 0, out)
        self.assertIn("- nextcloud está detenido.", out)
        self.assertIn("La suite volvió a responder.", out)
        self.assertEqual(
            changes, [f"{CRON}StopContainers.php", f"{CRON}StartContainers.php"]
        )
        inside = [c for c in self.server["calls"] if c.startswith("docker exec")]
        self.assertTrue(all("--user www-data" in c for c in inside), inside)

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
        (self.dir / "data" / "daily_backup_running").touch()
        self.refused("en curso")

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
        self.assertIn("un reinicio de la suite", out)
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
        self.server["boots"] = self.service
        code, out, changes = self.command("s\n")
        self.assertEqual(
            (code, changes), (0, [f"{CRON}{name}" for name in self.AGAIN]), out
        )
        log = self.dir / "boot.log"
        self.assertIn("Waiting for the suite's other start", log.read_text())
        with (self.dir / "suite-back.sh").open() as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)  # once the service is done
        self.assertEqual(self.steps(), [])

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


class Disk(Case):
    """«disco» against a server with a system disk (sda), the files' (sdb), the current backup's (sdc), and whatever
    disk each test connects as sdd."""

    ERASED = ("wipefs", "mkfs.ext4")

    def setUp(self):
        super().setUp()
        for tool in DISK_TOOLS:
            (self.dir / "bin" / tool).write_text(
                FAKE_DISKS.format(python=sys.executable)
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

    def destination(self):
        return self.server["aio"]["borg_backup_host_location"]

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
server = json.load(open(os.environ["SERVER"]))
if sys.argv[1] == {command!r}:
    disk = server["disks"][-1]
    {change}
    json.dump(server, open(os.environ["SERVER"], "w"))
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

    def test_the_image_carries_every_file_the_disks_part_needs(self):
        repo = COMMAND.parents[1]
        dockerfile = repo / "Containers/mastercontainer/Dockerfile"
        for copied in re.findall(
            r"^COPY (?:--\S+ )?(aps/.+)$", dockerfile.read_text(), re.MULTILINE
        ):
            *files, folder = copied.split()
            for file in files:
                target = self.dir / "image" / folder.strip("/") / Path(file).name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(repo / file, target)
        disk = self.dir / "image/aps/command/disk.py"
        load = f"import runpy; runpy.run_path({str(disk)!r})"
        loaded = subprocess.run(
            [sys.executable, "-I", "-B", "-c", load],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(loaded.returncode, 0, loaded.stderr)

    def test_only_the_disks_container_has_rights_over_the_server(self):
        self.connect()
        self.disco("sdd", "n")
        runs = [c for c in self.server["calls"] if c.startswith("docker run")]
        self.assertEqual(len(runs), 2, runs)
        for run in runs:
            self.assertIn("--rm --pull never", run)
            self.assertIn("--name aps-conecta-disk --privileged --pid host", run)
        self.assertNotIn("privileged", (COMMAND / "launcher.sh").read_text())


class Launcher(Case):
    def launch(self):
        return self.run_script(self.script("launcher.sh"))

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

    def test_without_the_mastercontainer_it_runs_the_image_the_server_holds(self):
        del self.server["containers"][MASTER]
        code, out, (run,) = self.launch()
        self.assertEqual(code, 0, out)
        self.assertIn("--entrypoint /aps/aps-conecta.sh sha256:tagged", run)


if __name__ == "__main__":
    unittest.main()
