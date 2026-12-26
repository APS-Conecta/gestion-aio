# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Seam 2 (gestion-aio#302, Testing Decisions): «Administración de la suite» in a throwaway Nextcloud container,
reached only through occ, its OCS API and its pages in Chromium, as an administrator and a staff member reach it. Docker
runs on the machine that runs this test, with Playwright and its Chromium; the container has a memory ceiling and is
removed when the class ends. Run with `python3 -I -B -m unittest discover -s aps/suite/seam`."""

import base64
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import xml.etree.ElementTree as ET
from contextlib import contextmanager, suppress
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from playwright.sync_api import TimeoutError as NoAnswer
from playwright.sync_api import sync_playwright

SUITE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUITE.parent / "gates"))
import store

sys.path.insert(0, str(SUITE.parent / "provisionador"))
import brand

# An app's version element in appinfo/info.xml.
VERSION = r"<version>(\d+)\.(\d+)\.(\d+)<"

# The Nextcloud version our thin image ships, which test_the_seam_runs_the_version_the_thin_image_ships holds it to.
IMAGE = "nextcloud:34.0.7-apache@sha256:36d602920e7bea51b323869acfd1ea0293d9813b15496eab8ccbcb5ff21ae441"
APP = "aps_suite"
LOCALE = {
    "default_language": "es",
    "force_language": "es",
    "default_locale": "es_CL",
    "default_phone_region": "CL",
}
OCS = "http://localhost/ocs/v2.php"
# Each step the install ran itself before the step moved here, with the settings it left on a server: a system setting by
# its key and an app's by "app/key", each with the value the install set and one a person puts in its place.
MOVED = {
    "0001-timezone": {
        "default_timezone": ("America/Santiago", "Europe/Madrid"),
        "logtimezone": ("America/Santiago", "Europe/Madrid"),
    },
    "0002-jobs": {
        "core/backgroundjobs_mode": ("cron", "webcron"),
        "maintenance_window_start": (1, 5),
    },
    "0003-menu": {
        "side_menu/background-color": ("#654321", "#123456"),
        "side_menu/background-color-to": ("#654321", "#123456"),
    },
    "0004-office": {
        "office/enabled": ("yes", "no"),
        "eurooffice/defFormats": ('{"odt":true,"ods":true,"odp":true}', "{}"),
        "eurooffice/editFormats": ('{"odt":true,"ods":true,"odp":true}', "{}"),
        "eurooffice/sameTab": ("true", "false"),
        "eurooffice/enableSharing": ("false", "true"),
        "eurooffice/DocumentServerInternalUrl": (
            "http://nextcloud-aio-eurooffice/",
            "http://otro/",
        ),
        "eurooffice/StorageUrl": (
            "http://nextcloud-aio-apache.nextcloud-aio:23973/",
            "http://otro/",
        ),
    },
    "0006-locale": {
        "default_language": ("es", "en"),
        "force_language": ("es", "en"),
        "default_locale": ("es_CL", "es_ES"),
        "default_phone_region": ("CL", "ES"),
    },
    "0009-establishment": {
        "estadistica/deis_code": ("999001", "999009"),
        "estadistica/establishment_type": ("CESFAM", "SAPU"),
        "estadistica/comuna_cut": ("13101", "05201"),
        "recursos_humanos/establishment": ("CESFAM Los Castaños", "Otro"),
    },
}
# The same for the steps of the Safety list, which set their settings at every update, whatever a person put there.
SAFETY = {
    "0005-antivirus": {"files_antivirus/av_infected_action": ("delete", "only_log")},
    "0008-security": {
        "admin_audit/enabled": ("yes", "no"),
        "remember_login_cookie_lifetime": (0, 1296000),
    },
}
# What the suite set until the sessions step, which deletes it.
TIMED = {"session_lifetime": 900, "session_keepalive": False}
SESSIONS_STEP = "0013-sessions"
LIFETIME = 90  # seconds, a test's session_lifetime: an open page asks the server every 60 s at the most often
MENU_APP = "side_menu"
MENU_KEYS = ("background-color", "background-color-to")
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


def picked(table, pick):
    """Every setting of MOVED or SAFETY with its value `pick`: 0 the install's, 1 a person's."""
    return {
        name: values[pick] for step in table.values() for name, values in step.items()
    }


FRESH = (
    "/tmp/fresh"  # in the container: the fresh instance's database and configuration
)
SEARCH_APP = "fulltextsearch"
SEARCH_ENGINE_APP = "fulltextsearch_elasticsearch"
SEARCH_STEP = "0010-search.php"
NAMES_JOB = "OCA\\ApsSuite\\BackgroundJob\\IndexNames"
INDEX_RUNS = "/tmp/fulltextsearch-index-runs"  # in the container: a line for each run of the stand-in's index command
STAND_IN_INFO = """<?xml version="1.0"?>
<info><id>fulltextsearch</id><name>Full text search</name><summary>Stand-in</summary><description>Stand-in</description>
<version>1.0.0</version><licence>agpl</licence><author>APS Conecta</author><namespace>FullTextSearch</namespace>
<category>search</category><dependencies><nextcloud min-version="34" max-version="34"/></dependencies>
<commands><command>OCA\\FullTextSearch\\Command\\Index</command></commands></info>"""
STAND_IN_INDEX = f"""<?php
namespace OCA\\FullTextSearch\\Command;
use Symfony\\Component\\Console\\Command\\Command;
use Symfony\\Component\\Console\\Input\\InputInterface;
use Symfony\\Component\\Console\\Input\\InputOption;
use Symfony\\Component\\Console\\Output\\OutputInterface;
class Index extends Command {{
	protected function configure(): void {{
		$this->setName('fulltextsearch:index')->addOption('no-readline', null, InputOption::VALUE_NONE);
	}}
	protected function execute(InputInterface $input, OutputInterface $output): int {{
		return false === file_put_contents('{INDEX_RUNS}', "run\\n", FILE_APPEND) ? 1 : 0;
	}}
}}
"""
# The teams as the install hands them to the suite app: a program has no Team group.
TEAMS = [
    {"id": "sector-norte", "name": "Sector Norte", "group": "team-norte"},
    {"id": "prog-cardiovascular", "name": "Programa Cardiovascular", "group": None},
    {"id": "unidad-some", "name": "SOME", "group": "team-some"},
]
GROUPS = "lib/groups.json"  # in the suite app: its fixed groups
# AIO's folder of trusted CAs, as it mounts it in Nextcloud, and the variable that says it holds some.
CACERTS = "/usr/local/share/ca-certificates"


HOST = "host.docker.internal"  # how the throwaway Nextcloud reaches this test's AIO stand-in
SETTINGS = {
    "daily_backup_time": "06:00",
    "automatic_updates": True,
    "daily_backup": True,
}


@contextmanager
def aio_stand_in(address, token, seen, answer=SETTINGS, redirect=None):
    """What AIO's settings route answers: `answer` (SETTINGS) to the token in the X-APS-Token header, 401 to any other; each
    request's path and token header go in `seen`. Serves plain http on `address`, a (host, port), as AIO's private listener does.
    With `redirect` it sends every request there instead."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.path, self.headers.get("X-APS-Token")))
            right = self.headers.get("X-APS-Token") == token
            body = json.dumps(answer).encode() if right and not redirect else b""
            self.send_response(302 if redirect else 200 if right else 401)
            if redirect:
                self.send_header("Location", redirect)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    with listening(address, Handler):
        yield


