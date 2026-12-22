# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Seam 2 (gestion-aio#302, Testing Decisions): «Administración de la suite» in a throwaway Nextcloud container,
reached only through occ and its OCS API, as an administrator and a staff member reach it. Docker runs on the machine
that runs this test; the container has a memory ceiling and is removed when the class ends. Run with
`python3 -I -B -m unittest discover -s aps/suite/seam`."""

import json
import os
import secrets
import subprocess
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

SUITE = Path(__file__).resolve().parents[1]
# Nextcloud 34.0.5, the version of the upstream image our thin image builds on (Containers/nextcloud/Dockerfile).
IMAGE = "nextcloud:34.0.5-apache@sha256:d8ad0b77c863611b9fab6e72a82a5d35fbcb218b660f9f20fec9941a50806281"
APP = "aps_suite"
OCS = "http://localhost/ocs/v2.php"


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
        cls.passwords = {"admin": secrets.token_hex(16)}
        docker(
            "run", "--detach", "--name", cls.name, "--memory", "1g",
            "--volume", f"{SUITE}:/var/www/html/custom_apps/{APP}:ro",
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
