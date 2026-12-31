# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The real suite port's answers to the name service's refusals and outages, with urlopen patched (and docker exec,
where a restored AIO holds the claim's credential); the GPU it finds on a server, from stand-ins of the kernel's folders;
where Ollama says a Model runs; and what it does on the server to look at copies, with every command answered by a
stand-in for the server."""

import contextlib
import fcntl
import io
import json
import os
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import unittest
import urllib.error
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import ClassVar
from unittest import mock

import copies
import ports
import suite


class Answer:
    """The name service's answer to a request that succeeded, carrying `body` as its JSON."""

    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return json.dumps(self.body).encode()


def refusal(code):
    return urllib.error.HTTPError(
        "https://names.test/claim", code, "refused", {}, io.BytesIO(b'{"error": "no"}')
    )


class PortTest(unittest.TestCase):
    """The real suite port, over a throwaway folder."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        services = self.folder / "services.json"
        services.write_text(
            json.dumps(
                {
                    "url": "https://names.test",
                    "suffix": "gestion.apsconecta.cl",
                    "acme_ca": "https://acme.test/directory",
                }
            ),
            encoding="utf-8",
        )
        self.suite = suite.Suite(services, self.folder / "name-service.json")


class NameServiceAnswers(PortTest):
    def call(self, path, outcome):
        with (
            mock.patch("suite.urllib.request.urlopen", side_effect=outcome),
            mock.patch("sys.stderr", io.StringIO()),
        ):
            return self.suite.call(path, {})

    def message(self, path, outcome):
        with self.assertRaises(suite.Unreachable) as raised:
            self.call(path, outcome)
        return str(raised.exception)

    def test_a_name_in_use_is_taken(self):
        with self.assertRaises(suite.Taken):
            self.call("/claim", refusal(409))

    def test_the_claim_limits_ask_to_retry_later_on_a_claim_only(self):
        self.assertEqual(self.message("/claim", refusal(429)), suite.LIMITED)
        self.assertEqual(
            self.message("/address", refusal(429)), suite.REFUSED.format(code=429)
        )

    def test_an_answer_cut_in_its_body_does_not_tell_whether_it_was_done(self):
        class Cut(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(200)
                self.send_header("Content-Length", "100")
                self.end_headers()
                self.wfile.write(b"{")

            def log_message(self, *_):
                pass

        server = HTTPServer(("127.0.0.1", 0), Cut)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.handle_request, daemon=True).start()
        self.suite.services["url"] = f"http://127.0.0.1:{server.server_port}"
        with (
            mock.patch("sys.stderr", io.StringIO()),
            self.assertRaises(suite.Unanswered),
        ):
            self.suite.call("/release", {})

    def test_the_release_sends_the_stored_credential_for_its_own_name_and_drops_the_credential(
        self,
    ):
        self.suite.credential.write_text(
            json.dumps(
                {
                    "name": "cesfam-prueba.gestion.apsconecta.cl",
                    "username": "999009",
                    "password": "the-credentials-password",
                    "subdomain": "cesfam-prueba",
                    "server_url": "https://names.test",
                }
            ),
            encoding="utf-8",
        )
        seen = {}

        def urlopen(request, **_):
            seen["path"] = request.full_url
            seen["body"] = json.loads(request.data)
            seen["headers"] = {k.lower(): v for k, v in request.header_items()}
            return Answer({"name": "cesfam-prueba.gestion.apsconecta.cl"})

        with mock.patch("suite.urllib.request.urlopen", side_effect=urlopen):
            self.assertEqual(self.suite.free(), "cesfam-prueba.gestion.apsconecta.cl")
        self.assertEqual(seen["path"], "https://names.test/release")
        self.assertEqual(seen["body"], {"code": "999009"})
        self.assertEqual(seen["headers"]["x-api-user"], "999009")
        self.assertEqual(seen["headers"]["x-api-key"], "the-credentials-password")
        self.assertFalse(self.suite.credential.exists())

    RESTORED: ClassVar[dict] = {
        "domain": "cesfam-prueba.gestion.apsconecta.cl",
        "secrets": {
            "ACMEDNS_USERNAME": "999009",
            "ACMEDNS_PASSWORD": "the-previous-servers-password",
            "ACMEDNS_SUBDOMAIN": "cesfam-prueba",
            "ACMEDNS_SERVER_URL": "https://names.test",
        },
    }
    NEW: ClassVar[dict] = {
        "name": "cesfam-prueba.gestion.apsconecta.cl",
        "username": "999009",
        "password": "the-new-password",
        "subdomain": "cesfam-prueba",
        "server_url": "https://names.test",
    }

    @contextlib.contextmanager
    def restored_aio(self, config, answers):
        """The name service answering each path with `answers[path]` (a dict, or an HTTPError to raise) and AIO's
        mastercontainer holding `config` as its configuration.json (None: no file yet), through urlopen and docker
        exec. Yields what was asked of each: the name service's requests and the stdin of each php run."""
        asked = {"requests": [], "php": []}

        def urlopen(request, **_):
            path = request.full_url.removeprefix("https://names.test")
            headers = {k.lower(): v for k, v in request.header_items()}
            asked["requests"].append((path, headers.get("x-api-key")))
            answer = answers[path]
            if isinstance(answer, Exception):
                raise answer
            return Answer(answer)

        def run(command, **kwargs):
            if "php" in command:
                asked["php"].append(json.loads(kwargs["input"]))
                out = ""
            elif config is None:
                out = ""
            else:
                out = json.dumps(config)
            return subprocess.CompletedProcess(command, 0, out, "")

        with (
            mock.patch("suite.urllib.request.urlopen", side_effect=urlopen),
            mock.patch("suite.subprocess.run", side_effect=run),
            mock.patch("sys.stderr", io.StringIO()),
        ):
            yield asked

    def test_a_restored_aio_frees_its_name_with_the_restored_credential_then_claims_it(
        self,
    ):
        with self.restored_aio(
            self.RESTORED, {"/release": {}, "/claim": self.NEW}
        ) as asked:
            self.assertEqual(
                self.suite.claim("999009", "cesfam-prueba.gestion.apsconecta.cl"),
                "cesfam-prueba.gestion.apsconecta.cl",
            )
        self.assertEqual(
            asked["requests"],
            [("/release", "the-previous-servers-password"), ("/claim", None)],
        )
        self.assertEqual(json.loads(self.suite.credential.read_text()), self.NEW)
        self.assertEqual(
            asked["php"][-1]["secrets"]["ACMEDNS_PASSWORD"], "the-new-password"
        )

    def test_a_restored_credential_the_name_service_no_longer_knows_goes_on_to_the_claim(
        self,
    ):
        with self.restored_aio(
            self.RESTORED, {"/release": refusal(401), "/claim": self.NEW}
        ) as asked:
            self.suite.claim("999009", "cesfam-prueba.gestion.apsconecta.cl")
        self.assertEqual(
            [path for path, _ in asked["requests"]], ["/release", "/claim"]
        )
        self.assertEqual(json.loads(self.suite.credential.read_text()), self.NEW)

    def test_an_outage_during_the_free_claims_nothing_and_writes_nothing(self):
        with (
            self.restored_aio(
                self.RESTORED, {"/release": refusal(503), "/claim": self.NEW}
            ) as asked,
            self.assertRaises(suite.Unreachable) as raised,
        ):
            self.suite.claim("999009", "cesfam-prueba.gestion.apsconecta.cl")
        self.assertEqual(str(raised.exception), suite.UNREACHABLE)
        self.assertEqual([path for path, _ in asked["requests"]], ["/release"])
        self.assertEqual(asked["php"], [])
        self.assertFalse(self.suite.credential.exists())

    def test_a_release_without_a_stored_claim_answers_none_without_asking(self):
        with mock.patch(
            "suite.urllib.request.urlopen", side_effect=AssertionError("no request")
        ):
            self.assertIsNone(self.suite.free())

    def test_any_other_refusal_names_its_status_and_asks_to_contact_aps_conecta(self):
        for code in (400, 401, 403, 404):
            self.assertEqual(
                self.message("/claim", refusal(code)), suite.REFUSED.format(code=code)
            )
        self.assertIn("HTTP 401", suite.REFUSED.format(code=401))
        self.assertIn("Contacta a APS Conecta", suite.REFUSED.format(code=401))

    def test_a_server_error_or_a_network_failure_is_an_outage(self):
        for outcome in (
            refusal(500),
            refusal(502),
            urllib.error.URLError("no route"),
            TimeoutError("timed out"),
        ):
            self.assertEqual(
                self.message("/claim", outcome), suite.UNREACHABLE, outcome
            )


