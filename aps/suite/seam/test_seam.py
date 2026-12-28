# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Seam 2 (gestion-aio#302, Testing Decisions): «Administración de la suite» in a throwaway Nextcloud container,
reached only through occ, its OCS API and its pages in Chromium, as an administrator and a staff member reach it. Docker
runs on the machine that runs this test, with Playwright and its Chromium; the container has a memory ceiling and is
removed when the class ends. Run with `python3 -I -B -m unittest discover -s aps/suite/seam`."""

import base64
import html
import io
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
import xml.etree.ElementTree as ET
from contextlib import contextmanager, suppress
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from urllib.parse import quote, unquote, urlencode
from zoneinfo import ZoneInfo

from playwright.sync_api import TimeoutError as NoAnswer
from playwright.sync_api import expect, sync_playwright

SUITE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUITE.parent / "gates"))
import store

sys.path.insert(0, str(SUITE.parent / "provisionador"))
import teams
from steps import efemerides, suite_steps
from suite import Suite

import brand

sys.path.append(str(SUITE.parent / "acceptance"))
with mock.patch.dict(os.environ, {"TAG": "v0.0.0-ci.seam"}):  # which run.sh gives
    import browser
    import ia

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
        "farmacia/establishment": ("CESFAM Los Castaños", "Otro"),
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
FOLDERS_STEP = "0015-team-folder-search"
FARMACIA_STEP = "0016-farmacia-establishment"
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
FILES_SEARCH_APP = "files_fulltextsearch"
SEARCH_STEP = "0010-search.php"
NAMES_JOB = "OCA\\ApsSuite\\BackgroundJob\\IndexNames"
INDEX_RUNS = "/tmp/fulltextsearch-index-runs"  # in the container: a line for each run of the stand-in's index command
STAND_IN_INFO = """<?xml version="1.0"?>
<info><id>fulltextsearch</id><name>Full text search</name><summary>Stand-in</summary><description>Stand-in</description>
<version>1.0.0</version><licence>agpl</licence><author>APS Conecta</author><namespace>FullTextSearch</namespace>
<category>search</category><dependencies><nextcloud min-version="34" max-version="34"/></dependencies>
<commands><command>OCA\\FullTextSearch\\Command\\Index</command><command>OCA\\FullTextSearch\\Command\\Say</command></commands></info>"""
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
SAID_FAILED = (
    "El paso «0000-said» falló: Nextcloud no pudo completar «occ fulltextsearch:say»."
)
SAYS = "/tmp/fulltextsearch-says"  # in the container: what the stand-in's other command says as it fails
STAND_IN_SAY = f"""<?php
namespace OCA\\FullTextSearch\\Command;
use Symfony\\Component\\Console\\Command\\Command;
use Symfony\\Component\\Console\\Input\\InputInterface;
use Symfony\\Component\\Console\\Input\\InputOption;
use Symfony\\Component\\Console\\Output\\OutputInterface;
class Say extends Command {{
	protected function configure(): void {{
		$this->setName('fulltextsearch:say')->addOption('key', null, InputOption::VALUE_REQUIRED)->addOption('throw', null, InputOption::VALUE_NONE);
	}}
	protected function execute(InputInterface $input, OutputInterface $output): int {{
		$text = file_get_contents('{SAYS}');
		if ($input->getOption('throw')) {{
			throw new \\RuntimeException($text);
		}}
		$output->write($text, false, OutputInterface::OUTPUT_RAW);
		return 1;
	}}
}}
"""
# The teams as the install hands them to the suite app: a program has no Team group.
TEAMS = [
    {
        "id": "sector-norte",
        "name": "Sector Norte",
        "folder": "Sectores/Sector Norte",
        "group": "team-norte",
    },
    {
        "id": "prog-cardiovascular",
        "name": "Programa Cardiovascular",
        "folder": "Programas/Cardiovascular",
        "group": None,
    },
    {
        "id": "unidad-some",
        "name": "SOME",
        "folder": "Unidades/SOME",
        "group": "team-some",
    },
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
# What the same route says of the backup, and the places AIO's other route lists: this server's folder and two disks.
DISK, FOLDER = "/mnt/aps-conecta/copias/aps-conecta/copias", "/var/backups/aps-conecta"
BACKUP = {
    "backup_destination": DISK,
    "last_backup": {"at": 1798264812, "failed": False},  # 26 December 2026, 06:00 UTC
}
PLACES = [
    {"folder": FOLDER, "disk": None, "free": 212 * 10**9, "reason": None},
    {"folder": DISK, "disk": "WD Elements (/dev/sdb)", "free": 912 * 10**9, "reason": None},
    {"folder": "/mnt/aps-conecta/viejo/aps-conecta/copias", "disk": "Kingston (/dev/sdc)", "free": 10**9, "reason": "sin espacio suficiente"},
]  # fmt: skip
MOVE_ROUTE = "/api/aps/backup-destination"


def take(answer, change):
    """AIO takes the change, and its later answers hold it."""
    answer.update(change)
    return True


@contextmanager
def aio_stand_in(address, token, seen, answer=SETTINGS, redirect=None, take=take):
    """What AIO's settings route answers: `answer` (SETTINGS) to the token in the X-APS-Token header, 401 to any other; each
    request's path and token header go in `seen`, with the change when it is a POST. `take` applies that change to the
    answer and says whether AIO takes it: 400 when it does not. At MOVE_ROUTE it lists PLACES, and a POST moves the
    backup, or answers the `refusal` that `answer` holds. Serves plain http on `address`, a (host, port), as AIO's
    private listener does. With `redirect` it sends every request there instead."""
    answer = dict(answer)
    refusal = answer.pop("refusal", None)

    def move(to):
        if refusal:
            return refusal
        if "ssh" in to:
            to = {"folder": "ssh://{user}@{host}:{port}{folder}".format(**to["ssh"])}
        answer["backup_destination"] = to["folder"]
        return {"destination": to["folder"]}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.path, self.headers.get("X-APS-Token")))
            self.reply({"places": PLACES} if self.path == MOVE_ROUTE else answer)

        def do_POST(self):
            change = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.path, self.headers.get("X-APS-Token"), change))
            told, status = answer, 200
            if self.headers.get("X-APS-Token") == token:
                if self.path == MOVE_ROUTE:
                    told = move(change)
                elif not take(answer, change):
                    status = 400
            self.reply(told, status)

        def reply(self, told, status=200):
            right = self.headers.get("X-APS-Token") == token
            body = json.dumps(told).encode() if right and not redirect else b""
            self.send_response(302 if redirect else status if right else 401)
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
    Elasticsearch takes only on a closed index; `_update_by_query` takes the regexp `CAPITALS` alone and stores once
    more the names it matches, all of them or, with `cut`, the first alone before it fails."""

    NAMES = ("Protocolo de prueba.pdf", "sector/ÁREA de salud.odt", "acta.odt")
    CAPITALS = ".*[A-ZÀ-ÖØ-Þ].*"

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
            if body["query"] != {"regexp": {"title": self.CAPITALS}}:
                return 400, {"error": "unknown query"}
            for place, term in enumerate(self.terms):
                if re.fullmatch(self.CAPITALS, term):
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


def app_code(app, version, nextcloud=34):
    """An app's archive, as the store serves it: its info.xml alone, for that Nextcloud major version."""
    info = f"""<?xml version="1.0"?>
<info><id>{app}</id><name>{app.title()}</name><summary>Stand-in</summary><description>Stand-in</description>
<version>{version}</version><licence>agpl</licence><author>APS Conecta</author><namespace>{app.title()}</namespace>
<category>tools</category><dependencies><nextcloud min-version="{nextcloud}" max-version="{nextcloud}"/></dependencies>
</info>""".encode()
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w:gz") as tar:
        member = tarfile.TarInfo(f"{app}/appinfo/info.xml")
        member.size = len(info)
        tar.addfile(member, io.BytesIO(info))
    return packed.getvalue()


