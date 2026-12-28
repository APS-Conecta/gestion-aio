# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The uninstall's page through its HTTP API (seam 4), over fake commands of a server, and what opens it (seam 3).
Nothing here runs on the host: `docker`, `curl`, `systemctl` and `systemd-run` are fakes, and the page binds to
127.0.0.1."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent / "provisionador")]
import before
import names
import ports
import suite
from test_provisionador import Browser, Link

import uninstall

NAME = "cesfam-los-aromos.gestion.apsconecta.cl"
LATER = "Vuelve a intentarlo cuando termine."
WORKING = """nextcloud-aio-mastercontainer running Up 3 days (healthy)
nextcloud-aio-database running Up 3 days (healthy)
nextcloud-aio-nextcloud running Up 3 days (healthy)
nextcloud-aio-borgbackup exited Exited (0) 9 hours ago
"""
# Each fake answers from the files beside it, and does not answer at all while `silent` is there. `docker exec` runs the
# container's script for real, over the repo's suite-back.sh.
FAKES = {
    "docker": r"""case "$*" in
  "volume inspect"*) echo "$HERE/volume" ;;
  "ps --all"*) cat "$HERE/containers" ;;
  ps*) awk '$2 == "running" { print $1 }' "$HERE/containers" ;;
  inspect*) cat "$HERE/backup-exit" ;;
  exec*) bash -c "$(sed "s#/mnt/docker-aio-config#$HERE/volume#g; s#/suite-back.sh#$HERE/suite-back.sh#" <<< "${!#}")" ;;
esac""",
    "curl": r"""case "$*" in
  *--resolve*:443:192.0.2.7*/status.php) cat "$HERE/status" ;;
  *) cat "$HERE/names" ;;
esac""",
    "ip": 'echo "2: eth0    inet 192.0.2.7/24 brd 192.0.2.255 scope global eth0"',
    "systemctl": '[ -f "$HERE/active" ] && echo active',
    # in the mastercontainer: its cron runs, and the night's script while `night` is there
    "pgrep": '[[ "$*" != *-O* && ( "$*" == *ron.sh* || -f "$HERE/night" ) ]]',
}


class Noon(datetime):
    """27 December 2026 at noon, in the zone asked for."""

    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 27, 12, 0, tzinfo=tz)


class PageTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "bin").mkdir()
        for name, answers in FAKES.items():
            fake = self.dir / "bin" / name
            fake.write_text(
                f'#!/bin/bash\nHERE="{self.dir}"\n[ ! -f "$HERE/silent" ] || exec sleep 60\n{answers}\n'
            )
            fake.chmod(0o755)
        self.data = self.dir / "volume/data"
        self.data.mkdir(parents=True)
        turn = (REPO / "Containers/mastercontainer/suite-back.sh").read_text(
            encoding="utf-8"
        )
        self.write(
            "suite-back.sh",
            turn.replace("/mnt/docker-aio-config", f"{self.dir}/volume"),
        )
        self.write("containers", WORKING)
        self.write("backup-exit", "0\n")
        self.write("status", '{"installed":true,"maintenance":false}')
        self.write("names", '{"error":"Ruta desconocida."}')
        self.write(
            "services.json",
            '{"url":"https://nombres.example","suffix":"gestion.apsconecta.cl"}',
        )
        self.write("claim.json", json.dumps({"name": NAME, "credential": "SECRET"}))
        self.write("wizard.json", '{"centre":{"name":"CESFAM Los Aromos"}}')
        self.write(
            "volume/data/configuration.json",
            '{"timezone":"America/Santiago","backup-mode":"backup"}',
        )
        self.archives("2026-12-26 05:24:10", "2026-12-27 05:24:10")
        for patch in (
            mock.patch.dict(
                os.environ, {"PATH": f"{self.dir}/bin:{os.environ['PATH']}"}
            ),
            mock.patch.object(before, "INSTALLED", self.dir / "services.json"),
            mock.patch.object(before, "WIZARD", self.dir / "wizard.json"),
            mock.patch.object(before, "DOCKER_VOLUMES", self.dir / "none"),
            mock.patch.object(before, "datetime", Noon),
            mock.patch.object(suite, "CREDENTIAL", self.dir / "claim.json"),
            mock.patch.multiple(
                names,
                HALF_WAY=self.dir / "half-way",
                LAUNCHER=self.dir / "sbin/aps-conecta",
            ),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.start()

    def write(self, name, text):
        (self.dir / name).write_text(text, encoding="utf-8")

    def archives(self, *times):
        """AIO's list of backups, as borgbackup writes it."""
        self.write(
            "volume/data/backup_archives.list",
            "".join(f"{t[:10]}-nextcloud-aio,{t}\n" for t in times),
        )

    def start(self, port=0):
        self.app = uninstall.Uninstall(self.dir / "state")
        self.server = self.app.server(("127.0.0.1", port))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def link(self):
        r = subprocess.run(
            [sys.executable, "-B", HERE / "uninstall.py", "link"]
            + ["--state", self.dir / "state"],
            capture_output=True,
            check=False,
            text=True,
            timeout=60,
        )
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return Link(r.stdout)

    def person(self):
        """A browser that opened a fresh link."""
        link = self.link()
        browser = Browser(link.url)
        self.assertEqual(browser.open(link.url)[0], 200)
        return browser

    def facts(self):
        """The page's rows by label, and whether it takes the suite for broken."""
        status, answer = self.person().get("/api/before")
        self.assertEqual(status, 200)
        rows = {
            row["label"]: (row["value"], row["look"], row["note"])
            for row in answer["rows"]
        }
        return rows, answer["broken"]

    def assert_the_turn_is_free(self):
        free = ["flock", "-n", self.dir / "suite-back.sh", "true"]
        self.assertEqual(subprocess.run(free, check=False).returncode, 0)


class Before(PageTest):
    """«Antes de empezar»."""

    def test_a_suite_that_works(self):
        rows, broken = self.facts()
        self.assertFalse(broken)
        self.assertEqual(
            rows,
            {
                "Centro": ("CESFAM Los Aromos", "", ""),
                "Dirección": (NAME, "", ""),
                "La suite": ("Funciona", "green", ""),
                "Última copia de seguridad": (
                    "Hoy a las 02:24, sin errores",
                    "green",
                    "",
                ),
                "Tareas en curso": ("Ninguna", "green", ""),
                "Servicio de nombres": ("Responde", "green", ""),
            },
        )

    def test_what_goes_and_what_stays_is_what_the_uninstall_does(self):
        text = self.person().get("/before.html")[1].decode()
        goes, stays = text.split("<h2>No se toca</h2>")
        self.assertIn("Docker, solo si lo instaló la suite y nadie más lo usa", goes)
        self.assertNotIn("Docker", stays)
        self.assertIn("La dirección del centro, que queda libre", goes)
        self.assertNotIn("dirección", stays)

    def test_a_suite_that_does_not_answer(self):
        self.write("status", "")
        self.write(
            "containers",
            WORKING.replace("database running Up", "database exited Exited (1)"),
        )
        self.archives("2026-12-23 05:24:10")
        rows, broken = self.facts()
        self.assertTrue(broken)
        self.assertEqual(
            rows["La suite"],
            (
                "No responde",
                "failed",
                "La base de datos no está en marcha, así que no se puede hacer una última copia.",
            ),
        )
        self.assertEqual(
            rows["Última copia de seguridad"],
            (
                "23 de diciembre a las 02:24, sin errores",
                "warn",
                "Lo que el personal guardó después solo está en los archivos.",
            ),
        )

    def test_nothing_that_stays_silent_keeps_the_page_from_opening(self):
        self.write("silent", "")
        for file in ("wizard.json", "claim.json", "volume/data/configuration.json"):
            (self.dir / file).unlink()
        with mock.patch.object(before, "SECONDS", 0.5):
            rows, broken = self.facts()
        self.assertTrue(broken)
        self.assertEqual(
            {label: value for label, (value, _, _) in rows.items()},
            {
                "Centro": "No se sabe",
                "Dirección": "No se sabe",
                "La suite": "No responde",
                "Última copia de seguridad": "No se sabe",
                "Tareas en curso": "No se sabe",
                "Servicio de nombres": "No responde",
            },
        )
        self.assertIn("Docker no responde", rows["La suite"][2])

    def test_a_suite_without_its_containers(self):
        self.write("status", "")
        self.write("containers", "")
        rows, _ = self.facts()
        self.assertIn("Faltan sus contenedores", rows["La suite"][2])
        self.assertEqual(rows["Tareas en curso"][0], "Ninguna")

    def test_an_installation_that_stopped_before_the_centre_was_chosen(self):
        self.write("wizard.json", "{}")
        (self.dir / "claim.json").unlink()
        rows, _ = self.facts()
        self.assertEqual(rows["Centro"][0], "Todavía no se elige")
        self.assertEqual(rows["Dirección"][0], "Todavía no tiene")
        self.assertEqual(rows["La suite"][0], "No responde")

    def test_a_page_of_the_network_in_the_name_services_place_is_no_answer_of_its(self):
        self.write("names", "<html>Inicia sesión en la red</html>")
        rows, _ = self.facts()
        self.assertEqual(rows["Servicio de nombres"], ("No responde", "warn", ""))

    def test_the_last_backup_as_aio_left_it(self):
        for times, code, expected in (
            ((), "0", ("Todavía no hay ninguna", "warn", "")),
            (
                ("2026-12-26 05:24:10",),
                "1",
                (
                    "Ayer a las 02:24",
                    "warn",
                    "La copia siguiente terminó con un error.",
                ),
            ),
            # 02:30 UTC is still the day before in Chile
            (
                ("2025-12-24 02:30:00",),
                "",
                ("23 de diciembre de 2025 a las 23:30", "green", ""),
            ),
        ):
            with self.subTest(times=times):
                self.archives(*times)
                self.write("backup-exit", code)
                self.assertEqual(self.facts()[0]["Última copia de seguridad"], expected)

    def test_the_task_that_has_the_suite_is_told_and_explains_a_suite_that_is_stopped(
        self,
    ):
        self.write("status", "")
        self.write("volume/data/suite-holder", "la reparación")
        with subprocess.Popen(
            ["flock", self.dir / "suite-back.sh", "sh", "-c", "echo held; read line"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        ) as holder:
            holder.stdout.readline()
            rows, broken = self.facts()
            holder.communicate(b"\n")
        self.assertFalse(broken)
        self.assertEqual(
            rows["Tareas en curso"],
            ("Hay una", "warn", f"Hay otra tarea en curso: la reparación. {LATER}"),
        )
        self.assertEqual(rows["La suite"][1], "warn")

    def test_a_holder_that_ended_is_no_task_and_the_turn_is_given_back(self):
        self.write("volume/data/suite-holder", "la reparación")
        self.assertEqual(self.facts()[0]["Tareas en curso"][0], "Ninguna")
        self.assert_the_turn_is_free()

    def test_the_other_tasks(self):
        self.write("volume/data/daily_backup_running", "")
        self.write("night", "")
        self.assertIn("nocturnas", self.facts()[0]["Tareas en curso"][2])
        (self.dir / "night").unlink()  # its mark alone is what a broken night leaves
        self.assertEqual(self.facts()[0]["Tareas en curso"][0], "Ninguna")
        (self.data / "daily_backup_running").unlink()
        self.write("containers", WORKING.replace("exited Exited (0)", "running Up"))
        self.assertIn("copia de seguridad", self.facts()[0]["Tareas en curso"][2])
        self.write(
            "wizard.json", '{"install":{"steps":{"suite":{"status":"running"}}}}'
        )
        self.write("active", "")
        self.assertIn("instalación", self.facts()[0]["Tareas en curso"][2])

    def test_a_release_without_the_turn_still_tells_a_backup_from_a_broken_suite(self):
        (self.dir / "suite-back.sh").unlink()  # v1.4.0's image has none
        self.write("status", "")
        stopped = WORKING.replace("database running Up", "database exited Exited (1)")
        self.write("containers", stopped)
        rows, broken = self.facts()
        self.assertTrue(broken)
        self.assertEqual(rows["Tareas en curso"], ("No se sabe", "", ""))
        self.write("volume/data/daily_backup_running", "")
        self.write("night", "")
        rows, broken = self.facts()
        self.assertFalse(broken)
        self.assertIn("nocturnas", rows["Tareas en curso"][2])
        (self.data / "daily_backup_running").unlink()
        self.write("containers", stopped.replace("exited Exited (0)", "running Up"))
        rows, broken = self.facts()
        self.assertFalse(broken)
        self.assertEqual(
            rows["Tareas en curso"],
            (
                "Hay una",
                "warn",
                f"Hay una copia de seguridad o una restauración en curso. {LATER}",
            ),
        )


class Served(PageTest):
    """The page is the wizard's way of serving one: its link, its session, its refusals."""

    def test_the_page_loads_all_it_names_and_nothing_else(self):
        browser = Browser(self.link().url)
        status, shell = browser.get("/")
        self.assertEqual(status, 200)
        self.assertIn("default-src 'self'", browser.headers["Content-Security-Policy"])
        assets = re.findall(r'(?:src|href)="(/[^"]+)"', shell.decode())
        steps = re.findall(r'data-step="(\w+)"', shell.decode())
        self.assertEqual(steps, ["before", "keep", "review", "progress", "done"])
        files = [f"/{step}.{kind}" for step in steps for kind in ("html", "js")]
        for asset in [*assets, "/page.js", *files]:
            self.assertEqual(browser.get(asset)[0], 200, asset)
        self.assertEqual(browser.get("/uninstall.py")[0], 404)

    def test_only_who_opened_the_link_is_answered_and_the_link_serves_once(self):
        link = self.link()
        first, second = Browser(link.url), Browser(link.url)
        self.assertEqual(first.get("/api/before")[0], 401)
        self.assertEqual(first.request("POST", "/api/leave", {})[0], 401)
        self.assertEqual(first.open(link.url)[0], 200)
        self.assertEqual(second.open(link.url)[0], 401)
        self.assertEqual(first.get("/api/state")[0], 200)
        self.assertEqual(first.get("/api/centre")[0], 404)
        self.assertEqual(first.request("POST", "/api/leave", b"no")[0], 400)
        self.assertTrue(self.thread.is_alive())

    def test_leaving_ends_the_page_and_changes_nothing(self):
        kept = {
            path: path.read_bytes()
            for path in self.dir.rglob("*")
            if path.is_file() and "state" not in path.parts
        }
        browser = self.person()
        self.assertEqual(browser.request("POST", "/api/leave", {}), (200, {"ok": True}))
        self.thread.join(10)
        self.assertFalse(self.thread.is_alive())
        for path, content in kept.items():
            self.assertEqual(path.read_bytes(), content, path)

    def test_the_page_ends_once_nobody_has_it_open(self):
        with mock.patch.object(uninstall, "IDLE", 3):
            self.start()
            browser = self.person()
            until = time.monotonic() + 4
            while time.monotonic() < until:  # an open page keeps asking
                self.assertEqual(browser.get("/api/state")[0], 200)
            self.thread.join(20)
        self.assertFalse(self.thread.is_alive())

    def test_it_has_the_port_the_installer_chose_for_the_wizard(self):
        chosen = self.server.server_address[1]
        self.server.shutdown()
        self.server.server_close()
        (self.dir / "ports").write_text(f"page={chosen}\n", encoding="utf-8")
        with mock.patch.object(ports, "FILE", self.dir / "ports"):
            self.server = uninstall.Uninstall(self.dir / "state").server()
        self.addCleanup(self.server.server_close)
        self.assertEqual(self.server.server_address, ("0.0.0.0", chosen))

    def test_beside_a_wizard_that_is_open_it_takes_a_free_port(self):
        taken = self.server.server_address[1]
        self.start(taken)
        self.assertNotEqual(self.server.server_address[1], taken)
        self.assertEqual(self.person().port, self.server.server_address[1])


OPEN_FAKES = {
    "systemctl": '[ -f "$HERE/active" ]',
    "systemd-run": '[ ! -f "$HERE/refused" ] && touch "$HERE/active"',
    "python3": ":",
}


class Opened(unittest.TestCase):
    """open.sh, over fake commands: the page runs as a service, from a copy that goes with it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "bin").mkdir()
        for name, does in OPEN_FAKES.items():
            fake = self.dir / "bin" / name
            fake.write_text(
                f'#!/bin/bash\nHERE="{self.dir}"\necho "{name} $*" >> "$HERE/calls"\n{does}\n'
            )
            fake.chmod(0o755)
        code = self.dir / "code/uninstall"
        code.mkdir(parents=True)
        text = (HERE / "open.sh").read_text(encoding="utf-8")
        for place in ("FOLDER=/run/", "HALF_WAY=/var/lib/"):
            self.assertIn(place, text)
        text = text.replace("FOLDER=/run/", f"FOLDER={self.dir}/")
        text = text.replace("HALF_WAY=/var/lib/", f"HALF_WAY={self.dir}/half/")
        (code / "open.sh").write_text(text, encoding="utf-8")
        self.folder = self.dir / "aps-uninstall"
        self.half_way = self.dir / "half/aps-uninstall"

    def open(self):
        r = subprocess.run(
            ["bash", self.dir / "code/uninstall/open.sh"],
            capture_output=True,
            check=False,
            text=True,
            timeout=60,
            env={"PATH": f"{self.dir}/bin:{os.environ['PATH']}"},
        )
        calls = (self.dir / "calls").read_text(encoding="utf-8")
        (self.dir / "calls").unlink()
        return r.returncode, r.stdout + r.stderr, calls

    def test_the_page_runs_from_a_copy_that_goes_with_it(self):
        code, out, calls = self.open()
        self.assertEqual(code, 0, out)
        self.assertIn("Todavía no se elimina nada", out)
        self.assertTrue((self.folder / "uninstall/open.sh").exists())
        self.assertEqual(self.folder.stat().st_mode & 0o777, 0o700)
        last = f"ExecStopPost=-/bin/bash {self.folder}/uninstall/packages.sh last "
        self.assertIn(last, calls)
        self.assertIn(f"ExecStopPost=/bin/rm -rf {self.folder} ", calls.split(last)[1])
        self.assertIn(f"python3 -B {self.folder}/uninstall/uninstall.py link", calls)

    def test_a_page_that_is_open_gives_another_link(self):
        self.open()
        code, out, calls = self.open()
        self.assertEqual(code, 0, out)
        self.assertNotIn("systemd-run", calls)
        self.assertIn("uninstall.py link", calls)
        self.assertIn("Todavía no se elimina nada", out)
        (self.folder / "removing").touch()
        _code, out, _calls = self.open()
        self.assertIn("La desinstalación está en curso", out)
        self.assertNotIn("Todavía no se elimina nada", out)
        (self.folder / "removing").write_text("pausa")
        _code, out, _calls = self.open()
        self.assertIn("La desinstalación está en pausa", out)
        self.assertNotIn("sigue sola", out)

    def cut(self):
        """What an uninstall that a power cut ended leaves: its memory, with its own copy of the code."""
        shutil.copytree(self.dir / "code", self.half_way)
        (self.half_way / "memory").touch()

    def test_one_that_was_cut_goes_on_from_its_own_copy(self):
        self.cut()
        code, out, calls = self.open()
        self.assertEqual(code, 0, out)
        self.assertTrue((self.folder / "memory").exists())
        self.assertIn("La desinstalación se cortó. Sigue desde donde iba", out)
        self.assertNotIn("Todavía no se elimina nada", out)
        self.assertIn("uninstall.py link", calls)
        (self.dir / "active").unlink()
        shutil.rmtree(self.folder)
        (self.dir / "refused").touch()
        code, out, _calls = self.open()
        self.assertEqual(code, 1, out)
        self.assertIn("que quedó a medias", out)
        self.assertTrue((self.half_way / "memory").exists())

    def test_one_that_was_done_when_it_was_cut_ends_without_a_page(self):
        self.cut()
        (self.half_way / "last").write_text("python3\n/srv/aps-conecta/x/informe.txt\n")
        (self.half_way / "uninstall/packages.sh").write_text(
            'echo "packages $*" >> "$(dirname "$0")/../../../calls"\n'
        )
        code, out, calls = self.open()
        self.assertEqual(code, 0, out)
        self.assertIn("packages last", calls)
        self.assertNotIn("systemd-run", calls)
        self.assertIn("El informe quedó en /srv/aps-conecta/x/informe.txt.", out)

    def test_a_page_that_cannot_start_leaves_nothing(self):
        (self.dir / "refused").touch()
        code, out, calls = self.open()
        self.assertEqual(code, 1, out)
        self.assertIn("No se desinstaló nada", out)
        self.assertFalse(self.folder.exists())
        self.assertNotIn("uninstall.py link", calls)

    def test_two_that_open_it_at_once_do_not_share_a_copy(self):
        self.folder.mkdir()
        code, out, calls = self.open()
        self.assertEqual(code, 1, out)
        self.assertIn("se está abriendo o cerrando", out)
        self.assertNotIn("systemd-run", calls)
        self.assertTrue(self.folder.exists())


class Offered(unittest.TestCase):
    def test_a_test_build_offers_the_uninstall_and_a_release_does_not(self):
        for tag, offers in (
            ("v0.0.0-ci.52036142827", True),
            ("v1.5.0", False),
            ("v1.5.0-rc.1", False),
            ("", False),
        ):
            r = subprocess.run([HERE / "offered.sh", tag], check=False)
            self.assertEqual(r.returncode == 0, offers, tag)


if __name__ == "__main__":
    unittest.main()