class Neighbour(PortTest):
    """Two programs on this server, on ports of the kernel's in place of 443 and 80, the first with a certificate."""

    def setUp(self):
        super().setUp()
        key, certificate = self.folder / "key", self.folder / "certificate"
        subprocess.run(
            [
                *("openssl", "req", "-x509", "-newkey", "ec", "-nodes", "-days", "2"),
                *("-pkeyopt", "ec_paramgen_curve:P-256", "-subj", "/CN=otro.example"),
                *("-addext", "subjectAltName=DNS:otro.example"),
                *("-keyout", key, "-out", certificate),
            ],
            check=True,
            capture_output=True,
        )

        class Page(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302)
                self.end_headers()

            def log_message(self, *_):
                pass

        self.ports = {}
        for port in (443, 80):
            server = HTTPServer(("127.0.0.1", 0), Page)
            self.addCleanup(server.server_close)
            self.ports[port] = server.server_port
            if port == 443:
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                context.minimum_version = ssl.TLSVersion.TLSv1_2
                context.load_cert_chain(certificate, key)
                server.socket = context.wrap_socket(server.socket, server_side=True)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.shutdown)
        connect = socket.create_connection
        there = mock.patch.object(
            suite.socket,
            "create_connection",
            lambda place, timeout: connect((place[0], self.ports[place[1]]), timeout),
        )
        there.start()
        self.addCleanup(there.stop)

    def test_its_certificate_and_its_page_are_told_by_port(self):
        found = self.suite.neighbour("127.0.0.1")
        self.assertIn(b"otro.example", found[443][0])
        self.assertEqual(found[443][1], b"HTTP/1.0 302 Found\r\n")
        self.assertEqual(found[80], (None, b"HTTP/1.0 302 Found\r\n"))

    def test_a_port_that_does_not_encrypt_and_one_that_nothing_has_are_told_apart(self):
        self.ports[443] = self.ports[80]
        with socket.create_server(("127.0.0.1", 0)) as gone:
            self.ports[80] = gone.getsockname()[1]
        self.assertEqual(self.suite.neighbour("127.0.0.1"), {443: (None, None)})

    def test_another_programs_certificate_is_no_answer_of_the_suite(self):
        self.assertTrue(self.suite.answers("otro.example", "127.0.0.1"))
        self.assertFalse(self.suite.answers("cesfam.example", "127.0.0.1"))


class BackupTime(PortTest):
    def test_the_backup_time_is_the_one_aio_holds_and_none_without_a_daily_backup(self):
        config, held = self.folder / "configuration.json", self.folder / "time"
        config.write_text('{"borg_backup_host_location": "/srv/copias"}')
        with (
            mock.patch("suite.AIO_CONFIG", config),
            mock.patch("suite.AIO_BACKUP_TIME", held),
            mock.patch("suite.exec_prefix", return_value=[]),
        ):
            self.assertEqual(self.suite.backup_settings(), ("/srv/copias", None))
            self.assertIsNone(self.suite.night())
            for switch, updates in (
                ("automaticUpdatesAreNotEnabled", False),
                ("", True),
            ):
                held.write_text(f"02:00\n{switch}\n")
                self.assertEqual(self.suite.backup_settings(), ("/srv/copias", "02:00"))
                self.assertEqual(
                    self.suite.night(), {"time": "02:00", "updates": updates}
                )


class SuiteTurn(PortTest):
    """The upgrade's stop, over the mastercontainer's own lock (suite-back.sh), and AIO's page once another has it."""

    def setUp(self):
        super().setUp()
        (self.folder / "data").mkdir()
        self.suite_back = self.folder / "suite-back.sh"
        shared = Path(__file__).parents[2] / "Containers/mastercontainer/suite-back.sh"
        self.suite_back.write_text(
            shared.read_text(encoding="utf-8").replace(
                "/mnt/docker-aio-config", str(self.folder)
            ),
            encoding="utf-8",
        )
        self.ran = self.folder / "ran"
        php = self.folder / "php"  # AIO's stop, which says who has the suite then
        php.write_text(
            f"#!/bin/sh\necho stopped\nflock -n {self.suite_back} true || cat {self.folder}/data/suite-holder > {self.ran}\n"
        )
        php.chmod(0o755)
        self.enterContext(
            mock.patch.dict("os.environ", PATH=f"{self.folder}:{os.environ['PATH']}")
        )
        run = subprocess.run

        def inside(command, **kwargs):
            here = str(self.suite_back)
            return run([w.replace("/suite-back.sh", here) for w in command], **kwargs)

        self.enterContext(mock.patch("suite.exec_prefix", return_value=[]))
        self.enterContext(mock.patch("suite.subprocess.run", inside))

    def test_the_stop_has_the_suite_while_it_runs(self):
        self.suite.stop()
        self.assertEqual(self.ran.read_text(), "el instalador\n")

    def test_the_stop_is_refused_while_another_has_the_suite_and_says_who(self):
        with self.suite_back.open() as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            (self.folder / "data/suite-holder").write_text("la página de AIO\n")
            with self.assertRaises(suite.Unreachable) as refused:
                self.suite.stop()
        self.assertEqual(
            str(refused.exception),
            "Hay otra tarea en curso: la página de AIO. Espera a que termine y vuelve a intentarlo.",
        )
        self.assertFalse(self.ran.exists())

    def test_aios_page_that_refuses_gives_its_reason_and_starts_nothing(self):
        page = suite.AioPage(None, "127.0.0.1")
        shown = "<html><div>Hay otra tarea en curso: &quot;X&quot;. Espera.</div><div>La página</div></body>\n</html>"
        for form in (
            lambda: self.suite.start(lambda container: None),
            lambda: self.suite._run_borg(page, "/api/docker/restore", {}, "no", 1),
        ):
            with (
                mock.patch.object(page, "request", return_value=(409, shown)),
                mock.patch.object(self.suite, "_signed_in", return_value=page),
                mock.patch.object(self.suite, "containers", return_value=[]),
                mock.patch("suite.VIEW", self.folder),
                self.assertRaises(suite.Unreachable) as refused,
            ):
                form()
            self.assertEqual(
                str(refused.exception), 'Hay otra tarea en curso: "X". Espera.'
            )