class Seam(unittest.TestCase):
    """The throwaway Nextcloud of a test class, and what its tests do with it."""

    @classmethod
    def setUpClass(cls):
        cls.name = f"aps-suite-seam-{secrets.token_hex(4)}"
        # A copy the tests add steps to and bump the version of, as a newer release would; the container reads it.
        cls.app = Path(tempfile.mkdtemp(prefix="aps-suite-seam-"))
        cls.addClassCleanup(shutil.rmtree, cls.app)
        shutil.copytree(
            SUITE,
            cls.app / APP,
            ignore=shutil.ignore_patterns("seam", "node_modules", SEARCH_STEP),
        )
        # A stand-in for full-text search, whose index command records each run (vanilla's app is not in the image).
        stand_in = cls.app / SEARCH_APP
        (stand_in / "appinfo").mkdir(parents=True)
        (stand_in / "lib/Command").mkdir(parents=True)
        (stand_in / "appinfo/info.xml").write_text(STAND_IN_INFO)
        (stand_in / "lib/Command/Index.php").write_text(STAND_IN_INDEX)
        (stand_in / "lib/Command/Say.php").write_text(STAND_IN_SAY)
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
        otherwise."""
        status, body = cls.curl(
            user,
            f"{OCS}{path}?format=json",
            "--header",
            "OCS-APIRequest: true",
            *request,
        )
        return status, json.loads(body)["ocs"]["data"] if body else None

    @classmethod
    def curl(cls, user, url, *options):
        """The status and body Nextcloud answers `user` at `url`; the login goes in on curl's stdin."""
        login = f'user = "{user}:{cls.passwords[user]}"\n'
        out = docker(
            "exec", "--interactive", cls.name, "curl", "--silent", "--config", "-",
            "--write-out", "\n%{http_code}", *options, url,
            stdin=login,
        )  # fmt: skip
        body, status = out.rsplit("\n", 1)
        return int(status), body

    def shell(self, script):
        """What `script` prints in the container; it stops at the first command that fails."""
        return docker("exec", self.name, "sh", "-euc", script)

    def place(self, user, path, *request):
        return self.ocs(user, f"/apps/{APP}/api/v1/{path}", *request)

    def history(self):
        """Each line of the history, newest first, as (who, what)."""
        status, lines = self.place("admin", "history")
        self.assertEqual(200, status)
        return [(line["who"], line["what"]) for line in lines]

    @classmethod
    def staff(cls, *options):
        """A fresh staff account, its password given to occ in its environment alone; `options` are user:add's."""
        user = f"staff-{secrets.token_hex(4)}"
        cls.passwords[user] = secrets.token_hex(16)
        cls.occ(
            "user:add",
            "--password-from-env",
            *options,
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

    def log(self):
        return docker(
            "exec", self.name, "sh", "-c", "cat data/nextcloud.log 2>/dev/null; true"
        )

    def put_back(self):
        """The settings Nextcloud's log says the suite put back, each entry with its time, in name order."""
        said = []
        for entry in map(json.loads, self.log().splitlines()):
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

    def run_job(self, job, **env):
        """A run of AIO's cron, in its environment and `env`, for a job of the suite app alone."""
        env = {"AIO_TOKEN": self.aio_token, **env}
        docker(
            "exec", "--user", "www-data", *(f"--env={key}" for key in env), self.name,
            "php", "cron.php", job, env=env,
        )  # fmt: skip

    def version(self, app):
        """The version of an app that is on, None of one that is off."""
        return json.loads(self.occ("app:list", "--output=json"))["enabled"].get(app)

    def place_code(self, app, folder):
        """The app's code at 1.0.0 in a folder of the container, as the image's start or an earlier night left it."""
        subprocess.run(
            [
                "docker", "exec", "--interactive", self.name, "sh", "-c",
                f"mkdir -p {folder} && tar -xz -C {folder} && chown -R www-data {folder}/{app}",
            ],
            input=app_code(app, "1.0.0"),
            check=True,
        )  # fmt: skip

    def search_apps(self):
        """The search apps the index needs come on: the engine's and its files provider."""
        self.place_code(FILES_SEARCH_APP, "custom_apps")
        self.occ("app:enable", SEARCH_APP, FILES_SEARCH_APP)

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
        self.addCleanup(file.unlink, missing_ok=True)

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

    def ran(self):
        """The ids of the steps that ran."""
        return json.loads(self.occ("config:app:get", APP, "steps"))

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
        self.search_apps()
        self.run_steps()
        self.release("0004-first", "0005-second")
        self.assertEqual("0005-second", self.zone())
        self.assertEqual(
            [
                "0001-timezone",
                "0002-jobs",
                "0003-menu",
                "0006-locale",
                "0007-certificates",
                "0009-establishment",
                "0010-search",
                SESSIONS_STEP,
                FOLDERS_STEP,
                FARMACIA_STEP,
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

    def test_an_office_key_its_app_stored_with_a_type_goes_back_to_the_suites_value(
        self,
    ):
        """Euro-Office's own page stores each of its settings with a type, whichever the administrator changed."""
        self.occ("aps_suite:steps")
        self.occ("config:app:delete", "eurooffice", "sameTab")
        self.occ("config:app:set", "eurooffice", "sameTab", "--type=boolean", "--value=false")  # fmt: skip
        self.release()
        self.assertEqual("true", self.eurooffice("sameTab"))
        self.assertEqual("success", self.warning()[0])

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
        self.assert_held({"farmacia/establishment": CENTRE["centre_short_name"]})

    def test_a_server_whose_establishment_step_ran_without_farmacias_name_gets_it_at_its_update(
        self,
    ):
        self.run_steps()
        for pick, own in ((0, {}), (1, picked(MOVED, 1))):
            with self.subTest(own=own):
                # What the release before Farmacia's name left on the server.
                self.occ("config:app:delete", "farmacia", "establishment")
                ran = [step for step in self.ran() if step != FARMACIA_STEP]
                settings = json.loads(self.occ("config:app:get", APP, "set"))
                settings.pop("farmacia/establishment", None)
                for key, value in (("steps", ran), ("set", settings)):
                    self.occ("config:app:set", APP, key, f"--value={json.dumps(value)}")
                self.put(own)
                self.release()
                self.assert_held(picked({"": MOVED["0009-establishment"]}, pick))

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
                    *sorted({*MOVED, "0007-certificates"} - {"0004-office"}),
                    SESSIONS_STEP,
                    FOLDERS_STEP,
                    FARMACIA_STEP,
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
        self.assertIn("El comando dijo", text)
        self.assertNotIn("El comando dijo", upgrade)
        alone = self.occ("aps_suite:steps", "0000-occ", check=False).strip()
        self.assertEqual("El paso «0000-occ» falló: Nextcloud no pudo completar «occ aps_suite:missing».", alone)  # fmt: skip
        self.assertNotIn("El comando dijo", self.log())

    def told(self, says, *options, env=None):
        """What an administrator reads of a step whose command, run with `options`, failed after it said `says`, bytes."""
        self.occ("app:enable", SEARCH_APP)
        text = base64.b64encode(says).decode()
        docker("exec", "--interactive", self.name, "sh", "-c", f"base64 -d > {SAYS}", stdin=text)  # fmt: skip
        args = "".join(f", '{option}'" for option in options)
        self.step("0000-said", f"$s->occ('fulltextsearch:say'{args})")
        self.occ("aps_suite:steps", env=env, check=False)
        [failure] = json.loads(self.occ("config:app:get", APP, "failed"))
        shown = self.warning()[1]
        self.assertTrue(shown.startswith(html.escape(failure, quote=False)), shown)
        logged = [json.loads(line)["message"] for line in self.log().splitlines()]
        self.assertIn(SAID_FAILED, logged)
        self.assertNotIn("El comando dijo", self.log())
        self.assertTrue(failure.startswith(SAID_FAILED), failure)
        return failure.removeprefix(SAID_FAILED).removeprefix(" El comando dijo: ")

    def test_an_administrator_reads_what_the_command_of_a_failed_step_said(self):
        long = "No se pudo abrir la carpeta «Protocolos» " + "de la unidad " * 12
        lines = [f"Documento {n:04}" for n in range(300)]  # 14 characters each
        for name, says, options, told in (
            ("nothing", "", (), ""),
            ("its own words", "\n  Falta «Norte».\n\n", (), "Falta «Norte»."),
            ("markup", "Falta <b>Norte</b>", (), "Falta <b>Norte</b>."),
            ("an exception", long, ("--throw",), f"{long.strip()}."),
            ("a long line", "a" * 1000, (), "a" * 1000 + "."),
            ("too long a line", "a" * 1001, (), "a" * 999 + "…."),
            ("the last lines", "\n".join(lines), (), " ".join(lines[-66:]) + "."),
        ):
            with self.subTest(name):
                self.assertEqual(told, self.told(says.encode(), *options))
        self.assertEqual("Falta ? «Norte».", self.told(b"Falta \xff " + "«Norte»".encode()))  # fmt: skip

    def test_no_password_or_key_is_in_what_a_failed_steps_command_said(self):
        """Neither one the step passed nor one the server holds, also when a secret is part of another."""
        passed, env, system, app, login = (secrets.token_hex(16) for _ in range(5))
        pem = [secrets.token_hex(32) for _ in range(2)]
        self.occ("config:system:set", "redis", "password", f"--value={system}")
        self.occ("config:system:set", "redis", "port", "--type=integer", "--value=9200")
        for key, value in (("key", f"{app}-{env}"), ("pem", "\n".join(pem))):
            self.occ("config:app:set", "ia", key, "--sensitive", f"--value={value}")
        says = f"""Uno {passed} dos {env} tres {system} cuatro {app}-{env} cinco
            {pem[0]}
            {pem[1]}
            seis http://elastic:{login}@localhost:9200/indice siete
Stack trace:
#0 /var/www/html/a.php(7): Step->run('{passed[:15]}...')"""
        self.assertEqual(
            "Uno *** dos *** tres *** cuatro *** cinco *** *** seis http://***@localhost:9200/indice siete.",
            self.told(says.encode(), f"--key={passed}", env={"SEARCH_PASSWORD": env}),
        )

    def test_a_fresh_instance_builds_the_search_index_once_the_search_apps_are_on(self):
        self.search_step()
        self.occ("aps_suite:steps")
        self.assertEqual(
            (0, False),
            (self.indexed(), "0010-search" in self.ran()),
            "the step waits while the search apps are off",
        )
        self.search_apps()
        self.occ("aps_suite:steps")
        self.assertEqual(
            (1, True),
            (self.indexed(), "0010-search" in self.ran()),
        )

    def test_the_search_index_waits_for_its_files_provider(self):
        self.search_step()
        self.occ("app:enable", SEARCH_APP)
        self.occ("aps_suite:steps")
        self.assertEqual((0, False), (self.indexed(), "0010-search" in self.ran()))

    def test_an_update_does_not_build_the_search_index_again(self):
        self.search_step()
        self.search_apps()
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
        self.search_apps()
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
        self.search_apps()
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
        self.search_apps()
        self.occ("aps_suite:steps")
        self.assertEqual(
            (1, [name.lower() for name in Engine.NAMES], True),
            (self.indexed(), engine.terms, engine.open),
        )

    def a_server_with_an_index(self, hours):
        """The engine of a server whose index was there before its update, `hours` after its night window opened."""
        engine = self.search_step()
        self.search_apps()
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
        self.assertIn(FAILED, self.log())
        self.assertNotIn(engine.password, self.log())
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
        self.occ("app:enable", SEARCH_APP, "--groups", "admin")
        self.tick(NAMES_JOB)
        self.assertEqual([name.lower() for name in Engine.NAMES], engine.terms)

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

    def sign_in(self, page, user=None):
        """`user`, or a fresh staff member, signs in on the login page; their username."""
        user = user or self.staff()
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
    "No hay archivos en Documento de texto",
)
OFFICE_FAILED = "No se pudieron cargar los archivos"
# The Spanish texts of Nextcloud's own that aps/theme/texts.json replaces on purpose, since they read wrong (#576).
WRONG_SPANISH = {"apps/office": {"Failed to load files", "No {category} found"}}
RELEASED = "/tmp/theme"  # in the container: the theme as the image ships it
RELEASE = "1.2.3"  # the Suite release the theme is built for
# The theming keys as the install hands them to the suite app; the colours are those of the theme's brand token file.
THEMING = {
    "name": "APS Conecta Gestión",
    "productName": "APS Conecta Gestión",
    "url": "https://apsconecta.cl",
    "slogan": "La salud que compartimos es la que mejora",
}
TOKENS = brand.tokens()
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
    "theming/primary_color": (TOKENS["--aps-violet"], "#111111"),
    "theming/background_color": (TOKENS["--aps-violet-dark"], "#222222"),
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


class ThemedSeam(BrowserSeam):
    """A test class whose instance has the theme folder as the thin image's start places it."""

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


class ThemeSeam(ThemedSeam):
    """The theme step, over that theme folder."""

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

    def test_the_help_page_sends_staff_without_a_team_to_the_director_or_the_subdirector(
        self,
    ):
        self.brand_step()
        self.assertIn(
            "Si no eres de un sector ni de una unidad, pídela al director/a o al subdirector/a.",
            self.file("contrasena.html"),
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

    def test_a_release_with_other_brand_colours_shows_them_after_the_nightly_update_alone(
        self,
    ):
        """An earlier install handed the colours over with the rest of the theming: that answer stays as it was."""
        installed = {"primary_color": "#2468ac", "background_color": "#13579b"}
        self.brand_step(theming=json.dumps({**THEMING, **installed}))
        self.shell(
            "sed -i -E -e 's/(--aps-violet:) *[^;]+/\\1 #123abc/'"
            " -e 's/(--aps-violet-dark:) *[^;]+/\\1 #0a1b2c/'"
            f" {THEMES}/apsconecta/brand/tokens.css"
        )
        self.release()
        self.assert_held(
            {
                "theming/primary_color": "#123abc",
                "theming/background_color": "#0a1b2c",
            }
        )
        self.assertEqual([], self.put_back(), "no administrator changed them")

    def test_a_new_establishment_name_shows_on_the_next_page_load(self):
        """In a browser that holds the old name's stylesheet, which it keeps while the name stays, and after the start
        that every night puts the release's theme files back (aps/images/nextcloud/Dockerfile)."""

        def loaded():
            page.goto(f"http://{self.address}/index.php/login")
            page.wait_for_selector("#password")
            return page.evaluate(
                "getComputedStyle(document.querySelector('.login-form__headline'), '::before').content"
            )

        def asked():
            return re.findall(r"GET (\S*/site\.css\S*)", docker("logs", self.name))

        before = len(asked())
        self.brand_step(centre_short_name="CESFAM Los Castaños")
        page = self.login_page()
        self.assertEqual(['"CESFAM Los Castaños"'] * 2, [loaded(), loaded()])
        self.assertEqual(
            1, len(asked()[before:]), "the browser kept the old name's stylesheet"
        )
        self.occ("config:app:set", APP, "establishment_name", "--value=CESFAM Nuevo")
        self.occ("aps_suite:steps")
        self.shell(f"cp {RELEASED}/core/css/*.css {THEMES}/apsconecta/core/css/")
        self.assertEqual(['"CESFAM Nuevo"'] * 2, [loaded(), loaded()])
        first, second = asked()[before:]
        self.assertNotEqual(first, second, "each name has an address of its own")

    def test_a_phone_gives_a_page_its_whole_width_and_a_wider_screen_keeps_the_margin(
        self,
    ):
        self.brand_step()
        for theme in ("light", "none"):
            if theme == "none":
                self.occ("config:system:delete", "enforce_theme")
            page = self.login_page()
            user = self.sign_in(page)
            page.request.put(
                f"http://{self.address}/remote.php/dav/files/{user}/Acta.md",
                data="Acta",
                headers={"OCS-APIRequest": "true"},
            )
            page.goto(f"http://{self.address}/index.php/apps/files/")
            page.get_by_role("button", name="Opciones de compartir").click()
            title = page.locator("#app-sidebar-vue .app-sidebar-header__mainname")
            title.wait_for()
            for width, margin in ((390, 0), (1023, 0), (1024, 8)):
                page.set_viewport_size({"width": width, "height": 800})
                with self.subTest(theme=theme, width=width):
                    content = page.locator("#content-vue").bounding_box()
                    cut = title.bounding_box()["x"] < content["x"]
                    self.assertEqual(
                        {"x": margin, "width": width - 2 * margin, "title cut": False},
                        {
                            "x": content["x"],
                            "width": content["width"],
                            "title cut": cut,
                        },
                    )

    def test_a_theme_folder_without_its_files_fails_the_step_alone(self):
        for missing, reason in (
            (
                "brand/favicon.svg",
                "Nextcloud no pudo completar «occ theming:config favicon»",
            ),
            ("core/css", "Nextcloud no pudo escribir «core/css/site.css» en el tema"),
            (
                "brand/tokens.css",
                "Nextcloud no encontró «--aps-violet» en «brand/tokens.css» del tema",
            ),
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
        """An override replaces a text that names Nextcloud, gives one Nextcloud lacks, or replaces a Spanish text of
        Nextcloud's own that reads wrong (WRONG_SPANISH lists those, two on the page «Oficina»). Once a new Nextcloud
        translates one it lacked, this names it, and it leaves aps/theme/texts.json. The apps the image lacks
        (custom_apps) are not read."""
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
                self.assertEqual(WRONG_SPANISH.get(folder, set()), set(hidden))

    def test_every_override_is_of_a_text_the_shipped_nextcloud_has(self):
        """Nextcloud's own apps: their Spanish holds the text, or their code does. A dead one leaves aps/theme/texts.json."""
        texts = json.loads((SUITE.parent / "theme/texts.json").read_text())
        for folder in [f for f in texts if f.startswith("apps/")]:
            own = json.loads(self.shell(f"cat {folder}/l10n/es.json"))["translations"]
            missing = [key for key in texts[folder] if key not in own]
            code = missing and self.shell(
                f"find {folder} -name l10n -prune -o -type f"
                " \\( -name '*.php' -o -name '*.js' -o -name '*.mjs' \\) -exec cat {} +"
            )
            with self.subTest(folder):
                self.assertEqual([], [key for key in missing if key not in code])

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
            page.route("**/remote.php/dav/**", lambda route: route.fulfill(status=500))
            page.reload()
            with self.subTest("Oficina without its list", language=language):
                expect(page.locator("main")).to_contain_text(OFFICE_FAILED)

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


PAUSED = "Pausó las actualizaciones automáticas."
RESUMED = "Reanudó las actualizaciones automáticas."
SWITCH = "Pausar las actualizaciones automáticas"
NO_HISTORY = "Todavía no hay actualizaciones ni cambios."
# Stand-ins for our apps, by id: the name each gives itself and its own PHP. «IA» has a section in Nextcloud's
# administration settings; the other two hold their settings in their own pages, at a route of theirs.
OUR_APPS = {
    "ia": (
        "IA",
        "Ia",
        "<settings><admin-section>OCA\\Ia\\Section</admin-section></settings>",
        {
            "lib/Section.php": "namespace OCA\\Ia; class Section implements \\OCP\\Settings\\IIconSection {"
            " function getID() { return 'ia'; } function getName() { return 'IA'; }"
            " function getPriority() { return 80; } function getIcon() { return ''; } }"
        },
    ),
    "recursos_humanos": (
        "Recursos Humanos",
        "RecursosHumanos",
        "",
        {
            "appinfo/routes.php": "return ['routes' => [['name' => 'page#index', 'url' => '/', 'verb' => 'GET']]];"
        },
    ),
    "totem": (
        "Totem",
        "Totem",
        "",
        {
            "appinfo/routes.php": "return ['routes' => [['name' => 'page#admin', 'url' => '/admin', 'verb' => 'GET']]];"
        },
    ),
}


class PlacePage(BrowserSeam):
    """A test class of «Administración de la suite», the section of Nextcloud's administration settings. Its page is the
    one the thin image carries, built by the same stage of its Dockerfile."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        page = f"{cls.name}-page"
        docker(
            "build", "--quiet", "--target", "suite-page", "--build-context", f"suite={SUITE}",
            "--tag", page, str(SUITE.parent / "images/nextcloud"),
        )  # fmt: skip
        cls.addClassCleanup(docker, "image", "rm", "--force", page)
        docker("create", "--name", page, page)
        cls.addClassCleanup(docker, "rm", page)
        docker("cp", f"{page}:/suite/js", str(cls.app / APP / "js"))

    def our_apps(self):
        """The stand-ins of OUR_APPS, on."""
        for app, (name, namespace, settings, files) in OUR_APPS.items():
            folder = self.app / "ours" / app
            info = (
                f'<?xml version="1.0"?><info><id>{app}</id><name>{name}</name><summary>Stand-in</summary>'
                "<description>Stand-in</description><version>1.0.0</version><licence>agpl</licence><author>APS Conecta"
                f"</author><namespace>{namespace}</namespace><category>organization</category><dependencies>"
                f'<nextcloud min-version="34" max-version="34"/></dependencies>{settings}</info>'
            )
            for path, text in {"appinfo/info.xml": info, **files}.items():
                (folder / path).parent.mkdir(parents=True, exist_ok=True)
                php = path.endswith(".php")
                (folder / path).write_text(f"<?php {text}" if php else text)
            docker("cp", str(folder), f"{self.name}:/var/www/html/custom_apps/")
            self.addCleanup(
                docker, "exec", self.name, "rm", "-r", f"/var/www/html/custom_apps/{app}"
            )  # fmt: skip
            self.occ("app:enable", app)

    def open_place(self):
        """The section, as an administrator opens it from the list of Nextcloud's administration settings."""
        self.occ("app:disable", "firstrunwizard")  # as the theme step does
        page = self.login_page()
        page.set_default_timeout(15000)
        self.sign_in(page, "admin")
        page.goto(f"http://{self.address}/index.php/settings/admin/overview")
        page.get_by_role("link", name="Administración de la suite").click()
        page.wait_for_url("**/settings/admin/aps_suite")
        return page

    def assert_fits(self, page):
        self.assertLessEqual(
            page.evaluate("document.documentElement.scrollWidth"),
            page.viewport_size["width"],
        )

    def switch(self, on, user="admin"):
        """The place's switch for automatic updates, as its page asks for it."""
        return self.place(
            user, "automatic-updates", "--request", "PUT", "--data", f"enabled={on}"
        )

    def move(self, start, user="admin"):
        """The ventana nocturna moved to `start`, the centre's hour, as the place's page asks for it."""
        return self.place(
            user, "night-window", "--request", "PUT", "--data-urlencode", f"start={start}"
        )  # fmt: skip

    def move_backup(self, user="admin", **asked):
        """The backup's destination, as the place's page asks to change it."""
        return self.place(
            user, "backup-destination", "--request", "PUT",
            "--header", "Content-Type: application/json", "--data", json.dumps(asked),
        )  # fmt: skip

    def audited(self, text):
        """The audit log's lines that hold `text`, as (user, message)."""
        log = docker("exec", self.name, "cat", "data/audit.log", check=False)
        entries = [json.loads(line) for line in log.splitlines()]
        return [(e["user"], e["message"]) for e in entries if text in e["message"]]

    def in_santiago(self):
        self.occ("config:system:set", "default_timezone", "--value=America/Santiago")
        self.occ("config:system:set", "force_language", "--value=es")
        self.occ("config:system:set", "force_locale", "--value=es_CL")

    def stand_in(self, **answer):
        self.aio_seen.clear()
        return aio_stand_in(
            self.aio_address, self.aio_token, self.aio_seen, {**SETTINGS, **BACKUP, **answer}
        )  # fmt: skip

    def record_audit(self):
        """The audit log, empty, as AIO's Nextcloud start sets it: it takes what admin_audit says below the log's own
        level."""
        self.occ(
            "config:system:set", "log.condition", "apps", "0", "--value=admin_audit"
        )
        self.reload_apache()
        docker("exec", self.name, "rm", "-f", "data/audit.log")

    def changes(self):
        """Each change AIO was asked for, in order."""
        return [asked[2] for asked in self.aio_seen if len(asked) == 3]


class PlaceSeam(PlacePage):
    """What «Administración de la suite» asks and records of the updates."""

    def test_each_pause_and_resume_leaves_one_history_line_and_one_audit_line(self):
        self.occ("aps_suite:steps")
        self.record_audit()
        name = f"Administradora {secrets.token_hex(4)}"
        admin = self.staff("--group", "admin", "--display-name", name)
        with self.stand_in():
            self.assertEqual([], self.history())
            status, data = self.switch("false", admin)
            self.assertEqual((200, False), (status, data["automatic_updates"]))
            self.assertTrue(data["daily_backup"])
            self.switch("false")  # paused already: nothing changes, nothing is recorded
            self.assertEqual([(name, PAUSED)], self.history())
            self.assertEqual(200, self.switch("true", admin)[0])
            self.assertEqual([(name, RESUMED), (name, PAUSED)], self.history())
        changes = [asked for asked in self.aio_seen if len(asked) == 3]
        self.assertEqual(
            [
                ("/api/aps/settings", self.aio_token, {"automatic_updates": on})
                for on in (False, True)
            ],
            changes,
        )
        self.assertEqual([(admin, PAUSED)], self.audited(PAUSED))
        self.assertEqual([(admin, RESUMED)], self.audited(RESUMED))

    def test_the_history_shows_the_servers_own_updates_in_its_time(self):
        self.occ("aps_suite:steps")
        self.reload_apache()
        # Chile's summer time is UTC-3 and its winter time UTC-4: 24 December 02:31, 25 December 02:36 and 15 July 02:05
        # there.
        back = {"at": 1798090260, "from": "v1.6.0", "to": "v1.5.0"}
        with self.stand_in(
            went_back=[back], held_back=[1798176960], unfinished_update=1784095500
        ):
            status, lines = self.place("admin", "history")
        self.assertEqual(200, status)
        self.assertEqual(
            [
                {
                    "when": "25 de diciembre de 2026, 2:36",
                    "who": "El servidor",
                    "what": "La actualización de esa noche quedó retenida porque falló la copia de seguridad.",
                },
                {
                    "when": "24 de diciembre de 2026, 2:31",
                    "who": "El servidor",
                    "what": "Falló la actualización a la versión 1.6.0: el servidor volvió a la versión 1.5.0.",
                },
                {
                    "when": "15 de julio de 2026, 2:05",
                    "who": "El servidor",
                    "what": "La actualización de esa noche todavía no termina.",
                },
            ],
            lines,
        )

    def test_an_update_leaves_one_history_line_with_the_version_it_left_and_the_new_one(
        self,
    ):
        self.release()
        self.occ("maintenance:repair")  # as AIO's start does: it is no update
        # AIO does not answer here: the place's own lines show without it.
        self.assertEqual(
            [
                (
                    "El servidor",
                    "La suite se actualizó de la versión 0.0.0 a la versión 0.0.1.",
                )
            ],
            self.history(),
        )

    def test_the_history_shows_its_last_fifty_lines(self):
        shown = {}
        with self.stand_in():
            for lines in range(1, 52):
                self.switch("false" if lines % 2 else "true")
                if lines > 48:
                    shown[lines] = self.history()
        self.assertEqual([49, 50, 50], [len(lines) for lines in shown.values()])
        self.assertEqual(("admin", PAUSED), shown[51][0])

    def test_a_change_aio_does_not_take_is_a_clear_error_and_leaves_no_line(self):
        unanswered = "No se pudo cambiar la configuración de AIO."
        status, data = self.switch("false")
        self.assertEqual((502, unanswered), (status, data["message"]))
        self.assertNotIn(self.aio_token, json.dumps(data))
        with aio_stand_in(self.aio_address, secrets.token_hex(24), []):
            status, data = self.switch("false")
        self.assertEqual((502, unanswered), (status, data["message"]))
        self.assertEqual([], self.history())

    def test_a_change_without_its_value_is_refused_and_asks_aio_nothing(self):
        with self.stand_in():
            status, _ = self.place("admin", "automatic-updates", "--request", "PUT")
            self.assertEqual((400, []), (status, self.aio_seen))

    def test_nobody_but_an_administrator_reaches_the_place(self):
        """Staff, and a jefatura that administers its group and holds every settings page an administrator may delegate."""
        jefa = self.staff()
        self.occ("group:add", "team-norte")
        self.occ("group:adduser", "team-norte", jefa)
        self.assertEqual(
            200,
            self.ocs(
                "admin", f"/cloud/users/{jefa}/subadmins", "--data", "groupid=team-norte"
            )[0],
        )  # fmt: skip
        delegated = "OCA\\Theming\\Settings\\Admin"
        self.occ("admin-delegation:add", delegated, "team-norte")
        self.occ(
            "admin-delegation:add",
            "OCA\\ApsSuite\\Settings\\Admin",
            "team-norte",
            check=False,
        )
        for user in (self.staff(), jefa):
            with self.subTest(user), self.stand_in():
                for path in (
                    *("version", "aio-settings", "history", "night-window"),
                    *("backup", "backup-places"),
                ):
                    self.assertEqual(403, self.place(user, path)[0], path)
                self.assertEqual(403, self.switch("false", user)[0])
                self.assertEqual(403, self.move_backup(user, folder=FOLDER)[0])
                self.assertEqual(403, self.move("02:00", user)[0])
                self.assertEqual([], self.aio_seen)
                self.assertEqual(403, self.section_status(user))
        self.assertEqual(200, self.section_status("admin"))
        self.assertEqual([], self.history())

    def section_status(self, user):
        """The status Nextcloud answers `user` with at the section's own address."""
        return self.curl(user, "http://localhost/index.php/settings/admin/aps_suite")[0]

    def test_an_administrator_pauses_and_resumes_the_updates_on_the_page(self):
        with self.stand_in():
            page = self.open_place()
            page.get_by_text("Versión instalada: 0.0.0").wait_for()
            page.get_by_text(NO_HISTORY).wait_for()
            switch = page.get_by_role("switch", name=SWITCH)
            expect(switch).not_to_be_checked()
            for size in ({"width": 1280, "height": 900}, {"width": 390, "height": 844}):
                page.set_viewport_size(size)
                for paused, line, note in (
                    (True, PAUSED, "Las actualizaciones están pausadas hasta que"),
                    (False, RESUMED, "se actualizan en la ventana nocturna"),
                ):
                    with self.subTest(size=size["width"], paused=paused):
                        page.get_by_text(SWITCH).click()
                        page.get_by_text(note).wait_for()
                        expect(switch).to_be_checked(checked=paused)
                        self.assertEqual(
                            {"automatic_updates": not paused},
                            [seen[2] for seen in self.aio_seen if len(seen) == 3][-1],
                        )
                        # The newest line of the page's history is this change's.
                        expect(
                            page.get_by_role("listitem").filter(has_text="· admin").first
                        ).to_contain_text(line)  # fmt: skip
                        self.assertEqual(0, page.get_by_text(NO_HISTORY).count())
                        self.assert_fits(page)

    def test_the_page_links_the_settings_of_each_of_our_apps_that_is_on(self):
        with self.stand_in():
            page = self.open_place()
            page.get_by_text(NO_HISTORY).wait_for()
            title = page.get_by_text("Configuración de las aplicaciones")
            self.assertEqual(0, title.count())
            self.our_apps()
            self.reload_apache()
            page.reload()
            title.wait_for()
            for name, path in (
                ("IA", "/settings/admin/ia"),
                ("Recursos Humanos", "/apps/recursos_humanos/#ajustes"),
                ("Totem", "/apps/totem/admin"),
            ):
                link = page.locator("#aps-suite").get_by_role("link", name=name)
                self.assertEqual(path, link.get_attribute("href"))
            links = page.locator("#aps-suite").get_by_role("link")
            self.assertEqual(len(OUR_APPS), links.count())

    def test_the_page_says_that_aio_does_not_answer_or_does_not_take_the_change(self):
        page = self.open_place()
        page.get_by_text("No se pudo leer si las actualizaciones están").wait_for()
        self.assertEqual(0, page.get_by_role("switch", name=SWITCH).count())
        with self.stand_in():
            page.reload()
            page.get_by_role("switch", name=SWITCH).wait_for(state="attached")
        page.get_by_text(SWITCH).click()
        page.get_by_text("No se pudo guardar el cambio.").wait_for()
        expect(page.get_by_role("switch", name=SWITCH)).not_to_be_checked()
        page.get_by_text(NO_HISTORY).wait_for()

    def test_the_page_says_that_without_the_daily_backup_nothing_updates(self):
        off = {
            "daily_backup_time": "",
            "automatic_updates": False,
            "daily_backup": False,
        }
        with self.stand_in(**off):
            page = self.open_place()
            page.get_by_text("La copia de seguridad diaria está apagada.").wait_for()
            expect(page.get_by_role("switch", name=SWITCH)).to_be_disabled()

    def test_the_page_says_that_the_history_was_not_read_and_drops_a_late_answer(self):
        with self.stand_in():
            page = self.open_place()
            page.get_by_text(NO_HISTORY).wait_for()
            page.route("**/api/v1/history*", lambda route: route.abort())
            page.reload()
            page.get_by_text("No se pudo leer el historial.").wait_for()
            page.unroute("**/api/v1/history*")
            held = []
            page.route("**/api/v1/history*", lambda route: held.append(route), times=1)
            page.reload()
            page.get_by_text(SWITCH).click()
            line = page.get_by_role("listitem").filter(has_text=PAUSED)
            line.wait_for()
            # The page's first request, answered now with the history before the change.
            with page.expect_response("**/api/v1/history*"):
                held[0].fulfill(json={"ocs": {"data": []}})
            page.evaluate("new Promise(requestAnimationFrame)")
            self.assertEqual(1, line.count())


FILES_PROVIDER = "files_fulltextsearch"  # full-text search's provider of files
TEAM_FOLDERS = f"{FILES_PROVIDER}/files_group_folders"  # its option, off as it ships
JOB = "OCA\\ApsSuite\\BackgroundJob\\IndexTeamFolders"
FAILED = "Error while running background job"  # what Nextcloud's log says of a job that throws


class TeamFoldersSeam(Seam):
    """A test class whose instance has the store's Groupfolders, each test from no folder."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Docker made the folder for the apps it mounts, as root.
        docker("exec", cls.name, "chown", "www-data", "custom_apps")
        cls.occ("app:install", "groupfolders")

    def setUp(self):
        super().setUp()
        docker("exec", self.name, "rm", "-rf", "data/__groupfolders")
        self.occ("app:enable", "groupfolders")

    def listed_folders(self):
        """Each folder by its mount point, as occ lists it."""
        listed = json.loads(self.occ("groupfolders:list", "--output=json"))
        return {folder["mountPoint"]: folder for folder in listed}

    def grants(self):
        """Each folder's groups with their permissions, by mount point."""
        folders = self.listed_folders().items()
        return {mount: folder["groups_list"] or {} for mount, folder in folders}

    def folder_id(self, mount):
        return str(self.listed_folders()[mount]["id"])

    def grant(self, mount, group, *words):
        self.occ("groupfolders:group", self.folder_id(mount), group, *words)

    def run_steps(self):
        self.occ("aps_suite:steps")


class TeamFolderSearchSeam(TeamFoldersSeam):
    """The index of the team folders' documents, with the stand-in for full-text search."""

    def setUp(self):
        """A server as an earlier release left it: a folder that a group works in, and the option saved as off."""
        super().setUp()
        self.occ("app:enable", SEARCH_APP)
        self.occ("config:app:set", FILES_PROVIDER, "installed_version", "--value=1.0.0")
        self.folders(False)
        self.occ("group:add", "norte")
        self.folder = self.occ("groupfolders:create", "Sector Norte").strip()
        self.occ("groupfolders:group", self.folder, "norte", "read")

    def folders(self, on):
        app, key = TEAM_FOLDERS.split("/")
        self.occ(
            "config:app:set", app, key, "--type=boolean", f"--value={str(on).lower()}"
        )

    def runs_after_a_tick(self):
        """How many times the index command ran once the suite app's job, run at once, ended."""
        self.tick(JOB)
        return self.indexed()

    def test_an_update_turns_the_team_folders_on_and_a_job_indexes_them_once(self):
        self.release()
        self.assert_held({TEAM_FOLDERS: True})
        self.assertEqual(0, self.indexed(), "the update does not wait for the index")
        self.assertEqual([1, 1], [self.runs_after_a_tick() for _ in range(2)])

    def test_a_new_version_of_the_files_provider_is_indexed_once(self):
        self.release()
        self.runs_after_a_tick()
        self.occ("config:app:set", FILES_PROVIDER, "installed_version", "--value=1.0.1")
        self.assertEqual([2, 2], [self.runs_after_a_tick() for _ in range(2)])

    def test_a_group_given_a_folder_or_taken_from_it_is_indexed_once(self):
        self.release()
        self.runs_after_a_tick()
        self.occ("group:add", "sur")
        self.occ("groupfolders:group", self.folder, "sur", "read")
        self.assertEqual([2, 2], [self.runs_after_a_tick() for _ in range(2)])
        self.occ("groupfolders:group", self.folder, "sur", "--delete")
        self.assertEqual([3, 3], [self.runs_after_a_tick() for _ in range(2)])

    def test_the_search_turned_on_again_indexes_what_changed_meanwhile(self):
        self.release()
        self.assertEqual(1, self.runs_after_a_tick())
        self.occ("app:disable", SEARCH_APP)
        self.assertEqual(1, self.runs_after_a_tick())
        self.occ("app:enable", SEARCH_APP)
        self.assertEqual([2, 2], [self.runs_after_a_tick() for _ in range(2)])

    def test_an_index_that_fails_runs_again(self):
        self.release()
        # The stand-in cannot write its line in a folder.
        docker("exec", self.name, "mkdir", INDEX_RUNS)
        self.runs_after_a_tick()
        self.assertIn(FAILED, self.log())
        docker("exec", self.name, "rmdir", INDEX_RUNS)
        self.assertEqual(1, self.runs_after_a_tick())

    def test_the_job_waits_for_the_search_and_for_groupfolders(self):
        self.release()
        for app in (SEARCH_APP, "groupfolders"):
            self.occ("app:disable", app)
            self.assertEqual(0, self.runs_after_a_tick(), app)
            self.assertNotIn(FAILED, self.log(), app)
            self.occ("app:enable", app)
        self.assertEqual(1, self.runs_after_a_tick())

    def test_an_administrator_who_turns_the_team_folders_off_keeps_them_off(self):
        self.release()
        self.folders(False)
        self.release()
        self.assert_held({TEAM_FOLDERS: False})


HR_FOLDER = "Unidades/Recursos Humanos"
DIRECTION = "Unidades/Dirección"
SECRETARY = "role-secretario-direccion"
HR = "role-recursos-humanos"
MANAGE = 31  # Groupfolders' permission bits to read, write, delete and share
EVERY_PERMISSION = ("write", "delete", "share")


class HrFolderSeam(TeamFoldersSeam):
    """The step that takes the folder of «Recursos Humanos» from the Secretario/a de Dirección, once."""

    def setUp(self):
        """A server an earlier release installed: that cargo has every permission in both folders. The app keeps HR's
        cargo and an Overview group in its own, and an administrator let another group write there."""
        super().setUp()
        for group in (SECRETARY, HR, "cat-jefaturas", "norte"):
            self.occ("group:add", group)
        for mount in (HR_FOLDER, DIRECTION):
            self.occ("groupfolders:create", mount)
            self.grant(mount, SECRETARY, *EVERY_PERMISSION)
        self.grant(HR_FOLDER, HR, *EVERY_PERMISSION)
        self.grant(HR_FOLDER, "cat-jefaturas", "read")
        self.grant(HR_FOLDER, "norte", "write")

    def assert_secretary(self, permissions):
        """That cargo holds `permissions` in the folder of «Recursos Humanos», and every other grant is as it was."""
        held = {HR: MANAGE, "cat-jefaturas": 1, "norte": 7}
        if permissions:
            held[SECRETARY] = permissions
        self.assertEqual(
            {HR_FOLDER: held, DIRECTION: {SECRETARY: MANAGE}}, self.grants()
        )

    def listed(self, user, path):
        """The status a WebDAV listing of `path` in the person's files answers, and the names in it."""
        status, body = self.curl(
            user, f"http://localhost/remote.php/dav/files/{user}/{quote(path)}",
            "--request", "PROPFIND", "--header", "Depth: 1",
        )  # fmt: skip
        hrefs = [href.text for href in ET.fromstring(body).iter("{DAV:}href")]
        return status, {unquote(href).rstrip("/").split("/")[-1] for href in hrefs[1:]}

    def test_an_update_takes_the_folder_from_that_cargo_alone(self):
        secretary = self.staff(f"--group={SECRETARY}")
        both = self.staff(f"--group={SECRETARY}", f"--group={HR}")
        self.release()
        self.assert_secretary(None)
        for user, sees, opens in (
            (secretary, {"Dirección"}, 404),
            (both, {"Dirección", "Recursos Humanos"}, 207),
        ):
            # Nextcloud makes the folder that holds the team folders as the person opens their files.
            self.assertIn("Unidades", self.listed(user, "")[1])
            self.assertEqual((207, sees), self.listed(user, "Unidades"))
            self.assertEqual(opens, self.listed(user, HR_FOLDER)[0])

    def test_the_one_command_takes_the_folder_from_that_cargo_too(self):
        self.occ("aps_suite:steps")
        self.assert_secretary(None)

    def test_an_administrator_who_gives_the_folder_back_later_keeps_it_so(self):
        self.release()
        self.grant(HR_FOLDER, SECRETARY, *EVERY_PERMISSION)
        self.release()
        self.occ("aps_suite:steps")
        self.assert_secretary(MANAGE)

    def test_a_read_only_grant_which_the_install_never_gave_stays(self):
        # As the app leaves a cargo that an administrator picked as an Overview group.
        self.grant(HR_FOLDER, SECRETARY, "read")
        self.release()
        self.assert_secretary(1)

    def test_the_step_waits_for_groupfolders(self):
        self.occ("app:disable", "groupfolders")
        self.release()
        self.assertEqual("[]", self.occ("config:app:get", APP, "failed").strip())
        self.occ("app:enable", "groupfolders")
        self.assert_secretary(MANAGE)
        self.release()
        self.assert_secretary(None)


STAFF = {"all-staff": MANAGE}
DIRECTORATE = {
    "role-director-cesfam": MANAGE,
    "role-subdirector-jefe-tecnico": MANAGE,
    SECRETARY: MANAGE,
}
PROTOCOLS, SOME = "Protocolos y normativa", "Unidades/SOME"
SECTOR = "Sectores/Sector Norte"
# The folders of an install that declares TEAMS, by mount point, with each group's permissions.
FOLDERS = {
    PROTOCOLS: STAFF,
    DIRECTION: DIRECTORATE,
    "Unidades/Subdirección": DIRECTORATE,
    SECTOR: STAFF,
    "Programas/Cardiovascular": STAFF,
    SOME: STAFF,
}
REM = "REM"
# The folder of each Optional app that has one, by the app's id.
APP_FOLDERS = {
    "recursos_humanos": {
        HR_FOLDER: {
            "role-director-cesfam": MANAGE,
            "role-subdirector-jefe-tecnico": MANAGE,
            HR: MANAGE,
        }
    },
    "estadistica": {REM: {"all-staff": 1, "role-jefe-some": 1 | 6 | 8}},
}
EVERY_FOLDER = {
    **FOLDERS,
    **APP_FOLDERS["recursos_humanos"],
    **APP_FOLDERS["estadistica"],
}
AUDIT = "\\OCP\\Log\\Audit\\CriticalActionPerformedEvent"  # what Groupfolders says it did, as it does it


class FoldersSeam(TeamFoldersSeam):
    """The step that makes the declared team folders, each with its groups' permissions as it makes it."""

    def setUp(self):
        super().setUp()
        for app in APP_FOLDERS:
            self.place_code(app, "custom_apps")

    def install(self, *apps):
        """What the install and the one command do, with TEAMS declared and these Optional apps ticked."""
        self.hand_over(
            teams=json.dumps(TEAMS), apps=json.dumps({app: app for app in apps})
        )
        self.run_steps()

    def delete(self, mount):
        self.occ("groupfolders:delete", "--force", self.folder_id(mount))

    def cut(self, message, *about, ends="exit(1)"):
        """A run that `ends`, by default with its process, as Groupfolders says `message` with the parameters `about`,
        before the call that did it returns. The step that does it ran, so no later run is cut."""
        dies = (
            f"\\OCP\\Server::get(\\OCP\\EventDispatcher\\IEventDispatcher::class)->addListener({AUDIT}::class,"
            f" fn ($e) => str_contains($e->getLogMessage(), '{message}')"
            f" && array_slice($e->getParameters(), 0, {len(about)}) === {json.dumps(about, ensure_ascii=False)} && {ends})"
        )
        self.step(f"0017-cut-{secrets.token_hex(4)}", dies)
        with self.assertRaises(subprocess.CalledProcessError):
            self.run_steps()

    def test_an_install_makes_each_declared_folder_with_its_groups_permissions(self):
        self.install()
        self.assertEqual(FOLDERS, self.grants())
        self.install("estadistica")
        self.assertEqual({**FOLDERS, **APP_FOLDERS["estadistica"]}, self.grants())
        self.install(*APP_FOLDERS)
        self.assertEqual(EVERY_FOLDER, self.grants())

    def test_the_install_that_brings_groupfolders_makes_the_folders(self):
        self.occ("app:disable", "groupfolders")
        self.install()
        self.assertEqual("[]", self.occ("config:app:get", APP, "failed").strip())
        self.install("groupfolders")
        self.assertEqual(FOLDERS, self.grants())

    def test_a_server_whose_install_handed_over_no_centro_gets_no_folder(self):
        self.run_steps()
        self.release()
        self.assertEqual({}, self.grants())

    def test_an_update_keeps_the_grants_people_changed_and_makes_a_missing_folder_again(
        self,
    ):
        self.install(*APP_FOLDERS)
        self.occ("group:add", "norte")
        self.occ("groupfolders:create", "Comité")
        self.grant(DIRECTION, "norte", "read")
        self.grant(PROTOCOLS, "all-staff", "read")
        self.grant(SOME, "all-staff", "--delete")
        for group in APP_FOLDERS["recursos_humanos"][HR_FOLDER]:
            self.grant(HR_FOLDER, group, "--delete")
        self.grant(HR_FOLDER, "cat-jefaturas", "read")
        changed = {
            **EVERY_FOLDER,
            "Comité": {},
            DIRECTION: {**DIRECTORATE, "norte": 1},
            PROTOCOLS: {"all-staff": 1},
            SOME: {},
            HR_FOLDER: {"cat-jefaturas": 1},
        }
        for update in (self.release, self.run_steps):
            self.delete(SECTOR)
            kept = self.listed_folders()
            update()
            self.assertEqual(changed, self.grants())
            now = self.listed_folders()
            self.assertEqual(kept, {mount: now[mount] for mount in kept})

    def test_a_run_cut_before_a_folder_gets_its_groups_gives_them_on_the_next_one(self):
        self.install(*APP_FOLDERS)
        for mount in (HR_FOLDER, REM):
            with self.subTest(mount):
                self.delete(mount)
                self.cut("was created", mount)
                self.assertEqual({**EVERY_FOLDER, mount: {}}, self.grants())
                self.release()
                self.assertEqual(EVERY_FOLDER, self.grants())

    def test_a_run_cut_between_two_groups_gives_both_on_the_next_one(self):
        self.install(*APP_FOLDERS)
        for ends in ("exit(1)", "throw new \\RuntimeException('Sin arreglo')"):
            with self.subTest(ends):
                self.delete(REM)
                self.cut("The permissions of group", "role-jefe-some", ends=ends)
                self.assertEqual({}, self.grants()[REM])
                self.run_steps()
                self.assertEqual(EVERY_FOLDER, self.grants())

    def test_a_folder_a_cut_run_left_keeps_the_groups_somebody_gave_it_since(self):
        self.install(*APP_FOLDERS)
        self.delete(HR_FOLDER)
        self.cut("was created", HR_FOLDER)
        self.grant(HR_FOLDER, "cat-jefaturas", "read")
        kept = {**EVERY_FOLDER, HR_FOLDER: {"cat-jefaturas": 1}}
        self.run_steps()
        self.assertEqual(kept, self.grants())
        self.grant(HR_FOLDER, "cat-jefaturas", "--delete")
        self.run_steps()
        self.assertEqual({**kept, HR_FOLDER: {}}, self.grants())

    def test_an_update_from_v1_4_0_deletes_nothing_and_gives_rem(self):
        """v1.4.0 made every folder but «REM», and gave the Secretario/a de Dirección the one of «Recursos Humanos»."""
        left = {**FOLDERS, HR_FOLDER: {**DIRECTORATE, HR: MANAGE}}
        for group in {group for groups in left.values() for group in groups}:
            self.occ("group:add", group)
        for mount, groups in left.items():
            made = self.occ("groupfolders:create", mount).strip()
            for group in groups:
                self.occ("groupfolders:group", made, group, *EVERY_PERMISSION)
        self.occ("group:add", "norte")
        self.grant(SOME, "norte", "write")
        self.occ("groupfolders:create", "Comité")
        before = self.listed_folders()
        files = "data/__groupfolders/*/files"
        docker("exec", "--user", "www-data", self.name, "sh", "-c", f'for d in {files}; do echo acta > "$d/acta.txt"; done')  # fmt: skip
        self.release()
        self.install(*APP_FOLDERS)
        self.assertEqual(
            {**EVERY_FOLDER, SOME: {**STAFF, "norte": 7}, "Comité": {}}, self.grants()
        )
        now = self.listed_folders()
        self.assertEqual(
            {mount: folder["id"] for mount, folder in before.items()},
            {mount: now[mount]["id"] for mount in before},
        )
        kept = docker("exec", self.name, "sh", "-c", f"cat {files}/acta.txt")
        self.assertEqual(["acta"] * len(before), kept.splitlines())


INTRAVOX = "http://localhost/index.php/apps/intravox/api"
HEADING = {
    "column": 1,
    "order": 1,
    "type": "heading",
    "content": "Bienvenida",
    "level": 3,
}
OLD_HOME = "page-aps-00000001-0000-4000-8000-000000000001"
# «Inicio» and the menu as the install wrote them up to v1.4.0 (its aps/provisionador/steps/welcome.py), with the
# establishment's heading alone of its rows.
OLD_PAGES = {
    "home.json": {
        "uniqueId": OLD_HOME,
        "title": "Inicio",
        "language": "es",
        "layout": {
            "columns": 1,
            "sideColumns": [],
            "rows": [
                {"columns": 1, "widgets": [HEADING]},
            ],
        },
    },
    "navigation.json": {
        "type": "megamenu",
        "items": [
            {
                "id": "nav_inicio",
                "title": "Inicio",
                "uniqueId": OLD_HOME,
                "url": None,
                "target": None,
                "children": [],
            }
        ],
    },
}


INTRANET_GRANTS = {"all-staff": MANAGE, "admin": MANAGE}
WELCOME_JOB = "OCA\\ApsSuite\\BackgroundJob\\SetUpWelcome"
WELCOME_FAILED = (
    "El paso «0019-welcome» falló: Nextcloud no pudo completar «occ intravox:site»."
)
BULLETINS = "/apps/ia/api/v1/bulletins"
DIGEST_STEP = "0020-weekly-digest"
DIGEST_FAILED = f"El paso «{DIGEST_STEP}» falló: Nextcloud no pudo completar «occ ia:bulletin:preset»."
# What a staff member edits in the intranet, and what a jefatura does.
STAFF_EDITS = {"Ayuda", "a Team page", "an aviso in SOME"}
EDITS = {*STAFF_EDITS, "Inicio", "the menu", "an aviso in Establecimiento"}


class WelcomeSeam(TeamFoldersSeam):
    """The welcome step against the IntraVox release aps/pins.json pins: what its site command makes of the facts the
    step hands it, on a new server and on one v1.4.0 installed, and who may do what in the Intranet. And the weekly
    digest, the preset Bulletin of the «IA» release pinned there, which reads the Intranet's avisos."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        aps = SUITE.parent
        released = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        pins = json.loads((aps / "pins.json").read_text())
        (released / "pins.json").write_text(
            json.dumps([app for app in pins if app["id"] in ("intravox", "ia")])
        )
        subprocess.run(
            [
                aps / "release/retry-refused.sh", sys.executable, "-I", aps / "release/apps.py",
                released / "pins.json", aps / "provisionador/apps.pub", released,
            ],
            check=True,
        )  # fmt: skip
        for app in ("intravox", "ia"):
            docker("cp", str(released / app), f"{cls.name}:/var/www/html/custom_apps/")
            docker("exec", cls.name, "chown", "-R", "www-data", f"custom_apps/{app}")

    def setUp(self):
        """An install up to the calendar: the wizard handed over what it knows, and the steps before the welcome step
        made the groups and each declared team's folder."""
        super().setUp()
        self.occ("app:enable", "intravox")
        self.context = SimpleNamespace(
            suite=self.port(),
            name="los-castanos.example",
            centre={
                "code": "999001",
                "type": "CESFAM",
                "name": "Centro de Salud Familiar Los Castaños",
                "short_name": "CESFAM Los Castaños",
                "comuna": "Santiago",
                "comuna_code": "13101",
                "health_service": "Servicio de Salud Metropolitano Central",
                "timezone": "America/Santiago",
            },
            teams=teams.declare(["Norte"], ["Cardiovascular"], ["SOME", "Farmacia"]),
            optional=(),
            ai=False,
            upgrade=False,
            restored=False,
        )
        # As the wizard hands them over, but for the apps, which would come from the store.
        answers = suite_steps.answers(self.context)
        self.hand_over(**{key: answers[key] for key in answers if key == "teams" or key.startswith("centre_")})  # fmt: skip
        self.run_steps()
        # The homes the last test's accounts left: the fresh database does not know them, and Nextcloud refuses their names.
        docker("exec", self.name, "rm", "-rf", *(f"data/{user}" for user in teams.SERVICE_USERS))  # fmt: skip
        self.assertEqual([], efemerides.run(self.context))
        self.person = self.staff(f"--group={teams.STAFF}")

    def port(self):
        """The Provisionador's own port, whose commands run in the throwaway Nextcloud."""
        port = Suite.__new__(Suite)
        port.execute = lambda _, command, stdin="", *__, **___: docker(
            "exec", "--interactive", "--user", "www-data", self.name, *command, stdin=stdin,
        )  # fmt: skip
        return port

    def welcome(self, **answers):
        """The wizard's last run of the steps, which hands over the calendar's link and `answers`."""
        link = efemerides.held(self.context.suite)["link"]
        for key, value in {"efemerides": link, **answers}.items():
            self.occ("config:app:set", APP, key, f"--value={value}")
        self.run_steps()

    def welcome_jobs(self):
        jobs = json.loads(self.occ("background-job:list", "--output=json"))
        return [job["class"] for job in jobs if job["class"] == WELCOME_JOB]

    def update(self):
        """A night's update, with no wizard: Nextcloud's upgrade, then the cron run that finds the suite up."""
        self.release()
        self.tick(WELCOME_JOB)
        self.assertEqual([], self.welcome_jobs())

    def as_v1_4_0(self):
        """The server as v1.4.0 left it, with its two pages in the Intranet."""
        self.occ("config:app:set", "intravox", "groupfolder_name", "--value=Intranet")
        self.occ("intravox:setup", "--skip-demo")
        [intranet] = [
            str(folder["id"])
            for folder in json.loads(self.occ("groupfolders:list", "--output=json"))
            if folder["mountPoint"] == "Intranet"
        ]
        self.occ("groupfolders:group", intranet, teams.STAFF, *teams.MANAGE)
        files = f"data/__groupfolders/{intranet}/files/es"
        for name, page in OLD_PAGES.items():
            docker(
                "exec", "--interactive", "--user", "www-data", self.name,
                "sh", "-c", f"mkdir -p {files} && cat > {files}/{name}",
                stdin=json.dumps(page, ensure_ascii=False, indent=1) + "\n",
            )  # fmt: skip
        self.occ("groupfolders:scan", intranet)
        self.occ("intravox:reindex")

    def answer(self, person, path, body=None, verb="PUT"):
        """The status and body IntraVox answers `person` at `path`, to a change when `body` is given."""
        change = () if body is None else (
            "--request", verb, "--header", "Content-Type: application/json", "--data", json.dumps(body),
        )  # fmt: skip
        return self.curl(
            person, f"{INTRAVOX}/{path}", "--header", "OCS-APIRequest: true", *change,
        )  # fmt: skip

    def intranet(self, path, body=None, verb="PUT"):
        """What IntraVox answers the staff member, who may do what they ask."""
        status, answer = self.answer(self.person, path, body, verb)
        self.assertIn(status, (200, 201), answer)
        return json.loads(answer)

    def edits(self, person):
        """What `person` may change in the intranet, by trying each: save the menu and each page as it is, and post an
        aviso in each folder."""
        tries = {
            "the menu": ("navigation", self.intranet("navigation")["navigation"], "POST"),
            **{
                name: (f"pages/{page}", self.intranet(f"pages/{page}"), "PUT")
                for name, page in (
                    ("Inicio", "page-inicio"), ("Ayuda", "page-ayuda"), ("a Team page", self.some_page()),
                )
            },
            **{
                f"an aviso in {folder}": (
                    "pages",
                    {
                        "id": f"aviso-{secrets.token_hex(4)}",
                        "title": "Aviso de prueba",
                        "layout": {"columns": 1, "rows": [{"columns": 1, "widgets": [HEADING]}]},
                        "parentPath": f"es/Avisos/{folder}",
                    },
                    "POST",
                )
                for folder in ("SOME", "Establecimiento")
            },
        }  # fmt: skip
        found = {name: self.answer(person, *asked) for name, asked in tries.items()}
        for name, (status, answer) in found.items():
            self.assertIn(status, (200, 201, 403), f"{name}: {answer}")
        return {name for name, (status, _) in found.items() if status != 403}

    def permit(self, path, group, *words):
        """An administrator's change in the Intranet's advanced permissions."""
        self.occ(
            "groupfolders:permissions", self.folder_id("Intranet"), f"--group={group}", "--", path, *words,
        )  # fmt: skip

    def pages(self):
        """Each page's title by its id."""
        return {page["uniqueId"]: page["title"] for page in self.intranet("pages")}

    def some_page(self):
        """The id of SOME's Team page; its page of avisos has the same title."""
        [page] = [
            page
            for page, title in self.pages().items()
            if title == "SOME" and page.startswith("page-equipo-")
        ]
        return page

    def site_menu(self):
        """The menu as nested titles, each with the page it opens."""

        def titles(items):
            return [
                (item["title"], item["uniqueId"], titles(item.get("children") or []))
                for item in items
            ]

        return titles(self.intranet("navigation")["navigation"]["items"])

    def content(self, page):
        """What a person writes in a page: its title and its layout."""
        answer = self.intranet(f"pages/{page}")
        return answer["title"], answer["layout"]

    def widgets(self, page, kind):
        return [
            widget
            for row in self.content(page)[1]["rows"]
            for widget in row["widgets"]
            if widget["type"] == kind
        ]

    def headings(self, page):
        return [widget["content"] for widget in self.widgets(page, "heading")]

    def assert_teams_in(self, menu):
        """The menu holds the declared teams by kind, each entry opening a page the staff member reads."""
        [equipos] = [children for title, _, children in menu if title == "Equipos"]
        self.assertEqual(
            {
                "Sectores": ["Sector Norte"],
                "Programas": ["Programa Cardiovascular"],
                "Unidades": ["SOME", "Farmacia"],
            },
            {kind: [team for team, *_ in found] for kind, _, found in equipos},
        )
        opened = {page for _, _, found in equipos for _, page, _ in found}
        self.assertLessEqual(opened, self.pages().keys())

    def test_a_new_server_opens_inicio_with_the_declared_teams_in_its_menu(self):
        self.welcome()
        self.assertEqual("Inicio", self.pages()["page-inicio"])
        self.assertIn("Del establecimiento", self.headings("page-inicio"))
        self.assert_teams_in(self.site_menu())
        self.assertEqual(
            {
                "name": "Centro de Salud Familiar Los Castaños",
                "line": "Santiago · Servicio de Salud Metropolitano Central",
            },
            json.loads(self.occ("config:app:get", "intravox", "site_header")),
        )
        some = self.some_page()
        [files] = self.widgets(some, "file-story")
        self.assertEqual("Unidades/SOME", files["config"]["folderPath"])
        [jefatura] = self.widgets(some, "people")
        [role] = jefatura["filters"]
        self.assertEqual(("role", "Jefe/a de SOME"), (role["fieldName"], role["value"]))
        [directory] = self.widgets("page-directorio", "people")
        [categories] = directory["viewerFilters"]["facets"]
        self.assertEqual(
            [
                "cat-clinicos",
                "cat-tecnicos",
                "cat-administrativos",
                "cat-jefaturas",
                "cargo-accounts",
            ],
            categories["values"],
        )
        [left_out] = directory["filters"]
        self.assertEqual(
            ("not_in", ["service-accounts"]), (left_out["operator"], left_out["values"])
        )

    def test_only_a_jefatura_or_an_administrator_edits_inicio_the_menu_and_the_establishments_avisos(
        self,
    ):
        self.welcome()
        self.assertEqual(STAFF_EDITS, self.edits(self.person))
        for group in (teams.JEFATURAS, "admin"):
            with self.subTest(group):
                person = self.staff(f"--group={teams.STAFF}", f"--group={group}")
                self.assertEqual(EDITS, self.edits(person))

    def test_the_welcome_page_waits_for_the_wizards_last_run(self):
        self.release()
        self.assertEqual([], self.welcome_jobs())
        self.assertNotIn("Intranet", self.grants())
        self.assertIsNotNone(self.version("dashboard"))

    def test_the_wizards_run_after_an_update_leaves_no_job_to_repeat_it(self):
        self.welcome()
        self.release()
        self.assertEqual([WELCOME_JOB], self.welcome_jobs())
        self.welcome()
        self.assertEqual([], self.welcome_jobs())

    def test_the_welcome_page_needs_intravox_and_groupfolders(self):
        for app in ("intravox", "groupfolders"):
            with self.subTest(app):
                self.occ("app:disable", app)
                self.welcome()
                self.release()
                self.assertEqual([], self.welcome_jobs())
                self.assertIsNotNone(self.version("dashboard"))
                self.occ("app:enable", app)

    def test_staff_land_on_inicio_the_only_home_until_an_administrator_chooses_another(
        self,
    ):
        def home():
            landing = self.occ("config:system:get", "defaultapp").strip()
            return landing, self.version("dashboard") is not None

        self.welcome()
        self.assertEqual(("intravox", False), home())
        self.occ("app:enable", "dashboard")
        self.put({"defaultapp": "files"})
        for run in (self.update, self.welcome):
            run()
            self.assertEqual(("files", True), home())

    def test_inicio_follows_the_apps_that_are_on(self):
        def linked():
            tiles = [tile for block in self.widgets("page-inicio", "links") for tile in block["items"]]  # fmt: skip
            return "IA" in [tile["text"] for tile in tiles]

        self.welcome()
        self.assertFalse(linked())
        self.occ("app:enable", "ia")
        self.welcome()
        self.assertTrue(linked())
        self.occ("app:disable", "ia")
        self.update()
        self.assertFalse(linked())

    def bulletins(self, person):
        """The Bulletins «IA» answers `person`, each with what an Editor sees of it."""
        status, listed = self.ocs(person, BULLETINS)
        self.assertEqual(200, status)
        return [
            self.ocs(person, f"{BULLETINS}/{each['id']}")[1]["bulletin"]
            for each in listed["bulletins"]
        ]

    def jefatura(self):
        return self.staff(f"--group={teams.STAFF}", f"--group={teams.JEFATURAS}")

    def test_the_install_with_ia_makes_the_weekly_digest_and_one_its_editors_deleted_stays_gone(
        self,
    ):
        self.occ("app:enable", "ia")
        self.welcome()
        jefatura = self.jefatura()
        [digest] = self.bulletins(jefatura)
        self.assertEqual(
            {
                "name": "Resumen del establecimiento",
                "role": "editor",
                "editorGroup": teams.JEFATURAS,
                "sources": ["Protocolos y normativa", "Avisos"],
                "readers": [teams.STAFF],
                "readsAsIa": True,
                "schedule": {"kind": "weekly", "day": 1},
            },
            {
                **{key: digest[key] for key in ("name", "role", "readsAsIa", "schedule")},
                "editorGroup": digest["editorGroup"]["id"],
                "sources": [source["name"] for source in digest["sources"]],
                "readers": [group["id"] for group in digest["readers"]],
            },
        )  # fmt: skip
        [read] = self.bulletins(self.person)
        self.assertEqual((digest["id"], "reader"), (read["id"], read["role"]))
        status, _ = self.ocs(jefatura, f"{BULLETINS}/{digest['id']}", "--request", "DELETE")  # fmt: skip
        self.assertEqual(200, status)
        for run in (self.update, self.welcome):
            with self.subTest(run.__name__):
                run()
                self.assertEqual([], self.bulletins(jefatura))

    def acceptance(self):
        """aps/acceptance/ia.py, what the «IA» checks share, speaking to the throwaway Nextcloud."""

        def as_person(user, _, method, url, body=None, headers=None):
            asked = {"OCS-APIRequest": "true", **(headers or {})}
            status, answer = self.curl(
                user, url, "--request", method,
                *(word for name in asked for word in ("--header", f"{name}: {asked[name]}")),
                *(() if body is None else ("--data-binary", body.decode())),
            )  # fmt: skip
            return status, answer.encode()

        shell = ("exec", "--user", "www-data", self.name, "sh", "-c")
        for module, name, stand_in in (
            (browser, "as_person", as_person),
            (ia, "as_person", as_person),
            (ia, "occ", lambda command: docker(*shell, f"php occ {command}")),
            (ia, "_suite", "http://localhost"),
        ):
            self.enterContext(mock.patch.object(module, name, stand_in))

    def test_the_acceptance_checks_take_the_turn_the_digest_due_that_day_would_have(
        self,
    ):
        self.occ("app:enable", "ia")
        self.acceptance()
        # A daily digest is due in the window on any day the test runs, as the Monday one is in one that ends on Monday.
        ia.off_hours("admin", None, [], -1, 3)
        self.welcome()
        admin = self.jefatura()
        [digest] = self.bulletins(admin)
        sources = [{key: source[key] for key in ("type", "id")} for source in digest["sources"]]  # fmt: skip
        status, _ = ia.ocs(
            admin, None, "PUT", f"{BULLETINS}/{digest['id']}",
            {"name": digest["name"], "sources": sources, "readers": [teams.STAFF], "schedule": {"kind": "daily"}},
        )  # fmt: skip
        self.assertEqual(200, status)
        # The pages of «Avisos» the welcome step writes hold no text: without a document no Model is asked.
        (name, notice), (other, text), *_ = ia.NOTICES.items()
        ia.put(admin, None, quote(f"{PROTOCOLS}/{name}"), notice.encode())
        ia.tick()
        [digest] = self.bulletins(admin)
        self.assertEqual(2, digest["writing"]["steps"])  # a Reading, the Resumen
        self.occ("group:adduser", "admin", admin)

        ia.no_digest(admin, None)
        self.assertEqual([], self.bulletins(admin))
        ia.off_hours(admin, None, [teams.JEFATURAS], -1, 3)
        folder = ia.mkdir(admin, None, "Protocolos")
        ia.put(admin, None, f"Protocolos/{other}", text.encode())
        ia.share(admin, None, "/Protocolos", teams.JEFATURAS)
        status, answer = ia.ocs(
            admin, None, "POST", BULLETINS,
            {
                "name": "Boletín de protocolos", "editorGroup": teams.JEFATURAS, "readers": [teams.JEFATURAS],
                "sources": [{"type": "folder", "id": str(folder)}], "schedule": {"kind": "daily"},
            },
        )  # fmt: skip
        self.assertEqual(201, status, answer)
        ia.tick()
        [bulletin] = self.bulletins(admin)
        self.assertEqual(2, bulletin["writing"]["steps"])  # 0 while it waits its turn

    def test_the_acceptance_checks_say_what_keeps_the_digest_or_a_step_under_way(self):
        self.occ("app:enable", "ia")
        self.acceptance()
        self.welcome()
        reader = self.staff(f"--group={teams.STAFF}", "--group=admin")
        with self.assertRaisesRegex(SystemExit, "Resumen del establecimiento.* 403"):
            ia.no_digest(reader, None)
        self.assertEqual(1, len(self.bulletins(reader)))
        with (
            mock.patch.object(ia, "tasks", side_effect=[["a step"], []]),
            mock.patch.object(ia.time, "sleep") as slept,
        ):
            ia.settled()
        slept.assert_called_once_with(ia.PAUSE)
        with (
            mock.patch.object(ia, "tasks", return_value=["a step"]),
            mock.patch.object(ia, "STEP", -1),
            self.assertRaisesRegex(SystemExit, "leaving 1 task in flight"),
        ):
            ia.settled()

    def test_a_server_that_gets_ia_later_gets_the_digest_once_with_nobody_at_the_wizard(
        self,
    ):
        self.welcome()
        self.assertNotIn(DIGEST_STEP, self.ran())
        self.occ("app:enable", "ia")
        self.release()
        jefatura = self.jefatura()
        self.assertEqual([], self.bulletins(jefatura))
        self.assertEqual("success", self.warning()[0])
        self.tick(WELCOME_JOB)
        [digest] = self.bulletins(jefatura)
        self.assertIn(DIGEST_STEP, self.ran())
        self.update()
        self.assertEqual([digest], self.bulletins(jefatura))

    def test_a_source_of_the_digest_that_ia_cannot_open_is_named_until_it_can(self):
        self.occ("app:enable", "ia")
        self.run_steps()  # before the calendar there is no Intranet yet, which is no failure
        account = teams.SERVICE_USERS[0]
        self.occ("group:removeuser", teams.STAFF, account)
        with self.assertRaises(subprocess.CalledProcessError):
            self.welcome()
        failed = f"{DIGEST_FAILED} El comando dijo: La cuenta «IA» no encuentra la carpeta «Protocolos y normativa»."
        self.assertEqual([failed], json.loads(self.occ("config:app:get", APP, "failed")))  # fmt: skip
        self.update()
        self.assertIn(failed, self.warning()[1])
        self.occ("group:adduser", teams.STAFF, account)
        self.update()
        self.assertEqual("success", self.warning()[0])
        self.assertEqual(1, len(self.bulletins(self.person)))

    def test_a_jefatura_outside_the_staff_is_named_with_the_folder_they_cannot_open(
        self,
    ):
        self.occ("app:enable", "ia")
        name = f"Rosa Quilaleo {secrets.token_hex(4)}"
        self.staff("--display-name", name, f"--group={teams.JEFATURAS}")
        with self.assertRaises(subprocess.CalledProcessError):
            self.welcome()
        [failed] = json.loads(self.occ("config:app:get", APP, "failed"))
        self.assertTrue(failed.startswith(DIGEST_FAILED), failed)
        for told in (failed, self.warning()[1]):
            self.assertIn(f"«Protocolos y normativa» no la puede abrir: {name}.", told)
        self.assertNotIn(name, self.log())

    def test_an_update_gives_the_intranets_permissions_back(self):
        self.welcome()
        self.permit("es/inicio", teams.STAFF, "+write", "+create", "+delete")
        self.permit("es/Avisos", teams.STAFF, "clear")
        intranet = self.folder_id("Intranet")
        files = f"data/__groupfolders/{intranet}/files/es"
        docker("exec", "--user", "www-data", self.name, "mkdir", "-p", f"{files}/images", f"{files}/_resources")  # fmt: skip
        self.occ("groupfolders:scan", intranet)
        self.update()
        rules = json.loads(
            self.occ("groupfolders:permissions", intranet, "--output=json")
        )
        staffed = {
            path
            for path, given in rules.items()
            if teams.STAFF in [rule["mapping"]["id"] for rule in given]
        }
        self.assertIn("es/Ayuda", staffed)
        for folder in ("es/images", "es/_resources"):  # they hold no page
            self.assertNotIn(folder, staffed)
        self.assertEqual(STAFF_EDITS, self.edits(self.person))
        self.occ(
            "groupfolders:permissions", intranet, "--disable"
        )  # an administrator turned the advanced permissions off
        self.assertEqual(EDITS, self.edits(self.person))
        self.update()
        self.assertEqual(STAFF_EDITS, self.edits(self.person))

    def test_an_update_keeps_a_page_an_administrator_closed_and_another_groups_permission(
        self,
    ):
        self.welcome()
        self.permit("es/Ayuda", teams.STAFF, "-read")
        self.permit("es/inicio", "cat-clinicos", "+write")
        self.update()
        self.assertNotIn("page-ayuda", self.pages())
        clinician = self.staff(f"--group={teams.STAFF}", "--group=cat-clinicos")
        inicio = ("pages/page-inicio", self.intranet("pages/page-inicio"))
        self.assertEqual(200, self.answer(clinician, *inicio)[0])
        self.assertEqual(403, self.answer(self.person, *inicio)[0])

    def test_an_update_keeps_an_administrators_grant_and_adds_a_missing_page(self):
        self.welcome()
        self.assertEqual(INTRANET_GRANTS, self.grants()["Intranet"])
        ours = self.intranet("pages/page-ayuda")
        ours["layout"]["rows"] = [{"columns": 1, "widgets": [HEADING]}]
        self.intranet("pages/page-ayuda", ours)
        self.grant("Intranet", "cat-clinicos", "read")
        self.grant("Intranet", teams.STAFF, "read")
        self.grant("Intranet", "IntraVox Users", "read")
        self.occ("groupfolders:permissions", self.folder_id("Intranet"), "--disable")
        some = self.some_page()
        status, answer = self.answer("admin", f"pages/{some}", {}, "DELETE")
        self.assertEqual(200, status, answer)
        self.assertNotIn(some, self.pages())
        self.update()
        self.assertEqual(
            {**INTRANET_GRANTS, "cat-clinicos": 1}, self.grants()["Intranet"]
        )
        self.assertIn(some, self.pages())
        self.assertEqual(["Bienvenida"], self.headings("page-ayuda"))

    def test_a_team_without_its_folder_is_named_and_gets_no_page(self):
        self.welcome()
        self.release()
        self.occ("groupfolders:delete", "--force", self.folder_id("Unidades/SOME"))
        self.tick(WELCOME_JOB)
        self.assertIn(
            "El paso «0019-welcome» falló: Falta la carpeta de equipo «Unidades/SOME».",
            self.warning()[1],
        )
        self.update()
        self.assertEqual("success", self.warning()[0])

    def test_an_inicio_that_cannot_be_set_up_is_named_to_who_installs_and_to_an_administrator(
        self,
    ):
        self.as_v1_4_0()
        intranet = self.folder_id("Intranet")

        def rights(mode):
            """Nextcloud reads them from its cache, which a scan fills: `intravox:setup` leaves one running, and the site
            command may come first. This one ends before the step runs, and waits while that one holds the lock."""
            self.shell(f"chmod {mode} data/__groupfolders/{intranet}/files/es")
            self.wait(lambda: self.occ("groupfolders:scan", intranet, check=False))

        rights(500)  # IntraVox cannot write «Inicio»
        with self.assertRaises(subprocess.CalledProcessError):
            self.welcome()
        told = f'{WELCOME_FAILED} El comando dijo: No create permission for folder "inicio".'
        self.assertEqual([told], json.loads(self.occ("config:app:get", APP, "failed")))
        self.update()
        self.assertIn(told, self.warning()[1])
        rights(700)
        self.update()
        self.assertEqual(("success", ""), self.warning())

    def test_an_upgrade_replaces_an_untouched_inicio_and_keeps_a_persons_page_and_menu_entry(
        self,
    ):
        self.as_v1_4_0()
        layout = {"columns": 1, "rows": [{"columns": 1, "widgets": [HEADING]}]}
        own = self.intranet(
            "pages", {"id": "manos", "title": "Lavado de manos", "layout": layout}, "POST"
        )["uniqueId"]  # fmt: skip
        menu = self.intranet("navigation")["navigation"]
        entry = {"id": "nav_manos", "title": "Lavado de manos", "uniqueId": own, "children": []}  # fmt: skip
        self.intranet("navigation", {**menu, "items": [*menu["items"], entry]}, "POST")
        page = self.content(own)
        for run in (self.welcome, self.update):
            with self.subTest(run.__name__):
                run()
                pages, menu = self.pages(), self.site_menu()
                self.assertNotIn(OLD_HOME, pages)
                self.assertIn("Del establecimiento", self.headings("page-inicio"))
                self.assertNotIn("Bienvenida", self.headings("page-inicio"))
                self.assertEqual(page, self.content(own))
                self.assertEqual(
                    [("Inicio", "page-inicio", []), ("Lavado de manos", own, [])],
                    menu[:2],
                )
                self.assert_teams_in(menu)
                self.intranet(f"pages/{own}", self.intranet(f"pages/{own}"))

    def test_an_upgrade_keeps_an_inicio_a_person_edited_and_tells_the_administrators(
        self,
    ):
        self.as_v1_4_0()
        home = self.intranet(f"pages/{OLD_HOME}")
        home["layout"]["rows"][0]["widgets"][0]["content"] = "Nuestro Inicio"
        self.intranet(f"pages/{OLD_HOME}", home)
        for run in (self.welcome, self.update):
            with self.subTest(run.__name__):
                run()
                self.assertEqual(["Nuestro Inicio"], self.headings("page-inicio"))
                self.assert_teams_in(self.site_menu())
        status, told = self.ocs("admin", "/apps/notifications/api/v2/notifications")
        self.assertEqual(200, status)
        self.assertEqual(
            ["Hay un nuevo Inicio disponible"],
            [each["subject"] for each in told if each["app"] == "intravox"],
        )

    def health_link(self):
        """The one address the Efemérides block of «Inicio» reads."""
        [calendar] = self.widgets("page-inicio", "calendar")
        [link] = calendar["externalIcsUrls"]
        return link

    def health_days(self, start="", end=""):
        """What the Efemérides block of «Inicio» shows the staff member, or would between two dates: each day's name with
        its date."""
        asked = {
            "externalIcsUrls": json.dumps([self.health_link()]),
            "rangeStart": start,
            "rangeEnd": end,
            "limit": 20,
        }
        shown = self.intranet(f"calendar/events?{urlencode(asked)}")["events"]
        return {(day["summary"], day["start"][:10]) for day in shown}

    def health_calendar(self, person, path="", *options):
        """The status and body of `person`'s Calendario at `path`, or of every calendar in it."""
        return self.curl(
            person, f"http://localhost/remote.php/dav/calendars/{person}/{path}", *options
        )  # fmt: skip

    def test_inicio_shows_the_health_days_which_no_staff_member_has_in_their_calendario(
        self,
    ):
        self.welcome()
        self.assertTrue(self.health_days(), "no health day in the next 30 days")
        # The dates their owners give: the last day of February, a leap year's too, the Friday before the equinox, a week
        # and, as 1 November 2029 is a Thursday, the Saturday of the weekend after it (Ley 21.846).
        for name, day, after in (
            ("Día de las Enfermedades Raras", "2027-02-28", "2027-03-01"),
            ("Día de las Enfermedades Raras", "2028-02-29", "2028-03-01"),
            ("Día Mundial del Sueño", "2027-03-19", "2027-03-20"),
            ("Semana Mundial de la Lactancia Materna", "2028-08-01", "2028-08-08"),
            ("Día Nacional de la Teletón", "2029-11-10", "2029-11-11"),
        ):
            with self.subTest(name, day=day):
                self.assertIn((name, day), self.health_days(day, after))
        jefa = self.staff(f"--group={teams.STAFF}", f"--group={teams.JEFATURAS}")
        for person, calendars in ((self.person, 0), (jefa, 1)):
            status, listed = self.health_calendar(person, "", "--request", "PROPFIND")
            self.assertEqual(207, status)
            self.assertEqual(
                calendars, listed.count("<d:displayname>Efemérides Salud"), listed
            )

    def test_an_upgrade_keeps_what_a_jefatura_changed_or_erased_and_the_public_link_changes_nothing(
        self,
    ):
        self.welcome()
        link = self.health_link()
        jefa = self.staff(f"--group={teams.STAFF}", f"--group={teams.JEFATURAS}")
        shared = f"{efemerides.OWNER}_shared_by_{efemerides.OWNER}"
        braille = f"{shared}/dia-mundial-del-braille.ics"
        status, event = self.health_calendar(jefa, braille)
        self.assertEqual(200, status)
        ours = event.replace("Día Mundial del Braille", "Nuestro día del Braille")
        self.assertEqual(
            204,
            self.health_calendar(jefa, braille, "--request", "PUT", "--data-binary", ours)[0],
        )  # fmt: skip
        self.assertEqual(
            204,
            self.health_calendar(jefa, f"{shared}/dia-mundial-sin-tabaco.ics", "--request", "DELETE")[0],
        )  # fmt: skip
        self.assertEqual([], efemerides.run(self.context))
        self.welcome()
        self.assertEqual(link, self.health_link())
        calendar = docker("exec", self.name, "curl", "--silent", "--fail", link)
        self.assertEqual(198, calendar.count("BEGIN:VEVENT"))
        self.assertIn("SUMMARY:Nuestro día del Braille", calendar)
        self.assertNotIn("Día Mundial Sin Tabaco", calendar)
        # Nextcloud answers 404 to a change at a public link, and the day is still there.
        for verb, expected in (("DELETE", "404"), ("GET", "200")):
            answered = docker(
                "exec", self.name, "curl", "--silent", "--output", "/dev/null", "--write-out", "%{http_code}",
                "--request", verb, link.replace("?export", "/dia-mundial-del-braille.ics"),
            )  # fmt: skip
            self.assertEqual(expected, answered, verb)

    def test_a_run_cut_short_leaves_no_calendar_so_the_next_one_makes_it_whole(self):
        day = {
            "id": "dia", "name": "Día", "rrule": "FREQ=YEARLY", "start": "2027-01-04", "end": "2027-01-05",
            "source": "https://example.org/",
        }  # fmt: skip
        calendar = (self.person, "Prueba", teams.JEFATURAS)
        with self.assertRaises(subprocess.CalledProcessError):
            self.context.suite.calendar(*calendar, [day, day])  # its second is refused
        self.assertEqual(
            {"shared": False, "link": ""}, self.context.suite.calendar(*calendar)
        )
        self.assertTrue(self.context.suite.calendar(*calendar, [day])["shared"])


FAILED_STEP_AGAIN = "La suite vuelve a intentarlo en su próxima actualización."
FAILED_NIGHT_AGAIN = "La suite vuelve a intentarlo la próxima noche."
STORE_APP = (
    "agenda"  # an app of the store, on the server and behind the store's version
)
OTHER_STORE_APP = "zapatos"
NO_STORE = "La tienda de aplicaciones de Nextcloud no respondió, así que sus aplicaciones no se actualizaron."
PIN_FILE = "lib/pins.json"  # in the suite app, as the image carries it
AGENDA_UPDATED = "«Agenda» se actualizó de la versión 1.0.0 a la versión 1.1.0."
STARTUP_APPS = (
    "deck",
    "notes",
    "tasks",
)  # AIO's startup apps up to v1.4.0, which the suite never chose
OUR_APP = "propia"  # an app of ours, whose id the store offers above its pin
OUR_APPS_FOLDER = "/usr/src/nextcloud/aps_apps"  # in the container: our apps, as the image carries them
TEXTS_BUILT = "/tmp/browser-texts-built"  # in the container: a line for each run of the stand-in for browser-texts.php
UPDATE_JOB = "OCA\\ApsSuite\\BackgroundJob\\UpdateStoreApps"
CA_CONFIG = """[ca]
default_ca = ca
[ca]
database = index
default_md = sha256
default_crl_days = 30
"""


class StoreAppsSeam(Seam):
    """The apps the install hands over and their nightly update, against a stand-in for Nextcloud's app store that signs
    what it offers with a code signing authority of its own, which the throwaway Nextcloud trusts."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.authority = Path(tempfile.mkdtemp(prefix="aps-suite-seam-store-"))
        cls.addClassCleanup(shutil.rmtree, cls.authority)
        (cls.authority / "index").touch()
        (cls.authority / "ca.cnf").write_text(CA_CONFIG)
        cls.openssl(
            "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "ca.key", "-out", "ca.crt",
            "-subj", "/CN=Tienda de prueba", "-days", "2",
        )  # fmt: skip
        cls.openssl(
            "ca", "-gencrl", "-config", "ca.cnf", "-keyfile", "ca.key", "-cert", "ca.crt", "-out", "ca.crl",
        )  # fmt: skip
        for file in ("crt", "crl"):
            docker(
                "cp", str(cls.authority / f"ca.{file}"),
                f"{cls.name}:/var/www/html/resources/codesigning/root.{file}",
            )  # fmt: skip
        cls.offered, cls.archives, cls.running = [], {}, []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                body = cls.archives.get(self.path)
                if body is not None:
                    cls.running.append(docker("top", cls.name, "-eo", "pid,args"))
                if self.path == "/apps.json":
                    body = json.dumps(cls.offered).encode()
                self.send_response(404 if body is None else 200)
                self.send_header("Content-Length", str(len(body or b"")))
                self.end_headers()
                self.wfile.write(body or b"")

            def log_message(self, *args):
                pass

        port = cls.enterClassContext(listening((bridge_gateway(), 0), Handler))
        cls.store_url = f"http://{HOST}:{port}"
        cls.sh(
            "chown www-data custom_apps"
            f' && echo \'<?php file_put_contents("{TEXTS_BUILT}", "built\\n", FILE_APPEND);\' > /browser-texts.php'
        )

    @classmethod
    def openssl(cls, *args, stdin=None):
        return subprocess.run(
            ["openssl", *args],
            cwd=cls.authority,
            input=stdin,
            capture_output=True,
            check=True,
        ).stdout

    @classmethod
    def sh(cls, script):
        return docker("exec", cls.name, "sh", "-c", script)

    def setUp(self):
        super().setUp()
        self.offered.clear()
        self.sh(
            f"rm -rf custom_apps/{STORE_APP} custom_apps/{OTHER_STORE_APP} custom_apps/{OUR_APP} {OUR_APPS_FOLDER} {TEXTS_BUILT} data/appdata_*/appstore"
        )
        self.occ("config:system:set", "appstoreurl", f"--value={self.store_url}")
        self.occ(
            "config:system:set",
            "allow_local_remote_servers",
            "--type=boolean",
            "--value=true",
        )
        for app in STARTUP_APPS:
            self.sh(f"rm -rf custom_apps/{app}")
        self.place_code(OUR_APP, OUR_APPS_FOLDER)
        self.place_code(OUR_APP, "custom_apps")
        self.release_apps()

    def release_apps(self, *apps):
        """The pin file of the release the server runs."""
        (self.app / APP / PIN_FILE).write_text(json.dumps(apps))

    def offer(self, app, version, nextcloud=34):
        """The store's newest release of an app, signed for its id. Its list says it runs from Nextcloud 34 on, as a
        release's lower bound says to Nextcloud, whatever `nextcloud` its own info.xml asks for."""
        archive = app_code(app, version, nextcloud)
        self.openssl(
            "req", "-newkey", "rsa:2048", "-nodes", "-keyout", "app.key", "-out", "app.csr", "-subj", f"/CN={app}",
        )  # fmt: skip
        certificate = self.openssl(
            "x509", "-req", "-in", "app.csr", "-CA", "ca.crt", "-CAkey", "ca.key", "-CAcreateserial", "-days", "2",
        )  # fmt: skip
        self.archives[f"/{app}-{version}.tar.gz"] = archive
        self.offered[:] = [held for held in self.offered if held["id"] != app]
        self.offered.append(
            {
                "id": app,
                "certificate": certificate.decode(),
                "releases": [
                    {
                        "version": version,
                        "isNightly": False,
                        "rawPlatformVersionSpec": ">=34",
                        "rawPhpVersionSpec": "*",
                        "download": f"{self.store_url}/{app}-{version}.tar.gz",
                        "signature": base64.b64encode(
                            self.openssl(
                                "dgst", "-sha512", "-sign", "app.key", stdin=archive
                            )
                        ).decode(),
                    }
                ],
            }
        )
        # Nextcloud keeps the list an hour, by the time it holds beside it.
        self.sh(
            'find data -name apps.json -exec sed -i \'s/"timestamp":[0-9]*/"timestamp":0/\' {} +'
        )

    def cron(self, night="yes"):
        """A run of AIO's cron in the container the suite's start made; `night`, what AIO told that container."""
        self.run_job(UPDATE_JOB, UPDATE_NEXTCLOUD_APPS=night)

    def night(self, settings=SETTINGS):
        """AIO's night ended: it made the container anew, and cron runs, with AIO's `settings` to read."""
        self.sh("rm -f /tmp/aps-store-apps-updated")
        with aio_stand_in(self.aio_address, self.aio_token, [], settings):
            self.cron()

    def versions(self):
        return self.version(STORE_APP), self.version(OUR_APP)

    def behind(self):
        """A server whose store app and own app are on at 1.0.0 while the store offers 1.1.0 of both ids."""
        self.place_code(STORE_APP, "custom_apps")
        for app in (STORE_APP, OUR_APP):
            self.occ("app:enable", app)
            self.offer(app, "1.1.0")

    def texts_built(self):
        return self.sh(f"cat {TEXTS_BUILT} 2>/dev/null; true").count("built")

    def test_a_night_updates_a_store_app_and_leaves_an_id_of_ours_alone(self):
        self.behind()
        self.offer(APP, "99.0.0")
        self.night()
        self.assertEqual(("1.1.0", "1.0.0"), self.versions())
        self.assertEqual(("success", ""), self.warning())
        self.assertEqual(1, self.texts_built(), "the browser gets the new texts")
        self.night()
        self.assertEqual(
            [("El servidor", AGENDA_UPDATED)],
            self.history(),
            "the night with nothing new leaves no line",
        )

    def test_a_night_leaves_one_history_line_for_all_the_store_apps_it_updated(self):
        self.behind()
        self.place_code(OTHER_STORE_APP, "custom_apps")
        self.occ("app:enable", OTHER_STORE_APP)
        self.offer(OTHER_STORE_APP, "2.0.3")
        self.night()
        zapatos = "«Zapatos» se actualizó de la versión 1.0.0 a la versión 2.0.3."
        self.assertEqual(
            [("El servidor", f"{AGENDA_UPDATED} {zapatos}")], self.history()
        )

    def test_a_paused_server_updates_no_store_app(self):
        self.behind()
        self.night({**SETTINGS, "automatic_updates": False})
        self.assertEqual(("1.0.0", "1.0.0"), self.versions())

    def test_a_start_that_is_not_the_nights_updates_no_store_app(self):
        self.behind()
        self.sh("rm -f /tmp/aps-store-apps-updated")
        with aio_stand_in(self.aio_address, self.aio_token, []):
            self.cron(night="")
        self.assertEqual(("1.0.0", "1.0.0"), self.versions())

    def test_store_apps_update_once_a_night(self):
        self.behind()
        self.night()
        self.offer(STORE_APP, "1.2.0")
        with aio_stand_in(self.aio_address, self.aio_token, []):
            self.cron()  # a later run of cron, or a reboot of the server, which keeps the container
        self.assertEqual("1.1.0", self.versions()[0])
        self.night()
        self.assertEqual("1.2.0", self.versions()[0])
        self.night()
        self.assertEqual(2, self.texts_built(), "a night with no update builds none")

    def test_the_night_s_job_is_an_update_under_way_only_while_an_app_updates(self):
        """AIO's page and the repair command refuse to stop the suite by this name in the process list. Each app has a
        process of its own, so the hour after which they refuse no more is each app's."""
        self.behind()
        self.place_code(OTHER_STORE_APP, "custom_apps")
        self.occ("app:enable", OTHER_STORE_APP)
        self.offer(OTHER_STORE_APP, "1.1.0")
        script = SUITE.parents[1] / "Containers/mastercontainer/suite-back.sh"
        name = re.search(r"pgrep .* -f '([^']+)'", script.read_text())[1]
        self.running.clear()
        self.night()
        updates = [
            [line for line in seen.splitlines() if re.search(name, line)]
            for seen in [*self.running, docker("top", self.name, "-eo", "pid,args")]
        ]
        self.assertEqual([1, 1, 0], [len(lines) for lines in updates], updates)
        self.assertEqual(
            {STORE_APP, OTHER_STORE_APP},
            {lines[0].split()[-1] for lines in updates[:2]},
        )

    def test_an_update_that_fails_leaves_its_app_on_at_its_version_and_an_administrator_is_told(
        self,
    ):
        self.behind()
        self.place_code(OTHER_STORE_APP, "custom_apps")
        self.occ("app:enable", OTHER_STORE_APP)
        self.offer(OTHER_STORE_APP, "1.1.0")
        self.offer(STORE_APP, "1.1.0", nextcloud=33)
        self.night()
        self.assertEqual(
            ("1.0.0", "1.1.0"), (self.version(STORE_APP), self.version(OTHER_STORE_APP))
        )
        status = json.loads(self.occ("status", "--output=json"))
        self.assertEqual(
            (False, False), (status["maintenance"], status["needsDbUpgrade"])
        )
        severity, text = self.warning()
        self.assertEqual("error", severity)
        self.assertEqual(
            1, text.count("«Agenda» no se pudo actualizar y sigue en la versión 1.0.0.")
        )
        self.assertIn(FAILED_NIGHT_AGAIN, text)
        self.assertNotIn("en su próxima actualización", text)
        self.assertNotIn("Agenda", self.history()[0][1], "it did not update")
        self.offer(STORE_APP, "1.1.1")
        self.night()
        self.assertEqual("1.1.1", self.versions()[0])
        self.assertEqual(("success", ""), self.warning())

    def test_when_aio_does_not_answer_nothing_updates_until_the_next_night_and_an_administrator_is_told(
        self,
    ):
        self.behind()
        self.sh("rm -f /tmp/aps-store-apps-updated")
        self.cron()
        self.assertEqual(("1.0.0", "1.0.0"), self.versions())
        severity, text = self.warning()
        self.assertEqual("error", severity)
        self.assertIn("No se pudo leer la configuración de AIO", text)
        self.assertIn(FAILED_NIGHT_AGAIN, text)
        self.assertNotIn("en su próxima actualización", text)
        self.assertNotIn(self.aio_token, self.sh("cat data/nextcloud.log"))
        self.night()
        self.assertEqual(("1.1.0", "1.0.0"), self.versions())
        self.assertEqual(("success", ""), self.warning())

    def test_a_store_that_does_not_answer_is_told_until_a_night_reaches_it(self):
        self.behind()
        self.occ("config:system:set", "appstoreurl", f"--value=http://{HOST}:9")
        for _ in range(2):
            self.night()
            self.assertEqual(("1.0.0", "1.0.0"), self.versions())
            severity, text = self.warning()
            self.assertEqual("error", severity)
            self.assertEqual(1, text.count(f"{NO_STORE} {FAILED_NIGHT_AGAIN}"), text)
        self.assertEqual([], self.history())
        self.occ("config:system:set", "appstoreurl", f"--value={self.store_url}")
        self.occ("config:app:delete", "settings", "appstore-fetcher-lastFailure")
        self.offer(STORE_APP, "1.0.0")
        self.night()
        self.assertEqual(("success", ""), self.warning(), "nothing new is no failure")

    def test_the_night_of_a_release_turns_on_its_new_default_apps_alone(self):
        self.place_code(OTHER_STORE_APP, "custom_apps")
        self.occ("app:enable", OTHER_STORE_APP)
        self.occ("app:disable", OTHER_STORE_APP)  # an administrator
        self.place_code("deck", "custom_apps")
        self.place_code("notes", "custom_apps")
        self.offer(STORE_APP, "1.1.0")
        self.release_apps(
            {"id": OUR_APP, "name": "Propia", "source": "own"},
            {"id": STORE_APP, "name": "Agenda", "source": "store"},
            {"id": OTHER_STORE_APP, "name": "Zapatos", "source": "store"},
            {"id": "deck", "name": "Deck", "source": "own", "optional": True},
            {"id": "notes", "name": "IA", "source": "own", "ai": True},
        )
        self.night()
        self.assertEqual(("1.1.0", "1.0.0"), self.versions())
        self.assertIsNone(self.version(OTHER_STORE_APP), "turned off")
        self.assertIsNone(self.version("deck"), "not chosen")
        self.assertIsNone(self.version("notes"), "«IA»'s own step installs it")
        self.assertEqual(("success", ""), self.warning())
        self.assertEqual(1, self.texts_built(), "the browser gets the new texts")
        self.occ("app:disable", OUR_APP)
        self.night()
        self.assertIsNone(self.version(OUR_APP), "turned off after the release's night")

    def test_a_new_default_app_that_does_not_install_is_told_and_tried_the_next_night(
        self,
    ):
        self.release_apps(
            {"id": STORE_APP, "name": "Agenda", "source": "store"},
            {"id": OUR_APP, "name": "Propia", "source": "own"},
        )
        self.offer(OTHER_STORE_APP, "1.1.0")  # the store answers, without «Agenda»
        self.night()
        self.assertEqual((None, "1.0.0"), self.versions())
        failed = f"«Agenda» no se pudo instalar. {FAILED_NIGHT_AGAIN}"
        self.assertIn(failed, self.warning()[1])
        self.offer(STORE_APP, "1.1.0")
        self.night()
        self.assertEqual("1.1.0", self.version(STORE_APP))
        self.assertEqual(("success", ""), self.warning())

    def test_a_failed_step_and_a_failed_night_each_say_when_the_suite_tries_again(self):
        self.step("0000-broken", "throw new \\Error('Sin arreglo.')")
        self.occ("aps_suite:steps", check=False)
        step = f"El paso «0000-broken» falló: Sin arreglo. {FAILED_STEP_AGAIN}"
        night = f"No se pudo leer la configuración de AIO, así que las aplicaciones de la tienda no se actualizaron. {FAILED_NIGHT_AGAIN}"
        contact = "Si el aviso sigue, contacta a APS Conecta."
        self.assertEqual(("error", f"{step} {contact}"), self.warning())
        self.sh("rm -f /tmp/aps-store-apps-updated")
        self.cron()  # AIO does not answer
        self.assertEqual(("error", f"{step} {night} {contact}"), self.warning())

    def test_the_install_enables_every_app_handed_over(self):
        self.offer(STORE_APP, "1.1.0")
        self.offer(OUR_APP, "1.1.0")
        self.hand_over(apps=json.dumps({STORE_APP: "Agenda", OUR_APP: "Propia"}))
        self.occ("aps_suite:steps")
        self.assertEqual(
            ("1.1.0", "1.0.0"),
            self.versions(),
            "a store app from the store, ours from the code the image carries",
        )
        self.occ("app:disable", STORE_APP)
        self.release("0003-newer")
        self.assertIsNone(
            self.versions()[0], "an app turned off stays off when the suite starts"
        )
        self.occ("aps_suite:steps")
        self.assertEqual("1.1.0", self.versions()[0])
        self.assertEqual(
            [], self.put_back(), "no app handed over is of the Safety list"
        )

    def test_an_app_limited_to_a_group_is_on_and_stays_limited(self):
        self.occ("group:add", "clinicos")
        self.occ("app:enable", OUR_APP, "--groups", "clinicos")
        self.hand_over(apps=json.dumps({OUR_APP: "Propia"}))
        self.occ("aps_suite:steps")
        self.assertEqual(
            '["clinicos"]',
            self.occ("config:app:get", OUR_APP, "enabled").strip(),
        )

    def test_an_app_that_does_not_install_is_named_and_the_others_are_enabled(self):
        self.hand_over(
            apps=json.dumps(
                {STORE_APP: "Agenda", OUR_APP: "Propia", OTHER_STORE_APP: "Zapatos"}
            )
        )
        self.offer(OTHER_STORE_APP, "1.1.0")
        with self.assertRaises(subprocess.CalledProcessError) as red:
            self.occ("aps_suite:steps")
        self.assertIn(
            "El paso «0000-apps» falló: Nextcloud no pudo instalar «Agenda».\n",
            red.exception.stdout,
        )
        self.assertEqual(
            ("1.0.0", "1.1.0"), (self.version(OUR_APP), self.version(OTHER_STORE_APP))
        )

    def test_a_restored_server_keeps_the_apps_its_copy_brought(self):
        """Its copy holds the app at an older version than the store's."""
        self.behind()
        self.hand_over(apps=json.dumps({STORE_APP: "Agenda", OUR_APP: "Propia"}))
        self.occ("aps_suite:steps")
        self.assertEqual(("1.0.0", "1.0.0"), self.versions())


WINDOW = "Hora de tu centro"
CLOSED = "Durante esa hora la suite se cierra y nadie puede usarla"
CLOCK = "Cuando cambie la hora"
MONTHS = [
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
]


def utc(local, zone):
    """The UTC hour at which the clock of `zone` reads `local` today."""
    offset = datetime.now(ZoneInfo(zone)).utcoffset()
    return (datetime.strptime(local, "%H:%M") - offset).strftime("%H:%M")


def clock_change(start, zone):
    """The next clock change of `zone` within a year as the place tells it, its date there and the hour the window that
    starts at `start` moves to, found by asking each hour's offset; None without one."""
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    before = now.astimezone(ZoneInfo(zone)).utcoffset()
    for hours in range(1, 366 * 24):
        at = (now + timedelta(hours=hours)).astimezone(ZoneInfo(zone))
        if at.utcoffset() != before:
            moved = (
                datetime.strptime(start, "%H:%M") + at.utcoffset() - before
            ).strftime("%H:%M")
            return {
                "date": f"{at.day} de {MONTHS[at.month - 1]} de {at.year}",
                "start": moved,
            }
    return None


class NightWindowSeam(PlacePage):
    """The ventana nocturna an administrator moves, in the centre's own time; AIO and «IA» hold it in UTC."""

    def in_zone(self, zone):
        self.occ("config:system:set", "default_timezone", f"--value={zone}")

    def held_by_ia(self):
        return self.occ("config:app:get", "ia", "backup_time", check=False).strip()

    def test_the_window_is_shown_and_moved_in_the_centres_own_time_and_recorded(self):
        self.occ("aps_suite:steps")
        self.record_audit()
        for zone in ("America/Santiago", "America/Punta_Arenas", "Pacific/Easter"):
            with self.subTest(zone), self.stand_in(daily_backup_time="06:00"):
                self.in_zone(zone)
                offset = datetime.now(ZoneInfo(zone)).utcoffset()
                was = (datetime(2026, 1, 1, 6) + offset).strftime("%H:%M")
                self.assertEqual(
                    (200, {"start": was, "clock_change": clock_change(was, zone)}),
                    self.place("admin", "night-window"),
                )
                lines = len(self.history())
                window = {"start": "23:30", "clock_change": clock_change("23:30", zone)}
                self.assertEqual((200, window), self.move("23:30"))
                self.assertEqual((200, window), self.place("admin", "night-window"))
                self.assertEqual((200, window), self.move("23:30"))
                self.assertEqual(
                    [{"daily_backup_time": utc("23:30", zone)}], self.changes()
                )
                said = f"Movió la ventana nocturna de las {was} a las 23:30."
                self.assertEqual(("admin", said), self.history()[0])
                self.assertEqual(lines + 1, len(self.history()))
                self.assertIn(("admin", said), self.audited(said))
        self.assertEqual(3, len(self.audited("Movió la ventana nocturna")))
        self.assertIsNone(clock_change("23:30", "America/Punta_Arenas"))
        self.assertIsNotNone(clock_change("23:30", "America/Santiago"))

    def test_ia_holds_the_time_aio_holds_also_while_it_is_off(self):
        self.in_zone("America/Santiago")
        with self.stand_in():
            self.assertEqual(200, self.move("01:00")[0])
            self.assertEqual("", self.held_by_ia())  # no «IA» on this server
            self.our_apps()
            self.reload_apache()
            self.move("01:00")
            self.assertEqual(utc("01:00", "America/Santiago"), self.held_by_ia())
            self.occ("app:disable", "ia")
            self.move("04:00")
            self.assertEqual(utc("04:00", "America/Santiago"), self.held_by_ia())
        with aio_stand_in(self.aio_address, secrets.token_hex(24), []):
            status, data = self.move("05:00")
        self.assertEqual(
            (502, "No se pudo cambiar la configuración de AIO."),
            (status, data["message"]),
        )
        self.assertEqual(utc("04:00", "America/Santiago"), self.held_by_ia())
        self.assertEqual(2, len(self.history()))

    def test_an_hour_that_is_none_is_refused_and_asks_aio_nothing(self):
        with self.stand_in():
            for start in ("24:00", "23:60", "2:00", "02:00\n", "", "ahora"):
                with self.subTest(start):
                    self.assertEqual(400, self.move(start)[0])
            self.assertEqual(
                400, self.place("admin", "night-window", "--request", "PUT")[0]
            )
            self.assertEqual([], self.aio_seen)

    def test_without_the_daily_backup_there_is_no_window(self):
        off = {"daily_backup_time": "", "automatic_updates": False}
        with self.stand_in(**off, daily_backup=False):
            self.assertEqual(
                (200, {"start": None, "clock_change": None}),
                self.place("admin", "night-window"),
            )
            page = self.open_place()
            page.get_by_text(
                "Sin la copia de seguridad diaria no hay ventana nocturna."
            ).wait_for()
            self.assertEqual(0, page.get_by_role("combobox", name=WINDOW).count())

    def test_an_administrator_moves_the_window_on_the_page_with_the_keyboard_alone(
        self,
    ):
        self.occ("aps_suite:steps")
        self.in_zone("America/Santiago")
        was = (
            datetime(2026, 1, 1, 6)
            + datetime.now(ZoneInfo("America/Santiago")).utcoffset()
        ).strftime("%H:%M")
        with self.stand_in():
            page = self.open_place()
            window = page.get_by_role("combobox", name=WINDOW)
            chosen = page.locator("#aps-suite .night-window")
            expect(chosen).to_contain_text(f"{was}–{int(was[:2]) + 1:02}:00")
            page.get_by_text(CLOSED).wait_for()
            for size, start, shown in (
                ({"width": 1280, "height": 900}, "13:00", "13:00–14:00"),
                ({"width": 390, "height": 844}, "23:00", "23:00–00:00"),
            ):
                with self.subTest(size=size["width"]):
                    page.set_viewport_size(size)
                    window.focus()
                    page.keyboard.type(shown[:2])
                    # The window that ends at that hour is not offered.
                    expect(page.get_by_role("option")).to_have_text([shown])
                    self.assert_fits(page)
                    page.keyboard.press("Enter")
                    line = page.get_by_role("listitem").filter(
                        has_text=f"a las {start}."
                    )
                    line.wait_for()
                    expect(chosen).to_contain_text(shown)
                    change = clock_change(start, "America/Santiago")
                    page.get_by_text(CLOCK).wait_for()
                    expect(chosen).to_contain_text(change["date"])
                    expect(chosen).to_contain_text(f"a las {change['start']}")
                    expect(chosen).to_contain_text(
                        "Si prefieres otra hora, muévela a partir del día siguiente."
                    )
                    self.assertEqual(
                        {"daily_backup_time": utc(start, "America/Santiago")},
                        self.changes()[-1],
                    )
            self.in_zone("America/Punta_Arenas")  # its clock never changes
            self.reload_apache()
            page.reload()
            window.wait_for()  # the answer renders it together with the clock's line
            self.assertEqual(0, page.get_by_text(CLOCK).count())

    def test_the_page_says_that_the_window_was_not_read_or_not_moved(self):
        page = self.open_place()
        page.get_by_text("No se pudo leer la ventana nocturna.").wait_for()
        window = page.get_by_role("combobox", name=WINDOW)
        self.assertEqual(0, window.count())
        with self.stand_in():
            page.reload()
            window.wait_for()
        chosen = page.locator("#aps-suite .night-window")
        before = chosen.inner_text()
        window.focus()
        page.keyboard.type("13:00")
        page.keyboard.press("Enter")
        page.get_by_text("No se pudo mover la ventana nocturna.").wait_for()
        self.assertEqual(before, chosen.inner_text())


SSH = {"host": "copias.example", "port": 22, "user": "borg", "folder": "/srv/copias"}
REPOSITORY = "ssh://borg@copias.example:22/srv/copias"
MOVED_BACKUP = "Cambió el destino de las copias de seguridad a {}. Las copias anteriores siguen en {}."
NO_COMPUTER = {
    "refused": "El otro computador (copias.example) no responde por SSH.",
    "key": "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIKestaeslaclavepublicadelservidordeprueba aio",
}


class BackupSeam(PlacePage):
    """Where the backup goes, as AIO holds it, and the change to another destination, which AIO tests."""

    def test_the_destination_and_the_last_backup_are_told_in_the_centres_time(self):
        self.in_santiago()
        when = "26 de diciembre de 2026, 3:00"
        for last, said in (
            (BACKUP["last_backup"], {"failed": False, "last": when}),
            ({"at": 1798264812, "failed": True}, {"failed": True, "last": when}),
            ({"at": None, "failed": False}, {"failed": False, "last": None}),
        ):
            with self.subTest(last), self.stand_in(last_backup=last):
                self.assertEqual(
                    (200, {"destination": DISK, **said}), self.place("admin", "backup")
                )
        with self.stand_in():
            self.assertEqual((200, PLACES), self.place("admin", "backup-places"))

    def test_a_switch_leaves_one_history_line_and_one_audit_line(self):
        self.occ("aps_suite:steps")
        self.record_audit()
        with self.stand_in():
            status, backup = self.move_backup(ssh=SSH)
            self.assertEqual((200, REPOSITORY), (status, backup["destination"]))
            self.move_backup(ssh=SSH)  # the same: nothing is recorded
            self.assertEqual(200, self.move_backup(folder=FOLDER)[0])
            self.assertEqual(
                [{"ssh": SSH}, {"ssh": SSH}, {"folder": FOLDER}], self.changes()
            )
            said = [
                MOVED_BACKUP.format(FOLDER, REPOSITORY),
                MOVED_BACKUP.format(REPOSITORY, DISK),
            ]
            self.assertEqual([("admin", line) for line in said], self.history())
        for line in said:
            self.assertEqual([("admin", line)], self.audited(line))

    def test_a_refused_destination_is_told_with_its_reason_and_leaves_no_line(self):
        with self.stand_in(refusal=NO_COMPUTER):
            status, answer = self.move_backup(ssh=SSH)
            self.assertEqual(
                (400, {"message": NO_COMPUTER["refused"], "key": NO_COMPUTER["key"]}),
                (status, answer),
            )
            self.assertEqual(DISK, self.place("admin", "backup")[1]["destination"])
            self.assertEqual([], self.history())

    def test_a_change_that_names_no_destination_or_two_asks_aio_nothing(self):
        with self.stand_in():
            for asked in ({}, {"folder": FOLDER, "ssh": SSH}):
                with self.subTest(asked):
                    self.assertEqual(400, self.move_backup(**asked)[0])
            self.assertEqual([], self.aio_seen)

    def test_aio_that_does_not_answer_is_a_clear_error_that_holds_no_token(self):
        for (status, data), said in (
            (self.place("admin", "backup"), "No se pudo leer la configuración de AIO."),
            (
                self.place("admin", "backup-places"),
                "No se pudieron leer los discos de este servidor.",
            ),
            (
                self.move_backup(folder=FOLDER),
                "No se pudo cambiar la configuración de AIO.",
            ),
        ):
            with self.subTest(said):
                self.assertEqual((502, said), (status, data["message"]))
                self.assertNotIn(self.aio_token, json.dumps(data))
        self.assertEqual([], self.history())

    def open_backup(self, size):
        """The place open at that size, and its section of the backup."""
        page = self.open_place()
        page.set_viewport_size(size)
        return page, page.locator("#aps-suite .backup")

    def name_computer(self, section, folder):
        """Another computer typed as the new destination, with the folder as it is given."""
        section.get_by_text("Otro computador (SSH)").click()
        for label, value in (
            ("Nombre o dirección", SSH["host"]),
            ("Usuario", SSH["user"]),
            ("Carpeta", folder),
        ):
            section.get_by_label(label, exact=True).fill(value)

    def test_an_administrator_changes_the_destination_on_the_page(self):
        self.in_santiago()
        sizes = ({"width": 1280, "height": 900}, {"width": 390, "height": 844})
        for changes, size in enumerate(sizes, 1):
            with self.subTest(size["width"]), self.stand_in():
                page, section = self.open_backup(size)
                expect(section).to_contain_text(DISK)
                expect(section).to_contain_text("26 de diciembre de 2026, 3:00")
                self.assert_fits(page)
                section.get_by_role("button", name="Cambiar el destino").click()
                expect(
                    section.get_by_role("radio", name="Kingston (/dev/sdc)")
                ).to_be_disabled()
                expect(section).to_contain_text("(212 GB libres)")
                expect(section).to_contain_text("(sin espacio suficiente)")
                expect(section).to_contain_text("sudo aps-conecta disco")
                self.name_computer(section, f" {SSH['folder']} ")
                self.assert_fits(page)
                section.get_by_role("button", name="Probar y guardar").click()
                expect(section).to_contain_text(f"Las anteriores siguen en {DISK}.")
                expect(section).to_contain_text(REPOSITORY)
                self.assertEqual([{"ssh": SSH}], self.changes())
                line = MOVED_BACKUP.format(REPOSITORY, DISK)
                expect(
                    page.get_by_role("listitem").filter(has_text=line)
                ).to_have_count(changes)
                self.assert_fits(page)

    def test_the_page_says_why_a_destination_is_refused_and_shows_the_key(self):
        for size in ({"width": 1280, "height": 900}, {"width": 390, "height": 844}):
            with self.subTest(size["width"]), self.stand_in(refusal=NO_COMPUTER):
                page, section = self.open_backup(size)
                section.get_by_role("button", name="Cambiar el destino").click()
                self.name_computer(section, SSH["folder"])
                section.get_by_role("button", name="Probar y guardar").click()
                section.get_by_text(NO_COMPUTER["refused"]).wait_for()
                section.get_by_text(NO_COMPUTER["key"]).wait_for()
                self.assert_fits(page)
                section.get_by_role("button", name="Cancelar").click()
                section.get_by_role("button", name="Cambiar el destino").wait_for()
                expect(section).to_contain_text(DISK)
                self.assertEqual([], self.history())

    def test_the_page_says_that_the_last_backup_failed_or_that_there_is_none(self):
        for last, said in (
            ({"at": None, "failed": False}, "Todavía no hay copias."),
            ({"at": 1798264812, "failed": True}, "La última copia de seguridad falló."),
        ):
            with self.subTest(said), self.stand_in(last_backup=last):
                self.open_place().get_by_text(said).wait_for()
        self.open_place().get_by_text("No se pudo leer dónde se guardan").wait_for()


class UninstallSeam(PlacePage):
    """«Desinstalar la suite»: the page tells how it is done on the server, and does nothing itself."""

    NAME = "Desinstalar la suite"
    # The browser gives a page its clipboard at an https address alone, as each centre's is and this container's is not,
    # where Nextcloud puts one of its own.
    CLIPBOARD = """Object.defineProperty(navigator, "clipboard", {value: {
        writeText: async (text) => { if (%s) { throw new Error("refused") } window.copied = text },
    }})"""

    def open_steps(self, refuses="false"):
        """The place, with a browser's clipboard that takes what it is given, or `refuses`, and the steps its last
        section opens."""
        page = self.open_place()
        page.add_init_script(self.CLIPBOARD % refuses)
        page.reload()
        page.get_by_role("button", name=self.NAME).click()
        steps = page.get_by_role("dialog", name=self.NAME)
        steps.wait_for()
        return page, steps

    def test_the_last_section_shows_the_steps_and_copies_the_command_and_changes_nothing(
        self,
    ):
        self.in_santiago()
        with self.stand_in():
            page, steps = self.open_steps()
            sent = []
            page.on("request", lambda request: sent.append(request))
            for size in ({"width": 1280, "height": 900}, {"width": 390, "height": 844}):
                with self.subTest(size["width"]):
                    page.set_viewport_size(size)
                    page.reload()
                    page.get_by_text(NO_HISTORY).wait_for()
                    titles = page.locator("#aps-suite h2").all_inner_texts()
                    self.assertEqual(self.NAME, titles[-1])
                    self.assert_fits(page)
                    sent.clear()
                    page.get_by_role("button", name=self.NAME).click()
                    expect(steps.get_by_role("listitem")).to_contain_text(
                        [
                            "Avisa al personal.",
                            "sudo aps-conecta desinstalar",
                            "Abre el enlace que aparece.",
                        ]
                    )
                    expect(steps).to_contain_text(
                        "Última copia de seguridad: 26 de diciembre de 2026, 3:00, sin errores."
                    )
                    self.assert_fits(page)
                    steps.get_by_role("button", name="Copiar el comando").click()
                    steps.get_by_role("button", name="Comando copiado").wait_for()
                    self.assertEqual(
                        "sudo aps-conecta desinstalar", page.evaluate("window.copied")
                    )
                    steps.get_by_text("Cerrar", exact=True).click()
                    expect(steps).to_have_count(0)
                    asked = [
                        (request.method, request.url.partition("/apps/")[2])
                        for request in sent
                        if "/apps/user_status/" not in request.url  # Nextcloud's own
                    ]
                    self.assertIn(("GET", "aps_suite/api/v1/backup"), asked)
                    self.assertEqual({"GET"}, {method for method, _ in asked})
            self.assertEqual([], self.changes())
        self.assertEqual([], self.history())

    def test_a_backup_that_failed_or_is_missing_or_cannot_be_read_is_told(self):
        self.in_santiago()
        for last, said in (
            (
                {"at": 1798264812, "failed": True},
                "La última copia de seguridad falló. La última que resultó bien es del 26 de diciembre de 2026, 3:00.",
            ),
            (
                {"at": None, "failed": True},
                "La última copia de seguridad falló. Todavía no hay copias que hayan resultado bien.",
            ),
            ({"at": None, "failed": False}, "Todavía no hay copias de seguridad."),
        ):
            with self.subTest(said), self.stand_in(last_backup=last):
                _page, steps = self.open_steps()
                steps.get_by_text(said).wait_for()
        _page, steps = self.open_steps()  # AIO does not answer
        steps.get_by_text("No se pudo leer la última copia de seguridad.").wait_for()
        expect(steps).to_contain_text("sudo aps-conecta desinstalar")

    def test_a_late_answer_does_not_replace_the_last_openings(self):
        self.in_santiago()
        with self.stand_in():
            page = self.open_place()
            # «Copias de seguridad» asks the same route: its own request ends before one is held.
            page.locator("#aps-suite").get_by_text("26 de diciembre de 2026").wait_for()
            held = []
            page.route("**/api/v1/backup", lambda route: held.append(route), times=1)
            steps = page.get_by_role("dialog", name=self.NAME)
            page.get_by_role("button", name=self.NAME).click()
            steps.get_by_text("Cerrar", exact=True).click()
            expect(steps).to_have_count(0)
            page.get_by_role("button", name=self.NAME).click()
            last = steps.get_by_text(
                "Última copia de seguridad: 26 de diciembre de 2026, 3:00, sin errores."
            )
            last.wait_for()
            # The first opening's request, answered now.
            with page.expect_response("**/api/v1/backup"):
                held[0].fulfill(status=500)
            page.evaluate("new Promise(requestAnimationFrame)")
            expect(last).to_be_visible()
            expect(steps).not_to_contain_text(
                "No se pudo leer la última copia de seguridad."
            )

    def test_a_browser_that_does_not_copy_leaves_the_command_to_the_person(self):
        with self.stand_in():
            _page, steps = self.open_steps(refuses="true")
            copy = steps.get_by_role("button", name="Copiar el comando")
            copy.click()
            steps.get_by_text("El navegador no copió el comando.").wait_for()
            expect(copy).to_be_visible()


class SearchAndAddressSeam(Seam):
    """The warnings about the file search and the server's address. The engine's stand-in answers AIO's own health check."""

    PASSWORD = "the-engines-password"
    APPS = ("fulltextsearch", "fulltextsearch_elasticsearch", "files_fulltextsearch")

    def setUp(self):
        super().setUp()
        for app in self.APPS:
            self.search_app(app, "yes")

    def search_app(self, app, enabled):
        """An app of the search on (`yes`) or off (`no`), as AIO's start leaves it."""
        self.occ("config:app:set", app, "enabled", f"--value={enabled}")

    def engine(self, status):
        """The port of an engine whose health is `status`."""
        login = base64.b64encode(f"elastic:{self.PASSWORD}".encode()).decode()

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                known = self.headers.get("Authorization") == f"Basic {login}"
                health = self.path == "/_cluster/health?filter_path=status"
                body = json.dumps({"status": status}).encode()
                self.send_response(200 if known and health else 401)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = HTTPServer((bridge_gateway(), 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server.server_port

    def search(self, port, enabled="yes", password=PASSWORD):
        """The search's warning on a server whose AIO switch for it is `enabled`, with its engine at `port`."""
        env = {
            "FULLTEXTSEARCH_ENABLED": enabled,
            "FULLTEXTSEARCH_PROTOCOL": "http",
            "FULLTEXTSEARCH_HOST": HOST,
            "FULLTEXTSEARCH_PORT": str(port),
            "FULLTEXTSEARCH_USER": "elastic",
            "FULLTEXTSEARCH_PASSWORD": password,
        }
        return self.warning("Search", env)

    def assert_told(self, says, warning):
        severity, text = warning
        self.assertEqual("warning", severity)
        for part in says:
            self.assertIn(part, text)

    RESTART = "En la página de AIO, detén los contenedores"

    def test_an_administrator_is_told_that_the_search_is_off(self):
        port = self.engine("green")
        for app in self.APPS:
            with self.subTest(app):
                self.search_app(app, "no")
                self.assert_told(
                    ("está apagada", "pero no por lo que dicen", self.RESTART),
                    self.search(port),
                )
                self.search_app(app, "yes")

    def test_an_administrator_is_told_that_the_search_engine_does_not_answer(self):
        silent = socket.create_server((bridge_gateway(), 0))
        self.addCleanup(silent.close)
        with socket.create_server((bridge_gateway(), 0)) as closed:
            stopped = closed.getsockname()[1]
        says = ("no responde", "pero no por lo que dicen", self.RESTART)
        self.assert_told(says, self.search(stopped))
        self.assert_told(says, self.search(self.engine("red")))
        self.assert_told(says, self.search(self.engine("green"), password="another"))
        started = time.monotonic()
        self.assert_told(says, self.search(silent.getsockname()[1]))
        self.assertLess(
            time.monotonic() - started, 30, "«Vista general» waits for the engine"
        )

    def test_there_is_no_warning_while_the_search_works(self):
        for status in ("green", "yellow"):
            with self.subTest(status):
                self.assertEqual(("success", ""), self.search(self.engine(status)))

    def test_there_is_no_warning_on_a_server_set_up_without_the_search(self):
        self.search_app("fulltextsearch", "no")
        self.assertEqual(("success", ""), self.search(self.engine("red"), enabled=""))

    def address(self, answer):
        """The address's warning when AIO's settings route answers `answer`."""
        with aio_stand_in(self.aio_address, self.aio_token, self.aio_seen, answer):
            return self.warning("Address")

    def test_an_administrator_is_told_what_keeps_the_address_from_being_published(self):
        for fault, says in (
            ("missing", ("no está publicando su dirección", self.RESTART)),
            ("not published", ("no pudo publicar", "cada 10 minutos")),
        ):
            with self.subTest(fault):
                self.assert_told(
                    (*says, "el personal no puede abrir la suite por su nombre"),
                    self.address({**SETTINGS, "address_fault": fault}),
                )

    def test_there_is_no_warning_about_the_address_without_a_fault(self):
        for answer in ({**SETTINGS, "address_fault": None}, SETTINGS):
            with self.subTest(answer):
                self.assertEqual(("success", ""), self.address(answer))

    def test_an_aio_that_does_not_answer_is_no_warning_and_is_said(self):
        severity, text = self.warning("Address")
        self.assertEqual("info", severity)
        self.assertIn("AIO no responde", text)


if __name__ == "__main__":
    unittest.main()
