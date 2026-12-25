# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«sudo aps-conecta», driven through its command line: the launcher on the server and what it runs in the
mastercontainer's image, with `docker`, `php`, `curl`, `df`, `id` and `sleep` faked first on PATH. The fake server is
one JSON file the fakes read and change."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

COMMAND = Path(__file__).resolve().parent
MASTER = "nextcloud-aio-mastercontainer"
SUITE = ["nextcloud-aio-apache", "nextcloud-aio-nextcloud"]

FAKE = """#!{python}
import json, os, signal, sys
path = os.environ["SERVER"]
server = json.load(open(path))
name, args = os.path.basename(sys.argv[0]), sys.argv[1:]
server["calls"].append(" ".join([name, *args]))
out, code = "", 0
containers = server["containers"]
if name == "id":
    out = server["uid"]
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
    elif args[0] == "inspect":
        if args[-1] not in containers:
            print()  # as Docker's CLI does: an empty line, then the failure
            code = 1
        else:
            out = str(server.get("exit_code", 0)) if "ExitCode" in args[2] else containers[args[-1]]
    elif args[0] in ("start", "restart"):
        containers[args[-1]] = "running healthy"
    elif args[0] == "exec" and args[-1].endswith("StopContainers.php"):
        for c in server["suite"]:
            containers[c] = "exited "
        if server.get("hangs_up"):
            os.kill(os.getppid(), signal.SIGHUP)
    elif args[0] == "exec" and args[-1].endswith("StartContainers.php"):
        for c in server["suite"]:
            containers[c] = "running healthy"
        containers.update(server.get("stays", {{}}))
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
            },
        )
        self.server = json.loads((self.dir / "server.json").read_text())
        changes = [
            c
            for c in self.server["calls"]
            if c.startswith(
                ("docker start", "docker restart", "docker exec", "docker run")
            )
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
            [c.split()[-1].rsplit("/", 1)[-1] for c in changes],
            ["StopContainers.php", "StartContainers.php"],
        )
        self.assertTrue(all("--user www-data" in c for c in changes), changes)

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

    def test_each_disk_below_the_floor_is_named_in_correct_spanish(self):
        self.server["free"] = dict.fromkeys(self.server["free"], 4)
        _code, out, _changes = self.command()
        for whose in (
            "del sistema (/var/lib/docker)",
            "de los archivos (/mnt/datos/files)",
            "de la copia de seguridad (/mnt/copias/borg)",
        ):
            self.assertIn(f"- Queda menos de 5 GB en el disco {whose}.", out)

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