class Machine:
    """A server without the suite, as the port's commands see it: what is mounted, the containers there and the files of
    AIO's data folder. A mount shows its source's files; mounted again elsewhere, they are the layer's own copy."""

    def __init__(self, config=None):
        self.mounts = {}  # what is mounted at each folder: the words of its `mount`
        self.containers = {}  # the environment of each container
        self.aio = {} if config is None else {suite.AIO_CONFIG: json.dumps(config)}
        self.ran = []  # each command, as the process list shows it
        self.fails = ()  # the words of a command that fails
        self.ended = 0  # how AIO's backup container ends
        self.answer = 0, ""  # how the thin Borg image's command ends, and its stderr

    def run(self, command, **kwargs):
        command = [str(word) for word in command]
        self.ran.append(command)
        code, out, said = 0, "", ""
        if self.fails and all(word in command for word in self.fails):
            code = 32
        elif command[0] == "mount":
            self.mount(command)
        elif command[0] == "umount":
            del self.mounts[command[1]]
            for path in Path(command[1]).iterdir():
                shutil.rmtree(path) if path.is_dir() else path.unlink()
        elif command[0] == "mountpoint":
            code = int(command[-1] not in self.mounts)
        elif command[:2] == ["docker", "ps"]:
            name = command[-1].removeprefix("name=^").removesuffix("$")
            out = "id\n" if name in self.containers else ""
        elif command[:2] == ["docker", "rm"]:
            del self.containers[command[-1]]
        elif command[:2] == ["docker", "run"]:
            code, out, said = self.borg(command, kwargs["env"])
        elif command[:2] == ["docker", "wait"]:
            out = f"{self.ended}\n"
        elif command[:2] == ["docker", "exec"]:
            out = self.mastercontainer(
                command[command.index(suite.MASTERCONTAINER) + 1 :]
            )
        return subprocess.CompletedProcess(command, code, out, said)

    def mount(self, command):
        source = command[-2]
        if "overlay" in command:
            source = command[4].split(",")[0].removeprefix("lowerdir=")
        elif source.startswith("/dev/"):
            source = self.disk
        shutil.copytree(source, command[-1], dirs_exist_ok=True)
        self.mounts[command[-1]] = command[1:-1]

    def borg(self, command, env):
        self.passphrase = env.get("BORG_PASSPHRASE")
        self.rsh = env.get("BORG_RSH", "")
        code, said = self.answer
        return code, "" if code else "{}", said

    def mastercontainer(self, words):
        if words[0] == "sh" and suite.AIO_BACKUP_TIME in words[-1]:
            return self.aio.get(suite.AIO_BACKUP_TIME, "")
        if words[0] == "sh":
            return "kept\n" if suite.AIO_CONFIG in self.aio else ""
        if words[0] == "cat":
            return self.aio.get(words[1], "the authority")
        if words[0] == "rm":
            for path in words[2:]:
                self.aio.pop(path, None)
        elif words[-1] == suite.SET_UP:
            self.aio.setdefault(suite.AIO_CONFIG, json.dumps(CopiesView.NEW))
        elif words[-1] == suite.FORGET_COPIES:
            self.containers.pop(suite.BORGBACKUP, None)
            config = json.loads(self.aio[suite.AIO_CONFIG])
            for held in (
                "borg_restore_password",
                "borg_backup_host_location",
                "borg_restore_remote_repo",
            ):
                config.pop(held, None)
            self.aio[suite.AIO_CONFIG] = json.dumps(config)
            if "deleteDailyBackupTime()" in words[-1]:
                self.aio.pop(suite.AIO_BACKUP_TIME, None)
        return ""