class Engine:
    """A stand-in for Elasticsearch with the index of vanilla's app: `terms` holds each document's name as the index
    stores it, whole. Its analyzer «keyword» leaves a name as written until the index's settings redefine it, which
    Elasticsearch takes only on a closed index; `_update_by_query` stores once more the names its regexp matches, all
    of them or, with `cut`, the first alone before it fails."""

    NAMES = ("Protocolo de prueba.pdf", "sector/ÁREA de salud.odt", "acta.odt")

    def __init__(self):
        self.terms, self.asked = list(self.NAMES), []
        self.analyzers, self.open, self.cut = {"analyzer": {}}, True, False
        self.password = secrets.token_hex(16)

    def answer(self, action, body):
        """The status and body of one request."""
        self.asked.append(action)
        if action in ("_open", "_close"):
            self.open = action == "_open"
        elif action == "_settings" and body:
            if self.open:
                return 400, {"error": "Can't update non dynamic setting(s)"}
            self.analyzers |= body["analysis"]["analyzer"]
        elif action == "_settings":
            settings = {"index": {"analysis": {"analyzer": self.analyzers}}}
            return 200, {"nextcloud-aio": {"settings": settings}}
        elif not self.open:
            return 400, {"error": "index_closed_exception"}
        elif action == "_update_by_query":
            lower = "lowercase" in self.analyzers.get("keyword", {}).get("filter", [])
            wanted = body["query"]["regexp"]["title"]
            for place, term in enumerate(self.terms):
                if re.fullmatch(wanted, term):
                    self.terms[place] = term.lower() if lower else term
                    if self.cut:
                        return 500, {"error": "cut"}
        else:
            return 404, {"error": f"unknown request {action}"}
        return 200, {"acknowledged": True}

    @contextmanager
    def serving(self):
        """Its address, with its login, as vanilla's app holds it."""
        engine = self
        login = base64.b64encode(f"elastic:{self.password}".encode()).decode()

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                sent = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                index, action = self.path.partition("?")[0].strip("/").split("/")
                status, answer = 401, {"error": "security_exception"}
                if self.headers.get("Authorization") == f"Basic {login}":
                    status, answer = 404, {"error": "index_not_found_exception"}
                    if index == "nextcloud-aio":
                        status, answer = engine.answer(
                            action, json.loads(sent) if sent else None
                        )
                body = json.dumps(answer).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_PUT = do_POST

            def log_message(self, *args):
                pass

        with listening((bridge_gateway(), 0), Handler) as port:
            yield f"http://elastic:{self.password}@{HOST}:{port}"


