# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Seam 2 (gestion-aio#302, Testing Decisions): «Administración de la suite» in a throwaway Nextcloud container,
reached only through occ and its OCS API, as an administrator and a staff member reach it. Docker runs on the machine
that runs this test; the container has a memory ceiling and is removed when the class ends. Run with
`python3 -I -B -m unittest discover -s aps/suite/seam`."""

import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

SUITE = Path(__file__).resolve().parents[1]
# An app's version element in appinfo/info.xml.
VERSION = r"<version>(\d+)\.(\d+)\.(\d+)<"

# Nextcloud 34.0.5, the version of the upstream image our thin image builds on (Containers/nextcloud/Dockerfile).
IMAGE = "nextcloud:34.0.5-apache@sha256:d8ad0b77c863611b9fab6e72a82a5d35fbcb218b660f9f20fec9941a50806281"
APP = "aps_suite"
OCS = "http://localhost/ocs/v2.php"
# The Centro answers the install hands to the suite app, and the app setting each one becomes.
CENTRE = {
    "centre_code": "999001",
    "centre_type": "CESFAM",
    "centre_comuna_cut": "13101",
    "centre_short_name": "CESFAM Los Castaños",
}
CENTRE_SETTINGS = {
    "centre_code": ("estadistica", "deis_code"),
    "centre_type": ("estadistica", "establishment_type"),
    "centre_comuna_cut": ("estadistica", "comuna_cut"),
    "centre_short_name": ("recursos_humanos", "establishment"),
}


def docker(*args, stdin=None, env=None, check=True):
    """What `docker <args>` printed, its secrets in `env` (named in args with -e, never valued there)."""
    return subprocess.run(
        ["docker", *args],
        input=stdin,
        env={**os.environ, **(env or {})},
        capture_output=True,
        text=True,
        check=check,
    ).stdout


class SuiteSeam(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.name = f"aps-suite-seam-{secrets.token_hex(4)}"
        # A copy the tests add steps to and bump the version of, as a newer release would; the container reads it.
        cls.app = Path(tempfile.mkdtemp(prefix="aps-suite-seam-"))
        cls.addClassCleanup(shutil.rmtree, cls.app)
        shutil.copytree(SUITE, cls.app / APP, ignore=shutil.ignore_patterns("seam"))
        cls.app.chmod(0o755)
        cls.passwords = {"admin": secrets.token_hex(16)}
        docker(
            "run", "--detach", "--name", cls.name, "--memory", "1g",
            "--volume", f"{cls.app / APP}:/var/www/html/custom_apps/{APP}:ro",
            "--env", "SQLITE_DATABASE=nextcloud", "--env", "NEXTCLOUD_ADMIN_USER=admin", "--env", "NEXTCLOUD_ADMIN_PASSWORD",
            IMAGE,
            env={"NEXTCLOUD_ADMIN_PASSWORD": cls.passwords["admin"]},
        )  # fmt: skip
        cls.addClassCleanup(docker, "rm", "--force", "--volumes", cls.name)
        # The entrypoint installs before it starts Apache: wait for both.
        cls.wait(
            lambda: "installed: true" in cls.occ("status", check=False) and cls.web_up()
        )
        # What the thin image's start does at every start: enable the app, then start Apache. The restart drops
        # the running Apache's cached list of enabled apps, which `occ` cannot reach.
        cls.occ("app:enable", APP)
        docker("restart", cls.name)
        cls.wait(cls.web_up)

    @classmethod
    def wait(cls, ready):
        deadline = time.monotonic() + 300
        while not ready():
            if time.monotonic() > deadline:
                raise TimeoutError("the throwaway Nextcloud was not ready within 300 s")
            time.sleep(5)

    @classmethod
    def web_up(cls):
        return "ok" == docker(
            "exec", cls.name, "curl", "--silent", "--fail", "--write-out", "ok",
            "--output", "/dev/null", "http://localhost/status.php", check=False,
        )  # fmt: skip

    @classmethod
    def occ(cls, *args, env=None, check=True):
        return docker(
            "exec",
            "--user",
            "www-data",
            *(f"--env={k}" for k in env or {}),
            cls.name,
            "php",
            "occ",
            *args,
            env=env,
            check=check,
        )

    @classmethod
    def ocs(cls, user, path):
        """The status and parsed body the OCS API answers `user` at `path`; the login goes in on curl's stdin."""
        login = f'user = "{user}:{cls.passwords[user]}"\n'
        out = docker(
            "exec", "--interactive", cls.name, "curl", "--silent", "--config", "-",
            "--header", "OCS-APIRequest: true", "--write-out", "\n%{http_code}",
            f"{OCS}{path}?format=json",
            stdin=login,
        )  # fmt: skip
        body, status = out.rsplit("\n", 1)
        return int(status), json.loads(body)["ocs"]["data"]

    @classmethod
    def staff(cls):
        """A fresh staff account, its password given to occ in its environment alone."""
        user = f"staff-{secrets.token_hex(4)}"
        cls.passwords[user] = secrets.token_hex(16)
        cls.occ(
            "user:add",
            "--password-from-env",
            user,
            env={"OC_PASS": cls.passwords[user]},
        )
        return user

    def setUp(self):
        for key in ("steps", "set", "timezone", *CENTRE):
            self.occ("config:app:delete", APP, key, check=False)
        for app, key in CENTRE_SETTINGS.values():
            self.occ("config:app:delete", app, key, check=False)
        for key in ("default_timezone", "logtimezone"):
            self.occ("config:system:delete", key, check=False)

    def zone(self):
        return self.occ("config:system:get", "default_timezone", check=False).strip()

    def release(self, *steps, sets="$s->system('default_timezone', '{step}')"):
        """What a newer release brings: each step's file in lib/Steps and a higher version, run by Nextcloud's upgrade;
        a step runs `sets`, by default the timezone set to its own name."""
        for step in steps:
            file = self.app / APP / "lib/Steps" / f"{step}.php"
            file.write_text(
                "<?php use OCA\\ApsSuite\\Migration\\Settings;"
                f"return static fn (Settings $s) => {sets.format(step=step)};"
            )
            self.addCleanup(file.unlink)
        info = self.app / APP / "appinfo/info.xml"
        text = info.read_text()
        info.write_text(
            re.sub(VERSION, lambda m: f"<version>{m[1]}.{m[2]}.{int(m[3]) + 1}<", text)
        )
        self.occ("upgrade")

    def test_a_fresh_instance_gets_the_default_timezone(self):
        self.occ("aps_suite:steps")
        self.assertEqual("America/Santiago", self.zone())

    def test_a_fresh_instance_gets_the_timezone_handed_to_the_suite_app(self):
        self.occ("config:app:set", APP, "timezone", "--value=America/Punta_Arenas")
        self.occ("aps_suite:steps")
        self.assertEqual(
            ("America/Punta_Arenas",) * 2,
            (self.zone(), self.occ("config:system:get", "logtimezone").strip()),
        )

    def test_an_untouched_instance_moves_to_a_newer_default(self):
        self.occ("aps_suite:steps")
        self.release("0002-newer")
        self.assertEqual("0002-newer", self.zone())

    def test_an_administrators_timezone_is_kept_when_a_newer_step_changes_the_default(
        self,
    ):
        self.occ("aps_suite:steps")
        self.occ("config:system:set", "default_timezone", "--value=Europe/Madrid")
        self.release("0003-newer")
        self.assertEqual("Europe/Madrid", self.zone())

    def test_an_instance_two_steps_behind_runs_both_pending_steps_in_order(self):
        self.occ("aps_suite:steps")
        self.release("0004-first", "0005-second")
        self.assertEqual("0005-second", self.zone())
        self.assertEqual(
            ["0001-timezone", "0002-establishment", "0004-first", "0005-second"],
            json.loads(self.occ("config:app:get", APP, "steps")),
        )

    def hand_over(self, **answers):
        for key, value in {**CENTRE, **answers}.items():
            self.occ("config:app:set", APP, key, f"--value={value}")

    def held(self):
        return {
            key: self.occ("config:app:get", app, name, check=False).strip()
            for key, (app, name) in CENTRE_SETTINGS.items()
        }

    def test_the_centre_handed_to_the_suite_app_becomes_the_apps_establishment_settings(
        self,
    ):
        self.hand_over()
        self.occ("aps_suite:steps")
        self.assertEqual(CENTRE, self.held())

    def test_an_administrators_establishment_setting_is_kept_when_a_newer_step_sets_it_again(
        self,
    ):
        self.hand_over()
        self.occ("aps_suite:steps")
        self.occ("config:app:set", "recursos_humanos", "establishment", "--value=Otro")
        self.release(
            "0006-newer", sets="$s->app('recursos_humanos', 'establishment', 'Nuevo')"
        )
        self.assertEqual({**CENTRE, "centre_short_name": "Otro"}, self.held())

    def test_an_untouched_establishment_setting_moves_to_a_newer_step_value(self):
        self.hand_over()
        self.occ("aps_suite:steps")
        self.release(
            "0007-newer", sets="$s->app('recursos_humanos', 'establishment', 'Nuevo')"
        )
        self.assertEqual({**CENTRE, "centre_short_name": "Nuevo"}, self.held())

    def test_a_server_with_no_centre_handed_over_keeps_its_establishment_settings(self):
        self.occ("config:app:set", "estadistica", "deis_code", "--value=999009")
        self.occ("aps_suite:steps")
        self.assertEqual("999009", self.held()["centre_code"])

    def test_a_code_that_is_not_six_digits_stops_the_step_and_sets_nothing(self):
        self.hand_over(centre_code="99905")
        self.occ("aps_suite:steps", check=False)
        self.assertEqual(set(), set(self.held().values()) - {""})
        self.assertEqual(
            ["0001-timezone"], json.loads(self.occ("config:app:get", APP, "steps"))
        )

    def test_the_app_is_enabled(self):
        self.assertIn(APP, json.loads(self.occ("app:list", "--output=json"))["enabled"])

    def test_the_app_is_named_administracion_de_la_suite(self):
        status, data = self.ocs("admin", f"/cloud/apps/{APP}")
        self.assertEqual(200, status)
        self.assertEqual("Administración de la suite", data["name"])

    def test_an_administrator_reads_the_version(self):
        status, data = self.ocs("admin", f"/apps/{APP}/api/v1/version")
        self.assertEqual(200, status)
        self.assertEqual(
            {"version": ET.parse(SUITE / "appinfo/info.xml").findtext("version")}, data
        )

    def test_a_staff_member_is_refused(self):
        status, _ = self.ocs(self.staff(), f"/apps/{APP}/api/v1/version")
        self.assertEqual(403, status)


if __name__ == "__main__":
    unittest.main()