class CopiesView(PortTest):
    """Where the wizard looks at copies and restores one: their disk or folder read-only, nothing left when the look or
    the restore ends, fails or is cut short, and their key in no command line."""

    KEY = "clave-inventada-de-las-copias"
    ARCHIVE = "20261103_050000-nextcloud-aio"
    NEW: ClassVar[dict] = {"password": "frase"}  # what AIO's first-run setup makes
    DISK: ClassVar[dict] = {
        "id": "copias",
        "device": "/dev/copias",
        "filesystem": "ext4",
        "mounted": None,
    }

    # A repository on another computer, and what the computer answers when it does not give its copies, as OpenSSH 10.3 and
    # Borg 1.4.5 told it of a server with Borg 1.4.0; the connections that end before login, of a listener on 127.0.0.1
    # that closes or resets them.
    THERE = "ssh://copias@otro.example:22/srv/copias"
    HINT = "Connection closed by remote host. Is borg working on the server?\n"
    ANSWERS: ClassVar[dict] = {
        "no responde por SSH": (
            (81, "ssh: connect to host otro.example port 22: Connection refused\n"),
            (81, "ssh: connect to host otro.example port 22: Operation timed out\n"),
            (
                81,
                "ssh: Could not resolve hostname otro.example: Name does not resolve\n",
            ),
            (81, "Connection closed by 127.0.0.1 port 40000\n"),
            (81, "Connection reset by 127.0.0.1 port 40000\n"),
            (
                81,
                "kex_exchange_identification: read: Connection reset by peer\nConnection reset by 127.0.0.1 port 40000\n",
            ),
        ),
        "no acepta la clave": (
            (81, "copias@otro.example: Permission denied (publickey,password).\n"),
        ),
        "no se identifica como antes": (
            (
                81,
                "Host key for otro.example has changed and you have requested strict checking.\nHost key verification failed.\n",
            ),
        ),
        "no tiene Borg": (
            (81, "Remote: bash: line 1: borg: command not found\n"),
            (81, ""),
        ),
        "no hay copias que el usuario copias pueda abrir": (
            (13, f"Repository {THERE} does not exist.\n"),
            (15, f"{THERE} is not a valid repository. Check repo config.\n"),
            (83, "Repository path not allowed: /srv/copias\n"),
            (
                72,
                "Failed to create/acquire the lock ([Errno 13] Permission denied: '/srv/copias/lock.exclusive.tmp').\n",
            ),
        ),
    }

    # What AIO holds of the server the copy is of.
    COPIED: ClassVar[dict] = {
        "password": "la-del-servidor-anterior",
        "domain": "los-castanos.gestion.apsconecta.cl",
        "aio_community_containers": "caddy ollama speech",
    }

    def setUp(self):
        super().setUp()
        self.asked = []  # each restore AIO's page was asked for
        self.place = self.folder / "disco"
        self.copies = self.place / "aps-conecta" / "copias"
        (self.copies / copies.BORG).mkdir(parents=True)
        self.view = self.folder / "view"
        self.stderr = io.StringIO()
        images = self.folder / "images.lock"
        images.write_text("ghcr.io/aps-conecta/gestion-borgbackup@sha256:0\n")
        self.new_server()
        for patched in (
            mock.patch("suite.VIEW", self.view),
            mock.patch("suite.IMAGES", images),
            mock.patch(
                "suite.subprocess.run", lambda *a, **k: self.machine.run(*a, **k)
            ),
            mock.patch("suite.AioPage", lambda *_: self.page()),
            mock.patch("sys.stderr", self.stderr),
        ):
            patched.start()
            self.addCleanup(patched.stop)

    def new_server(self, config=None):
        self.machine = Machine(config)
        self.machine.disk = self.place

    def page(self):
        """AIO's page, whose test makes AIO's backup container and writes what AIO then holds of the copies; its restore
        brings the settings of the server the copy is of, but for AIO's passphrase and the place of the copies, as
        backupscript.sh does."""
        page = mock.Mock()

        def post(path, form, **_):
            aio = self.machine.aio
            if path == "/api/configuration":
                config = json.loads(aio[suite.AIO_CONFIG])
                aio[suite.AIO_CONFIG] = json.dumps({**config, **form})
            elif path == "/api/docker/restore":
                self.asked.append(form)
                config = json.loads(aio[suite.AIO_CONFIG])
                self.machine.containers[suite.BORGBACKUP] = {}
                aio[suite.AIO_CONFIG] = json.dumps(
                    {
                        **self.COPIED,
                        "password": config["password"],
                        **{k: v for k, v in config.items() if k.startswith("borg_")},
                        "borg_backup_host_location": str(self.view / "copies"),
                    }
                )
                aio[suite.AIO_BACKUP_TIME] = "18:30\nautomaticUpdatesAreNotEnabled\n"
            else:
                self.machine.containers[suite.BORGBACKUP] = {"key": self.KEY}
                aio[f"{suite.AIO_DATA}/backup_archives.list"] = "the copies"
                aio[f"{suite.AIO_DATA}/backupsecret"] = "AIO's own"

        page.post.side_effect = post
        return page

    def assert_nothing_left(self):
        self.assertEqual((self.machine.mounts, self.machine.containers), ({}, {}))
        self.assertFalse(self.view.exists())

    def mounted(self):
        """How each folder of the view is mounted, by its name."""
        return {Path(at).name: how for at, how in self.machine.mounts.items()}

    def test_a_disk_nobody_mounted_is_mounted_read_only_under_a_layer_that_takes_the_writes(
        self,
    ):
        for kind, options in (
            ("ext4", "ro,noload"),
            ("xfs", "ro,norecovery"),
            ("btrfs", "ro,nologreplay"),
        ):
            with self.suite.copies_view({**self.DISK, "filesystem": kind}):
                self.assertEqual(
                    self.mounted()["from"], ["-t", kind, "-o", options, "/dev/copias"]
                )
            self.assert_nothing_left()
        with self.suite.copies_view(self.DISK, ("aps-conecta/copias", "otra")) as seen:
            layer = self.mounted()["copies"]
            self.assertIn(
                f"lowerdir={self.view}/from/aps-conecta/copias,upperdir={self.view}/upper,workdir={self.view}/work",
                layer,
            )
            self.assertTrue((seen / copies.BORG).is_dir())
        self.assert_nothing_left()

    def test_a_mounted_disk_and_a_folder_are_seen_read_only_through_a_bind(self):
        for place in ({**self.DISK, "mounted": str(self.copies)}, str(self.copies)):
            with self.suite.copies_view(place):
                self.assertEqual(
                    self.mounted()["from"], ["--bind", "-o", "ro", str(self.copies)]
                )
            self.assert_nothing_left()

    def test_a_folder_that_is_not_there_holds_no_copy(self):
        with (
            self.assertRaisesRegex(copies.Unopened, "no hay ninguna copia"),
            self.suite.copies_view(f"{self.copies}/no-existe/{self.KEY}"),
        ):
            self.fail("a view of nothing")
        self.assert_nothing_left()
        # what was typed after the last folder there is may be the key, in the wrong field
        self.assertEqual(
            self.stderr.getvalue(),
            f"copies: no copy found: the path asked for exists only up to '{self.copies}'\n",
        )

    def test_a_disk_without_the_copies_folder_is_empty_or_holds_another_programs_files(
        self,
    ):
        empty, other = "no hay ninguna copia", "los guardó otro programa"

        def assert_unopened(why):
            with (
                self.assertRaisesRegex(copies.Unopened, why),
                self.suite.copies_view(self.DISK, ("otra",)),
            ):
                self.fail("a view of nothing")
            self.assert_nothing_left()

        assert_unopened(other)  # the copies, in a folder nobody named
        self.assertEqual(self.stderr.getvalue(), "")
        shutil.rmtree(self.place / "aps-conecta")
        assert_unopened(empty)
        self.assertEqual(
            self.stderr.getvalue(),
            "copies: no copy found: none of ('otra',) in the place, which holds []\n",
        )
        (self.place / "lost+found").mkdir()
        assert_unopened(empty)
        (self.place / "respaldo.tib").touch()
        assert_unopened(other)

    def test_nothing_stays_when_the_look_fails_or_a_mount_does(self):
        with self.assertRaises(ZeroDivisionError), self.suite.copies_view(self.DISK):
            self.suite.test_copies(self.view / "copies", self.KEY)
            raise ZeroDivisionError
        self.assert_nothing_left()
        for fails in (("mount", "ext4"), ("mount", "overlay")):
            self.machine.fails = fails
            with (
                self.assertRaises(suite.Unreachable),
                self.suite.copies_view(self.DISK),
            ):
                self.fail("a view of nothing")
            self.assert_nothing_left()

    def cut_short(self, at):
        """A look whose Provisionador was killed while the command or AIO's page's path `at` ran."""
        view = self.suite.copies_view(self.DISK)
        seen = view.__enter__()
        self.addCleanup(setattr, view, "gen", None)
        if at == "read":
            self.machine.containers[suite.READER] = {}
            return
        page = self.page()
        answer = page.post.side_effect

        def killed(path, form, **options):
            answer(path, form, **options)
            if path == at:
                raise KeyboardInterrupt

        page.post.side_effect = killed
        with (
            mock.patch("suite.AioPage", lambda *_: page),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.suite.test_copies(seen, self.KEY)

    def test_a_look_cut_short_leaves_nothing_once_the_provisionador_starts_again(self):
        for at in ("read", "/api/configuration", "/api/docker/backup-test"):
            with self.subTest(at):
                self.new_server()
                self.cut_short(at)
                self.assertTrue(self.machine.mounts)
                self.suite.close_copies_view()
                self.assert_nothing_left()
                self.assertEqual(self.machine.aio, {})

    def test_a_folder_that_cannot_be_removed_is_said_and_goes_the_next_time(self):
        self.cut_short("read")
        for cause, patched in (
            (
                "rmdir: busy",
                mock.patch("suite.Path.rmdir", side_effect=OSError("rmdir: busy")),
            ),
            (  # the port's shutil alone: the stand-in server unmounts with its own
                "rmtree: busy",
                mock.patch(
                    "suite.shutil", **{"rmtree.side_effect": OSError("rmtree: busy")}
                ),
            ),
        ):
            with self.subTest(cause):
                with patched, self.assertRaises(suite.Unreachable) as raised:
                    self.suite.close_copies_view()
                self.assertEqual(str(raised.exception), copies.NOT_OPENED)
                self.assertIn(cause, self.stderr.getvalue())
        self.suite.close_copies_view()
        self.assert_nothing_left()

    def test_aio_still_at_its_test_is_restarted_before_its_container_goes(self):
        restart = ["docker", "restart", suite.MASTERCONTAINER]
        self.cut_short("/api/docker/backup-test")
        self.suite.close_copies_view()
        remove = ["docker", "rm", "--force", suite.BORGBACKUP]
        self.assertLess(self.machine.ran.index(restart), self.machine.ran.index(remove))
        self.new_server()
        with self.suite.copies_view(self.DISK) as seen:
            self.suite.test_copies(seen, self.KEY)
        self.assertNotIn(restart, self.machine.ran, "a test that ended")

    def test_aio_forgets_the_copies_and_keeps_what_it_held_before(self):
        with self.suite.copies_view(self.DISK) as seen:
            self.suite.test_copies(seen, self.KEY)
            self.assertIn(self.KEY, self.machine.aio[suite.AIO_CONFIG])
        self.assertEqual(self.machine.aio, {}, "an AIO never set up is new again")
        self.new_server({"password": "la-que-anotó"})
        with self.suite.copies_view(self.DISK) as seen:
            self.suite.test_copies(seen, self.KEY)
        config = json.loads(self.machine.aio[suite.AIO_CONFIG])
        self.assertEqual(config["password"], "la-que-anotó")
        self.assertNotIn(self.KEY, json.dumps(self.machine.aio))
        self.assertNotIn(f"{suite.AIO_DATA}/backup_archives.list", self.machine.aio)

    def test_a_look_that_never_reached_aio_leaves_it_alone(self):
        with self.suite.copies_view(self.DISK):
            pass
        self.assertFalse([command for command in self.machine.ran if "exec" in command])

    def test_a_restore_begun_by_hand_on_aios_page_is_left_as_it_is(self):
        self.machine.containers[suite.BORGBACKUP] = {}
        with (
            self.assertRaisesRegex(copies.Unopened, "La página de AIO"),
            self.suite.copies_view(self.DISK),
        ):
            self.fail("a view beside the restore")
        self.assertIn(suite.BORGBACKUP, self.machine.containers)
        self.assertEqual(self.machine.mounts, {})

    def test_aios_test_that_fails_is_not_taken_for_an_opened_copy(self):
        with self.suite.copies_view(self.DISK) as seen:
            self.machine.ended = 1
            with self.assertRaises(suite.Unreachable):
                self.suite.test_copies(seen, self.KEY)
        self.assert_nothing_left()

    def restore(self, place=None):
        with self.suite.copies_view(place or self.DISK) as seen:
            self.suite.test_copies(seen, self.KEY)
            return self.suite.restore(self.ARCHIVE)

    def test_aio_restores_the_copy_twice_and_keeps_its_settings_but_no_backup_of_its_own(
        self,
    ):
        for held, place in (
            (None, self.DISK),
            ({"password": "la-que-anotó"}, self.DISK),
            (None, self.THERE),
        ):
            self.new_server(held)
            self.asked.clear()
            with self.subTest(held, place=place):
                self.assertEqual(self.restore(place), ["caddy", "ollama", "speech"])
                self.assertEqual(
                    self.asked, [{"selected_restore_time": self.ARCHIVE}] * 2
                )
                self.assert_nothing_left()
                config = json.loads(self.machine.aio[suite.AIO_CONFIG])
                self.assertEqual(config["domain"], self.COPIED["domain"])
                self.assertEqual(config["password"], (held or self.NEW)["password"])
                self.assertNotIn("borg_backup_host_location", config)
                self.assertNotIn(self.THERE, json.dumps(config))
                self.assertNotIn(suite.AIO_BACKUP_TIME, self.machine.aio)

    def test_the_copy_s_pause_and_hour_are_read_before_aio_forgets_them(self):
        with mock.patch("copies.found"):
            restored = copies.restore(
                self.suite, self.THERE, ("",), self.KEY, self.ARCHIVE, lambda: None
            )
        night = {"time": "18:30", "updates": False}
        self.assertEqual(restored, (["caddy", "ollama", "speech"], night))
        self.assertNotIn(suite.AIO_BACKUP_TIME, self.machine.aio)

    def test_a_restore_that_fails_or_is_cut_leaves_aio_without_a_backup_of_its_own(
        self,
    ):
        page = self.page()
        answer = page.post.side_effect

        def failing(path, form, **options):
            answer(path, form, **options)
            self.machine.ended = int(path == "/api/docker/restore")

        def killed(path, form, **options):
            answer(path, form, **options)
            if path == "/api/docker/restore":
                raise KeyboardInterrupt

        for stops, raised in (
            (failing, suite.Unreachable),
            (killed, KeyboardInterrupt),
        ):
            self.new_server()
            page.post.side_effect = stops
            with (
                self.subTest(raised),
                mock.patch("suite.AioPage", lambda *_: page),
            ):
                with self.assertRaises(raised):
                    self.restore()
                self.assert_nothing_left()
                self.assertIn(suite.AIO_CONFIG, self.machine.aio)
                self.assertNotIn(suite.AIO_BACKUP_TIME, self.machine.aio)
                self.machine.ended = 0
                page.post.side_effect = answer
                self.assertEqual(self.restore()[0], "caddy", "it can be repeated")

    def test_the_key_is_in_no_command_line_and_no_log(self):
        for place in (self.DISK, self.THERE):
            self.new_server()
            with self.subTest(place), self.suite.copies_view(place) as seen:
                self.assertEqual(self.suite.read_copies(seen, self.KEY), (0, "{}"))
                self.assertEqual(self.machine.passphrase, self.KEY)
                self.suite.test_copies(seen, self.KEY)
                self.suite.restore(self.ARCHIVE)
            self.assertNotIn(self.KEY, json.dumps(self.machine.ran))
        self.assertNotIn(self.KEY, self.stderr.getvalue())

    def assert_said(self, reason, answer, act):
        code, said = answer
        self.machine.answer = (code, said + self.HINT * (code == 81))
        with (
            self.subTest(said),
            self.assertRaisesRegex(suite.RemoteRefusal, reason),
        ):
            act()

    def test_each_answer_has_its_own_reason_and_leaves_nothing(self):
        for reason, answers in self.ANSWERS.items():
            for answer in answers:

                def look():
                    with self.suite.copies_view(self.THERE) as seen:
                        self.suite.read_copies(seen, self.KEY)

                self.assert_said(reason, answer, look)
                self.assert_nothing_left()

    def test_the_backup_destinations_test_gives_the_same_reasons(self):
        for reason, [answer, *_] in list(self.ANSWERS.items())[:4]:
            self.assert_said(reason, answer, lambda: self.suite.reachable(self.THERE))

    def test_a_wrong_key_and_copies_in_use_are_the_copies_own_reasons(self):
        for code, said, reason in (
            (52, "Passphrase supplied in BORG_PASSPHRASE", copies.WRONG_KEY),
            (
                73,
                "Failed to create/acquire the lock /srv/copias/lock.exclusive (timeout).",
                copies.LOCKED,
            ),
        ):
            self.machine.answer = (code, said)
            with self.assertRaises(copies.Unopened) as refused:
                copies.found(*self.suite.read_copies(self.THERE, self.KEY))
            self.assertEqual(str(refused.exception), reason)

    def test_the_copies_are_read_and_restored_from_there_and_nothing_is_mounted(self):
        with self.suite.copies_view(self.THERE) as seen:
            self.suite.read_copies(seen, self.KEY)
            [read] = self.machine.ran[-1:]
            self.assertIn(self.THERE, read)
            self.assertNotIn("none", read, "the reader reaches the network")
            self.suite.test_copies(seen, self.KEY)
            held = json.loads(self.machine.aio[suite.AIO_CONFIG])
            self.assertEqual(
                (held["borg_restore_remote_repo"], held["borg_restore_host_location"]),
                (self.THERE, ""),
            )
            self.assertEqual(self.machine.mounts, {})
        self.assert_nothing_left()

    def test_a_computer_seen_once_is_held_to_its_identification_by_aio_too(self):
        with self.suite.copies_view(self.THERE) as seen:
            self.suite.read_copies(seen, self.KEY)
            self.assertIn("StrictHostKeyChecking=accept-new", self.machine.rsh)
            [hosts] = [
                word.split("=")[1]
                for word in self.machine.rsh.split()
                if word.startswith("UserKnownHostsFile=")
            ]
            self.assertTrue(
                hosts.startswith(f"{suite.BORG_KEY}."), "which a restore leaves alone"
            )
            self.suite.test_copies(seen, self.KEY)
        kept = next(
            command
            for command in self.machine.ran
            if "nextcloud_aio_backup_cache:/root" in command
        )
        self.assertIn(hosts, kept[-1])
        self.assertIn("known_hosts", kept[-1])

    def test_aios_backup_knows_the_computer_almacenamiento_accepted(self):
        self.suite.back_up(self.THERE)
        [handed, destination] = self.machine.ran
        self.assertIn(suite.BORG_HOME, handed)
        self.assertIn(suite.BORG_HOSTS, handed[-1])
        self.assertEqual(destination[-1], suite.BACK_UP)

    def test_a_destination_is_not_set_when_its_identification_cannot_be_handed_over(
        self,
    ):
        self.machine.answer = (1, "")
        with self.assertRaises(suite.Unreachable):
            self.suite.back_up(self.THERE)
        self.assertNotIn(suite.BACK_UP, [ran[-1] for ran in self.machine.ran])

    def test_a_folder_on_this_server_has_no_identification_to_hand_over(self):
        self.suite.back_up("/var/backups/aps-conecta")
        self.assertEqual([ran[-1] for ran in self.machine.ran], [suite.BACK_UP])


class FilesFolder(PortTest):
    """Where AIO keeps the staff's files, and a backup destination that is AIO's already."""

    def setUp(self):
        super().setUp()
        self.aio = {suite.AIO_CONFIG: json.dumps({"password": "frase"})}
        self.ran, self.opened, self.real_page = [], [], suite.AioPage
        self.stored = self.folder / "files-folder"
        for patched in (
            mock.patch("suite.FILES_FOLDER", self.stored),
            mock.patch("suite.os.chown"),
            mock.patch("suite.subprocess.run", self.run_command),
            mock.patch("suite.AioPage", self.page),
        ):
            patched.start()
            self.addCleanup(patched.stop)

    def run_command(self, command, **_):
        command = [str(word) for word in command]
        self.ran.append(command)
        out = self.aio.get(command[-1], "") if "exec" in command else ""
        return subprocess.CompletedProcess(command, 0, out, "")

    def page(self, _, host):
        self.opened.append(host)
        return mock.Mock()

    def test_a_restore_places_the_files_before_the_server_has_its_name(self):
        folder = self.folder / "aps-conecta" / "archivos"
        self.suite.place_files(str(folder))
        self.assertEqual(self.stored.read_text(), f"{folder}\n")
        self.assertIn(["bash", str(suite.START), "keep"], self.ran)
        self.assertEqual(self.opened, ["127.0.0.1:8080"])
        (self.folder / "name-service.json").write_text('{"name": "castanos.test"}')
        self.suite.place_files(str(folder))
        self.assertEqual(self.opened[1:], ["castanos.test:8080"])

    def test_aios_page_is_asked_on_the_port_the_installer_chose(self):
        (self.folder / "ports").write_text("aio=8087\n")
        (self.folder / "name-service.json").write_text('{"name": "castanos.test"}')
        with mock.patch.object(ports, "FILE", self.folder / "ports"):
            self.suite.place_files(str(self.folder))
            with mock.patch("suite.http.client.HTTPSConnection") as connection:
                connection.return_value.request.side_effect = OSError
                with self.assertRaises(suite.Unreachable):
                    self.real_page(None, self.opened[0]).request("GET", "/login")
        self.assertEqual(self.opened, ["castanos.test:8087"])
        self.assertEqual(connection.call_args.args, ("127.0.0.1", 8087))

    def test_a_nextclouds_data_folder_is_known_by_its_mark(self):
        self.assertFalse(self.suite.carries_files(str(self.folder)))
        (self.folder / ".ncdata").touch()
        self.assertTrue(self.suite.carries_files(str(self.folder)))

    def test_a_destination_says_whether_aios_repository_is_there_already(self):
        self.assertFalse(self.suite.writable(str(self.folder)))
        (self.folder / copies.BORG).mkdir()
        self.assertFalse(self.suite.writable(str(self.folder)))
        (self.folder / copies.BORG / "config").touch()
        self.assertTrue(self.suite.writable(str(self.folder)))


class LettingGoOfADisk(unittest.TestCase):
    """`unmount`, over a stand-in for the server's /etc/fstab and its tools."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.fstab = self.dir / "fstab"
        self.point = self.dir / "mnt" / "uno"
        self.point.mkdir(parents=True)
        self.ran = []
        for patch in (
            mock.patch.object(suite, "FSTAB", self.fstab),
            mock.patch.object(suite, "host", lambda *a, failed: self.ran.append(a)),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def unmount(self, *lines):
        """What is left of an /etc/fstab with those lines."""
        self.fstab.write_bytes(b"".join(lines))
        suite.Suite.unmount({"id": "uno", "device": "sdb"}, str(self.point))
        return self.fstab.read_bytes()

    def line(self, options=b"defaults,nofail 0 2\n"):
        return b"UUID=uno %s ext4 %s" % (os.fsencode(self.point), options)

    def test_its_line_goes_with_the_options_somebody_gave_it_and_no_other_changes(self):
        others = (
            b"# caf\xe9, written by hand\r\n",
            b"UUID=raiz / ext4 defaults 0 1\n",
            b"#" + self.line(),
            b"UUID=uno /otro ext4 defaults 0 2\n",
        )
        self.assertEqual(
            self.unmount(*others[:3], self.line(b"noatime 0 0\n"), others[3]),
            b"".join(others),
        )
        self.assertFalse(self.point.exists())
        self.assertIn(("chattr", "-i", str(self.point)), self.ran)

    def test_a_mount_point_that_is_not_there_does_not_stop_it(self):
        self.point.rmdir()
        self.assertEqual(self.unmount(self.line()), b"")
        self.assertEqual(self.ran, [("systemctl", "daemon-reload")])


class BorgsReading(unittest.TestCase):
    """The command the reader container runs, with a stand-in for the parts of Borg it imports."""

    BORG: ClassVar[dict] = {
        "__init__": "",
        "logger": "def setup_logging(): pass",
        "repository": """
import contextlib, json

@contextlib.contextmanager
def Repository(path):
    with open(path) as held:
        yield json.load(held)
""",
        "remote": """
from borg.repository import Repository

def RemoteRepository(location, lock_wait, args):
    assert lock_wait == 1 and args.rsh is None
    return Repository(location.path)
""",
        "helpers": """
from types import SimpleNamespace

class Error(Exception): pass

def Location(text):
    proto, _, rest = text.rpartition("://")
    return SimpleNamespace(proto=proto or "file", path="/" + rest.partition("/")[2])

class Manifest:
    NO_OPERATION_CHECK = ()

    def load(repository, operations):
        return SimpleNamespace(archives=repository), None
""",
        "archive": """
import json
from types import SimpleNamespace

class Archive:
    def __init__(self, repository, key, manifest, name):
        self.files = repository[name]["files"]
        self.metadata = {"size": repository[name]["size"]}
        self.pipeline = SimpleNamespace(fetch_many=lambda ids: [json.dumps(self.files[path]).encode() for path in ids])

    def iter_items(self, wanted):
        items = [SimpleNamespace(path=path, chunks=[SimpleNamespace(id=path)]) for path in self.files]
        return filter(wanted, items)
""",
    }

    def test_borgs_reading_lists_the_newest_copies_first_and_no_more_than_the_most(
        self,
    ):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        (folder / "borg").mkdir()
        for module, text in self.BORG.items():
            (folder / "borg" / f"{module}.py").write_text(text)
        last = datetime(2026, 3, 1, 5, tzinfo=UTC)
        for made, listed in ((365, 365), (366, 366), (367, 366)):
            newest_first = [
                f"{last - timedelta(days=age):%Y%m%d_%H%M%S}-nextcloud-aio"
                for age in range(made)
            ]
            archives = {
                name: {
                    "size": 1000 + age,
                    "files": {
                        "nextcloud_aio_volumes/otro.json": {},
                        copies.CODE: f"<?php\n$OC_VersionString = '34.0.{age}';\n",
                        copies.SUITE_APP: f"<version>1.{age}.0</version>\n<version>9</version>",
                        copies.CONFIG: {
                            "domain": f"hace-{age}.gestion.apsconecta.cl",
                            "secrets": {"ACMEDNS_USERNAME": f"code-{age}"},
                        },
                    },
                }
                for age, name in enumerate(newest_first)
            }
            # a copy from before the Suite app
            del archives[newest_first[8]]["files"][copies.SUITE_APP]
            archives["zz-otro"] = {"size": 1, "files": {}}
            unsorted = sorted(archives, key=lambda name: name[::-1])
            self.assertNotIn(unsorted, (sorted(archives), sorted(archives)[::-1]))
            repository = folder / "repository"
            repository.write_text(
                json.dumps({name: archives[name] for name in unsorted})
            )
            for where in (str(repository), f"ssh://copias@otro.example:22{repository}"):
                for chosen, version, release in (
                    ("", None, None),
                    (newest_first[7], "34.0.7", "1.7.0"),
                    (newest_first[8], "34.0.8", None),
                ):
                    with self.subTest(made=made, where=where, chosen=chosen):
                        self.assert_listed(
                            folder,
                            copies.reading(where, chosen),
                            made,
                            newest_first[:listed],
                            version,
                            release,
                        )

    def assert_listed(self, folder, reading, made, newest_first, version, release):
        run = subprocess.run(
            reading,
            env={**os.environ, "PYTHONPATH": str(folder)},
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        self.assertEqual(
            json.loads(run.stdout),
            {
                "archives": made + 1,
                "copies": [[name, 1000 + age] for age, name in enumerate(newest_first)],
                "address": "hace-0.gestion.apsconecta.cl",
                "code": "code-0",
                "version": version,
                "release": release,
            },
        )


class CopiedModel(unittest.TestCase):
    """The Model a restored copy's connector holds, from the database dump AIO's restore brought back."""

    def test_the_model_is_read_from_the_connectors_row_of_the_dump(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        dump = Path(tmp.name) / "database-dump.sql"
        head = "COPY public.oc_appconfig (appid, configkey, configvalue, type, lazy) FROM stdin;\n"
        other = (
            "core\tnote\tintegration_openai\\tdefault_completion_model_id\\tx\t4\t0\n"
        )
        row = "integration_openai\tdefault_completion_model_id\t{}\t4\t0\n"
        port = suite.Suite.__new__(suite.Suite)
        for text, model in (
            (head + other + row.format("gemma4:e4b-aps"), "gemma4:e4b-aps"),
            (head + row.format(""), ""),
            (head + other, None),
            (None, None),
        ):
            if text is None:
                dump.unlink()
            else:
                dump.write_text(text, encoding="utf-8")
            with (
                self.subTest(text),
                mock.patch.object(suite, "host", return_value=f"{tmp.name}\n"),
                mock.patch("sys.stderr", io.StringIO()),
            ):
                self.assertEqual(port.copied_model(), model)


class Gpu(unittest.TestCase):
    """The GPU the real port reports, from stand-ins of the kernel's folders, of NVIDIA's device, of docker and of
    nvidia-smi: the dedicated one the engine is given, whatever its model, with the memory the Models are sized to."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for folder in ("drm", "pci"):
            (self.root / folder).mkdir()

    def card(self, address, vendor, files=None, renders=True, kind="0x030000"):
        """A card of the server as the kernel shows it: its folder by its PCI address, and its render device, a link to
        that folder, once a driver took it."""
        folder = self.root / "pci" / address
        for name, text in {"vendor": vendor, "class": kind, **(files or {})}.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(f"{text}\n", encoding="ascii")
        if renders:
            number = 128 + len(list((self.root / "drm").iterdir()))
            render = self.root / "drm" / f"renderD{number}"
            render.mkdir()
            (render / "device").symlink_to(folder)

    def gpu(self, driver=False, runtimes='{"runc": {}}', smi=None):
        """What gpu() answers, NVIDIA's driver loaded or not, where docker prints `runtimes` and nvidia-smi `smi` (None:
        it is not installed)."""

        def run(command, **kwargs):
            out = {"docker": runtimes, "nvidia-smi": smi}[command[0]]
            if out is None:
                raise FileNotFoundError(command[0])
            return subprocess.CompletedProcess(command, 0, out, "")

        if driver:
            (self.root / "nvidia0").touch()
        with (
            mock.patch.object(suite, "NVIDIA_DEVICE", self.root / "nvidia0"),
            mock.patch.object(suite, "DRM", self.root / "drm"),
            mock.patch.object(suite, "PCI", self.root / "pci"),
            mock.patch.object(subprocess, "run", run),
        ):
            return suite.Suite.gpu()

    TOOLKIT = '{"nvidia": {}, "runc": {}}'
    AMD, INTEL, NVIDIA = "0x1002", "0x8086", "0x10de"
    INTEGRATED: ClassVar = {"hwmon/hwmon3/in1_label": "vddnb"}

    def test_an_nvidia_gpu_s_memory_is_its_driver_s_of_the_first_one_rounded_up_to_gib(
        self,
    ):
        for printed, gib in (
            ("8188\n", 8),
            ("24564\n", 24),
            ("12282\n4096\n", 12),
            ("[N/A]\n", 0),  # used all the same
            ("", 0),
            (None, 0),
        ):
            with self.subTest(printed):
                self.assertEqual(
                    self.gpu(driver=True, runtimes=self.TOOLKIT, smi=printed),
                    {"vendor": "nvidia", "memory_gib": gib},
                )

    def test_an_nvidia_card_docker_does_not_reach_is_named_as_not_ready(self):
        """Without its driver, or with it and no NVIDIA Container Toolkit; a card's sound device is no card."""
        unready = {"vendor": "nvidia-unready", "memory_gib": 0}
        self.card("0000:01:00.1", self.NVIDIA, renders=False, kind="0x040300")
        self.assertIsNone(self.gpu())
        self.card("0000:01:00.0", self.NVIDIA, renders=False, kind="0x030200")
        self.assertEqual(self.gpu(), unready)
        self.assertEqual(self.gpu(driver=True, smi="8188\n"), unready)
        self.assertEqual(self.gpu(driver=True, runtimes="", smi="8188\n"), unready)

    def test_a_dedicated_amd_gpu_s_memory_is_the_kernel_s_rounded_up_to_gib(self):
        for number, (memory, gib) in enumerate(
            ((4 * 2**30, 4), (8573157376, 8), (17163091968, 16))
        ):
            files = {
                "mem_info_vram_total": memory,
                "hwmon/hwmon3/in0_label": "vddgfx",
            }
            self.card(f"0000:0{number}:00.0", self.AMD, files)
            with self.subTest(memory):  # beside the smaller ones: the biggest counts
                self.assertEqual(self.gpu(), {"vendor": "amd", "memory_gib": gib})

    def test_a_dedicated_gpu_whose_memory_cannot_be_read_is_used_all_the_same(self):
        for vendor, name, files in (
            (self.AMD, "amd", {}),
            (self.AMD, "amd", {"mem_info_vram_total": "N/A"}),
            (self.INTEL, "intel", {}),
        ):
            with self.subTest((name, files)):
                self.setUp()
                self.card("0000:03:00.0", vendor, files)
                self.assertEqual(self.gpu(), {"vendor": name, "memory_gib": 0})

    def test_integrated_graphics_and_other_devices_are_no_gpu(self):
        self.assertIsNone(self.gpu())  # nothing at all
        self.card(
            "0000:05:00.0",
            self.AMD,
            {"mem_info_vram_total": 32 * 2**30, **self.INTEGRATED},
        )
        self.card("0000:00:02.0", self.INTEL)
        self.card("0000:06:00.0", "0x1a03")  # a server board's own screen
        self.assertIsNone(self.gpu())

    def test_a_dedicated_gpu_counts_beside_integrated_graphics_and_before_an_unready_nvidia_one(
        self,
    ):
        self.card("0000:00:02.0", self.INTEL)
        self.card("0000:01:00.0", self.NVIDIA, renders=False)
        self.card("0000:03:00.0", self.INTEL)
        self.assertEqual(self.gpu(), {"vendor": "intel", "memory_gib": 0})
        self.card("0000:04:00.0", self.AMD, {"mem_info_vram_total": 16 * 2**30})
        self.assertEqual(self.gpu(), {"vendor": "amd", "memory_gib": 16})
        self.assertEqual(
            self.gpu(driver=True, runtimes=self.TOOLKIT, smi="8188\n"),
            {"vendor": "nvidia", "memory_gib": 8},
        )


class Notice(unittest.TestCase):
    """What the port tells the suite's administrators."""

    def test_it_goes_through_aio_s_script_for_administrators_in_nextcloud_s_container(
        self,
    ):
        port = suite.Suite.__new__(suite.Suite)
        done = subprocess.CompletedProcess([], 0, "", "")
        with mock.patch.object(suite.subprocess, "run", return_value=done) as ran:
            port.notify("Asunto", "Un mensaje.")
        command = ran.call_args.args[0]
        self.assertEqual(
            command[command.index(suite.NEXTCLOUD) + 1 :],
            ["bash", "/notify.sh", "Asunto", "Un mensaje."],
        )


class WhereTheModelRuns(unittest.TestCase):
    """How much of a Model Ollama has on the GPU, from its API's list of loaded ones."""

    def on_gpu(self, model, *loaded):
        """What on_gpu() answers where Ollama lists `loaded`, each its name, size and size on the GPU."""
        listed = [
            {"name": name, "size": size, "size_vram": vram}
            for name, size, vram in loaded
        ]
        port = suite.Suite.__new__(suite.Suite)
        with mock.patch.object(
            suite.Suite, "execute", return_value=json.dumps({"models": listed})
        ) as asked:
            answer = port.on_gpu(model)
        self.assertTrue(asked.call_args.args[1][-1].endswith("/api/ps"))
        return answer

    def test_it_is_all_part_or_none_by_the_sizes_ollama_gives(self):
        size = 7 * 10**9
        for vram, answer in ((size, "all"), (size - 1, "part"), (0, "none")):
            with self.subTest(vram):
                self.assertEqual(
                    self.on_gpu("uno:1b", ("otro:1b", 5, 5), ("uno:1b", size, vram)),
                    answer,
                )

    def test_a_model_ollama_has_not_loaded_is_unreachable(self):
        with self.assertRaises(suite.Unreachable):
            self.on_gpu("uno:1b", ("otro:1b", 5, 5))


class EngineSettings(unittest.TestCase):
    """What AIO starts «IA»'s engine with: the memory cap and how many models it keeps loaded."""

    def test_each_one_reaches_the_place_the_definition_has_for_it(self):
        port = suite.Suite.__new__(suite.Suite)
        with mock.patch.object(suite.Suite, "mastercontainer") as ran:
            port.switch_ollama({"gpu": None, "memory_gib": 8, "loaded": 2})
        sent = json.loads(ran.call_args.kwargs["stdin"])["secrets"]
        self.assertEqual(
            sent,
            {"OLLAMA_MEMORY_LIMIT": "8589934592", "OLLAMA_MAX_LOADED_MODELS": "2"},
        )
        path = "community-containers/ollama/ollama.json"
        (engine,) = json.loads(
            (Path(__file__).resolve().parents[2] / path).read_text(encoding="utf-8")
        )["aio_services_v1"]
        self.assertEqual(set(engine["secrets"]), set(sent))
        self.assertEqual(engine["memory_limit"], "%OLLAMA_MEMORY_LIMIT%")
        self.assertIn(
            "OLLAMA_MAX_LOADED_MODELS=%OLLAMA_MAX_LOADED_MODELS%",
            engine["environment"],
        )

    def test_speech_is_told_its_device_and_until_a_run_of_the_step_it_finds_its_own(
        self,
    ):
        """AIO invents a value for a secret that a definition names and it does not hold, as after an update, and the
        image refuses an unknown device: AIO's own code reads this one, empty while nobody set it."""
        port = suite.Suite.__new__(suite.Suite)
        with mock.patch.object(suite.Suite, "mastercontainer") as ran:
            port.switch_speech({"memory_gib": 2, "device": "cpu"})
        self.assertEqual(
            json.loads(ran.call_args.kwargs["stdin"])["secrets"],
            {"SPEECH_MEMORY_LIMIT": "2147483648", "SPEECH_DEVICE": "cpu"},
        )
        repo = Path(__file__).resolve().parents[2]
        path = "community-containers/speech/speech.json"
        (speech,) = json.loads((repo / path).read_text(encoding="utf-8"))[
            "aio_services_v1"
        ]
        self.assertEqual(speech["environment"], ["SPEECH_DEVICE=%SPEECH_DEVICE%"])
        self.assertNotIn("SPEECH_DEVICE", speech["secrets"])
        self.assertIn(
            "'SPEECH_DEVICE' => $this->get('secrets', [])['SPEECH_DEVICE'] ?? '',",
            (repo / "php/src/Data/ConfigurationManager.php").read_text(
                encoding="utf-8"
            ),
        )


if __name__ == "__main__":
    unittest.main()