@contextmanager
def listening(address, handler):
    """The port of an HTTP server at `address`, a (host, port), while it answers with `handler`."""
    server = HTTPServer(address, handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()


def bridge_gateway():
    """The docker bridge's gateway, where `host-gateway` points a container: the one address the stand-in listens on."""
    return docker(
        "network", "inspect", "bridge", "--format", "{{(index .IPAM.Config 0).Gateway}}"
    ).strip()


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


class Seam(unittest.TestCase):
    """The throwaway Nextcloud of a test class, and what its tests do with it."""

    @classmethod
    def setUpClass(cls):
        cls.name = f"aps-suite-seam-{secrets.token_hex(4)}"
        # A copy the tests add steps to and bump the version of, as a newer release would; the container reads it.
        cls.app = Path(tempfile.mkdtemp(prefix="aps-suite-seam-"))
        cls.addClassCleanup(shutil.rmtree, cls.app)
        shutil.copytree(
            SUITE, cls.app / APP, ignore=shutil.ignore_patterns("seam", SEARCH_STEP)
        )
        # A stand-in for full-text search, whose index command records each run (vanilla's app is not in the image).
        stand_in = cls.app / SEARCH_APP
        (stand_in / "appinfo").mkdir(parents=True)
        (stand_in / "lib/Command").mkdir(parents=True)
        (stand_in / "appinfo/info.xml").write_text(STAND_IN_INFO)
        (stand_in / "lib/Command/Index.php").write_text(STAND_IN_INDEX)
        cls.app.chmod(0o755)
        cls.passwords = {"admin": secrets.token_hex(16)}
        cls.aio_token = secrets.token_hex(24)
        with socket.socket() as free:
            free.bind((bridge_gateway(), 0))
            cls.aio_address = free.getsockname()
        cls.aio_seen = []
        docker(
            "run", "--detach", "--name", cls.name, "--memory", "1g",
            "--add-host", f"{HOST}:host-gateway",
            "--env", f"APS_AIO_API=http://{HOST}:{cls.aio_address[1]}", "--env", "AIO_TOKEN",
            "--volume", f"{cls.app / APP}:/var/www/html/custom_apps/{APP}:ro",
            "--volume", f"{cls.app / SEARCH_APP}:/var/www/html/custom_apps/{SEARCH_APP}:ro",
            "--env", "TRUSTED_CACERTS_DIR=" + CACERTS,
            "--env", "SQLITE_DATABASE=nextcloud", "--env", "NEXTCLOUD_ADMIN_USER=admin", "--env", "NEXTCLOUD_ADMIN_PASSWORD",
            IMAGE,
            env={"NEXTCLOUD_ADMIN_PASSWORD": cls.passwords["admin"], "AIO_TOKEN": cls.aio_token},
        )  # fmt: skip
        cls.addClassCleanup(docker, "rm", "--force", "--volumes", cls.name)
        # The entrypoint installs before it starts Apache: wait for both.
        cls.wait(
            lambda: "installed: true" in cls.occ("status", check=False) and cls.web_up()
        )
        # What the thin image's start does at every start: enable the app, then start Apache. The restart drops
        # the running Apache's cached list of enabled apps, which `occ` cannot reach.
        cls.occ("app:enable", APP)
        # Apache would answer from the last test's app settings for 3 s after setUp puts the fresh database back.
        cls.occ(
            "config:system:set", "cache_app_config", "--type=boolean", "--value=false"
        )
        docker("restart", cls.name)
        cls.wait(cls.web_up)
        docker(
            "exec", cls.name, "sh", "-c",
            f"mkdir {FRESH} && cp -a config/config.php data/nextcloud.db* {FRESH}/",
        )  # fmt: skip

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
    def ocs(cls, user, path, *request):
        """The status and parsed body the OCS API answers `user` at `path`, a GET unless `request`, curl's options, says
        otherwise; the login goes in on curl's stdin."""
        login = f'user = "{user}:{cls.passwords[user]}"\n'
        out = docker(
            "exec", "--interactive", cls.name, "curl", "--silent", "--config", "-",
            "--header", "OCS-APIRequest: true", "--write-out", "\n%{http_code}",
            *request, f"{OCS}{path}?format=json",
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
        """Each test starts from the fresh instance, whose app is at its own version and holds no search step."""
        shutil.copy(SUITE / "appinfo/info.xml", self.app / APP / "appinfo/info.xml")
        (self.app / APP / "lib/Steps" / SEARCH_STEP).unlink(missing_ok=True)
        docker(
            "exec", self.name, "sh", "-c",
            f"rm -rf {INDEX_RUNS} config/config.php data/nextcloud.db* data/files_external data/nextcloud.log"
            f" && cp -a {FRESH}/config.php config/ && cp -a {FRESH}/nextcloud.db* data/",
        )  # fmt: skip

    def put_back(self):
        """The settings Nextcloud's log says the suite put back, each entry with its time, in name order."""
        log = docker(
            "exec", self.name, "sh", "-c", "cat data/nextcloud.log 2>/dev/null; true"
        )
        said = []
        for entry in map(json.loads, log.splitlines()):
            if found := re.match("La suite volvió a poner «(.*?)»", entry["message"]):
                self.assertTrue(entry["time"])
                said.append(found[1])
        return sorted(said)

    def search_step(self):
        """The suite's own search step joins the app's copy, as the image carries it, and full-text search its engine."""
        shutil.copy(SUITE / "lib/Steps" / SEARCH_STEP, self.app / APP / "lib/Steps")
        engine = Engine()
        for key, value in {
            "elastic_host": self.enterContext(engine.serving()),
            "elastic_index": "nextcloud-aio",
        }.items():
            self.occ("config:app:set", SEARCH_ENGINE_APP, key, f"--value={value}", "--lazy")  # fmt: skip
        return engine

    def tick(self, job):
        """Runs a job of the suite app once, at once."""
        self.occ("background-job:execute", "--force-execute", self.job(job), check=False)  # fmt: skip

    def job(self, job):
        jobs = json.loads(self.occ("background-job:list", "--output=json"))
        [id] = [each["id"] for each in jobs if each["class"] == job]
        return id

    def indexed(self):
        """How many times the index command ran."""
        return docker(
            "exec", self.name, "sh", "-c", f"cat {INDEX_RUNS} 2>/dev/null; true"
        ).count("run")

    def zone(self):
        return self.occ("config:system:get", "default_timezone", check=False).strip()

    def step(self, name, runs):
        """A step of the app's copy, which runs the PHP expression `runs`."""
        file = self.app / APP / "lib/Steps" / f"{name}.php"
        file.write_text(
            "<?php use OCA\\ApsSuite\\Migration\\Settings;"
            f"return static fn (Settings $s) => {runs};"
        )
        self.addCleanup(file.unlink)

    def release(self, *steps, sets="$s->system('default_timezone', '{step}')"):
        """What a newer release brings: each step's file in lib/Steps and a higher version, run by Nextcloud's upgrade;
        a step runs the PHP expression `sets`, by default the timezone set to its own name."""
        for step in steps:
            self.step(step, sets.replace("{step}", step))
        info = self.app / APP / "appinfo/info.xml"
        text = info.read_text()
        info.write_text(
            re.sub(VERSION, lambda m: f"<version>{m[1]}.{m[2]}.{int(m[3]) + 1}<", text)
        )
        return self.occ("upgrade")

    def hand_over(self, **answers):
        for key, value in {**CENTRE, **answers}.items():
            self.occ("config:app:set", APP, key, f"--value={value}")

    def put(self, settings):
        for name, value in settings.items():
            app, _, key = name.rpartition("/")
            if app:
                self.occ("config:app:set", app, key, f"--value={value}")
            else:
                kind = {bool: "boolean", int: "integer", str: "string"}[type(value)]
                value = str(value).lower() if kind == "boolean" else value
                self.occ("config:system:set", key, f"--type={kind}", f"--value={value}")

    def assert_held(self, settings):
        listed = json.loads(self.occ("config:list"))
        for name, value in settings.items():
            app, _, key = name.rpartition("/")
            held = listed["apps"].get(app, {}) if app else listed["system"]
            with self.subTest(name):
                self.assertEqual(value, held.get(key))

    def reload_apache(self):
        # Apache's opcache holds config.php for 60 s after occ writes it.
        docker("exec", self.name, "apache2ctl", "graceful")
        self.wait(self.web_up)

    def menu(self):
        return tuple(
            self.occ("config:app:get", MENU_APP, key, check=False).strip()
            for key in MENU_KEYS
        )

    def warning(self, check="FailedSteps", env=None):
        """What «Vista general» tells an administrator from a check of the suite app's: its severity and its text."""
        checks = json.loads(
            self.occ("setupchecks", "--output=json", env=env, check=False)
        )
        check = checks["system"][f"OCA\\ApsSuite\\SetupChecks\\{check}"]
        return check["severity"], check["description"] or ""


class SuiteSeam(Seam):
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

    def test_a_fresh_instance_gets_the_antivirus_deleting_what_it_finds_infected(self):
        self.occ(
            "config:app:set",
            "files_antivirus",
            "av_infected_action",
            "--value=only_log",
        )
        self.occ("aps_suite:steps")
        self.assertEqual(
            "delete",
            self.occ("config:app:get", "files_antivirus", "av_infected_action").strip(),
        )

    def test_a_fresh_instance_gets_spanish_with_chiles_formats(self):
        self.occ("aps_suite:steps")
        self.assertEqual(
            LOCALE,
            {key: self.occ("config:system:get", key).strip() for key in LOCALE},
        )

    def test_an_administrators_locale_is_kept_through_an_update(self):
        self.occ("aps_suite:steps")
        self.occ("config:system:set", "default_locale", "--value=es_ES")
        self.occ("config:app:delete", APP, "steps")
        self.release()
        self.assertEqual(
            "es_ES", self.occ("config:system:get", "default_locale").strip()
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
        self.search_step()
        self.occ("app:enable", SEARCH_APP)
        self.run_steps()
        self.release("0004-first", "0005-second")
        self.assertEqual("0005-second", self.zone())
        self.assertEqual(
            [
                "0001-timezone",
                "0002-jobs",
                "0003-menu",
                "0004-office",
                "0006-locale",
                "0007-certificates",
                "0009-establishment",
                "0010-search",
                SESSIONS_STEP,
                "0004-first",
                "0005-second",
            ],
            json.loads(self.occ("config:app:get", APP, "steps")),
        )

    def test_the_seam_runs_the_version_the_thin_image_ships(self):
        status = json.loads(self.occ("status", "--output=json"))
        self.assertEqual(
            store.nextcloud_version(SUITE.parents[1]), status["versionstring"]
        )

    def test_a_fresh_instance_gets_cron_and_the_night_maintenance_window(self):
        self.occ("aps_suite:steps")
        self.assertEqual(
            ("cron", "1"),
            (
                self.occ("config:app:get", "core", "backgroundjobs_mode").strip(),
                self.occ("config:system:get", "maintenance_window_start").strip(),
            ),
        )

    def test_an_administrators_maintenance_window_is_kept_when_a_newer_step_sets_it(
        self,
    ):
        self.occ("aps_suite:steps")
        self.occ(
            "config:system:set",
            "maintenance_window_start",
            "--type=integer",
            "--value=5",
        )
        self.release("0006-window", sets="$s->system('maintenance_window_start', 3)")
        self.assertEqual(
            "5", self.occ("config:system:get", "maintenance_window_start").strip()
        )

    def test_an_untouched_maintenance_window_moves_to_a_newer_step_value(self):
        self.occ("aps_suite:steps")
        self.release("0007-window", sets="$s->system('maintenance_window_start', 3)")
        self.assertEqual(
            "3", self.occ("config:system:get", "maintenance_window_start").strip()
        )

    def run_steps(self):
        """What the install and the one command do: hand the answers over, then run the pending steps."""
        self.hand_over(menu_color="#654321")
        self.occ("aps_suite:steps")

    def upgraded(self, settings):
        """A server the install's own steps set up, before any step ran here, holding `settings`: AIO's night brings the
        steps, with no answers, and then the one command hands the answers over and runs them."""
        self.put(settings)
        self.release()
        self.run_steps()

    def test_an_upgraded_server_keeps_every_setting_a_person_changed(self):
        self.upgraded(picked(MOVED, 1))
        self.assert_held(picked(MOVED, 1))

    def test_an_upgraded_server_gets_every_safety_setting_back(self):
        self.upgraded(picked(SAFETY, 1))
        self.assert_held(picked(SAFETY, 0))

    def test_an_upgraded_servers_untouched_settings_stay_and_move_with_a_newer_step(
        self,
    ):
        self.upgraded(picked(MOVED, 0))
        self.assert_held(picked(MOVED, 0))
        moves = []
        for name, newer in picked(MOVED, 1).items():
            app, _, key = name.rpartition("/")
            call = f"app('{app}', '{key}'" if app else f"system('{key}'"
            moves.append(f"$s->{call}, {json.dumps(newer, ensure_ascii=False)})")
        self.release("0098-newer", sets=f"[{', '.join(moves)}]")
        self.assert_held(picked(MOVED, 1))

    def test_an_update_sets_the_safety_list_again_says_so_and_keeps_every_other_change(
        self,
    ):
        self.run_steps()
        self.assertEqual([], self.put_back(), "an install puts nothing back")
        self.put({**picked(MOVED, 1), **picked(SAFETY, 1)})
        held = {**picked(MOVED, 1), **picked(SAFETY, 0)}
        self.release()
        self.assert_held(held)
        self.assertEqual(sorted(picked(SAFETY, 0)), self.put_back())
        self.release()
        self.run_steps()
        self.assert_held(held)
        self.assertEqual(sorted(picked(SAFETY, 0)), self.put_back(), "all was in place")

    def test_a_safety_value_a_newer_release_changes_is_not_said_to_be_put_back(self):
        self.run_steps()
        self.release(
            "0098-newer", sets="$s->enforceSystem('remember_login_cookie_lifetime', 60)"
        )
        self.assert_held({"remember_login_cookie_lifetime": 60})
        self.assertEqual([], self.put_back())

    def test_a_server_whose_safety_steps_ran_once_gets_its_safety_list_back(self):
        """A build before this list ran its steps once: their ids are kept, and no record of the values they set."""
        self.run_steps()
        ran = json.loads(self.occ("config:app:get", APP, "steps"))
        ran = json.dumps(sorted({*ran, *SAFETY}))
        self.occ("config:app:set", APP, "steps", f"--value={ran}")
        self.occ("config:app:delete", APP, "set")
        self.put(picked(SAFETY, 1))
        self.release()
        self.assert_held(picked(SAFETY, 0))
        self.assertEqual(sorted(picked(SAFETY, 0)), self.put_back())

    def test_a_fresh_instance_paints_the_menu_in_the_colour_handed_to_the_suite_app(
        self,
    ):
        self.occ("config:app:set", APP, "menu_color", "--value=#2468ac")
        self.occ("aps_suite:steps")
        self.assertEqual(("#2468ac",) * 2, self.menu())

    def test_an_administrators_menu_colour_is_kept_when_a_newer_step_changes_it(self):
        self.occ("config:app:set", APP, "menu_color", "--value=#2468ac")
        self.occ("aps_suite:steps")
        self.occ("config:app:set", MENU_APP, "background-color", "--value=#123456")
        self.release(
            "0090-newer-menu",
            sets="$s->app('side_menu', 'background-color', '#abcdef')",
        )
        self.assertEqual("#123456", self.menu()[0])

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
        self.release("0006-office", sets="$s->app('eurooffice', 'sameTab', 'true')")
        self.assertEqual("false", self.eurooffice("sameTab"))

    def test_an_untouched_office_key_moves_to_a_newer_step_value(self):
        self.occ("aps_suite:steps")
        self.release("0007-office", sets="$s->app('eurooffice', 'sameTab', 'moved')")
        self.assertEqual("moved", self.eurooffice("sameTab"))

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
        self.assertNotIn(
            "0009-establishment", json.loads(self.occ("config:app:get", APP, "steps"))
        )

    def ran(self):
        """The ids of the steps that ran."""
        return json.loads(self.occ("config:app:get", APP, "steps"))

    def test_a_step_that_fails_holds_back_no_later_step_and_alone_runs_again(self):
        self.step(
            "0000-broken",
            "$s->answer('mended', '') === '' ? throw new \\Error('Sin arreglo.') : true",
        )
        self.step(
            "0099-counted",
            "$s->enforceApp('aps_suite', 'counted', $s->answer('counted', '') . 'x')",
        )
        for _ in range(2):
            with self.assertRaises(subprocess.CalledProcessError) as red:
                self.run_steps()
            self.assertIn(
                "El paso «0000-broken» falló: Sin arreglo.\n", red.exception.stdout
            )
            self.assertEqual(
                ["El paso «0000-broken» falló: Sin arreglo."],
                json.loads(
                    self.occ("config:app:get", APP, "failed", "--default-value=[]")
                ),
                "what the wizard reads",
            )
            self.assertEqual(
                [
                    *sorted({**MOVED, "0007-certificates": {}}),
                    SESSIONS_STEP,
                    "0099-counted",
                ],
                self.ran(),
            )
        logged = [
            json.loads(line)
            for line in docker(
                "exec", self.name, "cat", "data/nextcloud.log"
            ).splitlines()
        ]
        self.assertIn(
            (APP, "El paso «0000-broken» falló: Sin arreglo."),
            [(entry["app"], entry["message"]) for entry in logged],
        )
        self.occ("config:app:set", APP, "mended", "--value=yes")
        self.run_steps()
        self.assertIn("0000-broken", self.ran())
        self.assertEqual("x", self.occ("config:app:get", APP, "counted").strip())
        self.assertEqual(("success", ""), self.warning())

    def test_nextcloud_starts_when_steps_fail_during_an_update_and_an_administrator_sees_them(
        self,
    ):
        self.step("0000-error", "throw new \\Error('Sin arreglo.')")
        self.step("0000-exception", "throw new \\RuntimeException()")
        self.step("0000-occ", "$s->occ('aps_suite:missing')")
        upgrade = self.release()
        status = json.loads(self.occ("status", "--output=json"))
        self.assertEqual(
            (False, False), (status["maintenance"], status["needsDbUpgrade"])
        )
        self.assertEqual(200, self.ocs("admin", f"/apps/{APP}/api/v1/version")[0])
        self.assertEqual("America/Santiago", self.zone(), "the later steps ran")
        severity, text = self.warning()
        self.assertEqual("error", severity)
        for failure in (
            "El paso «0000-error» falló: Sin arreglo.",
            "El paso «0000-exception» falló: RuntimeException.",
            "El paso «0000-occ» falló: Nextcloud no pudo completar «occ aps_suite:missing».",
        ):
            self.assertIn(failure, text)
            self.assertIn(f"Repair warning: {failure}", upgrade)

    def test_a_fresh_instance_builds_the_search_index_once_the_search_apps_are_on(self):
        self.search_step()
        self.occ("aps_suite:steps")
        self.assertEqual(
            (0, False),
            (self.indexed(), "0010-search" in self.ran()),
            "the step waits while the search apps are off",
        )
        self.occ("app:enable", SEARCH_APP)
        self.occ("aps_suite:steps")
        self.assertEqual(
            (1, True),
            (self.indexed(), "0010-search" in self.ran()),
        )

    def test_an_update_does_not_build_the_search_index_again(self):
        self.search_step()
        self.occ("app:enable", SEARCH_APP)
        self.occ("aps_suite:steps")
        self.release("0003-newer")
        self.occ("aps_suite:steps")
        self.assertEqual(
            (1, "0003-newer"),
            (self.indexed(), self.zone()),
            "the newer step ran and the index was not built again",
        )

    def test_an_upgraded_server_does_not_build_the_index_its_install_built(self):
        self.search_step()
        self.occ("app:enable", SEARCH_APP)
        self.occ("config:app:set", APP, "search_index", "--value=built")
        self.occ("aps_suite:steps")
        self.assertEqual((0, True), (self.indexed(), "0010-search" in self.ran()))

    def test_a_step_waiting_for_the_search_apps_does_not_hold_back_the_next_one(self):
        self.search_step()
        self.occ("aps_suite:steps")
        self.release("0003-newer")
        self.assertEqual(
            ("0003-newer", False),
            (self.zone(), "0010-search" in self.ran()),
            "the search step stays pending and the newer step runs",
        )

    def test_an_upgrade_leaves_the_search_index_to_the_steps_command(self):
        self.search_step()
        self.occ("aps_suite:steps")
        self.occ("app:enable", SEARCH_APP)
        self.release("0003-newer")
        self.assertEqual(
            (0, "0003-newer"),
            (self.indexed(), self.zone()),
            "the upgrade runs in maintenance mode and builds no index",
        )
        self.occ("aps_suite:steps")
        self.assertEqual(
            (1, True),
            (
                self.indexed(),
                "0010-search" in self.ran(),
            ),
        )

    def test_the_first_search_index_holds_each_name_in_lower_case(self):
        engine = self.search_step()
        self.occ("app:enable", SEARCH_APP)
        self.occ("aps_suite:steps")
        self.assertEqual(
            (1, [name.lower() for name in Engine.NAMES], True),
            (self.indexed(), engine.terms, engine.open),
        )

    def a_server_with_an_index(self, hours):
        """The engine of a server whose index was there before its update, `hours` after its night window opened."""
        engine = self.search_step()
        self.occ("app:enable", SEARCH_APP)
        self.occ("config:app:set", APP, "search_index", "--value=built")
        self.occ("background-job:delete", self.job(NAMES_JOB))
        self.release()  # the update that brings the job
        self.occ("aps_suite:steps")
        self.night(hours)
        return engine

    def night(self, hours):
        opens = (time.gmtime().tm_hour - hours) % 24
        self.occ("config:system:set", "maintenance_window_start", "--type=integer", f"--value={opens}")  # fmt: skip

    def test_an_index_a_server_has_is_repaired_once_by_the_job_and_only_at_night(self):
        engine = self.a_server_with_an_index(hours=5)
        self.tick(NAMES_JOB)
        self.assertEqual([], engine.asked, "nothing by day, nor in the update")
        self.night(2)
        for _ in range(2):
            self.tick(NAMES_JOB)
        self.assertEqual(
            ([name.lower() for name in Engine.NAMES], True, 1),
            (engine.terms, engine.open, engine.asked.count("_close")),
        )

    def test_a_repair_that_is_cut_goes_on_at_the_next_run(self):
        engine = self.a_server_with_an_index(hours=2)
        engine.cut = True
        self.tick(NAMES_JOB)
        self.assertEqual(["protocolo de prueba.pdf", *Engine.NAMES[1:]], engine.terms)
        log = docker("exec", self.name, "cat", "data/nextcloud.log")
        self.assertIn("Error while running background job", log)
        self.assertNotIn(engine.password, log)
        engine.cut, engine.open = False, False  # cut with the index closed too
        self.tick(NAMES_JOB)
        self.assertEqual(
            ([name.lower() for name in Engine.NAMES], True),
            (engine.terms, engine.open),
        )

    def test_the_repair_waits_for_the_search_apps(self):
        engine = self.a_server_with_an_index(hours=2)
        self.occ("app:disable", SEARCH_APP)
        self.tick(NAMES_JOB)
        self.assertEqual([], engine.asked)

    def ca(self, directory):
        """A new root certificate in `directory` of the container, named as its file: its name."""
        name = f"seam-{secrets.token_hex(4)}.crt"
        path = f"{directory}/{name}"
        docker(
            "exec", self.name, "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
            "-keyout", "/dev/null", "-out", path, "-subj", f"/CN={name}", "-days", "2",
        )  # fmt: skip
        self.addCleanup(docker, "exec", self.name, "rm", "-f", path)
        self.addCleanup(self.occ, "security:certificates:remove", name, check=False)
        return name

    def trusted(self):
        return self.occ("security:certificates")

    def test_the_issuers_aio_trusts_are_imported(self):
        issuer = self.ca(CACERTS)
        self.occ("aps_suite:steps")
        self.assertIn(issuer, self.trusted())

    def test_a_missing_issuer_is_added_again_and_an_administrators_certificate_is_kept(
        self,
    ):
        kept, missing = self.ca(CACERTS), self.ca(CACERTS)
        administrators = self.ca("/tmp")
        self.occ("aps_suite:steps")
        self.occ("security:certificates:import", f"/tmp/{administrators}")
        self.occ("security:certificates:remove", missing)
        self.occ("config:app:delete", APP, "steps")
        self.occ("aps_suite:steps")
        for name in (kept, missing, administrators):
            self.assertIn(name, self.trusted())

    def test_an_upgraded_server_holds_the_issuer_its_install_imported_once(self):
        issuer = self.ca(CACERTS)
        self.occ("security:certificates:import", f"{CACERTS}/{issuer}")
        self.occ("aps_suite:steps")
        self.assertEqual(
            1,
            [
                c["name"]
                for c in json.loads(self.occ("security:certificates", "--output=json"))
            ].count(issuer),
        )

    def test_no_issuer_is_imported_when_aio_holds_no_folder_of_trusted_CAs(self):
        issuer = self.ca(CACERTS)
        self.occ("aps_suite:steps", env={"TRUSTED_CACERTS_DIR": ""})
        self.assertNotIn(issuer, self.trusted())

    def groups(self):
        """Each group's display name, by its id, without Nextcloud's own."""
        listed = json.loads(self.occ("group:list", "--info", "--output=json"))
        return {
            group: info["displayName"]
            for group, info in listed.items()
            if group != "admin"
        }

    def run_groups(self, teams=TEAMS):
        """What a run of the wizard does with the teams «Equipos» declares."""
        self.hand_over(teams=json.dumps(teams))
        self.occ("aps_suite:steps")

    def rename(self, group, name):
        """An administrator gives the group another name in «Cuentas»."""
        status, _ = self.ocs(
            "admin", f"/cloud/groups/{group}", "--request", "PUT",
            "--data-urlencode", "key=displayname", "--data-urlencode", f"value={name}",
        )  # fmt: skip
        self.assertEqual((200, name), (status, self.groups()[group]))

    def release_groups(self, **names):
        """A newer release whose fixed groups have these names, by id, an added group's among them."""
        file = self.app / APP / GROUPS
        self.addCleanup(shutil.copy, SUITE / GROUPS, file)
        fixed = json.loads(file.read_text())
        for group, name in names.items():
            fixed[group.replace("_", "-")] = {"name": name}
        file.write_text(json.dumps(fixed))
        self.release()

    def test_a_fresh_instance_gets_the_fixed_groups_and_a_group_per_sector_and_unidad(
        self,
    ):
        self.run_groups()
        groups = self.groups()
        self.assertEqual(
            {
                "all-staff": "Todo el personal",
                "service-accounts": "Cuentas de servicio",
                "cargo-accounts": "Cargos",
                "cat-jefaturas": "Jefaturas",
                "cat-clinicos": "Clínicos",
                "cat-tecnicos": "Técnicos",
                "cat-administrativos": "Administrativos",
                "team-norte": "Sector Norte",
                "team-some": "SOME",
            },
            {g: name for g, name in groups.items() if not g.startswith("role-")},
        )
        self.assertEqual(
            (43, "Director/a de CESFAM", "Médico General / de Familia"),
            (
                sum(group.startswith("role-") for group in groups),
                groups["role-director-cesfam"],
                groups["role-medico"],
            ),
        )

    def test_a_server_with_no_centre_handed_over_gets_no_group(self):
        self.occ("aps_suite:steps")
        self.assertEqual({}, self.groups())

    def test_a_group_name_an_administrator_changed_outlives_an_update_and_a_rerun(self):
        self.run_groups()
        self.rename("role-medico", "Médicos")
        self.rename("team-norte", "Equipo Norte")
        self.release_groups(role_medico="Médico/a")
        self.run_groups()
        groups = self.groups()
        self.assertEqual(
            ("Médicos", "Equipo Norte"), (groups["role-medico"], groups["team-norte"])
        )

    def test_a_missing_group_is_made_again_on_an_update(self):
        self.run_groups()
        made = self.groups()
        self.rename("role-medico", "Médicos")
        self.occ("group:delete", "role-medico")
        self.occ("group:delete", "team-norte")
        self.release()
        self.assertEqual(made, self.groups())

    def test_an_update_brings_a_releases_new_group_and_new_name_to_an_untouched_server(
        self,
    ):
        self.run_groups()
        made = self.groups()
        self.release_groups(role_medico="Médico/a", role_nuevo="Cargo nuevo")
        self.assertEqual(
            {**made, "role-medico": "Médico/a", "role-nuevo": "Cargo nuevo"},
            self.groups(),
        )

    def test_a_team_declared_in_a_later_run_of_the_wizard_gets_its_group(self):
        self.run_groups()
        made = self.groups()
        dental = {"id": "unidad-dental", "name": "Dental", "group": "team-dental"}
        self.run_groups([*TEAMS, dental])
        self.assertEqual({**made, "team-dental": "Dental"}, self.groups())

    def test_an_upgraded_server_keeps_the_group_name_a_person_changed_before_the_step_moved(
        self,
    ):
        self.occ("group:add", "--display-name=Médicos", "role-medico")
        self.occ("group:add", "--display-name=Enfermera/o", "role-enfermeria")
        self.run_groups()
        self.release_groups(role_enfermeria="Enfermería")
        groups = self.groups()
        self.assertEqual(
            ("Médicos", "Enfermería"),
            (groups["role-medico"], groups["role-enfermeria"]),
        )

    def test_a_group_nextcloud_does_not_name_stops_the_step(self):
        self.hand_over(teams=json.dumps([{**TEAMS[0], "name": ""}]))
        with self.assertRaises(subprocess.CalledProcessError) as refused:
            self.occ("aps_suite:steps")
        self.assertIn("team-norte", refused.exception.stdout + refused.exception.stderr)
        self.run_groups()
        self.assertEqual("Sector Norte", self.groups()["team-norte"])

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

    def stand_in(self):
        return aio_stand_in(self.aio_address, self.aio_token, self.aio_seen)

    def test_an_administrator_reads_aios_settings_through_its_token(self):
        self.aio_seen.clear()
        with self.stand_in():
            status, data = self.ocs("admin", f"/apps/{APP}/api/v1/aio-settings")
        self.assertEqual(200, status)
        self.assertEqual(SETTINGS, data)
        # The token is in the header and nowhere in the path.
        self.assertEqual([("/api/aps/settings", self.aio_token)], self.aio_seen)

    def test_unreachable_aio_is_a_clear_error_that_holds_no_token(self):
        status, data = self.ocs("admin", f"/apps/{APP}/api/v1/aio-settings")
        self.assertEqual(502, status)
        self.assertEqual("No se pudo leer la configuración de AIO.", data["message"])
        self.assertNotIn(self.aio_token, json.dumps(data))

    def test_aio_refusing_the_token_is_the_same_error(self):
        # AIO answering a token it does not hold (401, no body) is not a reading.
        wrong = secrets.token_hex(24)
        with aio_stand_in(self.aio_address, wrong, []):
            status, _ = self.ocs("admin", f"/apps/{APP}/api/v1/aio-settings")
        self.assertEqual(502, status)

    def test_an_answer_that_lacks_a_setting_is_the_same_error(self):
        incomplete = {k: v for k, v in SETTINGS.items() if k != "daily_backup"}
        with aio_stand_in(self.aio_address, self.aio_token, [], incomplete):
            status, _ = self.ocs("admin", f"/apps/{APP}/api/v1/aio-settings")
        self.assertEqual(502, status)

    def elsewhere(self):
        """The address of a second host, which must never see the token."""
        with socket.socket() as free:
            free.bind((bridge_gateway(), 0))
            return free.getsockname()

    def test_the_token_does_not_follow_a_redirect(self):
        other, leaked = self.elsewhere(), []
        there = f"http://{HOST}:{other[1]}/api/aps/settings"
        with (
            aio_stand_in(other, self.aio_token, leaked),
            aio_stand_in(self.aio_address, self.aio_token, [], redirect=there),
        ):
            status, _ = self.ocs("admin", f"/apps/{APP}/api/v1/aio-settings")
        self.assertEqual((502, []), (status, leaked))

    def test_the_token_does_not_go_through_the_servers_proxy(self):
        other, leaked = self.elsewhere(), []
        self.addCleanup(self.reload_apache)
        self.addCleanup(self.occ, "config:system:delete", "proxy")
        self.occ("config:system:set", "proxy", f"--value={HOST}:{other[1]}")
        self.reload_apache()
        with aio_stand_in(other, self.aio_token, leaked), self.stand_in():
            status, data = self.ocs("admin", f"/apps/{APP}/api/v1/aio-settings")
        self.assertEqual((200, SETTINGS, []), (status, data, leaked))

    def test_a_staff_member_is_refused_aios_settings(self):
        with self.stand_in():
            status, _ = self.ocs(self.staff(), f"/apps/{APP}/api/v1/aio-settings")
        self.assertEqual(403, status)


class AntivirusSeam(Seam):
    """The antivirus's warning. Each stand-in for ClamAV has its own address in the container, at ClamAV's port."""

    ANSWERS, SILENT, STOPPED = "127.0.0.2", "127.0.0.3", "127.0.0.4"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for address, answer in ((cls.ANSWERS, "PONG\\n"), (cls.SILENT, "")):
            docker(
                "exec", "--detach", cls.name, "php", "-r",
                f"$clamd = stream_socket_server('tcp://{address}:3310');"
                "while ($client = stream_socket_accept($clamd, -1)) {"
                f' fgets($client) === "PING\\n" && fwrite($client, "{answer}"); $clients[] = $client; }}',
            )  # fmt: skip
            cls.wait(
                lambda address=address: docker(
                    "exec", cls.name, "php", "-r",
                    f"echo @fsockopen('{address}', 3310) ? 'up' : '';", check=False,
                )
            )  # fmt: skip

    def antivirus(self, clamav, enabled="yes"):
        """The warning on a server whose AIO switch for ClamAV is `enabled`, with ClamAV at the address `clamav`."""
        return self.warning(
            "Antivirus", {"CLAMAV_ENABLED": enabled, "CLAMAV_HOST": clamav}
        )

    def antivirus_app(self, enabled):
        """The antivirus app on (`yes`) or off (`no`), as AIO's start leaves it."""
        self.occ("config:app:set", "files_antivirus", "enabled", f"--value={enabled}")

    def assert_told(self, says, warning):
        severity, text = warning
        self.assertEqual("warning", severity)
        for part in (says, "En la página de AIO, detén los contenedores"):
            self.assertIn(part, text)

    def test_an_administrator_is_told_that_the_antivirus_app_is_off(self):
        says = "los archivos que el personal sube no se revisan en busca de virus"
        self.assert_told(says, self.antivirus(self.ANSWERS))
        self.antivirus_app("no")
        self.assert_told(says, self.antivirus(self.ANSWERS))

    def test_an_administrator_is_told_that_clamav_does_not_answer(self):
        self.antivirus_app("yes")
        self.assert_told("El antivirus no responde", self.antivirus(self.STOPPED))
        started = time.monotonic()
        self.assert_told("El antivirus no responde", self.antivirus(self.SILENT))
        self.assertLess(
            time.monotonic() - started, 30, "«Vista general» waits for ClamAV"
        )

    def test_there_is_no_warning_while_the_antivirus_works(self):
        self.antivirus_app("yes")
        self.assertEqual(("success", ""), self.antivirus(self.ANSWERS))

    def test_there_is_no_warning_on_a_server_set_up_without_the_antivirus(self):
        self.assertEqual(("success", ""), self.antivirus(self.STOPPED, enabled=""))


class BrowserSeam(Seam):
    """A test class whose tests also open the instance's pages in Chromium."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        playwright = cls.enterClassContext(sync_playwright())
        cls.browser = playwright.chromium.launch()
        cls.addClassCleanup(cls.browser.close)
        cls.address = docker(
            "inspect", "--format", "{{.NetworkSettings.Networks.bridge.IPAddress}}", cls.name,
        ).strip()  # fmt: skip

    def login_page(self):
        """The login page in a browser of its own, with the configuration as it is at this moment."""
        self.occ("config:system:set", "trusted_domains", "1", f"--value={self.address}")
        self.reload_apache()
        self.addCleanup(self.reload_apache)
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.goto(f"http://{self.address}/index.php/login")
        page.wait_for_selector("#password")
        return page

    def sign_in(self, page):
        """A staff member signs in on the login page; their username."""
        user = self.staff()
        page.fill("#user", user)
        page.fill("#password", self.passwords[user])
        page.click("[data-login-form-submit]")
        page.wait_for_url(lambda url: "/login" not in url)
        return user


THEMES = "/var/www/html/themes"
BROWSER_TEXTS = SUITE.parent / "images/nextcloud/browser-texts.php"
# What «Oficina» shows a person with no files, whose only kind of document here is the one of Nextcloud's Text.
OFFICE_TEXTS = (
    "Recientes: Documento de texto",
    "Mis archivos",
    "Elige «Todo» para ver todos los archivos a los que tienes acceso",
)
RELEASED = "/tmp/theme"  # in the container: the theme as the image ships it
RELEASE = "1.2.3"  # the Suite release the theme is built for
# The theming keys as the install hands them to the suite app, with colours of the test's own.
THEMING = {
    "name": "APS Conecta Gestión",
    "productName": "APS Conecta Gestión",
    "url": "https://apsconecta.cl",
    "slogan": "La salud que compartimos es la que mejora",
    "primary_color": "#2468ac",
    "background_color": "#13579b",
}
SHORT_NAME = 'CESFAM "Los Castaños" & Cía. \\'
ADDRESS = "cesfam-los-castanos.gestion.apsconecta.cl"
# What the brand is on a server, as MOVED names a setting: its value, and one a person puts in its place.
BRAND = {
    "theme": ("apsconecta", ""),
    "enforce_theme": ("light", "dark"),
    "knowledgebaseenabled": (False, True),
    "simpleSignUpLink.shown": (False, True),
    "updatechecker": (False, True),
    "customclient_ios_appid": ("", "1125420102"),
    "lost_password_link": (
        f"https://{ADDRESS}/themes/apsconecta/contrasena.html",
        "https://nextcloud.com",
    ),
    "theming/name": (THEMING["name"], "Otra suite"),
    "theming/productName": (THEMING["productName"], "Otra suite"),
    "theming/primary_color": (THEMING["primary_color"], "#111111"),
    "theming/background_color": (THEMING["background_color"], "#222222"),
    "theming/disable-user-theming": (True, "0"),
    "theming/backgroundMime": ("backgroundColor", ""),
    "nextcloud_announcements/enabled": ("no", "yes"),
    "firstrunwizard/enabled": ("no", "yes"),
    "survey_client/enabled": ("no", "yes"),
    "support/enabled": ("no", "yes"),
}
# Settings `occ config:list` hides or that only theming's own command sets.
HIDDEN = {"url": THEMING["url"], "slogan": THEMING["slogan"]}
IMAGES = {
    "logo": "core/img/logo.svg",
    "logoheader": "core/img/logoheader.svg",
    "favicon": "brand/favicon.svg",
}


class ThemeSeam(BrowserSeam):
    """The theme step, over the theme folder as the thin image's start places it."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.theme = cls.app / "theme"
        subprocess.run(
            [sys.executable, "-I", "-B", SUITE.parent / "release/theme.py", RELEASE, cls.theme],
            check=True,
        )  # fmt: skip
        docker("cp", str(cls.theme), f"{cls.name}:{RELEASED}")
        docker(
            "exec", cls.name, "sh", "-c",
            f"chown -R www-data {RELEASED} && cp -a data/appdata_* {FRESH}/",
        )  # fmt: skip

    def setUp(self):
        super().setUp()
        self.shell(
            f"rm -rf {THEMES}/apsconecta data/appdata_*"
            f" && cp -a {RELEASED} {THEMES}/apsconecta && cp -a {FRESH}/appdata_* data/"
        )

    def shell(self, script):
        return docker("exec", self.name, "sh", "-c", script)

    def brand_step(self, **answers):
        """What the install does: hand the theme's answers over and run the steps."""
        self.hand_over(
            **{
                "theming": json.dumps(THEMING, ensure_ascii=False),
                "address": ADDRESS,
                "centre_short_name": SHORT_NAME,
                **answers,
            }
        )
        self.occ("aps_suite:steps")

    def get(self, path):
        """What the web server answers a browser without a session at `path`."""
        return docker(
            "exec", self.name, "curl", "--silent", "--location", f"http://localhost{path}"
        )  # fmt: skip

    def file(self, path):
        return self.get(f"/themes/apsconecta/{path}")

    def named(self):
        """The establishment's name in the top bar's stylesheet and in the help page, as each writes it."""
        return (
            self.file("core/css/site.css"),
            re.search(
                r'class="establishment">(.*)</p>', self.file("contrasena.html")
            ).group(1),
        )

    def assert_brand(self):
        self.assert_held(picked({"brand": BRAND}, 0))
        for key, value in HIDDEN.items():
            self.assertEqual(value, self.occ("config:app:get", "theming", key).strip())
        for image, path in IMAGES.items():
            with self.subTest(image):
                self.assertEqual(
                    self.file(path).strip(),
                    self.get(f"/index.php/apps/theming/image/{image}").strip(),
                )

    def test_a_fresh_instance_gets_the_theming_keys_and_the_establishments_name(self):
        self.brand_step()
        self.assert_brand()
        self.assertEqual([], self.put_back(), "an install puts nothing back")
        self.assertEqual("", self.occ("config:system:get", "skeletondirectory").strip())
        self.assertEqual(
            (
                ':root { --aps-establishment: "CESFAM \\"Los Castaños\\" & Cía. \\\\"; }\n',
                "CESFAM &quot;Los Castaños&quot; &amp; Cía. \\",
            ),
            self.named(),
        )

    def test_the_login_page_loads_the_theme_and_says_the_suites_name_and_the_motto(
        self,
    ):
        self.brand_step()
        self.reload_apache()
        self.addCleanup(self.reload_apache)
        page = self.get("/index.php/login")
        self.assertIn("/themes/apsconecta/core/css/server.css?v=", page)
        for said in (THEMING["name"], THEMING["slogan"]):
            self.assertIn(said, page)

    def test_the_maintenance_page_names_the_suite_its_address_and_the_motto(self):
        self.brand_step()
        self.occ("maintenance:mode", "--on")
        self.reload_apache()
        self.addCleanup(self.reload_apache)
        page = self.get("/index.php/login")
        for said in (*(THEMING[key] for key in ("name", "slogan", "url")), "guest.css"):
            self.assertIn(said, page)
        self.assertIn("mantenimiento", page)
        self.assertNotRegex(page, r'href="[^"]*nextcloud\.com')

    def test_a_server_with_no_theming_handed_over_keeps_its_look(self):
        self.hand_over()
        self.occ("aps_suite:steps")
        self.assertEqual("", self.occ("config:system:get", "theme", check=False))
        self.assertNotIn("CESFAM", "".join(self.file("core/css/site.css")))

    def test_an_update_sets_the_brand_again_and_keeps_what_is_not_the_brand(self):
        self.brand_step()
        self.put(picked({"brand": BRAND}, 1))
        self.put({"skeletondirectory": "/srv/plantilla"})
        self.occ("theming:config", "slogan", "Otro lema")
        self.occ("theming:config", "logo", f"{THEMES}/apsconecta/brand/favicon.svg")
        self.occ("theming:config", "favicon", "--reset")
        self.release()
        self.assert_brand()
        self.assert_held({"skeletondirectory": "/srv/plantilla"})
        # The settings under the names the step gives them: theming's own command takes «background».
        said = {f"theming/{key}" for key in ("slogan", "logo", "favicon", "background")}
        said = sorted(said | set(BRAND) - {"theming/backgroundMime"})
        self.assertEqual(said, self.put_back())
        self.release()
        self.assert_brand()
        self.assertEqual(said, self.put_back(), "all was in place")

    def test_an_establishment_name_an_administrator_changed_outlives_an_update_and_a_rerun(
        self,
    ):
        self.brand_step()
        self.occ("config:app:set", APP, "establishment_name", "--value=CESFAM Nuevo")
        shown = (':root { --aps-establishment: "CESFAM Nuevo"; }\n', "CESFAM Nuevo")
        self.release()
        self.assertEqual(shown, self.named())
        self.brand_step()
        self.assertEqual(shown, self.named(), "the rerun hands the install's name")

    def test_an_update_brings_a_releases_help_page_with_the_establishments_name(self):
        self.brand_step(centre_short_name="CESFAM Los Castaños")
        page = self.app / APP / "lib/contrasena.html"
        self.addCleanup(shutil.copy, SUITE / "lib/contrasena.html", page)
        page.write_text('<p class="establishment">{establishment}</p><p>Nueva</p>')
        self.release()
        self.assertEqual(
            '<p class="establishment">CESFAM Los Castaños</p><p>Nueva</p>',
            self.file("contrasena.html"),
        )

    def test_a_server_the_installer_themed_keeps_its_look_through_the_update_and_the_rerun(
        self,
    ):
        """v1.4.0's installer set the theme itself: AIO's night brings the step with no answers, then the one command
        hands them over."""
        self.put(picked({"brand": BRAND}, 0))
        for key, value in {
            **HIDDEN,
            "disable-user-theming": "yes",
            **{key: f"{THEMES}/apsconecta/{path}" for key, path in IMAGES.items()},
            "background": "backgroundColor",
        }.items():
            self.occ("theming:config", key, value)
        self.shell(
            "echo ':root { --aps-establishment: \"CESFAM Los Castaños\"; }'"
            f" > {THEMES}/apsconecta/core/css/site.css; chown www-data {THEMES}/apsconecta/core/css/site.css;"
            f" echo '<p class=\"establishment\">CESFAM Los Castaños</p>' > {THEMES}/apsconecta/contrasena.html;"
            f" chown www-data {THEMES}/apsconecta/contrasena.html"
        )
        self.assert_brand()
        named = self.named()
        self.release()
        self.assert_brand()
        self.assertEqual(named, self.named())
        self.brand_step(centre_short_name="CESFAM Los Castaños")
        self.assert_brand()
        self.assertEqual(named, self.named())
        self.assertEqual([], self.put_back(), "all was in place")

    def test_a_theme_folder_without_its_files_fails_the_step_alone(self):
        for missing, reason in (
            (
                "brand/favicon.svg",
                "Nextcloud no pudo completar «occ theming:config favicon»",
            ),
            ("core/css", "Nextcloud no pudo escribir «core/css/site.css» en el tema"),
        ):
            with self.subTest(missing):
                self.shell(f"rm -r {THEMES}/apsconecta/{missing}")
                with self.assertRaises(subprocess.CalledProcessError) as red:
                    self.brand_step()
                self.assertIn(
                    f"El paso «0012-theme» falló: {reason}.", red.exception.stdout
                )
        self.assertEqual("America/Santiago", self.zone(), "the other steps ran")

    def test_the_theme_serves_the_brand_token_file_and_its_art_in_its_colours(self):
        self.assertEqual(
            (brand.FOLDER / "tokens.css").read_text(encoding="utf-8"),
            self.file("brand/tokens.css"),
        )
        for art in IMAGES.values():
            with self.subTest(art):
                drawn = self.file(art)
                self.assertNotIn("var(--aps-", drawn)
                self.assertRegex(drawn, "<svg[^$]*#[0-9a-fA-F]{6}")

    def test_a_new_release_has_the_browser_load_every_stylesheet_of_the_theme_again(
        self,
    ):
        imported = re.findall(
            r'@import url\("(.*)"\)',
            self.file("core/css/server.css") + self.file("core/css/guest.css"),
        )
        self.assertEqual(
            [
                "../../brand/tokens.css?v=1.2.3",
                "variable-map.css?v=1.2.3",
                "site.css?v=1.2.3",
                "server.css?v=1.2.3",
            ],
            imported,
        )

    def test_the_text_overrides_say_aps_conecta_gestion_where_nextclouds_spanish_names_nextcloud(
        self,
    ):
        texts = {
            path.relative_to(self.theme).as_posix(): json.loads(path.read_text())[
                "translations"
            ]
            for path in self.theme.rglob("l10n/es.json")
        }
        self.assertLessEqual(
            {
                "core/l10n/es.json",
                "apps/settings/l10n/es.json",
                "custom_apps/spreed/l10n/es.json",
                "custom_apps/files_antivirus/l10n/es.json",
                "custom_apps/fulltextsearch/l10n/es.json",
                "custom_apps/eurooffice/l10n/es.json",
            },
            set(texts),
        )
        said = [
            value for translations in texts.values() for value in translations.values()
        ]
        self.assertFalse([value for value in said if "Nextcloud" in str(value)])
        calendar = texts["custom_apps/calendar/l10n/es.json"].values()
        unshipped = re.compile(r"\b(tareas|deck)\b", re.IGNORECASE)  # gestion-aio#157
        self.assertFalse([value for value in calendar if unshipped.search(value)])
        welcome = [
            v
            for k, v in texts["custom_apps/spreed/l10n/es.json"].items()
            if k.startswith("# Welcome to")
        ]
        self.assertTrue(
            welcome and welcome[0].startswith("# Bienvenido/a a Talk"), welcome
        )

    def test_an_override_never_hides_a_spanish_text_nextcloud_has_of_its_own(self):
        """An override replaces a text that names Nextcloud or gives one Nextcloud lacks: once a new Nextcloud translates
        that one, this names it, and it leaves aps/theme/texts.json. The apps the image lacks (custom_apps) are not read."""
        texts = json.loads((SUITE.parent / "theme/texts.json").read_text())
        self.assertIn("apps/office", list(texts))
        for folder in [f for f in texts if not f.startswith("custom_apps/")]:
            own = json.loads(self.shell(f"cat {folder}/l10n/es.json"))["translations"]
            hidden = [
                key
                for key in texts[folder]
                if key in own and "Nextcloud" not in str(own[key])
            ]
            with self.subTest(folder):
                self.assertEqual([], hidden)

    def test_the_new_file_menu_and_the_office_page_read_in_spanish(self):
        self.brand_step()
        docker("cp", str(BROWSER_TEXTS), f"{self.name}:/tmp/browser-texts.php")
        self.shell("php /tmp/browser-texts.php")
        apps = f"http://{self.address}/index.php/apps"
        for language in ("es", "es_CL"):
            page = self.login_page()
            user = self.sign_in(page)
            self.occ("user:setting", user, "core", "lang", language)
            page.goto(f"{apps}/files/")
            page.get_by_role("button", name="Nuevo", exact=True).click()
            entries = page.get_by_role("menuitem")
            entries.first.wait_for()
            with self.subTest("Nuevo", language=language):
                self.assertIn("Documento de texto", entries.all_inner_texts())
            page.goto(f"{apps}/office/")
            page.locator("#files-section-heading").wait_for()
            shown = page.locator("main").inner_text().splitlines()
            with self.subTest("Oficina", language=language):
                self.assertEqual([], [t for t in OFFICE_TEXTS if t not in shown], shown)

    def test_everyones_personal_settings_link_the_source_code_and_its_licence(self):
        notice = (
            self.theme
            / "apps/settings/templates/settings/personal/development.notice.php"
        ).read_text()
        self.assertIn('href="https://github.com/APS-Conecta/gestion-aio"', notice)
        self.assertIn('href="https://www.gnu.org/licenses/agpl-3.0.html"', notice)
        self.assertNotIn("nextcloud.com", notice)


class SecuritySeam(BrowserSeam):
    """What the security and sessions steps leave: the audit log, no «Recordarme» and no session ended by time."""

    def assert_nextclouds_own(self):
        """Neither session setting is in the configuration, so Nextcloud's own default applies to both."""
        self.assert_held(dict.fromkeys(TIMED))

    def test_a_fresh_instance_gets_the_security_settings_and_nextclouds_own_sessions(
        self,
    ):
        self.occ("app:disable", "admin_audit")
        self.occ("aps_suite:steps")
        self.assert_held(picked({"security": SAFETY["0008-security"]}, 0))
        self.assert_nextclouds_own()

    def test_a_server_the_install_set_up_loses_the_old_session_values_at_its_update(
        self,
    ):
        self.put(TIMED)
        self.release()
        self.assert_nextclouds_own()

    def test_a_server_whose_step_enforced_them_loses_the_old_session_values_at_its_update(
        self,
    ):
        self.occ("aps_suite:steps")
        ran = json.loads(self.occ("config:app:get", APP, "steps"))
        ran = json.dumps([step for step in ran if step != SESSIONS_STEP])
        self.occ("config:app:set", APP, "steps", f"--value={ran}")
        self.put(TIMED)
        self.release()
        self.assert_nextclouds_own()

    def test_an_administrators_session_values_outlive_this_update_and_later_ones(self):
        chosen = {"session_lifetime": 3600, "session_keepalive": True}
        self.put(chosen)
        self.release()
        self.assert_held(chosen)
        # Chosen after the sessions step ran, the suite's old values are the administrator's too.
        for later in (chosen, TIMED):
            self.put(later)
            self.release()
            self.occ("aps_suite:steps")
            self.assert_held(later)

    def test_an_open_page_nobody_touches_keeps_its_session_past_the_lifetime(self):
        self.put(TIMED)
        self.release()
        self.put({"session_lifetime": LIFETIME})
        page = self.login_page()
        user = self.sign_in(page)
        opened = time.monotonic()
        for _ in range(2):
            # Until the page renews its session, or past the lifetime when it never does.
            with (
                suppress(NoAnswer),
                page.expect_response("**/csrftoken", timeout=(LIFETIME + 5) * 1000),
            ):
                pass
        self.assertGreater(time.monotonic() - opened, LIFETIME)
        page.reload()
        self.assertEqual(
            user, page.locator("head").get_attribute("data-user"), page.url
        )

    def test_the_login_page_offers_no_recordarme_and_a_sign_in_is_in_the_audit_log(
        self,
    ):
        self.occ("aps_suite:steps")
        # As AIO's Nextcloud start does: the audit log takes what admin_audit says below the log's own level.
        self.occ(
            "config:system:set", "log.condition", "apps", "0", "--value=admin_audit"
        )
        page = self.login_page()
        self.assertEqual(0, page.get_by_text("Recordarme").count())
        user = self.sign_in(page)
        self.assertIn(
            f'Login successful: \\"{user}\\"',
            docker("exec", self.name, "cat", "data/audit.log"),
        )


if __name__ == "__main__":
    unittest.main()
