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
# The keys of Euro-Office's connector the office step sets.
OFFICE_KEYS = (
    "defFormats",
    "editFormats",
    "sameTab",
    "enableSharing",
    "DocumentServerInternalUrl",
    "StorageUrl",
)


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
        for key in ("steps", "set", "timezone"):
            self.occ("config:app:delete", APP, key, check=False)
        for key in ("default_timezone", "logtimezone"):
            self.occ("config:system:delete", key, check=False)
        for key in OFFICE_KEYS:
            self.occ("config:app:delete", "eurooffice", key, check=False)

    def zone(self):
        return self.occ("config:system:get", "default_timezone", check=False).strip()

    def release(self, *steps, setting=None):
        """What a newer release brings: each step's file in lib/Steps and a higher version, run by Nextcloud's upgrade;
        a step sets the timezone to its own name, or `setting`'s PHP call when it gives one."""
        for step in steps:
            file = self.app / APP / "lib/Steps" / f"{step}.php"
            call = setting or f"system('default_timezone', '{step}')"
            file.write_text(
                "<?php use OCA\\ApsSuite\\Migration\\Settings;"
                f"return static fn (Settings $s) => $s->{call};"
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
            ["0001-timezone", "0002-office", "0004-first", "0005-second"],
            json.loads(self.occ("config:app:get", APP, "steps")),
        )

    def eurooffice(self, key):
        return self.occ("config:app:get", "eurooffice", key, check=False).strip()

    def test_a_fresh_instance_gets_the_office_settings(self):
        self.occ("aps_suite:steps")
        self.assertIn(
            "office", json.loads(self.occ("app:list", "--output=json"))["enabled"]
        )
        self.assertEqual(
            (
                self.eurooffice("sameTab"),
                self.eurooffice("enableSharing"),
                self.eurooffice("DocumentServerInternalUrl"),
                self.eurooffice("StorageUrl"),
                json.loads(self.eurooffice("defFormats")),
                json.loads(self.eurooffice("editFormats")),
            ),
            (
                "true",
                "false",
                "http://nextcloud-aio-eurooffice/",
                "http://nextcloud-aio-apache.nextcloud-aio:23973/",
                {"odt": True, "ods": True, "odp": True},
                {"odt": True, "ods": True, "odp": True},
            ),
        )

    def test_an_office_key_an_administrator_changed_is_kept_when_a_newer_step_sets_it(
        self,
    ):
        self.occ("aps_suite:steps")
        self.occ("config:app:set", "eurooffice", "sameTab", "--value=false")
        self.release("0006-office", setting="app('eurooffice', 'sameTab', 'true')")
        self.assertEqual("false", self.eurooffice("sameTab"))

    def test_an_untouched_office_key_moves_to_a_newer_step_value(self):
        self.occ("aps_suite:steps")
        self.release("0007-office", setting="app('eurooffice', 'sameTab', 'moved')")
        self.assertEqual("moved", self.eurooffice("sameTab"))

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
