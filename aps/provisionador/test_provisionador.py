# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Wizard-API tests: the Provisionador's HTTP API on loopback against the fake suite port.

Each test runs a real Provisionador over a throwaway state directory and a register built here, and
mints links with the real `link` command, as the bootstrap does. No browser, no Docker.
"""

import base64
import contextlib
import copy
import hashlib
import http.client
import io
import itertools
import json
import os
import posixpath
import re
import shutil
import ssl
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
import zipfile
from datetime import datetime
from pathlib import Path
from typing import ClassVar
from unittest import mock
from urllib.parse import urlencode, urlsplit
from xml.etree import ElementTree

import apps
import copies
import disks
import recovery
import runner
import steps
import suite
import teams
from steps import (
    account_groups,
    cargo_accounts,
    local_ai,
    people,
    start,
    suite_steps,
    welcome,
)
from steps import (
    backups as steps_backups,
)
from suite import FakeSuite, Suite, threaded

import brand
import provisionador

HERE = Path(__file__).resolve().parent

# Fixture codes only: the DEIS-code gate proves no real register code is named here.
HEADER = "codigo,tipo,nombre,direccion,comuna_codigo,comuna,region_codigo,region,servicio_salud,dependencia,latitud,longitud\n"
REGISTER = (
    HEADER
    + """\
999001,CESFAM,Centro de Salud Familiar Los Castaños,Calle Uno 100,13101,Santiago,13,Metropolitana de Santiago,Servicio de Salud Metropolitano Central,Municipal,-33.45,-70.66
999002,CECOSF,Centro Comunitario de Salud Familiar Estrecho,Avenida Dos 200,12101,Punta Arenas,12,Magallanes y de la Antártica Chilena,Servicio de Salud Magallanes,Municipal,-53.16,-70.91
999003,SAPU,SAPU Rapa Nui,Calle Tres 300,05201,Isla de Pascua,05,Valparaíso,Servicio de Salud Viña del Mar Quillota,Municipal,-27.15,-109.43
999004,CESFAM,Centro de Salud Familiar Doctor Juan Pérez,"Calle Cuatro 400, Villa Sur",13101,Santiago,13,Metropolitana de Santiago,Servicio de Salud Metropolitano Central,Municipal,-33.47,-70.64
"""
)


def fingerprint(pem):
    """A certificate's SHA-256 fingerprint, AA:BB:…, from its PEM text, whatever explanatory text comes before it."""
    h = (
        hashlib.sha256(
            ssl.PEM_cert_to_DER_cert(pem[pem.index("-----BEGIN CERTIFICATE-----") :])
        )
        .hexdigest()
        .upper()
    )
    return ":".join(h[i : i + 2] for i in range(0, len(h), 2))


class Link:
    """What the `link` command printed: the URL and the certificate fingerprint."""

    def __init__(self, output):
        self.output = output
        self.url = re.search(r"https://\S+", output).group(0)
        self.fingerprint = re.search(r"(?:[0-9A-F]{2}:){31}[0-9A-F]{2}", output).group(
            0
        )


class Browser:
    """A browser on the operator's laptop: trusts exactly the certificate the server presents for its
    address, keeps the session cookie, and opens a link the way the page does."""

    def __init__(self, url):
        parts = urlsplit(url)
        self.host, self.port = parts.hostname, parts.port
        pem = ssl.get_server_certificate((self.host, self.port))
        self.fingerprint = fingerprint(pem)
        self.context = ssl.create_default_context(cadata=pem)
        self.cookie = None
        self.headers = {}

    def request(self, method, path, body=None, content_type="application/json"):
        """`body` is sent as JSON, or as is when it is bytes."""
        headers = {"Cookie": self.cookie} if self.cookie else {}
        data = None
        if body is not None:
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            headers["Content-Type"] = content_type
        conn = http.client.HTTPSConnection(
            self.host, self.port, context=self.context, timeout=10
        )
        try:
            conn.request(method, path, body=data, headers=headers)
            response = conn.getresponse()
            raw = response.read()
            self.headers = dict(response.getheaders())
        finally:
            conn.close()
        if "Set-Cookie" in self.headers:
            self.cookie = self.headers["Set-Cookie"].split(";", 1)[0]
        is_json = self.headers.get("Content-Type", "").startswith("application/json")
        return response.status, json.loads(raw) if is_json else raw

    def get(self, path):
        return self.request("GET", path)

    def open(self, url):
        return self.request("POST", "/api/session", {"link": urlsplit(url).fragment})


class WizardTest(unittest.TestCase):
    REGISTER = REGISTER

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name) / "state"
        self.register = Path(tmp.name) / "establecimientos-deis-2026-07-23.csv"
        self.register.write_text(self.REGISTER, encoding="utf-8")
        self.suite = FakeSuite()
        self.server = None
        self.addCleanup(self.stop)
        self.start()

    def start(self, port=0):
        """Start the Provisionador over the state directory, as systemd does at boot."""
        self.server = provisionador.Provisionador(
            self.state, self.register, self.suite
        ).server(("127.0.0.1", port))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.thread.join()
            self.server = None

    def link(self):
        r = subprocess.run(
            [
                sys.executable,
                "-B",
                str(HERE / "provisionador.py"),
                "link",
                "--state",
                str(self.state),
            ],
            capture_output=True,
            check=False,
            text=True,
            timeout=60,
        )
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return Link(r.stdout)

    def operator(self):
        """A browser that opened a fresh link."""
        link = self.link()
        browser = Browser(link.url)
        status, _ = browser.open(link.url)
        self.assertEqual(status, 200)
        return browser


class OneTimeLink(WizardTest):
    def test_the_link_names_the_running_wizard_and_carries_its_secret_in_the_fragment(
        self,
    ):
        url = urlsplit(self.link().url)
        self.assertEqual(
            (url.hostname, url.port, url.path),
            ("127.0.0.1", self.server.server_address[1], "/"),
        )
        self.assertGreaterEqual(len(url.fragment), 43)

    def test_every_wizard_call_without_a_session_is_refused(self):
        browser = Browser(self.link().url)
        for method, path in (
            ("GET", "/api/state"),
            ("GET", "/api/register"),
            ("GET", "/api/establishments?name=castanos"),
            ("POST", "/api/centre"),
            ("POST", "/api/address"),
            ("POST", "/api/teams"),
            ("POST", "/api/retire"),
            ("POST", "/api/install"),
        ):
            status, body = browser.request(
                method, path, {} if method == "POST" else None
            )
            self.assertEqual(status, 401, path)
            self.assertIn("enlace", body["error"])
        browser.cookie = f"{provisionador.COOKIE}=forged"
        self.assertEqual(browser.get("/api/state")[0], 401)

    def test_the_secret_opens_one_session_on_first_use_only(self):
        link = self.link()
        browser = Browser(link.url)
        self.assertEqual(browser.open(link.url)[0], 200)
        cookie = browser.headers["Set-Cookie"]
        for attribute in ("Path=/", "Secure", "HttpOnly", "SameSite=Strict"):
            self.assertIn(attribute, cookie)
        self.assertEqual(browser.get("/api/state")[0], 200)
        self.assertEqual(
            browser.open(link.url)[0],
            200,
            "the browser that opened it keeps its session",
        )

        stranger = Browser(link.url)
        status, body = stranger.open(link.url)
        self.assertEqual(status, 401)
        self.assertIn("vuelve a ejecutar", body["error"])
        self.assertEqual(stranger.get("/api/state")[0], 401)

    def test_a_link_opened_by_a_browser_with_a_session_is_spent_too(self):
        browser = self.operator()
        link = self.link()
        self.assertEqual(browser.open(link.url)[0], 200)
        self.assertEqual(Browser(link.url).open(link.url)[0], 401)

    def test_a_post_that_is_not_json_is_refused_so_other_origins_need_a_preflight(self):
        browser = self.operator()
        status, body = browser.request(
            "POST", "/api/centre", b'{"code": "999001"}', content_type="text/plain"
        )
        self.assertEqual(status, 415)
        self.assertIn("JSON", body["error"])
        self.assertIsNone(browser.get("/api/state")[1]["centre"])

    def test_a_body_nested_too_deep_is_refused(self):
        browser = Browser(self.link().url)
        status, body = browser.request("POST", "/api/session", b"[" * 60000)
        self.assertEqual(status, 400)
        self.assertIn("JSON", body["error"])

    def test_rerunning_the_command_prints_a_fresh_link_and_the_unused_one_stops_working(
        self,
    ):
        first, second = self.link(), self.link()
        self.assertNotEqual(first.url, second.url)
        self.assertEqual(Browser(first.url).open(first.url)[0], 401)
        self.assertEqual(Browser(second.url).open(second.url)[0], 200)

    def test_the_link_comes_with_the_ssh_tunnel_recipe_and_its_localhost_form(self):
        link = self.link()
        lan = urlsplit(link.url)
        self.assertIn(
            f"ssh -L {lan.port}:localhost:{lan.port} <usuario>@<servidor>", link.output
        )
        tunnelled = f"https://localhost:{lan.port}/#{lan.fragment}"
        self.assertIn(tunnelled, link.output)

    def test_the_printed_fingerprint_is_the_served_certificate_and_the_one_the_wizard_shows(
        self,
    ):
        link = self.link()
        browser = Browser(link.url)
        self.assertEqual(link.fingerprint, browser.fingerprint)
        browser.open(link.url)
        status, state = browser.get("/api/state")
        self.assertEqual(status, 200)
        self.assertEqual(state["fingerprint"], link.fingerprint)


class Page(WizardTest):
    def test_the_link_opens_the_spanish_page_and_everything_it_loads(self):
        browser = Browser(self.link().url)
        status, page = browser.get("/")
        self.assertEqual(status, 200)
        page = page.decode()
        self.assertIn('<html lang="es-CL">', page)
        self.assertIn("Centro", page)
        assets = re.findall(r'(?:src|href)="(/[^"]+)"', page)
        self.assertTrue(assets)
        for asset in assets:
            self.assertEqual(browser.get(asset)[0], 200, asset)
        self.assertEqual(browser.get("/provisionador.py")[0], 404)

    def test_the_page_takes_its_palette_and_fonts_from_the_brand_token_file(self):
        browser = Browser(self.link().url)
        page = browser.get("/")[1].decode()
        self.assertIn('<link rel="stylesheet" href="/tokens.css">', page)
        status, tokens = browser.get("/tokens.css")
        self.assertEqual(
            (status, tokens), (200, (brand.FOLDER / "tokens.css").read_bytes())
        )
        fonts = re.findall(r'url\("([^"]+)"\)', tokens.decode())
        self.assertEqual(sorted(fonts), ["fraunces.woff2", "nunito-sans.woff2"])
        for font in fonts:
            self.assertEqual(browser.get(f"/{font}")[0], 200, font)

    def test_the_wizard_serves_the_motto_its_header_shows(self):
        status, state = self.operator().get("/api/state")
        self.assertEqual((status, state["motto"]), (200, MOTTO))


class CentroSearch(WizardTest):
    def codes(self, browser, **query):
        status, body = browser.get("/api/establishments?" + urlencode(query))
        self.assertEqual(status, 200, body)
        return [row["code"] for row in body["rows"]]

    def test_the_register_lists_regions_north_to_south_their_comunas_and_the_types(
        self,
    ):
        status, register = self.operator().get("/api/register")
        self.assertEqual(status, 200)
        self.assertEqual(register["date"], "2026-07-23")
        self.assertEqual([r["code"] for r in register["regions"]], ["05", "13", "12"])
        self.assertIn(
            {"code": "12101", "name": "Punta Arenas", "region": "12"},
            register["comunas"],
        )
        self.assertEqual(
            register["types"],
            [
                {"code": "CESFAM", "name": "Centro de Salud Familiar"},
                {"code": "CECOSF", "name": "Centro Comunitario de Salud Familiar"},
                {"code": "SAPU", "name": "Servicio de Atención Primaria de Urgencia"},
            ],
        )

    def test_search_by_region_comuna_type_or_name_returns_register_rows(self):
        browser = self.operator()
        self.assertEqual(self.codes(browser, region="12"), ["999002"])
        self.assertEqual(
            self.codes(browser, comuna="13101"), ["999004", "999001"], "by name"
        )
        self.assertEqual(self.codes(browser, type="SAPU"), ["999003"])
        self.assertEqual(self.codes(browser, name="CASTANOS"), ["999001"])
        self.assertEqual(
            self.codes(browser, name="juan perez", type="CESFAM", comuna="13101"),
            ["999004"],
        )
        self.assertEqual(self.codes(browser, region="12", type="SAPU"), [])
        _status, body = browser.get(
            "/api/establishments?" + urlencode({"name": "los castaños"})
        )
        self.assertEqual(
            body,
            {
                "total": 1,
                "rows": [
                    {
                        "code": "999001",
                        "type": "CESFAM",
                        "name": "Centro de Salud Familiar Los Castaños",
                        "address": "Calle Uno 100",
                        "comuna": "Santiago",
                        "region": "Metropolitana de Santiago",
                        "point": {"latitude": -33.45, "longitude": -70.66},
                    }
                ],
            },
        )


class CentroChoice(WizardTest):
    def choose(self, browser, **body):
        return browser.request("POST", "/api/centre", body)

    def test_choosing_an_establishment_stores_its_identity_and_official_point(self):
        browser = self.operator()
        self.assertIsNone(browser.get("/api/state")[1]["centre"])
        status, body = self.choose(browser, code="999004")
        self.assertEqual(status, 200, body)
        official = {"latitude": -33.47, "longitude": -70.64}
        self.assertEqual(
            body["centre"],
            {
                "code": "999004",
                "type": "CESFAM",
                "name": "Centro de Salud Familiar Doctor Juan Pérez",
                "short_name": "CESFAM Doctor Juan Pérez",
                "address": "Calle Cuatro 400, Villa Sur",
                "comuna_code": "13101",
                "comuna": "Santiago",
                "region_code": "13",
                "region": "Metropolitana de Santiago",
                "health_service": "Servicio de Salud Metropolitano Central",
                "dependency": "Municipal",
                "official_point": official,
                "point": official,
                "timezone": "America/Santiago",
            },
        )
        self.assertEqual(browser.get("/api/state")[1]["centre"], body["centre"])

    def test_a_moved_point_is_stored_beside_the_official_one(self):
        browser = self.operator()
        status, body = self.choose(
            browser, code="999001", point={"latitude": -33.4512, "longitude": -70.6634}
        )
        self.assertEqual(status, 200, body)
        self.assertEqual(
            body["centre"]["point"], {"latitude": -33.4512, "longitude": -70.6634}
        )
        self.assertEqual(
            body["centre"]["official_point"], {"latitude": -33.45, "longitude": -70.66}
        )
        self.assertEqual(
            browser.get("/api/state")[1]["centre"]["point"], body["centre"]["point"]
        )

    def test_an_unknown_establishment_or_an_invalid_point_is_refused_and_changes_nothing(
        self,
    ):
        browser = self.operator()
        self.assertEqual(self.choose(browser, code="999999")[0], 404)
        self.assertEqual(self.choose(browser, code=999001)[0], 404)
        self.assertEqual(self.choose(browser, code=["999001"])[0], 404)
        for point in (
            {"latitude": 91, "longitude": 0},
            {"latitude": 0, "longitude": -181},
            {"latitude": "-33", "longitude": -70},
            {"latitude": True, "longitude": -70},
            {"latitude": -33},
            "-33,-70",
        ):
            status, body = self.choose(browser, code="999001", point=point)
            self.assertEqual(status, 400, point)
            self.assertIn("punto", body["error"])
        self.assertIsNone(browser.get("/api/state")[1]["centre"])

    def test_the_timezone_follows_magallanes_and_isla_de_pascua(self):
        browser = self.operator()
        for code, timezone in (
            ("999002", "America/Punta_Arenas"),
            ("999003", "Pacific/Easter"),
            ("999001", "America/Santiago"),
        ):
            status, body = self.choose(browser, code=code)
            self.assertEqual(
                (status, body["centre"]["timezone"]), (200, timezone), code
            )


class CentroNameSpacing(WizardTest):
    """The register stays as published, with the spacing of its names; the short name the suite shows collapses runs of
    spaces, a non-breaking one and an edge one among them (gestion-aio#299)."""

    REGISTER = REGISTER.replace(
        "Centro de Salud Familiar Los Castaños,",
        " Centro de Salud Familiar  Los\xa0Castaños ,",
    )

    def test_the_short_name_collapses_the_registers_repeated_spaces(self):
        status, body = self.operator().request(
            "POST", "/api/centre", {"code": "999001"}
        )
        self.assertEqual(status, 200, body)
        self.assertEqual(body["centre"]["short_name"], "CESFAM Los Castaños")


class HiddenTestEstablishment(WizardTest):
    """A test establishment beside the register, in establecimientos-prueba.csv: the API takes its code, as a
    tokened claim sends it, and «Dirección» names it from the slug table, but «Centro» never lists it."""

    TESTS = (
        HEADER
        + "999009,CESFAM,Centro de Salud Familiar Prueba,Sin dirección,13132,Vitacura,13,Metropolitana de "
        "Santiago,Servicio de Salud Metropolitano Oriente,Municipal,-33.39,-70.59\n"
    )

    def setUp(self):
        super().setUp()
        self.register.with_name("establecimientos-prueba.csv").write_text(
            self.TESTS, encoding="utf-8"
        )
        self.stop()
        self.start()
        self.browser = self.operator()

    def test_the_api_takes_its_code_and_direccion_claims_its_name(self):
        status, body = self.browser.request("POST", "/api/centre", {"code": "999009"})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["centre"]["name"], "Centro de Salud Familiar Prueba")
        self.assertEqual(
            self.browser.get("/api/state")[1]["address"],
            {"name": "cesfam-prueba.gestion.apsconecta.cl", "claimed": False},
        )
        status, body = self.browser.request("POST", "/api/address", {})
        self.assertEqual((status, self.suite.claims), (200, ["999009"]), body)

    def test_centro_never_lists_it(self):
        for query in (
            {},
            {"name": "prueba"},
            {"region": "13"},
            {"comuna": "13132"},
            {"type": "CESFAM"},
        ):
            status, body = self.browser.get("/api/establishments?" + urlencode(query))
            self.assertEqual(status, 200, body)
            self.assertNotIn("999009", [row["code"] for row in body["rows"]], query)
        self.assertEqual(self.browser.get("/api/establishments")[1]["total"], 4)
        register = self.browser.get("/api/register")[1]
        self.assertNotIn("13132", [comuna["code"] for comuna in register["comunas"]])


class ListedTestEstablishment(WizardTest):
    """The register's test establishments, on a test build (services.json's test_build): «Centro» lists them, so
    the dev sandbox's operator picks one as any establishment (#214). A release never lists them, as the class
    above proves."""

    def setUp(self):
        super().setUp()
        self.register.with_name("establecimientos-prueba.csv").write_text(
            HiddenTestEstablishment.TESTS, encoding="utf-8"
        )
        self.stop()
        self.start()
        self.suite.test_build = True
        self.browser = self.operator()

    def test_centro_lists_it(self):
        for query in (
            {},
            {"name": "prueba"},
            {"region": "13"},
            {"comuna": "13132"},
            {"type": "CESFAM"},
        ):
            status, body = self.browser.get("/api/establishments?" + urlencode(query))
            self.assertEqual(status, 200, body)
            self.assertIn("999009", [row["code"] for row in body["rows"]], query)
        self.assertEqual(self.browser.get("/api/establishments")[1]["total"], 5)


class PublishCommand(unittest.TestCase):
    """provisionador.py publish, which the address timer of a release up to v1.4.0 runs from this release's bundle
    when its upgrade stopped half-way: the server's only publisher until the upgrade ends."""

    def test_an_earlier_release_s_timer_still_publishes_the_inside_address(self):
        suite = FakeSuite()
        suite.credential = ReleaseCommand.CLAIM
        with mock.patch("provisionador.Suite", return_value=suite):
            self.assertEqual(provisionador.main(["publish"]), 0)
            self.assertEqual(suite.published, [provisionador.lan_ip()])
            suite.down = {"address"}
            with mock.patch("sys.stderr", io.StringIO()):
                self.assertEqual(provisionador.main(["publish"]), 1)


# `provisionador.py release` in a session of its own, whose terminal is the one named, or none, over the fake suite port:
# it prints what the port holds afterwards. Nothing may run on the host.
AT_A_TERMINAL = """
import json, os, sys
paths, state, claim, terminal, outage = json.loads(sys.argv[1])
sys.path[:0] = paths
import provisionador
from suite import FakeSuite, Unreachable
if terminal:
    os.open(terminal, os.O_RDWR)  # a session's first terminal becomes its own
suite = FakeSuite()
suite.credential = claim
def unreachable():
    raise Unreachable
if outage:
    suite.free = unreachable
provisionador.subprocess.run = None
provisionador.Suite = lambda services: suite
code = provisionador.main(["release", "--state", state])
print(json.dumps([suite.credential, suite.freed]))
sys.exit(code)
"""


class ReleaseCommand(unittest.TestCase):
    """provisionador.py release: the machine's own name, freed by its claim's credential (#214) once the person at the
    terminal says so (#247) — refused while an install runs or without a terminal, plain when no claim is held, and
    running nothing on the host once freed."""

    CLAIM: ClassVar[dict] = {
        "name": "cesfam-prueba.gestion.apsconecta.cl",
        "username": "999009",
        "password": "the-credentials-password",
        "subdomain": "cesfam-prueba",
        "server_url": "https://names.test",
    }

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = provisionador.State(Path(tmp.name) / "state")
        self.suite = FakeSuite()

    def stop(self):
        return mock.patch("provisionador.subprocess.run")

    def test_refuses_while_an_install_runs(self):
        self.suite.credential = self.CLAIM
        with self.state.change() as s:
            s["install"] = {"steps": {"welcome": {"status": "running"}}}
        with self.stop() as run, mock.patch("provisionador.print") as said:
            self.assertEqual(provisionador.release(self.state, self.suite), 1)
        run.assert_not_called()
        self.assertEqual(self.suite.credential, self.CLAIM)
        self.assertTrue(any("en curso" in str(c) for c in said.call_args_list))

    def test_without_a_claim_it_says_so(self):
        with self.stop() as run, mock.patch("provisionador.print") as said:
            self.assertEqual(provisionador.release(self.state, self.suite), 0)
        run.assert_not_called()
        self.assertTrue(
            any("no tiene un nombre reclamado" in str(c) for c in said.call_args_list)
        )

    def release(self, typed, outage=False):
        """The exit code, what the terminal showed, what was printed, and the claim and the freed codes afterwards, on an
        installed server whose person `typed` this, or that has no terminal (None)."""
        with self.state.change() as s:
            s.update(closed=True, install={"listo": True, "steps": {}})
        terminal = shown = ""
        if typed is not None:
            person, held = os.openpty()
            self.addCleanup(os.close, person)
            terminal = os.ttyname(held)
            os.write(person, typed.encode())
        given = [sys.path, str(self.state.dir), self.CLAIM, terminal, outage]
        r = subprocess.run(
            [sys.executable, "-I", "-B", "-c", AT_A_TERMINAL, json.dumps(given)],
            input="s\n",  # what a pipe feeds it is no answer
            capture_output=True,
            check=False,
            encoding="utf-8",
            env={"PYTHONIOENCODING": "utf-8"},
            start_new_session=True,
            timeout=60,
        )
        if typed is not None:
            os.close(held)
            with contextlib.suppress(OSError):  # the end of a terminal nobody holds
                while part := os.read(person, 4096):
                    shown += part.decode()
        *said, after = r.stdout.splitlines() or [r.stderr]
        return r.returncode, shown, "\n".join([*said, r.stderr]), *json.loads(after)

    def test_a_yes_at_the_terminal_frees_the_name_and_runs_nothing_on_the_host(self):
        code, shown, said, claim, freed = self.release("s\n")
        self.assertEqual((code, claim, freed), (0, None, ["999009"]), said)
        self.assertIn(
            "¿Liberar el nombre cesfam-prueba.gestion.apsconecta.cl? La dirección dejará de responder y su "
            "certificado no se renovará. (s/N)",
            shown,
        )
        self.assertIn("Se liberó el nombre de cesfam-prueba", said)

    def test_anything_but_a_yes_frees_nothing(self):
        for typed in (
            "\n",
            "n\n",
            "no\n",
            "sin\n",
            "x\n",
            "\x04",
        ):  # the last one closes it
            with self.subTest(typed=typed):
                code, shown, said, claim, freed = self.release(typed)
                self.assertEqual((code, claim, freed), (1, self.CLAIM, []), said)
                self.assertIn("¿Liberar el nombre", shown)
                self.assertIn("No se liberó el nombre.", said)

    def test_without_a_terminal_it_refuses_and_frees_nothing(self):
        code, _shown, said, claim, freed = self.release(None)
        self.assertEqual((code, claim, freed), (1, self.CLAIM, []), said)
        self.assertIn("No se liberó el nombre: hay que confirmarlo", said)

    def test_an_outage_of_the_name_service_is_reported_and_keeps_the_claim(self):
        code, _shown, said, claim, _freed = self.release("s\n", outage=True)
        self.assertEqual((code, claim), (1, self.CLAIM), said)
        self.assertIn(suite.UNREACHABLE, said)


NAME = "cesfam-los-castanos.gestion.apsconecta.cl"


class Direccion(WizardTest):
    """«Dirección»: the centre's name from the slug table, claimed from the APS name service through the suite port."""

    def setUp(self):
        super().setUp()
        self.browser = self.operator()

    def choose(self, code="999001", **body):
        return self.browser.request("POST", "/api/centre", {"code": code, **body})

    def claim(self, **body):
        return self.browser.request("POST", "/api/address", body)

    def address(self):
        return self.browser.get("/api/state")[1]["address"]

    def test_the_name_is_the_centres_from_the_slug_table_and_is_not_editable(self):
        self.assertIsNone(self.address())
        for code, slug in (
            ("999002", "cecosf-estrecho"),
            ("999003", "sapu-rapa-nui"),
            ("999004", "cesfam-doctor-juan-perez"),
            ("999001", "cesfam-los-castanos"),
        ):
            self.choose(code)
            self.assertEqual(
                self.address(),
                {"name": f"{slug}.gestion.apsconecta.cl", "claimed": False},
            )
        status, body = self.claim(name="otro-nombre.gestion.apsconecta.cl")
        self.assertEqual((status, body["address"]["name"]), (200, NAME))

    def test_there_is_no_claim_before_the_centre_is_chosen(self):
        status, body = self.claim()
        self.assertEqual(status, 409)
        self.assertIn("centro", body["error"])
        self.assertEqual(self.suite.claims, [])

    def test_the_claim_asks_nothing_sets_the_suite_to_the_name_and_publishes_the_inside_address(
        self,
    ):
        self.choose()
        status, body = self.claim()
        self.assertEqual(
            (status, body), (200, {"address": {"name": NAME, "claimed": True}})
        )
        self.assertEqual((self.suite.claims, self.suite.domain), (["999001"], NAME))
        self.assertEqual(self.suite.published, [provisionador.lan_ip()])
        self.assertEqual(self.address(), body["address"])

    def test_a_name_in_use_says_aps_conecta_can_release_it_and_a_retry_claims_it_once_released(
        self,
    ):
        self.suite.in_use = {"999001"}
        self.choose()
        status, body = self.claim()
        self.assertEqual(status, 409)
        for text in (NAME, "en uso", "APS Conecta puede liberarla", "Reintentar"):
            self.assertIn(text, body["error"])
        self.assertEqual(
            (self.suite.claims, self.suite.domain, self.address()["claimed"]),
            ([], None, False),
        )
        self.suite.in_use = set()
        self.assertEqual(self.claim()[0], 200)
        self.assertEqual(self.suite.claims, ["999001"])

    def test_an_outage_or_the_claim_limits_say_so_in_spanish_with_retry_and_change_nothing(
        self,
    ):
        self.choose()
        self.suite.down = {"claim", "address"}
        status, body = self.claim()
        self.assertEqual(status, 503)
        self.assertIn("servicio de nombres", body["error"])
        self.assertIn("Reintentar", body["error"])
        self.suite.down = set()
        self.suite.limited = True
        status, body = self.claim()
        self.assertEqual(status, 503)
        self.assertIn("limita", body["error"])
        self.assertIn("Reintentar", body["error"])
        self.assertEqual(
            (self.suite.claims, self.suite.domain, self.address()["claimed"]),
            ([], None, False),
        )

    def test_a_claim_that_succeeded_is_reused_not_repeated(self):
        self.choose()
        self.suite.down = {"address"}
        status, body = self.claim()
        self.assertEqual(status, 503)
        self.assertIn("Reintentar", body["error"])
        self.assertEqual(
            (self.suite.claims, self.suite.published, self.address()["claimed"]),
            (["999001"], [], False),
        )
        port = self.server.server_address[1]
        self.stop()
        self.start(port)
        self.suite.down = set()
        self.assertEqual(self.claim()[1]["address"]["claimed"], True)
        self.assertEqual(self.claim()[1]["address"]["claimed"], True)
        self.assertEqual((self.suite.claims, self.suite.domain), (["999001"], NAME))
        self.assertEqual(self.suite.published, [provisionador.lan_ip()])

    def restore(self, name=NAME, code="999001"):
        """AIO's first-run restore brought the previous server's domain and its claim's credential back, among AIO's
        secrets; this server stores no claim of its own (#246)."""
        self.suite.domain = name
        self.suite.restored_claim = {"name": name, "username": code}

    def test_a_restored_server_frees_its_name_with_the_restored_credential_then_claims_it(
        self,
    ):
        self.restore()
        self.choose()
        status, body = self.claim()
        self.assertEqual(
            (status, body), (200, {"address": {"name": NAME, "claimed": True}})
        )
        self.assertEqual(
            (self.suite.freed, self.suite.claims, self.suite.domain),
            (["999001"], ["999001"], NAME),
        )
        self.assertEqual(self.suite.credential, {"username": "999001", "name": NAME})

    def test_a_restored_server_refuses_another_centre_naming_the_restored_address(
        self,
    ):
        self.restore()
        self.choose("999002")
        status, body = self.claim()
        self.assertEqual(status, 409)
        for text in (NAME, "restauró", "«Centro»"):
            self.assertIn(text, body["error"])
        self.assertEqual(
            (self.suite.freed, self.suite.claims, self.suite.credential),
            ([], [], None),
        )
        self.assertEqual((self.suite.domain, self.address()["claimed"]), (NAME, False))

    def test_an_outage_during_the_free_changes_nothing_and_a_retry_frees_then_claims(
        self,
    ):
        self.restore()
        self.choose()
        self.suite.down = {"release"}
        status, body = self.claim()
        self.assertEqual(status, 503)
        for text in ("servicio de nombres", "Reintentar"):
            self.assertIn(text, body["error"])
        self.assertEqual(
            (self.suite.freed, self.suite.claims, self.suite.credential),
            ([], [], None),
        )
        self.assertEqual(
            (self.suite.restored_claim, self.suite.domain, self.address()["claimed"]),
            ({"name": NAME, "username": "999001"}, NAME, False),
        )
        self.suite.down = set()
        self.assertEqual(self.claim()[0], 200)
        self.assertEqual(
            (self.suite.freed, self.suite.claims), (["999001"], ["999001"])
        )

    def test_a_claim_that_fails_after_the_free_is_retried_without_freeing_again(self):
        self.restore()
        self.choose()
        self.suite.down = {"claim"}
        self.assertEqual(self.claim()[0], 503)
        self.assertEqual((self.suite.freed, self.suite.claims), (["999001"], []))
        self.suite.down = set()
        self.assertEqual(self.claim()[0], 200)
        self.assertEqual(
            (self.suite.freed, self.suite.claims), (["999001"], ["999001"])
        )

    def test_once_claimed_the_centre_keeps_its_name_and_only_its_point_can_move(self):
        self.choose()
        self.claim()
        status, body = self.choose("999002")
        self.assertEqual(status, 409)
        self.assertIn(NAME, body["error"])
        moved = {"latitude": -33.4512, "longitude": -70.6634}
        self.assertEqual(self.choose(point=moved)[0], 200)
        state = self.browser.get("/api/state")[1]
        self.assertEqual(
            (
                state["centre"]["code"],
                state["centre"]["point"],
                state["address"]["name"],
            ),
            ("999001", moved, NAME),
        )

    def test_a_stored_claim_locks_the_centre_and_names_the_suite_even_before_the_wizard_records_it(
        self,
    ):
        self.choose()
        self.suite.down = {"address"}
        self.assertEqual(self.claim()[0], 503)
        status, body = self.choose("999002")
        self.assertEqual(status, 409)
        self.assertIn(NAME, body["error"])
        self.suite.down = set()
        status, body = self.claim()
        self.assertEqual(
            (status, body["address"]["name"], self.suite.domain), (200, NAME, NAME)
        )


COMPONENTS = {
    "talk",
    "eurooffice",
    "imaginary",
    "clamav",
    "fulltextsearch",
}  # HaRP stays off: no app is an ExApp
# This ticket's steps, by what they need of the suite: Nextcloud's command line, or AIO and the name service alone.
# Later tickets add steps of their own; these tests go by these.
NEEDS_NEXTCLOUD = {
    "Pasos de la suite",
}
AIO_SIDE = {
    "Componentes",
    "Copias de seguridad",
    "Inicio de la suite",
    "Dirección de la suite",
    "Archivo de contraseñas",
}


def openssl(*args, data=None):
    return subprocess.run(
        ["openssl", *map(str, args)], input=data, check=True, capture_output=True
    ).stdout


class AppKey:
    """A throwaway app key, which signs the tests' App releases as signify signs APS Conecta's: Ed25519 over
    SHA256SUMS, with the key's number before the key and before each signature."""

    def __init__(self):
        self.secret = openssl("genpkey", "-algorithm", "ed25519")
        self.number = os.urandom(8)
        self.public = self.armoured(
            openssl("pkey", "-pubout", "-outform", "DER", data=self.secret)[-32:]
        )

    def armoured(self, raw):
        return f"untrusted comment: clave de prueba\n{base64.b64encode(b'Ed' + self.number + raw).decode()}\n"

    def sign(self, data):
        with tempfile.TemporaryDirectory() as tmp:
            message = Path(tmp, "message")
            message.write_bytes(
                data
            )  # Ed25519 signs the whole message at once, so openssl needs its size
            return self.armoured(
                openssl(
                    "pkeyutl",
                    "-sign",
                    "-rawin",
                    "-inkey",
                    "/dev/stdin",
                    "-in",
                    message,
                    data=self.secret,
                )
            ).encode()


KEY = AppKey()


def forged(assets):
    """An App release's assets, its sums signed with a signature that names the app key but was made with another one."""
    forger = AppKey()
    forger.number = KEY.number
    return {**assets, "SHA256SUMS.minisig": forger.sign(assets["SHA256SUMS"])}


RELEASED = [
    app for app in apps.MANIFEST if app["source"] != "store"
]  # the own and fork apps
# The own apps every install has.
OWN_DEFAULTS = [
    app for app in RELEASED if app["source"] == "own" and not app.get("optional")
]
DEFAULT_APPS = {app["id"] for app in apps.MANIFEST if not app.get("optional")}
OPTIONAL_APPS = {app["id"] for app in apps.MANIFEST if app.get("optional")}
STEPS = "Pasos de la suite"  # the step that installs the apps
NOT_INSTALLED = "El paso «0000-apps» falló: Nextcloud no pudo instalar {}."
LISTED = json.loads((HERE / "model.json").read_text(encoding="utf-8"))
MODELS = [
    model for model in LISTED if model["model"] != "bge-m3:567m"
]  # the release's Model list
(VECTORS,) = (
    model for model in LISTED if model not in MODELS
)  # the embedding model, which «Revisar» never offers
PIN = next(
    model for model in MODELS if model["model"] == "gemma4:e2b"
)  # the Model «Revisar» preselects on every server, the list's first entry
E4B = next(
    model for model in MODELS if model["model"] == "gemma4:e4b"
)  # the bigger Model a CPU server may hold
READER = "nextcloud-aio-reader"  # «IA»'s reader, and its parser, as community-containers/reader names them
READER_PARSER = "nextcloud-aio-reader-parser"
SPEECH = "nextcloud-aio-speech"  # «IA»'s Speech model container, as community-containers/speech names it


def nvidia(memory_gib=8):
    """An NVIDIA GPU as the suite port reports it, with its own memory."""
    return {"vendor": "nvidia", "memory_gib": memory_gib}


def amd(memory_gib=8):
    """A dedicated AMD GPU as the suite port reports it, with its own memory."""
    return {"vendor": "amd", "memory_gib": memory_gib}


def intel(memory_gib=8):
    """A dedicated Intel GPU as the suite port reports it, with its own memory."""
    return {"vendor": "intel", "memory_gib": memory_gib}


versions = itertools.count(1)


def app_release(app, nextcloud=FakeSuite.nextcloud, key=KEY, extra=(), version=None):
    """An App release of the app: its tag, and its four assets, for that Nextcloud version (both bounds) and signed with
    the key, at the `version` when given, else one above every release made before. Its tarball holds the app's
    info.xml, and the `extra` files."""
    version = version or f"1.{next(versions)}.0"
    info = (
        f'<?xml version="1.0"?>\n<info><id>{app}</id><version>{version}</version><dependencies>'
        f'<nextcloud min-version="{nextcloud}" max-version="{nextcloud}"/></dependencies></info>\n'
    ).encode()
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w:gz") as tar:
        for name in (f"{app}/appinfo/info.xml", *extra):
            member = tarfile.TarInfo(name)
            member.size = len(info)
            tar.addfile(member, io.BytesIO(info))
    assets = {f"{app}.tar.gz": packed.getvalue(), "info.xml": info}
    sums = "".join(
        f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name, data in assets.items()
    ).encode()
    return f"v{version}", {
        **assets,
        "SHA256SUMS": sums,
        "SHA256SUMS.minisig": key.sign(sums),
    }


def publish(suite):
    """Nextcloud holds the code of every manifest app and of «IA»'s app, which the image carries, and the open app store
    offers «IA»'s connector; Ollama's registry serves the release's Models, each at its pinned digest."""
    suite.store = {app["id"] for app in apps.MANIFEST} | {
        "integration_openai",
        local_ai.IA,
    }
    suite.registry = {model["model"]: model["digest"] for model in LISTED}
    suite.model_needs = {model["model"]: model["memory_gib"] for model in LISTED}


RELEASE = "v0.0.0-ci.1"  # the release an upgrade brings, as its bundle's VERSION names it: a test build's tag


def command(suite, *args):
    """`provisionador.py <args>`, as the host runs it, over the fake suite port: its exit code."""
    with mock.patch.object(provisionador, "Suite", return_value=suite):
        return provisionador.main(list(args))


class InstallTest(WizardTest):
    """A wizard whose operator has a session, with what «Revisar» and «Instalar» need."""

    def setUp(self):
        super().setUp()
        journal = mock.patch(
            "sys.stdout", io.StringIO()
        )  # the Provisionador's journal, out of the tests' output
        self.journal = journal.start()
        self.addCleanup(journal.stop)
        self.addCleanup(self.settle)
        self.browser = self.operator()
        publish(self.suite)

    def settle(self):
        """Let an install still running finish before its state directory goes."""
        self.suite.release.set()
        self.suite.answering, self.suite.down = True, set()
        if self.server and self.server.app.worker:
            self.server.app.worker.join(10)

    def handed_folders(self):
        """The folder of each team the suite app was told, which its folders step makes."""
        handed = json.loads(self.suite.apps["aps_suite"]["teams"])
        return [team["folder"] for team in handed]

    def claim(self, code="999001"):
        """The centre and its address, with the people spreadsheet «Instalar» needs."""
        self.browser.request("POST", "/api/centre", {"code": code})
        self.assertEqual(self.browser.request("POST", "/api/address", {})[0], 200)
        self.browser.request(
            "POST", "/api/people", csv_file(spreadsheet("ana;Ana;Rojas;;;;sí"))
        )

    def download(self):
        status, body = self.browser.get("/api/spreadsheet")
        self.assertEqual(
            (status, body.get("file")), (200, "planilla-personal.xlsx"), body
        )
        return base64.b64decode(body["content"])

    def install(self, **body):
        return self.browser.request("POST", "/api/install", body)

    def upgrade(self, release=RELEASE):
        """`provisionador.py upgrade`, as install.sh runs it once the bundle of `release` is in place: its exit code."""
        bundled = self.state.parent / "VERSION"
        bundled.write_text(f"{release}\n", encoding="utf-8")
        with mock.patch.object(provisionador, "VERSION", bundled):
            return command(self.suite, "upgrade", "--state", str(self.state))

    def choose(self, files=None, backups=None):
        """«Almacenamiento»: the files disk, by its id, and the backup destination, {"disk": id} or {"folder": True}."""
        body = {
            key: value
            for key, value in (("files", files), ("backups", backups))
            if value is not None
        }
        return self.browser.request("POST", "/api/storage", body)

    def close(self):
        """«Listo»'s end: the Recovery sheet downloaded, then the wizard closed; the answer of POST /api/close."""
        self.browser.request("POST", "/api/sheet", {})
        return self.browser.request("POST", "/api/close", {})

    def marked(self):
        """The Models «Revisar» marks, by their tag."""
        ai = self.browser.get("/api/state")[1]["ai"]
        return [m["model"] for m in ai["models"] if m["picked"]]

    def connector_model(self):
        return self.suite.apps["integration_openai"]["default_completion_model_id"]

    def progress(self):
        return self.browser.get("/api/state")[1]["install"]

    def until(self, status):
        """The install's progress once it reaches `status`. At «done» its worker, which still runs for a moment, has ended:
        until then the next change is refused."""
        deadline = time.monotonic() + 10
        while (install := self.progress())["status"] != status:
            self.assertLess(time.monotonic(), deadline, install)
            time.sleep(0.02)
        if status == "done" and self.server.app.worker:
            self.server.app.worker.join(10)
        return install

    def until_step(self, name, status):
        deadline = time.monotonic() + 10
        while self.steps(install := self.progress())[name][0] != status:
            self.assertLess(time.monotonic(), deadline, install)
            time.sleep(0.02)
        return install

    def until_checked(self, name):
        """The install's progress once the end-of-install check reached the step: it runs, every other one is green."""
        deadline = time.monotonic() + 10
        while True:
            install = self.progress()
            if {n: s for n, (s, _) in self.steps(install).items() if s != "green"} == {
                name: "running"
            }:
                return install
            self.assertLess(time.monotonic(), deadline, install)
            time.sleep(0.02)

    @staticmethod
    def steps(install):
        """Each step's status and reason, by its Spanish name."""
        return {s["name"]: (s["status"], s.get("reason")) for s in install["steps"]}

    def named(self, install, status):
        """The steps with that status."""
        return {name for name, (now, _) in self.steps(install).items() if now == status}

    def enabled(self):
        """The ids of the apps Nextcloud has enabled."""
        return {
            app
            for app, values in self.suite.apps.items()
            if values.get("enabled") == "yes"
        }

    def member_of(self, user):
        return {
            gid for gid, group in self.suite.groups.items() if user in group["members"]
        }

    @staticmethod
    def texts(install):
        """The install's log, by its lines' texts."""
        return [line["text"] for line in install["log"]]

    def until_logged(self, text):
        deadline = time.monotonic() + 10
        while text not in self.texts(install := self.progress()):
            self.assertLess(time.monotonic(), deadline, install["log"])
            time.sleep(0.02)
        return install

    def until_pressed(self):
        """Once the step pressed AIO's start, after it logged each container whose image AIO downloads."""
        deadline = time.monotonic() + 10
        while not self.suite.starts:
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.02)


def bootstrap_floors(**variables):
    """The floors the bootstrap requires, as aps/bootstrap/install.sh alone sets them, each by its key: `variables` names
    their variables there; by default the cores and the memory in GiB."""
    script = (HERE.parent / "bootstrap" / "install.sh").read_text()
    return {
        key: int(re.search(rf"^{variable}=(\d+)$", script, re.MULTILINE)[1])
        for key, variable in (
            variables or {"cpus": "MIN_CPUS", "memory_gib": "MIN_MEMORY_GIB"}
        ).items()
    }


def disk(disk_id, **facts):
    """A disk beside the fake's system disk: by default an ext4 data disk of 1 TB, nearly empty and not mounted."""
    return {
        "id": disk_id,
        "device": f"/dev/{disk_id}",
        "drive": f"/dev/{disk_id}",
        "model": "Disco de datos",
        "size": 10**12,
        "free": 990 * 10**9,
        "filesystem": "ext4",
        "system": False,
        "usb": False,
        "mounted": None,
        "at_boot": False,
        **facts,
    }


class Almacenamiento(InstallTest):
    """«Almacenamiento», between «Equipos» and «Revisar»: every disk of the server, with what it may hold or why it
    can't. The staff's files go to the disk with the most free space unless the operator chooses otherwise; the backup
    goes where the operator chooses, and only a server with nowhere but the backup folder has it chosen already. The
    fake's server has one disk, the system disk, until a test adds others."""

    def storage(self):
        status, body = self.browser.get("/api/storage")
        self.assertEqual(status, 200, body)
        return body

    def test_a_one_disk_server_keeps_the_files_and_the_backup_folder_on_the_system_disk(
        self,
    ):
        storage = self.storage()
        self.assertEqual(
            [
                (d["id"], d["system"], d["files"], d["backups"], d["reasons"])
                for d in storage["disks"]
            ],
            [
                (
                    FakeSuite.SYSTEM_DISK["id"],
                    True,
                    True,
                    True,
                    {"files": None, "backups": None},
                )
            ],
        )
        self.assertEqual(
            (
                storage["files"],
                storage["backups"],
                storage["folder"],
                storage["same_disk"],
            ),
            (
                FakeSuite.SYSTEM_DISK["id"],
                {"folder": True},
                "/var/backups/aps-conecta",
                True,
            ),
        )

    def add(self, disk_id, **facts):
        self.suite.found_disks.append(disk(disk_id, **facts))

    def test_a_bigger_data_disk_takes_the_files_and_the_backup_waits_for_the_operator(
        self,
    ):
        self.add("data")
        storage = self.storage()
        self.assertEqual(
            [(d["id"], d["files"], d["backups"]) for d in storage["disks"]],
            [(FakeSuite.SYSTEM_DISK["id"], True, True), ("data", True, True)],
        )
        self.assertEqual(
            (storage["files"], storage["backups"], storage["same_disk"]),
            ("data", None, False),
        )

    def test_beside_a_smaller_data_disk_the_files_stay_on_the_system_disk_and_the_backup_waits_for_the_operator(
        self,
    ):
        self.add("data", size=32 * 10**9, free=31 * 10**9)
        storage = self.storage()
        self.assertEqual(
            (storage["files"], storage["backups"], storage["same_disk"]),
            (FakeSuite.SYSTEM_DISK["id"], None, False),
        )

    def test_a_disk_without_a_linux_filesystem_is_listed_with_its_reason_and_offered_for_nothing(
        self,
    ):
        self.add("blank", filesystem=None, free=None)
        self.add("windows", filesystem="ntfs")
        self.add("camera", filesystem="exfat")
        self.add("mac", filesystem="hfsplus")
        self.add("unread", free=None)
        storage = self.storage()
        self.assertEqual(
            {
                d["id"]: (d["files"], d["backups"], d["reasons"]["files"])
                for d in storage["disks"][1:]
            },
            {
                "blank": (False, False, "sin formato"),
                "windows": (False, False, "formato de Windows"),
                "camera": (False, False, "formato de Windows"),
                "mac": (False, False, "formato hfsplus, no compatible"),
                "unread": (False, False, "no se pudo leer su espacio libre"),
            },
        )
        self.assertTrue(
            all(
                d["reasons"]["files"] == d["reasons"]["backups"]
                for d in storage["disks"][1:]
            )
        )
        self.assertEqual(
            (storage["files"], storage["backups"], storage["same_disk"]),
            (FakeSuite.SYSTEM_DISK["id"], {"folder": True}, True),
        )

    def test_xfs_and_btrfs_disks_are_offered_as_ext4_ones_are(self):
        self.add("xfs", filesystem="xfs")
        self.add("btrfs", filesystem="btrfs", free=995 * 10**9)
        storage = self.storage()
        self.assertEqual(
            [(d["files"], d["backups"]) for d in storage["disks"][1:]],
            [(True, True), (True, True)],
        )
        self.assertEqual((storage["files"], storage["backups"]), ("btrfs", None))

    def test_a_usb_disk_is_offered_for_backups_only_however_big(self):
        self.add("usb", usb=True, size=4 * 10**12, free=4 * 10**12)
        storage = self.storage()
        self.assertEqual(
            [(d["files"], d["backups"], d["reasons"]) for d in storage["disks"][1:]],
            [(False, True, {"files": "disco USB: solo para copias", "backups": None})],
        )
        self.assertEqual(
            (storage["files"], storage["backups"], storage["same_disk"]),
            (FakeSuite.SYSTEM_DISK["id"], None, False),
        )

    def test_with_a_data_disk_and_a_small_usb_disk_the_files_take_the_data_disk_and_the_backup_waits(
        self,
    ):
        self.add("data")
        self.add("usb", usb=True, size=32 * 10**9, free=31 * 10**9)
        storage = self.storage()
        self.assertEqual(
            (storage["files"], storage["backups"], storage["same_disk"]),
            ("data", None, False),
        )

    def test_it_reads_the_disks_again_each_time_so_a_disk_plugged_in_meanwhile_shows(
        self,
    ):
        self.assertEqual(len(self.storage()["disks"]), 1)
        self.add("usb", usb=True)
        self.assertEqual(
            [d["id"] for d in self.storage()["disks"]],
            [FakeSuite.SYSTEM_DISK["id"], "usb"],
        )

    FLOORS: ClassVar[dict] = {
        role: room * 10**9  # in bytes, as the disks' free space
        for role, room in bootstrap_floors(
            program="MIN_PROGRAM_GB", files="MIN_FILES_GB", backup="MIN_BACKUP_GB"
        ).items()
    }
    ROOM = "sin espacio suficiente"

    def roles(self):
        """Why each disk beside the system disk may not hold (the files, the backup), None where it may."""
        return {
            d["id"]: (d["reasons"]["files"], d["reasons"]["backups"])
            for d in self.storage()["disks"][1:]
        }

    def system(self, free):
        """The system disk with that much free space: why it may not hold (the files, the backup), None where it may."""
        self.suite.found_disks[0]["free"] = free
        found = self.storage()["disks"][0]
        return found["reasons"]["files"], found["reasons"]["backups"]

    def test_a_disk_without_room_for_the_install_s_own_files_holds_nothing_and_is_refused(
        self,
    ):
        self.add("full", free=self.FLOORS["files"] - 1)
        self.add("files", free=self.FLOORS["files"])
        self.assertEqual(
            self.roles(), {"full": (self.ROOM, self.ROOM), "files": (None, self.ROOM)}
        )
        status, body = self.choose("full")
        self.assertEqual(status, 400)
        self.assertIn(self.ROOM, body["error"])
        self.assertEqual(self.choose("files")[0], 200)

    def test_a_disk_holds_the_backup_once_it_has_room_for_a_first_one(self):
        self.add("short", free=self.FLOORS["backup"] - 1)
        self.add("room", free=self.FLOORS["backup"])
        self.assertEqual(
            self.roles(), {"short": (None, self.ROOM), "room": (None, None)}
        )

    def test_beside_a_disk_for_the_backup_the_system_disk_holds_the_files_with_room_for_the_program_and_them(
        self,
    ):
        self.add("backups", usb=True, free=self.FLOORS["backup"])
        need = self.FLOORS["program"] + self.FLOORS["files"]
        self.assertEqual(self.system(need)[0], None)
        self.assertEqual(self.choose(FakeSuite.SYSTEM_DISK["id"])[0], 200)
        self.assertEqual(self.system(need - 1), (self.ROOM, self.ROOM))
        status, body = self.choose(FakeSuite.SYSTEM_DISK["id"])
        self.assertEqual(status, 400)
        self.assertIn(self.ROOM, body["error"])

    def test_beside_the_files_disk_the_system_disk_holds_the_backup_with_room_for_the_program_and_it(
        self,
    ):
        self.add("data")
        need = self.FLOORS["program"] + self.FLOORS["backup"]
        self.assertEqual(self.storage()["files"], "data")
        self.assertEqual(self.system(need)[1], None)
        self.assertEqual(self.system(need - 1)[1], self.ROOM)

    def test_holding_the_files_the_system_disk_holds_the_backup_only_with_room_for_the_files_too(
        self,
    ):
        self.add("backups", usb=True, free=self.FLOORS["backup"])
        need = self.FLOORS["program"] + self.FLOORS["files"] + self.FLOORS["backup"]
        self.assertEqual(self.system(need - 1), (None, self.ROOM))
        self.assertEqual(self.storage()["files"], FakeSuite.SYSTEM_DISK["id"])
        self.assertEqual(self.system(need), (None, None))

    def test_alone_the_system_disk_holds_both_with_room_for_the_program_the_files_and_the_backup(
        self,
    ):
        need = self.FLOORS["program"] + self.FLOORS["files"] + self.FLOORS["backup"]
        self.assertEqual(self.system(need), (None, None))
        self.assertEqual(
            (self.storage()["files"], self.storage()["backups"]),
            (FakeSuite.SYSTEM_DISK["id"], {"folder": True}),
        )
        self.assertEqual(self.system(need - 1)[0], self.ROOM)
        self.assertEqual(self.storage()["files"], None)

    def test_once_instalar_was_pressed_the_floors_no_longer_apply_for_the_suite_already_takes_its_room(
        self,
    ):
        self.claim()
        self.install()
        self.until("done")
        self.suite.found_disks[0]["free"] = self.FLOORS["backup"]
        storage = self.storage()
        self.assertEqual(
            (storage["files"], storage["backups"], storage["disks"][0]["files"]),
            (FakeSuite.SYSTEM_DISK["id"], {"folder": True}, True),
        )
        self.assertEqual(self.choose(FakeSuite.SYSTEM_DISK["id"])[0], 200)

    def test_with_no_disk_with_room_for_the_files_instalar_is_refused(self):
        self.suite.found_disks[0]["free"] = self.FLOORS["program"]
        self.claim()
        status, body = self.install()
        self.assertEqual(status, 409)
        self.assertIn("espacio", body["error"])
        self.assertEqual(self.suite.starts, 0)

    def test_the_progress_never_reads_the_disks(self):
        self.suite.disks = mock.Mock(
            side_effect=AssertionError("GET /api/state read the disks")
        )
        self.assertEqual(self.browser.get("/api/state")[0], 200)

    def test_the_operator_chooses_the_files_disk(self):
        self.add("data", size=32 * 10**9, free=31 * 10**9)
        status, body = self.choose("data")
        self.assertEqual((status, body["files"]), (200, "data"))
        self.assertEqual(self.storage()["files"], "data")

    def test_a_disk_that_may_not_hold_the_files_is_refused_with_its_reason(self):
        self.add("usb", usb=True)
        self.add("windows", filesystem="ntfs")
        for chosen, reason in (
            ("usb", "disco USB: solo para copias"),
            ("windows", "formato de Windows"),
            ("gone", "Ese disco ya no está en el servidor"),
        ):
            status, body = self.choose(chosen)
            self.assertEqual(status, 400, chosen)
            self.assertIn(reason, body["error"])
        self.assertEqual(self.storage()["files"], FakeSuite.SYSTEM_DISK["id"])

    def test_once_instalar_was_pressed_the_files_disk_stays(self):
        self.add("data")
        self.claim()
        self.choose("data", {"folder": True})
        self.assertFalse(self.storage()["files_locked"])
        self.install()
        self.until("done")
        status, body = self.choose(FakeSuite.SYSTEM_DISK["id"])
        self.assertEqual(status, 409)
        self.assertIn("«Instalar»", body["error"])
        self.assertEqual(self.choose("data")[0], 200)
        self.assertEqual(
            (self.storage()["files"], self.storage()["files_locked"]), ("data", True)
        )

    def test_a_server_installed_before_almacenamiento_may_post_the_system_disk_it_shows(
        self,
    ):
        self.add("data")
        self.claim()
        self.choose(backups={"folder": True})
        self.install()
        self.until("done")
        with provisionador.State(self.state).change() as held:
            held.pop("storage")
        self.assertEqual(self.storage()["files"], FakeSuite.SYSTEM_DISK["id"])
        status, body = self.choose(FakeSuite.SYSTEM_DISK["id"])
        self.assertEqual(
            (status, body.get("files")), (200, FakeSuite.SYSTEM_DISK["id"]), body
        )
        self.assertEqual(self.choose("data")[0], 409)

    def test_the_first_instalar_keeps_the_files_disk_revisar_showed(self):
        self.add("data")
        self.claim()
        self.choose(backups={"folder": True})
        self.install()
        self.until("done")
        self.assertEqual(self.storage()["files"], "data")
        self.assertEqual(
            self.suite.files_in, "/mnt/aps-conecta/data/aps-conecta/archivos"
        )


class BackupDestination(InstallTest):
    """«Almacenamiento»'s backup part: the operator chooses where AIO's nightly backup goes, the backup folder on this
    server or another disk, USB included, until «Listo»; the install mounts that disk for good, tests the destination
    by writing a file there and hands it to AIO. One drive is one disk: a backup on the files disk's drive is warned
    about, and a partition of the system drive is no other disk."""

    FOLDER, COPIES = {"folder": True}, "/mnt/aps-conecta/usb/aps-conecta/copias"
    ROOM = "sin espacio suficiente"
    STEP = "Copias de seguridad"

    def storage(self):
        return self.browser.get("/api/storage")[1]

    def test_the_operator_chooses_the_backup_folder_or_a_disk_usb_included(self):
        self.suite.found_disks.append(disk("usb", usb=True))
        self.assertEqual(self.storage()["backups"], None)
        status, body = self.choose(backups=self.FOLDER)
        self.assertEqual((status, body["backups"]), (200, self.FOLDER), body)
        status, body = self.choose(backups={"disk": "usb"})
        self.assertEqual((status, body["backups"]), (200, {"disk": "usb"}), body)
        self.assertEqual(self.storage()["backups"], {"disk": "usb"})

    def test_a_destination_that_may_not_hold_the_backup_is_refused_with_its_reason(
        self,
    ):
        self.suite.found_disks += [
            disk("windows", filesystem="ntfs"),
            disk("short", free=10**9),
        ]
        for backups, reason in (
            ({"disk": "windows"}, "formato de Windows"),
            ({"disk": "short"}, self.ROOM),
            ({"disk": "gone"}, "Ese disco ya no está en el servidor"),
            ({"elsewhere": True}, "copia de seguridad"),
        ):
            status, body = self.choose(backups=backups)
            self.assertEqual(status, 400, backups)
            self.assertIn(reason, body["error"])
        self.suite.found_disks[0]["free"] = 10**9
        status, body = self.choose(backups=self.FOLDER)
        self.assertEqual(status, 400)
        self.assertIn(self.ROOM, body["error"])

    def test_a_small_usb_disk_keeps_its_own_reason_for_each_part(self):
        self.suite.found_disks.append(disk("usb", usb=True, free=10**9))
        self.assertEqual(
            self.storage()["disks"][1]["reasons"],
            {"files": "disco USB: solo para copias", "backups": self.ROOM},
        )

    def test_a_partition_of_the_system_drive_is_no_other_disk_so_the_backup_folder_is_chosen_already(
        self,
    ):
        self.suite.found_disks.append(disk("srv", drive=FakeSuite.SYSTEM_DISK["drive"]))
        self.assertEqual(self.storage()["backups"], self.FOLDER)

    def test_a_backup_on_the_files_disk_s_drive_is_warned_about_and_one_on_another_drive_is_not(
        self,
    ):
        self.suite.found_disks += [
            disk("data"),
            disk("data2", drive="/dev/data"),
            disk("usb", usb=True),
        ]
        self.choose("data", {"disk": "data2"})
        self.assertTrue(self.storage()["same_disk"])
        self.choose(backups={"disk": "usb"})
        self.assertFalse(self.storage()["same_disk"])
        self.choose(backups=self.FOLDER)
        self.assertFalse(self.storage()["same_disk"])

    def test_a_server_installed_before_almacenamiento_shows_the_backup_folder_it_backs_up_to(
        self,
    ):
        self.claim()
        self.install()
        self.until("done")
        with provisionador.State(self.state).change() as held:
            held.pop("storage")
        self.suite.found_disks.append(disk("usb", usb=True))
        self.assertEqual(self.storage()["backups"], self.FOLDER)

    def test_with_somewhere_to_choose_the_first_instalar_waits_for_the_operator_s_choice(
        self,
    ):
        self.suite.found_disks.append(disk("usb", usb=True))
        self.claim()
        status, body = self.install()
        self.assertEqual(status, 409)
        self.assertIn("«Almacenamiento»", body["error"])
        self.choose(backups={"disk": "usb"})
        self.assertEqual(self.install()[0], 202)
        self.until("done")

    def test_with_nowhere_with_room_for_a_backup_the_first_instalar_is_refused(self):
        floors = bootstrap_floors(program="MIN_PROGRAM_GB", files="MIN_FILES_GB")
        self.suite.found_disks[0]["free"] = (
            floors["program"] + floors["files"]
        ) * 10**9
        self.suite.found_disks.append(
            disk("data", free=3 * 10**9)
        )  # room for the files, not for a backup
        self.claim()
        status, body = self.install()
        self.assertEqual(status, 409)
        self.assertIn("copia de seguridad", body["error"])
        self.assertEqual(self.suite.starts, 0)

    def test_the_install_mounts_the_backup_disk_tests_the_destination_and_hands_it_to_aio(
        self,
    ):
        self.suite.found_disks.append(disk("usb", usb=True))
        self.claim()
        self.choose(backups={"disk": "usb"})
        self.install()
        install = self.until("done")
        self.assertEqual(self.suite.mounts, [("usb", "/mnt/aps-conecta/usb")])
        self.assertEqual(
            (self.suite.tested, self.suite.backup),
            ([self.COPIES], (self.COPIES, "06:00")),
        )
        self.assertIn(
            f"Copia de seguridad: se pudo escribir en {self.COPIES}.",
            self.texts(install),
        )

    def test_no_nightly_backup_runs_before_the_suite_is_installed(self):
        """AIO's nightly backup stops the suite: at 06:00 UTC during an install, one would cut Nextcloud's first install
        short for good, or stop Nextcloud under the steps that run then. AIO holds the destination as its containers
        start, and the backup's time only once the end-of-install check is clean, as «Listo» comes."""
        held = []  # the time AIO's nightly backup held as each of Nextcloud's commands ran
        occ = self.suite.occ
        self.suite.occ = lambda *args, **kwargs: (
            held.append(self.suite.backup_settings()[1]) or occ(*args, **kwargs)
        )
        self.suite.release.clear()
        self.claim()
        self.install()
        self.until_pressed()
        self.assertEqual(
            self.suite.backup_settings(), ("/var/backups/aps-conecta", None)
        )
        self.suite.release.set()
        self.until("done")
        self.assertEqual(
            (set(held), self.suite.backup),
            ({None}, ("/var/backups/aps-conecta", "06:00")),
        )

    def test_a_destination_that_cannot_be_written_turns_the_step_red_until_reintentar(
        self,
    ):
        self.suite.unwritable.add("/var/backups/aps-conecta")
        self.claim()
        self.install()
        status, reason = self.steps(self.until("failed"))[self.STEP]
        self.assertEqual(status, "failed")
        self.assertIn("/var/backups/aps-conecta", reason)
        self.assertEqual(self.suite.starts, 0)
        self.suite.unwritable.clear()
        self.install()
        self.until("done")
        self.assertEqual(self.suite.backup, ("/var/backups/aps-conecta", "06:00"))

    def test_until_listo_a_new_destination_runs_the_storage_and_backup_steps_again(
        self,
    ):
        self.suite.found_disks.append(disk("usb", usb=True))
        self.suite.unwritable.add("/var/backups/aps-conecta")
        self.claim()
        self.choose(backups=self.FOLDER)
        self.install()
        self.until("failed")
        status, body = self.choose(backups={"disk": "usb"})
        self.assertEqual(status, 200, body)
        self.until("done")
        self.assertEqual(self.suite.backup, (self.COPIES, "06:00"))
        status, body = self.choose(backups=self.FOLDER)
        self.assertEqual(status, 409)
        self.assertIn("«Administración de la suite»", body["error"])

    def stopped_before_listo(self):
        """An install the Suite app's pending steps stopped red after «Copias de seguridad» went green: before «Listo»."""
        self.suite.down.add("steps")
        self.claim()
        self.choose(backups=self.FOLDER)
        self.install()
        self.until("failed")

    def test_after_instalar_a_new_destination_still_needs_room_for_a_backup(self):
        self.stopped_before_listo()
        self.suite.found_disks.append(disk("small", usb=True, free=10**9))
        status, body = self.choose(backups={"disk": "small"})
        self.assertEqual(status, 400)
        self.assertIn(self.ROOM, body["error"])

    def test_a_new_destination_after_aio_backed_up_starts_its_repository_afresh_there(
        self,
    ):
        self.stopped_before_listo()
        self.suite.repository = "/var/backups/aps-conecta"  # AIO backed up once: its borg.config holds the old place
        self.suite.found_disks.append(disk("usb", usb=True))
        self.assertEqual(self.choose(backups={"disk": "usb"})[0], 200)
        self.until("failed")
        self.assertEqual(
            (self.suite.repository, self.suite.backup), (None, (self.COPIES, None))
        )  # no time before «Listo»

    def test_while_the_steps_run_the_destination_waits(self):
        self.suite.found_disks.append(disk("usb", usb=True))
        self.suite.release.clear()
        self.claim()
        self.choose(backups=self.FOLDER)
        self.install()
        self.until_step("Inicio de la suite", "running")
        status, body = self.choose(backups={"disk": "usb"})
        self.assertEqual(status, 409)
        self.assertIn("Espera", body["error"])

    def test_the_end_of_install_check_finds_aio_backing_up_elsewhere(self):
        self.claim()
        self.suite.answering = False
        self.install()
        self.until_checked("Dirección de la suite")
        self.suite.backup = ("/srv/otra", "06:00")
        self.suite.answering = True
        status, reason = self.steps(self.until("failed"))[self.STEP]
        self.assertEqual(status, "failed")
        self.assertIn("/var/backups/aps-conecta", reason)


class RemoteBackup(InstallTest):
    """«Almacenamiento»'s other computer: the nightly backup goes over SSH to a computer the operator names, its own or
    a Borg hosting service. The wizard makes AIO's key as AIO would and shows its public half, tests the computer at
    once with Borg alone and says what is wrong; the install tests it again before handing AIO the remote repository."""

    TARGET: ClassVar[dict] = {
        "host": "copias.example",
        "port": 22,
        "user": "aio",
        "folder": "/srv/copias/aio",
    }
    REPO = "ssh://aio@copias.example:22/srv/copias/aio"
    HOSTED: ClassVar[dict] = {
        "host": "xyz.repo.borgbase.com",
        "port": 22,
        "user": "xyz",
        "folder": "./repo",
    }

    def remote(self, target=None):
        return self.choose(backups={"ssh": target or self.TARGET})

    def test_a_computer_that_answers_is_chosen_and_aio_s_key_shows(self):
        status, body = self.remote()
        self.assertEqual((status, body["backups"]), (200, {"ssh": self.TARGET}), body)
        self.assertEqual(self.suite.tested, [self.REPO])
        self.assertTrue(self.suite.ssh_key_made)
        storage = self.browser.get("/api/storage")[1]
        self.assertEqual(
            (storage["backups"], storage["ssh_key"]),
            ({"ssh": self.TARGET}, FakeSuite.SSH_KEY),
        )

    def test_a_hosting_service_s_relative_folder_makes_its_repository(self):
        self.assertEqual(self.remote(self.HOSTED)[0], 200)
        self.assertEqual(
            self.suite.tested, ["ssh://xyz@xyz.repo.borgbase.com:22/./repo"]
        )

    def test_each_failure_of_the_test_is_its_own_spanish_answer_with_aio_s_public_key(
        self,
    ):
        for answer, text in (
            ("unreachable", "no responde"),
            ("key", "clave"),
            ("borg", "Borg"),
            ("folder", "carpeta"),
        ):
            self.suite.remote_answer = answer
            status, body = self.remote()
            self.assertEqual(status, 400, answer)
            self.assertIn(text, body["error"])
            self.assertEqual(body["key"], FakeSuite.SSH_KEY)
            self.assertNotIn("PRIVATE KEY", json.dumps(body))
        self.assertEqual(
            self.browser.get("/api/storage")[1]["backups"], {"folder": True}
        )  # a refusal stores nothing

    def test_fields_that_make_no_remote_repository_are_refused(self):
        for target in (
            {**self.TARGET, "host": ""},
            {**self.TARGET, "host": "a b"},
            {**self.TARGET, "port": 0},
            {**self.TARGET, "port": "22"},
            {**self.TARGET, "user": "a@b"},
            {**self.TARGET, "folder": ""},
            {**self.TARGET, "folder": "/srv/../etc"},
            {k: v for k, v in self.TARGET.items() if k != "user"},
        ):
            status, body = self.remote(target)
            self.assertEqual(status, 400, target)
            self.assertIn("otro computador", body["error"])
        self.assertEqual(self.suite.tested, [])

    def test_the_install_tests_the_computer_again_and_hands_aio_the_remote_repository(
        self,
    ):
        self.claim()
        self.remote()
        self.install()
        install = self.until("done")
        self.assertEqual(
            (self.suite.tested, self.suite.backup),
            ([self.REPO, self.REPO], (self.REPO, "06:00")),
        )
        self.assertIn(
            "Copia de seguridad: copias.example responde por SSH con Borg.",
            self.texts(install),
        )
        self.assertEqual(self.suite.mounts, [])

    def test_each_failure_of_the_test_turns_the_backup_step_red_until_reintentar(self):
        self.claim()
        self.remote()
        for answer, text in (
            ("unreachable", "no responde"),
            ("key", "clave"),
            ("borg", "Borg"),
            ("folder", "carpeta"),
        ):
            self.suite.remote_answer = answer
            self.install()
            status, reason = self.steps(self.until("failed"))["Copias de seguridad"]
            self.assertEqual(status, "failed", answer)
            self.assertIn(text, reason)
            self.assertNotIn("«Probar de nuevo»", reason)
        self.suite.remote_answer = None
        self.install()
        self.until("done")
        self.assertEqual(self.suite.backup, (self.REPO, "06:00"))

    def test_the_backup_step_makes_aio_s_key_when_aio_has_none(self):
        self.claim()
        self.remote()
        self.suite.ssh_key_made = False
        self.install()
        self.until("done")
        self.assertTrue(self.suite.ssh_key_made)

    def test_a_repository_the_computer_keeps_is_marked_for_aio_once_the_install_hands_it_over(
        self,
    ):
        self.suite.remote_kept = True  # an append-only hosting account keeps the test's repository: AIO's own first one
        self.claim()
        self.remote()
        self.assertEqual(
            self.suite.repository, None
        )  # the test itself writes nothing in AIO
        self.install()
        self.until("done")
        self.assertEqual(self.suite.repository, self.REPO)

    def test_a_kept_repository_left_for_the_backup_folder_leaves_aio_unmarked(self):
        self.suite.remote_kept = True
        self.claim()
        self.remote()
        self.choose(backups={"folder": True})
        self.install()
        self.until("done")
        self.assertEqual(self.suite.repository, None)

    def test_a_bare_folder_is_under_the_user_s_home(self):
        self.assertEqual(self.remote({**self.TARGET, "folder": "copias"})[0], 200)
        self.assertEqual(self.suite.tested, ["ssh://aio@copias.example:22/./copias"])


class FilesDisk(InstallTest):
    """The install step «Almacenamiento»: before AIO first creates Nextcloud's container, the chosen disk is mounted for
    good under /mnt/aps-conecta/<uuid>, unless it already is at boot, and AIO keeps the staff's files in its
    aps-conecta/archivos folder. Files on the system disk stay in AIO's own volume. Its check finds a disk no longer
    mounted for good and an AIO that keeps the files elsewhere."""

    FOLDER = "/mnt/aps-conecta/data/aps-conecta/archivos"
    STEP = "Almacenamiento"

    def chosen(self, files, *disks):
        """These disks beside the system disk, the centre claimed, that files disk chosen and the backup folder."""
        self.suite.found_disks += disks
        self.claim()
        self.assertEqual(self.choose(files, {"folder": True})[0], 200)

    def installed(self, files, *disks):
        """The install run with these disks beside the system disk and that files disk chosen."""
        self.chosen(files, *disks)
        self.install()
        return self.until("done")

    def test_the_chosen_disk_is_mounted_for_good_and_aio_keeps_the_files_there_from_its_first_start(
        self,
    ):
        install = self.installed("data", disk("data"))
        self.assertEqual(self.suite.mounts, [("data", "/mnt/aps-conecta/data")])
        self.assertEqual(
            (self.suite.files_in, self.suite.files_at_start), (self.FOLDER, self.FOLDER)
        )
        self.assertIn(
            "Disco Disco de datos (/dev/data) montado en /mnt/aps-conecta/data.",
            self.texts(install),
        )

    def test_a_disk_with_its_boot_entry_but_not_mounted_is_mounted_before_aio_keeps_the_files_there(
        self,
    ):
        self.installed("data", disk("data", at_boot=True))
        self.assertEqual(self.suite.mounts, [("data", "/mnt/aps-conecta/data")])
        self.assertEqual(self.suite.files_in, self.FOLDER)

    def test_a_disk_mounted_at_boot_keeps_its_mount_point(self):
        self.installed("srv", disk("srv", mounted="/srv", at_boot=True))
        self.assertEqual(self.suite.mounts, [])
        self.assertEqual(self.suite.files_in, "/srv/aps-conecta/archivos")

    def test_files_on_the_system_disk_stay_in_aios_own_volume(self):
        self.installed(FakeSuite.SYSTEM_DISK["id"], disk("data"))
        self.assertEqual(
            (self.suite.mounts, self.suite.files_in, self.suite.restarts), ([], None, 0)
        )

    def test_a_chosen_disk_gone_turns_the_step_red_until_it_is_back(self):
        self.chosen("data", disk("data"))
        self.suite.found_disks.pop()
        self.install()
        status, reason = self.steps(self.until("failed"))[self.STEP]
        self.assertEqual(status, "failed")
        self.assertIn("ya no está en el servidor", reason)
        self.assertEqual(self.suite.starts, 0)
        self.suite.found_disks.append(disk("data"))
        self.install()
        self.until("done")
        self.assertEqual(self.suite.files_in, self.FOLDER)

    def test_the_end_of_install_check_finds_the_disk_no_longer_mounted_for_good(self):
        self.chosen("data", disk("data"))
        self.suite.answering = False
        self.install()
        self.until_checked("Dirección de la suite")
        self.suite.found_disks[-1]["at_boot"] = False
        self.suite.answering = True
        status, reason = self.steps(self.until("failed"))[self.STEP]
        self.assertEqual(status, "failed")
        self.assertIn("/mnt/aps-conecta/data", reason)

    def test_a_disk_holding_the_files_and_the_backup_is_reported_once_when_no_longer_mounted_for_good(
        self,
    ):
        self.suite.found_disks.append(disk("data"))
        self.claim()
        self.choose("data", {"disk": "data"})
        self.suite.answering = False
        self.install()
        self.until_checked("Dirección de la suite")
        self.suite.found_disks[-1]["at_boot"] = False
        self.suite.answering = True
        status, reason = self.steps(self.until("failed"))[self.STEP]
        self.assertEqual(
            (status, reason.count("ya no queda montado")), ("failed", 1), reason
        )

    def test_the_end_of_install_check_finds_aio_keeping_the_files_elsewhere(self):
        self.chosen("data", disk("data"))
        self.suite.answering = False
        self.install()
        self.until_checked("Dirección de la suite")
        self.suite.files_in = None
        self.suite.answering = True
        status, reason = self.steps(self.until("failed"))[self.STEP]
        self.assertEqual(status, "failed")
        self.assertIn(self.FOLDER, reason)


class Instalar(InstallTest):
    """«Revisar» and «Instalar»: one summary, then the install's steps, each once the steps it needs are green; the
    progress shows them and, once AIO runs only our components, each container as AIO reports it. «Listo» needs every
    step green and a clean end-of-install check."""

    def test_revisar_summarises_the_centre_the_address_and_the_components(self):
        self.claim()
        state = self.browser.get("/api/state")[1]
        self.assertEqual(
            (state["centre"]["name"], state["address"]["name"], state["install"]),
            ("Centro de Salud Familiar Los Castaños", NAME, None),
        )
        self.assertEqual(
            state["components"],
            [
                "Talk",
                "Euro-Office",
                "Imaginary",
                "ClamAV (antivirus)",
                "Búsqueda de texto completo",
            ],
        )

    def test_there_is_no_install_before_the_address_is_claimed(self):
        self.browser.request("POST", "/api/centre", {"code": "999001"})
        status, body = self.install()
        self.assertEqual(status, 409)
        self.assertIn("«Dirección»", body["error"])
        self.assertEqual(
            (self.suite.switched, self.suite.backup, self.suite.starts), (None, None, 0)
        )

    def test_instalar_runs_every_step_and_listo_follows_a_clean_end_of_install_check(
        self,
    ):
        self.claim("999002")
        status, body = self.install()
        self.assertEqual((status, body["install"]["status"]), (202, "installing"))
        install = self.until("done")
        self.assertLessEqual(NEEDS_NEXTCLOUD | AIO_SIDE, set(self.steps(install)))
        self.assertEqual(
            self.named(install, "green"),
            set(self.steps(install)),
            "every step the API lists is green",
        )
        self.assertEqual(self.suite.switched, COMPONENTS)
        self.assertEqual(self.suite.backup, ("/var/backups/aps-conecta", "06:00"))
        self.assertIs(
            self.suite.automatic_updates, True
        )  # AIO updates the suite each night, and the suite app then the store's apps
        self.assertEqual(self.suite.starts, 1)
        state = self.browser.get("/api/state")[1]
        handed = dict(self.suite.apps["aps_suite"])
        groups = ("some", "farmacia", "dental", "oirs", "estadistica-rem")
        self.assertEqual(
            json.loads(handed.pop("teams")),
            [
                {**team, "group": f"team-{group}"}
                for team, group in zip(state["teams"], groups, strict=True)
            ],
        )
        self.assertEqual(
            json.loads(handed.pop("apps")),
            {
                app["id"]: app["name"]
                for app in apps.MANIFEST
                if not app.get("optional")
            },
        )
        self.assertEqual(
            json.loads(handed.pop("theming")),
            {
                "name": "APS Conecta Gestión",
                "productName": "APS Conecta Gestión",
                "url": "https://apsconecta.cl",
                "slogan": MOTTO,
            },
        )
        self.assertEqual(
            handed,
            {
                "timezone": "America/Punta_Arenas",
                "centre_code": "999002",
                "centre_type": "CECOSF",
                "centre_comuna_cut": "12101",
                "centre_short_name": "CECOSF Estrecho",
                "address": state["address"]["name"],
                "menu_color": TOKENS["--aps-violet-dark"],
            },
        )
        commands = self.suite.commands
        self.assertLess(
            commands.index(
                (
                    "config:app:set",
                    "aps_suite",
                    "timezone",
                    "--value=America/Punta_Arenas",
                )
            ),
            commands.index(("aps_suite:steps",)),
        )

    def test_progress_shows_each_container_as_aio_reports_it(self):
        """A component's container goes by its «Revisar» name; every other one keeps AIO's."""
        self.claim()
        self.suite.release.clear()
        self.suite.states = {
            "nextcloud-aio-database": ("PostgreSQL", "running"),
            "nextcloud-aio-nextcloud": ("Servidor de aplicaciones", "starting"),
            "nextcloud-aio-fulltextsearch": ("Fulltextsearch", "stopped"),
        }
        self.install()
        install = self.until_step("Inicio de la suite", "running")
        names = ["PostgreSQL", "Servidor de aplicaciones", "Búsqueda de texto completo"]
        self.assertEqual(
            (install["status"], install["containers"]),
            (
                "installing",
                [
                    {"name": name, "state": state}
                    for name, state in zip(names, ("running", "starting", "stopped"))
                ],
            ),
        )
        self.suite.states["nextcloud-aio-fulltextsearch"] = (
            "Fulltextsearch",
            "starting",
        )
        self.assertEqual(
            self.progress()["containers"][2],
            {"name": "Búsqueda de texto completo", "state": "starting"},
        )
        self.suite.release.set()
        self.assertEqual(
            self.until("done")["containers"],
            [{"name": name, "state": "running"} for name in names],
        )

    def test_container_progress_shows_only_once_aio_runs_our_components(self):
        """Before the components step, AIO's own list still holds what it runs by default, such as Collabora."""
        self.claim()
        self.suite.states = {"nextcloud-aio-collabora": ("Collabora", "stopped")}
        self.suite.down = {"aio"}
        self.install()
        install = self.until("failed")
        self.assertEqual(self.steps(install)["Componentes"][0], "failed")
        self.assertNotIn("containers", install)
        self.suite.down = set()
        self.suite.states = {"nextcloud-aio-talk": ("Talk", "stopped")}
        self.install()
        self.assertEqual(
            self.until("done")["containers"], [{"name": "Talk", "state": "running"}]
        )

    def test_a_reading_of_the_containers_that_fails_says_why_and_the_progress_goes_on(
        self,
    ):
        self.claim()
        self.suite.release.clear()
        self.suite.states = {"nextcloud-aio-talk": ("Talk", "starting")}
        self.install()
        self.until_step("Inicio de la suite", "running")
        self.suite.down = {"aio"}
        install = self.progress()
        self.assertEqual((install["status"], install["containers"]), ("installing", []))
        self.assertIn("contenedor maestro", install["error"])
        self.suite.down = set()
        install = self.progress()
        self.assertEqual(
            (install["containers"], "error" in install),
            ([{"name": "Talk", "state": "starting"}], False),
        )

    def test_instalar_again_while_installing_or_once_listo_starts_nothing_more(self):
        self.claim()
        self.suite.release.clear()
        self.install()
        self.assertEqual(self.install()[1]["install"]["status"], "installing")
        self.suite.release.set()
        self.until("done")
        commands = len(self.suite.commands)
        self.assertEqual(self.install()[1]["install"]["status"], "done")
        self.assertEqual((self.suite.starts, len(self.suite.commands)), (1, commands))

    def test_a_poll_reads_whether_the_install_runs_together_with_its_steps(self):
        """The poll's status matches the steps it read, even if «Reintentar» starts a run meanwhile. The fake suite port
        cannot reach the moment between the install's last green step and «Listo», so snapshot() keeps the order that
        covers it: whether the install runs, then the state."""
        self.claim()
        self.suite.down = {"aio"}
        self.install()
        self.until("failed")
        self.suite.down = set()
        self.suite.release.clear()
        held, go, answer = threading.Event(), threading.Event(), {}

        def hardware():  # the poll's reading of the server, held until `go`; the install's own reading is not
            del self.suite.hardware
            held.set()
            go.wait(10)
            return self.suite.hardware()

        self.suite.hardware = hardware
        poll = threading.Thread(target=lambda: answer.update(self.progress()))
        poll.start()
        self.assertTrue(held.wait(10))
        self.install()
        go.set()
        poll.join(10)
        self.assertEqual(
            (answer["status"], self.steps(answer)["Componentes"][0]),
            ("failed", "failed"),
        )
        self.assertEqual(self.progress()["status"], "installing")


class StepRunner(InstallTest):
    """The step runner: a failed step never stops the steps that do not need it, its dependents wait, each red step
    says why, and «Reintentar» reruns only those."""

    def test_an_aio_outage_fails_the_steps_that_need_aio_and_their_dependents_wait_with_a_reason(
        self,
    ):
        self.claim()
        self.suite.down = {"aio"}
        self.install()
        steps = self.steps(self.until("failed"))
        for name in ("Componentes", "Copias de seguridad"):
            self.assertEqual(steps[name][0], "failed")
            self.assertIn("contenedor maestro", steps[name][1])
            self.assertIn("Reintentar", steps[name][1])
        self.assertEqual(
            steps["Inicio de la suite"],
            (
                "waiting",
                "Espera a que se complete: «Componentes», «Copias de seguridad».",
            ),
        )
        self.assertEqual(
            steps["Dirección de la suite"], ("green", None), "it needs no other step"
        )
        for name in NEEDS_NEXTCLOUD | {"Archivo de contraseñas"}:
            self.assertEqual(
                steps[name],
                ("waiting", "Espera a que se complete: «Inicio de la suite»."),
                name,
            )
        self.assertEqual((self.suite.starts, self.suite.commands), (0, []))
        self.suite.down = set()
        self.assertEqual(self.install()[0], 202)
        self.until("done")
        self.assertEqual((self.suite.switched, self.suite.starts), (COMPONENTS, 1))

    def test_reintentar_reruns_only_the_failed_and_waiting_steps(self):
        self.claim()
        self.suite.down = {"steps"}
        self.install()
        self.assertEqual(
            self.named(self.until("failed"), "waiting"),
            {
                "Cuentas de cargo",
                "Cuentas de servicio y de cargo",
                "Cuentas del personal",
                "Estadística para SOME",
                "IA",
                CALENDAR_STEP,
                WELCOME_STEP,
            },
            "the steps that need the groups wait for the suite app's steps",
        )
        starts = self.suite.starts
        self.suite.down = set()
        self.install()
        self.assertEqual(
            self.steps(self.until("done"))["Pasos de la suite"], ("green", None)
        )
        self.assertEqual(self.suite.starts, starts, "a green step does not run again")

    def test_the_suite_steps_that_fail_are_all_named_with_their_reasons(self):
        self.claim()
        self.suite.failed_steps = [
            "El paso «0003-menu» falló: Sin arreglo.",
            "El paso «0008-security» falló: RuntimeException.",
        ]
        self.install()
        install = self.until("failed")
        self.assertEqual({"Pasos de la suite"}, self.named(install, "failed"))
        self.assertEqual(
            "El paso «0003-menu» falló: Sin arreglo. "
            "El paso «0008-security» falló: RuntimeException. "
            "Nextcloud no pudo completar «occ aps_suite:steps». Presiona «Reintentar»; si vuelve a ocurrir, "
            "contacta a APS Conecta.",
            self.steps(install)["Pasos de la suite"][1],
        )
        self.suite.failed_steps = []
        self.install()
        self.assertEqual(
            ("green", None), self.steps(self.until("done"))["Pasos de la suite"]
        )

    def test_a_nextcloud_that_does_not_answer_fails_every_step_that_needs_it(self):
        self.claim()
        self.suite.down = {"nextcloud"}
        self.install()
        install = self.until("failed")
        self.assertLessEqual(NEEDS_NEXTCLOUD, self.named(install, "failed"))
        for name in NEEDS_NEXTCLOUD:
            self.assertIn(
                "contenedor de Nextcloud no responde", self.steps(install)[name][1]
            )
        self.assertLessEqual(AIO_SIDE, self.named(install, "green"))
        self.assertEqual(self.suite.system, {})

    def test_listo_waits_until_the_suite_answers_at_its_name_once_its_inside_address_is_published_again(
        self,
    ):
        self.claim()
        self.suite.answering = False
        self.install()
        self.assertEqual(
            self.until_checked("Dirección de la suite")["status"], "installing"
        )
        self.suite.answering = True
        self.until("done")
        self.assertEqual(self.suite.published, [provisionador.lan_ip()] * 2)


class UpgradeTest(InstallTest):
    """An installed server, closed at «Listo», and the one command's upgrade of it, run to «Listo» again."""

    def installed(self, files=None, backups=None, optional=(), teams=None):
        """A finished, closed install, as the server holds it once the wizard ended: the Provisionador is stopped. With
        `files`, the staff's files went to that disk, by its id, and the backup to `backups`, the backup folder unless
        given; `optional` are the optional apps ticked on «Revisar»; `teams` is the body saved on «Equipos». Returns
        the wizard's state as GET /api/state answered it at «Listo»."""
        self.claim()
        if teams:
            self.assertEqual(self.browser.request("POST", "/api/teams", teams)[0], 200)
        if files:
            self.assertEqual(self.choose(files, backups or {"folder": True})[0], 200)
        self.assertEqual(self.install(optional=list(optional))[0], 202)
        self.until("done")
        shown = self.browser.get("/api/state")[1]
        self.assertEqual(self.close()[0], 200)
        self.stop()
        return shown

    def upgrading(self, release=RELEASE):
        """The upgrade under way: the bootstrap restarts the Provisionador, which resumes the install by itself, and the
        operator opens it."""
        self.assertEqual(self.upgrade(release), 0)
        self.start()
        self.browser = self.operator()

    def upgraded(self):
        """The upgrade, run to «Listo» and closed: the bootstrap restarts the Provisionador, which resumes the install
        by itself, and the wizard closes again."""
        self.upgrading()
        self.assertEqual(self.until("done")["status"], "done")
        self.assertFalse(self.progress()["sheet_pending"])
        self.assertEqual(self.browser.request("POST", "/api/close", {})[0], 200)
        self.stop()


class Upgrade(UpgradeTest):
    """The one command's upgrade of an installed server: `provisionador.py upgrade` (install.sh runs it once the new
    release's bundle and mastercontainer are in place) stops the suite, so AIO's forms can be posted again, and sets
    every step but the people's to run again; the restarted Provisionador resumes the install by itself and «Listo»
    follows, as at the first install. The people stay with their Users page."""

    def test_an_app_limited_to_a_group_is_on_and_stays_limited(self):
        """A Default app, one that later steps work with, and «IA»'s two, as an administrator limits them in «Aplicaciones»."""
        self.suite.machine = {**self.suite.machine, "cpus": 8, "memory_gib": 32}
        self.assertEqual(self.browser.request("POST", "/api/ai", {"on": True})[0], 200)
        self.installed()
        limited = dict.fromkeys(
            ("calendar", "groupfolders", local_ai.APP, local_ai.IA), '["cat-clinicos"]'
        )
        for app, groups in limited.items():
            self.suite.apps[app]["enabled"] = groups
        self.upgraded()
        self.assertEqual(
            {app: self.suite.apps[app]["enabled"] for app in limited}, limited
        )

    # The apps Nextcloud's own start turns off with their component, by AIO's switch.
    COMPONENT_APPS: ClassVar[dict] = {
        "eurooffice": ["eurooffice"],
        "fulltextsearch": [
            "fulltextsearch",
            "fulltextsearch_elasticsearch",
            "files_fulltextsearch",
        ],
    }

    def turn_off(self, *switches):
        """An administrator turned these components off in «Administración de la suite», and the night came."""
        self.suite.switched = self.suite.switched - set(switches)
        for switch in switches:
            for app in self.COMPONENT_APPS.get(switch, ()):
                self.suite.apps[app]["enabled"] = "no"

    def test_an_upgrade_keeps_off_what_an_administrator_turned_off(self):
        self.installed()
        self.turn_off("talk", "eurooffice", "clamav", "fulltextsearch")
        self.upgraded()
        self.assertEqual({"imaginary"}, self.suite.switched)
        handed = json.loads(self.suite.apps["aps_suite"]["apps"])
        for app in itertools.chain(*self.COMPONENT_APPS.values()):
            self.assertEqual("no", self.suite.apps[app]["enabled"])
            self.assertNotIn(app, handed)

    def test_an_upgrade_records_talk_calls_by_the_servers_hardware_also_while_talk_is_off(
        self,
    ):
        self.installed()
        self.turn_off("talk")
        self.suite.machine = {**self.suite.machine, "cpus": 8, "memory_gib": 32}
        self.upgraded()
        self.assertEqual(
            COMPONENTS - {"talk"} | {"talk-recording"}, self.suite.switched
        )

    def test_an_upgrade_names_an_app_that_is_off_with_its_component_on(self):
        self.installed()
        self.turn_off("eurooffice")
        self.suite.apps["fulltextsearch"]["enabled"] = "no"
        self.upgrading()
        self.assertEqual("failed", self.until("failed")["status"])
        self.assertIn(suite_steps.OFF, json.dumps(self.progress(), ensure_ascii=False))

    def test_an_upgrade_keeps_the_group_admins_administrators_added_and_restores_the_declared_ones(
        self,
    ):
        self.installed()
        admins = self.suite.sub_admins  # in «Cuentas», after «Listo», an administrator
        admins["ana"] = {"cat-clinicos"}  # made a person a group admin,
        admins["jefe.some"].add(
            "cat-administrativos"
        )  # gave a cargo account another group
        del admins["subdirector"]  # and took «Todo el personal» from the subdirector
        self.upgraded()
        self.assertEqual(
            self.suite.sub_admins,
            {
                **POSITION_ADMINS,
                "ana": {"cat-clinicos"},
                "jefe.some": {"team-some", "cat-administrativos"},
            },
        )

    def test_an_upgrade_takes_a_cargo_account_out_of_the_cargo_it_lost_and_keeps_its_other_groups(
        self,
    ):
        self.installed()
        groups = self.suite.groups
        groups["role-quimico-farmaceutico"]["members"].add(
            "jefe.farmacia"
        )  # v1.2.0 put the Farmacia jefatura in the pharmacists' cargo
        groups["comite-calidad"] = {
            "name": "Comité de Calidad",
            "members": {"jefe.farmacia"},
        }  # an administrator's group
        self.upgraded()
        self.assertEqual(
            {
                gid
                for gid, group in groups.items()
                if "jefe.farmacia" in group["members"]
            },
            {
                "role-jefe-farmacia",
                "cat-jefaturas",
                "all-staff",
                "team-farmacia",
                "cargo-accounts",
                "comite-calidad",
            },
        )

    def grants(self):
        """Each group folder's grants, by its mount point."""
        return {
            folder["mount"]: folder["groups"]
            for folder in self.suite.group_folders.values()
        }

    def test_an_upgrade_never_keeps_the_grants_of_intravoxs_own_groups_whoever_gave_them(
        self,
    ):
        self.installed()
        intranet = self.grants()[
            "Intranet"
        ]  # after «Listo», IntraVox's own groups, which the suite never uses,
        intranet.update(
            dict.fromkeys(welcome.INTRAVOX_GROUPS, MANAGE)
        )  # got the Intranet,
        intranet["cat-clinicos"] = (
            MANAGE  # and an administrator gave a category the Intranet
        )
        self.upgraded()
        self.assertEqual(
            self.grants()["Intranet"], {**INTRANET, "cat-clinicos": MANAGE}
        )

    def test_an_upgrade_opens_the_pages_people_added_and_keeps_an_administrators_permissions(
        self,
    ):
        self.installed()
        [intranet] = [f for f in self.suite.group_folders.values() if f["mount"] == "Intranet"]  # fmt: skip
        intranet["pages"] |= {"lavado-de-manos", "sumario", "_resources", "images"}
        rules = intranet["rules"]
        rules["es/sumario"] = {"all-staff": (1, 0)}  # a page closed to the staff
        rules["es/Ayuda"]["cat-clinicos"] = READS  # another group's permission
        expected = {
            **copy.deepcopy(rules),
            "es/lavado-de-manos": {"all-staff": CHANGES},
        }
        self.upgraded()
        self.assertEqual(rules, expected)

    def test_the_first_upgrade_of_a_server_whose_release_kept_no_record_ends_with_exactly_the_declared_set(
        self,
    ):
        self.installed()
        (
            self.state / steps.RECORD
        ).unlink()  # the release that installed the server kept no record of what it set
        self.grants()["Intranet"]["cat-jefaturas"] = (
            MANAGE  # as an earlier release declared it
        )
        self.suite.sub_admins["ana"] = {"all-staff"}
        self.upgraded()
        self.assertEqual(self.grants()["Intranet"], INTRANET)
        self.assertEqual(self.suite.sub_admins, POSITION_ADMINS)
        self.grants()["Intranet"]["role-jefe-some"] = (
            1  # an administrator's grant after that «Listo»,
        )
        self.upgraded()  # which the next upgrade keeps
        self.assertEqual(self.grants()["Intranet"], {**INTRANET, "role-jefe-some": 1})

    def test_an_upgrade_withdraws_what_the_record_lists_and_the_release_no_longer_declares(
        self,
    ):
        self.installed()
        path = self.state / steps.RECORD
        record = json.loads(
            path.read_text(encoding="utf-8")
        )  # as an earlier release kept it, which also
        record[welcome.KIND]["Intranet"].append(
            "cat-jefaturas"
        )  # gave the Jefaturas the Intranet
        record[cargo_accounts.KIND]["jefe.some"].append(
            "all-staff"
        )  # and made jefe.some admin of «Todo el personal»
        path.write_text(json.dumps(record), encoding="utf-8")
        self.grants()["Intranet"].update(
            {"cat-jefaturas": MANAGE, "role-jefe-some": 1}
        )  # and, after
        self.suite.sub_admins["jefe.some"] |= {
            "all-staff",
            "cat-administrativos",
        }  # «Listo», administrators the latter
        self.upgraded()
        self.assertEqual(self.grants()["Intranet"], {**INTRANET, "role-jefe-some": 1})
        self.assertEqual(
            self.suite.sub_admins["jefe.some"],
            {"team-some", "cat-administrativos"},
        )

    def test_an_upgrade_leaves_out_the_steps_the_release_no_longer_has(self):
        self.installed()
        with provisionador.State(self.state).change() as s:
            s["install"]["steps"]["jobs"] = {"status": "green"}
            s["install"]["steps"]["locale"] = {"status": "failed", "reason": "…"}
        self.upgraded()
        held = provisionador.State(self.state).read()["install"]["steps"]
        self.assertEqual(held.keys() & {"jobs", "locale"}, set())

    def test_an_upgrade_an_earlier_release_began_runs_the_steps_this_release_adds(self):
        self.installed()
        with provisionador.State(self.state).change() as s:
            del s["closed"]
            s["install"].update(listo=False, upgrade="v0.0.1")
            del s["install"]["steps"]["suite_steps"]
            s["install"]["steps"]["jobs"] = {"status": "pending"}
            s["install"]["steps"]["welcome"] = {"status": "pending"}
        self.suite.commands.clear()
        self.upgraded()
        self.assertIn(("aps_suite:steps",), self.suite.commands)

    def test_a_wizard_left_open_is_not_at_listo_until_the_steps_this_release_adds_are_green(
        self,
    ):
        self.installed()
        with provisionador.State(self.state).change() as s:
            del s["closed"]
            del s["install"]["steps"]["suite_steps"]
        self.suite.down = {"steps"}
        self.assertEqual(self.upgrade(), 0)
        self.start()
        self.browser = self.operator()
        self.until("failed")
        self.assertEqual(self.close()[0], 409)
        self.suite.down = set()
        self.assertEqual(self.install()[0], 202)
        self.until("done")
        self.assertEqual(self.close()[0], 200)

    def test_an_upgrade_alone_tells_the_suite_app_of_the_built_index_and_the_startup_apps_to_remove(
        self,
    ):
        self.installed()
        self.assertNotIn("search_index", self.suite.apps["aps_suite"])
        self.assertNotIn("startup_apps", self.suite.apps["aps_suite"])
        self.upgraded()
        self.assertEqual(self.suite.apps["aps_suite"]["search_index"], "built")
        self.assertEqual(self.suite.apps["aps_suite"]["startup_apps"], "remove")

    def test_an_upgrade_runs_the_site_command_again_with_the_facts_of_that_moment(
        self,
    ):
        self.installed(teams={"sectors": ["Norte"]})
        # After «Listo» an administrator turned on an app of the store.
        self.suite.apps["forms"] = {"enabled": "yes"}
        self.upgraded()
        first, again = self.suite.sites
        self.assertEqual(again, {**first, "apps": sorted([*first["apps"], "forms"])})

    def test_an_install_still_under_way_is_left_to_resume_not_reconciled(self):
        self.claim()
        self.suite.release.clear()  # the install never reaches «Listo»
        self.install()
        self.until_step(start.NAME, "running")
        self.suite.release.set()
        self.assertEqual(self.upgrade(), 0)
        self.assertEqual(
            self.suite.stops, 0
        )  # nothing stops: the Provisionador carries the install on
        install = provisionador.State(self.state).read()["install"]
        self.assertNotIn("upgrade", install)  # and no reconcile was marked

    def test_a_first_install_that_failed_keeps_the_suite_up_for_reintentar(self):
        self.suite.down = {"steps"}
        self.claim()
        self.install()
        self.until("failed")
        self.stop()
        self.suite.down = set()
        self.upgrading()
        self.assertEqual(self.install()[0], 202)
        self.until("done")
        self.assertEqual((self.suite.stops, self.suite.starts), (0, 1))

    def test_a_wizard_not_closed_gets_the_container_the_release_adds_to_its_running_suite(
        self,
    ):
        """AIO creates it only at a start, and a start needs the suite stopped: the address container is the first."""
        added = "nextcloud-aio-address"
        for down, ended in ((set(), "done"), ({"steps"}, "failed")):
            with self.subTest(ended=ended):
                self.setUp()
                self.suite.states = {"nextcloud-aio-apache": ("Apache", "stopped")}
                self.suite.down = set(down)
                self.claim()
                self.install()
                self.until(ended)
                self.stop()
                self.suite.down = set()
                self.suite.states[added] = ("Dirección de la suite", "stopped")
                self.upgrading()
                self.until("done")
                self.assertEqual(self.suite.states[added][1], "running")
                self.assertEqual((self.suite.stops, self.suite.starts), (1, 2))

    def test_reintentar_starts_the_container_aio_opened_the_suite_without(self):
        self.suite.states = {"nextcloud-aio-apache": ("Apache", "stopped")}
        self.suite.down = {"steps"}
        self.claim()
        self.install()
        self.until("failed")
        self.suite.down = set()
        self.suite.states["nextcloud-aio-address"] = ("Dirección", "stopped")
        with provisionador.State(self.state).change() as s:
            s["install"]["steps"]["start"] = {"status": "failed"}
        self.assertEqual(self.install()[0], 202)
        self.until("done")
        self.assertEqual((self.suite.stops, self.suite.starts), (1, 2))

    def test_reintentar_finishes_an_upgrade_that_failed_once_the_suite_started(self):
        self.installed()
        self.suite.down = {"steps"}
        self.upgrading()
        self.until("failed")
        self.suite.down = set()
        self.assertEqual(self.install()[0], 202)
        self.until("done")
        self.assertEqual((self.suite.stops, self.suite.starts), (1, 2))

    def after_a_failed_upgrade(self, down, release):
        """The one command brings `release` once an upgrade to RELEASE ended red, `down` being out meanwhile: every step
        but the people's runs again by itself, the suite's start among them, to «Listo»."""
        self.suite.states = {"nextcloud-aio-apache": ("Apache", "stopped")}
        self.installed()
        before = len(self.suite.commands)
        self.assertEqual(self.upgrade(), 0)
        self.suite.down = {down}
        self.start()
        self.browser = self.operator()
        failed = self.until("failed")
        self.stop()
        self.suite.down = set()
        starts = self.suite.starts
        self.upgrading(release)
        install = self.until("done")
        self.assertEqual((self.suite.stops, self.suite.starts), (2, starts + 1))
        self.assertEqual(
            install["containers"], [{"name": "Apache", "state": "running"}]
        )
        self.assertIn(f"Comienza la actualización a {release}.", self.texts(install))
        self.assertEqual(
            self.texts(install).count(f"Paso «{people.NAME}»: en curso."), 1
        )
        self.assertEqual(
            {c[0] for c in self.suite.commands[before:] if c[0].startswith("user:")}
            - {"user:list"},  # a read
            set(),
        )
        self.assertEqual(self.close()[0], 200)
        return self.steps(failed)

    def test_a_newer_release_after_an_upgrade_that_failed_once_the_suite_started_starts_it_again(
        self,
    ):
        failed = self.after_a_failed_upgrade("steps", "v0.0.0-ci.2")
        self.assertEqual(failed[start.NAME], ("green", None))

    def test_the_same_release_after_an_upgrade_that_failed_once_the_suite_started_starts_it_again(
        self,
    ):
        failed = self.after_a_failed_upgrade("steps", RELEASE)
        self.assertEqual(failed[start.NAME], ("green", None))

    def test_the_same_release_after_an_upgrade_that_failed_at_the_suites_stop_reaches_listo(
        self,
    ):
        self.installed()
        self.suite.down = {"aio"}
        with self.assertRaises(provisionador.Unreachable):
            self.upgrade()
        self.suite.down = set()
        self.upgraded()
        self.assertEqual((self.suite.stops, self.suite.starts), (1, 2))

    def test_an_upgrade_leaves_paused_updates_paused(self):
        self.installed()
        self.suite.automatic_updates = False
        self.upgraded()
        self.assertIs(self.suite.automatic_updates, False)

    def test_a_newer_release_after_an_upgrade_that_failed_before_the_suite_started_runs_by_itself(
        self,
    ):
        failed = self.after_a_failed_upgrade("aio", "v0.0.0-ci.2")
        self.assertEqual(failed[start.NAME][0], "waiting")

    def test_the_upgrade_stops_the_suite_and_sets_every_step_but_the_people_to_run_again(
        self,
    ):
        self.installed()
        before = len(self.suite.commands)
        self.assertEqual(self.upgrade(), 0)
        self.assertEqual(self.suite.stops, 1)
        state = provisionador.State(self.state).read()
        owned = {
            name
            for name, module in runner.STEPS.items()
            if getattr(module, "OWNED", False)
        }
        self.assertEqual(owned, {"people"})
        self.assertEqual(
            {name: step["status"] for name, step in state["install"]["steps"].items()},
            {name: "green" if name in owned else "pending" for name in runner.STEPS},
        )
        self.assertEqual(
            (state["install"].get("listo"), state.get("closed")), (False, None)
        )
        self.start()  # the bootstrap restarts the Provisionador; it resumes the install by itself
        self.browser = self.operator()
        install = self.until("done")
        self.assertIn(f"Comienza la actualización a {RELEASE}.", self.texts(install))
        self.assertEqual(self.steps(install)[people.NAME], ("green", None))
        self.assertEqual(self.suite.starts, 2)
        self.assertIs(
            self.suite.automatic_updates, True
        )  # the release's backups step ran again
        self.assertFalse(
            [
                c
                for c in self.suite.commands[before:]
                if c[0].startswith("user:") and c[0] != "user:list"  # a read
            ],
            "the upgrade touched the people's accounts",
        )
        self.assertEqual(self.close()[0], 200)  # the wizard closes again

    def test_an_upgrade_keeps_the_people_with_their_users_page(self):
        self.installed()
        self.suite.users["ana"]["enabled"] = (
            False  # an administrator disabled a person after the install
        )
        self.assertEqual(self.upgrade(), 0)
        self.start()
        self.browser = self.operator()
        self.assertEqual(self.until("done")["status"], "done")
        self.assertFalse(
            self.suite.users["ana"]["enabled"],
            "the upgrade re-enabled a person the Users page disabled",
        )

    def test_an_upgrade_loads_the_same_people_from_a_spreadsheet_an_earlier_release_kept_as_its_text(
        self,
    ):
        before = self.installed()
        with provisionador.State(self.state).change() as s:
            s["spreadsheet"] = spreadsheet(
                "ana;Ana;Rojas;;;;sí"
            )  # the one claim() uploads, kept as its text
        self.assertEqual(self.upgrade(), 0)
        self.start()
        self.browser = self.operator()
        after = self.browser.get("/api/state")[1]
        self.assertEqual([person["user"] for person in before["people"]], ["ana"])
        self.assertEqual(
            (after["people"], after["errors"], after["retired"]),
            (before["people"], [], before["retired"]),
        )

    def saved_by_v1_2_0(self):
        """The saved state of a server v1.2.0 installed: «Equipos» saved no mark that its unidades are editable, as
        POST /api/teams marks every save from v1.3.0 on."""
        with provisionador.State(self.state).change() as s:
            s.pop("unidades_editable", None)

    def test_an_upgrade_from_v1_2_0_declares_the_standard_unidades_its_saved_teams_lack(
        self,
    ):
        """v1.2.0 saved only the sectors and programs on «Equipos»: its unidades were the fixed five."""
        self.installed(
            teams={"sectors": ["Norte"], "programs": ["Cardiovascular"], "unidades": []}
        )
        self.saved_by_v1_2_0()
        self.upgrading()
        self.until("done")
        declared = self.browser.get("/api/state")[1]["teams"]
        self.assertEqual(
            [team["name"] for team in declared[:2]],
            ["Sector Norte", "Programa Cardiovascular"],
        )
        self.assertEqual(declared[2:], STANDARD_UNITS)
        self.assertEqual(
            self.suite.sub_admins,
            {
                **POSITION_ADMINS,
                "jefe.norte": {"team-norte"},
            },
        )

    def test_an_upgrade_creates_the_jefatura_of_each_program_already_declared_and_no_other_account(
        self,
    ):
        self.installed(
            teams={"sectors": ["Norte"], "programs": ["Cardiovascular"], "unidades": []}
        )
        self.suite.users.pop("jefe.cardiovascular", None)
        self.suite.sub_admins.pop("jefe.cardiovascular", None)
        before = {user: dict(record) for user, record in self.suite.users.items()}
        self.upgrading()
        self.until("done")
        self.assertEqual(set(self.suite.users) - set(before), {"jefe.cardiovascular"})
        self.assertEqual({user: self.suite.users[user] for user in before}, before)
        self.assertNotIn("jefe.cardiovascular", self.suite.sub_admins)
        self.assertEqual(
            self.member_of("jefe.cardiovascular"),
            {
                "role-jefe-programa",
                "cat-jefaturas",
                "all-staff",
                "cargo-accounts",
            },
        )

    def test_an_upgrade_keeps_the_empty_unidades_the_operator_saved_on_a_release_with_editable_unidades(
        self,
    ):
        self.installed(teams={"sectors": ["Norte"], "programs": [], "unidades": []})
        self.upgrading()
        self.until("done")
        declared = self.browser.get("/api/state")[1]["teams"]
        self.assertEqual([team["name"] for team in declared], ["Sector Norte"])
        self.assertEqual(self.handed_folders(), ["Sectores/Sector Norte"])

    def test_a_second_upgrade_does_not_add_the_standard_unidades_again(self):
        self.installed(teams={"sectors": ["Norte"], "programs": [], "unidades": []})
        self.saved_by_v1_2_0()
        self.upgraded()
        self.upgraded()
        self.assertEqual(
            [team["name"] for team in provisionador.State(self.state).read()["teams"]],
            ["Sector Norte", *[unit["name"] for unit in STANDARD_UNITS]],
        )

    def test_an_upgrade_keeps_the_unidades_the_operator_declared(self):
        before = self.installed(
            teams={"sectors": [], "programs": [], "unidades": ["SOME", "Vacunatorio"]}
        )
        self.saved_by_v1_2_0()  # a list that holds a unidad is kept with or without the mark
        self.upgrading()
        self.until("done")
        self.assertEqual(self.browser.get("/api/state")[1]["teams"], before["teams"])
        self.assertEqual(
            self.handed_folders(), ["Unidades/SOME", "Unidades/Vacunatorio"]
        )

    def test_an_install_under_way_with_no_saved_teams_keeps_declaring_the_standard_unidades(
        self,
    ):
        self.browser.request("POST", "/api/centre", {"code": "999001"})
        self.assertEqual(self.upgrade(), 0)
        state = provisionador.State(self.state).read()
        self.assertNotIn("teams", state)
        self.assertNotIn("install", state)
        self.assertEqual(self.browser.get("/api/state")[1]["teams"], STANDARD_UNITS)

    def test_an_install_under_way_gains_the_standard_unidades_beside_the_teams_an_earlier_release_saved(
        self,
    ):
        self.browser.request(
            "POST",
            "/api/teams",
            {"sectors": ["Norte"], "programs": [], "unidades": []},
        )
        self.saved_by_v1_2_0()
        self.assertEqual(self.upgrade(), 0)
        self.assertNotIn("install", provisionador.State(self.state).read())
        self.assertEqual(
            [team["name"] for team in self.browser.get("/api/state")[1]["teams"]],
            ["Sector Norte", *[unit["name"] for unit in STANDARD_UNITS]],
        )

    def test_an_install_under_way_keeps_an_empty_spreadsheet_an_earlier_release_kept_as_no_spreadsheet(
        self,
    ):
        self.browser.request("POST", "/api/centre", {"code": "999001"})
        with provisionador.State(self.state).change() as s:
            s["spreadsheet"] = ""  # an empty upload, kept as its text
        self.assertEqual(self.upgrade(), 0)
        self.assertEqual(self.browser.get("/api/state")[1]["errors"], [])


class Apps(InstallTest):
    """The Suite manifest's apps: every default app and the optional apps ticked on «Revisar». An own or fork app is
    enabled from the code our Nextcloud image carries, with no download; a store app comes from the open app store. One
    app that fails is named in red while every other app installs, and «Reintentar» installs it."""

    def test_revisar_lists_the_default_apps_and_offers_the_optional_ones_off(self):
        self.claim()
        state = self.browser.get("/api/state")[1]
        self.assertEqual(
            state["apps"],
            [app["name"] for app in apps.MANIFEST if not app.get("optional")],
        )
        self.assertEqual(
            [(a["name"], a["chosen"]) for a in state["optional_apps"]],
            [
                ("Farmacia", False),
                ("Estadística", False),
                ("Tótem", False),
                ("Recursos Humanos", False),
            ],
        )
        self.assertTrue(all(a["summary"] for a in state["optional_apps"]))

    def test_instalar_enables_every_default_app_and_an_own_or_fork_app_is_never_downloaded(
        self,
    ):
        self.claim()
        self.install()
        self.until("done")
        self.assertLessEqual(DEFAULT_APPS, self.enabled())
        self.assertFalse(
            OPTIONAL_APPS & self.enabled(), "no optional app is installed unless ticked"
        )
        self.assertEqual((self.suite.api_calls, self.suite.unpacked), (0, []))
        self.assertFalse((self.state / "apps.lock.json").exists())

    def test_only_the_ticked_optional_apps_install_and_the_choice_stays(self):
        self.claim()
        self.assertEqual(self.install(optional=["farmacia"])[0], 202)
        self.until("done")
        self.assertIn("farmacia", self.enabled())
        self.assertFalse(
            {"estadistica", "totem", "recursos_humanos", "ia"} & self.enabled()
        )
        chosen = {
            a["id"]: a["chosen"]
            for a in self.browser.get("/api/state")[1]["optional_apps"]
        }
        self.assertEqual(
            chosen,
            {
                "farmacia": True,
                "estadistica": False,
                "totem": False,
                "recursos_humanos": False,
            },
        )

    def test_an_optional_app_the_manifest_does_not_offer_is_refused(self):
        self.claim()
        for optional in (["intravox"], ["desconocida"], "farmacia", [["farmacia"]]):
            status, body = self.install(optional=optional)
            self.assertEqual(status, 400, optional)
            self.assertIn("aplicaciones opcionales", body["error"])
        self.assertEqual((self.progress(), self.suite.starts), (None, 0))

    def test_an_app_the_image_lacks_or_a_store_app_that_does_not_install_names_that_app_and_reintentar_installs_it(
        self,
    ):
        app, store = (
            RELEASED[0],
            next(a for a in apps.MANIFEST if a["source"] == "store"),
        )
        self.suite.store.difference_update({app["id"], store["id"]})
        self.claim()
        self.install()
        reason = self.steps(self.until("failed"))[STEPS][1]
        named = [a for a in apps.MANIFEST if a["id"] in {app["id"], store["id"]}]
        self.assertIn(
            NOT_INSTALLED.format(", ".join(f"«{a['name']}»" for a in named)), reason
        )
        self.assertLessEqual(DEFAULT_APPS - {app["id"], store["id"]}, self.enabled())
        publish(self.suite)
        self.install()
        self.until("done")
        self.assertLessEqual(DEFAULT_APPS, self.enabled())

    def test_an_app_that_installs_on_reintentar_gets_its_browser_texts_then(self):
        """The browser texts are built again once «Reintentar» installs an app that was missing, rather than at the next
        start of Nextcloud's container."""
        self.suite.store.remove("calendar")
        self.claim()
        self.install()
        self.assertEqual(self.steps(self.until("failed"))[STEPS][0], "failed")
        self.assertEqual([], self.suite.texts_built)
        publish(self.suite)
        self.install()
        self.until("done")
        self.assertIn("calendar", self.suite.texts_built[-1])

    def test_the_end_of_install_check_finds_a_disabled_app_and_reintentar_enables_it_again(
        self,
    ):
        app = RELEASED[0]
        self.claim()
        self.suite.answering = False
        self.install()
        self.until_checked("Dirección de la suite")
        self.suite.apps[app["id"]]["enabled"] = "no"
        self.suite.answering = True
        status, reason = self.steps(self.until("failed"))[STEPS]
        self.assertEqual(status, "failed")
        self.assertIn(app["name"], reason)
        self.install()
        self.until("done")
        self.assertIn(app["id"], self.enabled())


class ReleaseApps(unittest.TestCase):
    """The release build downloads each pinned App release, proves it against the app key and unpacks it for the
    Nextcloud image, or stops naming the release (aps/release/apps.py)."""

    REPO, APP = "APS-Conecta/propia", "propia"

    def build(self, assets, tag="v1.0.0"):
        """The script's exit code and output over a release with these assets, served from a folder, and the
        folder the apps were unpacked into."""
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        served = tmp / self.REPO / "releases" / "download" / tag
        served.mkdir(parents=True)
        for name, data in assets.items():
            (served / name).write_bytes(data)
        (tmp / "pins.json").write_text(json.dumps({self.REPO: tag}))
        (tmp / "app.pub").write_text(KEY.public)
        run = subprocess.run(
            [
                sys.executable,
                "-I",
                str(HERE.parent / "release" / "apps.py"),
                tmp / "pins.json",
                tmp / "app.pub",
                tmp / "apps",
            ],
            capture_output=True,
            text=True,
            check=False,
            env={**os.environ, "APPS_BASE": tmp.as_uri()},
        )
        return run.returncode, run.stdout + run.stderr, tmp / "apps"

    def test_a_signed_release_is_unpacked_as_its_app_folder(self):
        tag, assets = app_release(self.APP, version="1.0.0")
        code, out, apps_folder = self.build(assets, tag)
        self.assertEqual(code, 0, out)
        self.assertTrue((apps_folder / self.APP / "appinfo" / "info.xml").is_file())

    def test_a_release_the_app_key_did_not_sign_an_altered_tarball_or_a_mispacked_one_stops_the_build(
        self,
    ):
        tag, assets = app_release(self.APP, version="1.0.0")
        package = f"{self.APP}.tar.gz"
        _, outside = app_release(
            self.APP, version="1.0.0", extra=["otra/appinfo/info.xml"]
        )
        _, older = app_release(self.APP, version="0.9.0")
        defects = {
            "unsigned": (forged(assets), "did not sign"),
            "altered": (
                {**assets, package: assets[package] + b"\0"},
                "not the one its SHA256SUMS name",
            ),
            "more than the app": (outside, "is not only propia at that version"),
            "an old release under a new tag": (
                older,
                "is not only propia at that version",
            ),
        }
        for defect, (release, message) in defects.items():
            with self.subTest(defect):
                code, out, apps_folder = self.build(release, tag)
                self.assertEqual(code, 1, out)
                self.assertIn(f"{self.REPO} {tag}: ", out)
                self.assertIn(message, out)
                self.assertFalse((apps_folder / self.APP).exists())
        two = assets["SHA256SUMS"] + f"{'0' * 64}  otra.tar.gz\n".encode()
        without = {k: v for k, v in assets.items() if k != package}
        for defect, (release, message) in {
            "a second tarball in SHA256SUMS": (
                {**assets, "SHA256SUMS": two, "SHA256SUMS.minisig": KEY.sign(two)},
                f"{self.REPO} {tag}: ",
            ),
            "a tarball that is not there": (without, "did not answer"),
        }.items():
            with self.subTest(defect):
                code, out, apps_folder = self.build(release, tag)
                self.assertEqual(code, 1, out)
                self.assertIn(message, out)
                if "second" in defect:
                    self.assertIn("name 2 tarballs, not one", out)
                self.assertFalse((apps_folder / self.APP).exists())


REM_APP = "estadistica"
REM_STEP = "Estadística para SOME"
ESTADISTICA_SETTINGS = "OCA\\Estadistica\\Settings\\AdminSettings"
DELEGATED = ("admin-delegation:add", ESTADISTICA_SETTINGS, "role-jefe-some")


class EstadisticaForSome(UpgradeTest):
    """Ticked, Estadística's settings are delegated to SOME's jefatura."""

    def delegations(self):
        return [c for c in self.suite.commands if c[0] == "admin-delegation:add"]

    def test_instalar_with_estadistica_delegates_its_settings_to_some(
        self,
    ):
        self.installed(optional=[REM_APP])
        self.assertEqual(self.delegations(), [DELEGATED])

    def test_without_estadistica_there_is_no_delegation(self):
        self.installed()
        self.upgraded()
        self.assertEqual(self.delegations(), [])

    def test_an_upgrade_of_a_server_without_the_delegation_makes_it(
        self,
    ):
        self.installed(optional=[REM_APP])
        # As an earlier release, or an administrator who took the delegation from SOME, left it.
        self.suite.delegated = {}
        self.upgraded()
        self.assertEqual(self.delegations(), [DELEGATED, DELEGATED])

    def test_an_upgrade_keeps_another_groups_delegation(
        self,
    ):
        self.installed(optional=[REM_APP])
        self.suite.delegated[ESTADISTICA_SETTINGS].insert(0, "role-informatico")
        self.upgraded()
        self.assertEqual(
            self.suite.delegated,
            {ESTADISTICA_SETTINGS: ["role-informatico", "role-jefe-some"]},
        )
        self.assertEqual(self.delegations(), [DELEGATED])

    def test_a_missing_delegation_turns_the_check_red_and_reintentar_gives_it_again(
        self,
    ):
        self.claim()
        self.suite.answering = False
        self.install(optional=[REM_APP])
        self.until_checked("Dirección de la suite")
        # Another group's delegation stays, and does not stand in for SOME's.
        self.suite.delegated = {ESTADISTICA_SETTINGS: ["role-informatico"]}
        self.suite.answering = True
        status, reason = self.steps(self.until("failed"))[REM_STEP]
        self.assertEqual(status, "failed")
        self.assertIn("SOME no puede configurar Estadística", reason)
        self.install()
        self.until("done")
        self.assertEqual(
            self.suite.delegated,
            {ESTADISTICA_SETTINGS: ["role-informatico", "role-jefe-some"]},
        )

    def test_without_the_app_its_settings_are_not_delegated(self):
        self.suite.store.discard(REM_APP)
        self.claim()
        self.install(optional=[REM_APP])
        steps = self.steps(self.until("failed"))
        self.assertIn(NOT_INSTALLED.format("«Estadística»"), steps[STEPS][1])
        self.assertEqual(steps[REM_STEP][0], "waiting")
        self.assertEqual(self.delegations(), [])


TEAMS = {
    "sectors": ["Norte", "Sector Sur", "sector norte", " "],
    "programs": ["Programa Atención Domiciliaria", "Salud Mental/Adulto"],
}
STANDARD_UNITS = [
    {
        "id": "unidad-some",
        "kind": "unidad",
        "name": "SOME",
        "folder": "Unidades/SOME",
    },
    {
        "id": "unidad-farmacia",
        "kind": "unidad",
        "name": "Farmacia",
        "folder": "Unidades/Farmacia",
    },
    {
        "id": "unidad-dental",
        "kind": "unidad",
        "name": "Dental",
        "folder": "Unidades/Dental",
    },
    {"id": "unidad-oirs", "kind": "unidad", "name": "OIRS", "folder": "Unidades/OIRS"},
    {
        "id": "unidad-estadistica-rem",
        "kind": "unidad",
        "name": "Estadística-REM",
        "folder": "Unidades/Estadística-REM",
    },
]  # the unidades «Equipos» starts with, before the operator edits them
# The typed sectors, programs and unidades of TEAMS, as the wizard declares them (the standard unidades while the
# request leaves them out).
DECLARED = [
    {
        "id": "sector-norte",
        "kind": "sector",
        "name": "Sector Norte",
        "folder": "Sectores/Sector Norte",
    },
    {
        "id": "sector-sur",
        "kind": "sector",
        "name": "Sector Sur",
        "folder": "Sectores/Sector Sur",
    },
    {
        "id": "prog-atencion-domiciliaria",
        "kind": "program",
        "name": "Programa Atención Domiciliaria",
        "folder": "Programas/Atención Domiciliaria",
    },
    {
        "id": "prog-salud-mental-adulto",
        "kind": "program",
        "name": "Programa Salud Mental-Adulto",
        "folder": "Programas/Salud Mental-Adulto",
    },
    *STANDARD_UNITS,
]
CARGO = {
    "director",
    "subdirector",
    "jefe.farmacia",
    "jefe.some",
    "jefe.dental",
    "jefe.oirs",
    "jefe.estadistica-rem",
    "jefe.norte",
    "jefe.sur",
    "jefe.atencion-domiciliaria",
    "jefe.salud-mental-adulto",
}
# The Team groups of TEAMS: one per sector and unidad.
TEAM_GROUPS = (
    "team-norte",
    "team-sur",
    "team-some",
    "team-farmacia",
    "team-dental",
    "team-oirs",
    "team-estadistica-rem",
)
GPU_ONLY = next(
    model for model in MODELS if model["model"] == "gemma4:12b"
)  # the biggest of the list, which only a GPU runs
# The 43 cargos by category, in order, as a SAPU names them: each cargo's group id and name.
CARGOS = {
    "cat-jefaturas": {
        "role-director-cesfam": "Director/a de SAPU",
        "role-subdirector-jefe-tecnico": "Subdirector/a Médico o Jefe Técnico",
        "role-jefe-sector-mais": "Jefe/a de Sector (Gestión MAIS)",
        "role-jefe-some": "Jefe/a de SOME",
        "role-jefe-farmacia": "Jefe/a de Farmacia (Director/a Técnico/a)",
        "role-jefe-unidad": "Jefe/a de Unidad",
        "role-jefe-programa": "Jefe/a de Programa",
        "role-medico-gestor": "Médico/a Gestor/a",
        "role-jefe-apoyo-clinico": "Jefe/a de Apoyo Clínico",
        "role-jefe-servicios-generales": "Jefe/a de Servicios Generales",
    },
    "cat-clinicos": {
        "role-medico": "Médico General / de Familia",
        "role-dentista": "Cirujano Dentista",
        "role-quimico-farmaceutico": "Químico/a Farmacéutico/a",
        "role-enfermeria": "Enfermera/o",
        "role-matroneria": "Matrona/Matrón",
        "role-kinesiologo": "Kinesiólogo/a",
        "role-psicologo": "Psicólogo/a",
        "role-trabajador-social": "Trabajador/a Social",
        "role-nutricionista": "Nutricionista",
        "role-terapeuta-ocupacional": "Terapeuta Ocupacional",
        "role-fonoaudiologo": "Fonoaudiólogo/a",
        "role-tecnologo-medico": "Tecnólogo/a Médico/a",
        "role-educador-parvulos": "Educador/a de Párvulos",
        "role-profesor-educacion-fisica": "Profesor/a de Educación Física",
        "role-gestor-comunitario": "Gestor/a Comunitario/a",
        "role-medico-oftalmologo": "Médico/a Oftalmólogo/a",
    },
    "cat-tecnicos": {
        "role-tens-procedimientos": "TENS – Procedimientos / Vacunatorio",
        "role-tens-farmacia": "TENS – Farmacia / PNAC",
        "role-tons": "TONS (Técnico en Odontología)",
        "role-podologo": "Podólogo/a",
        "role-tecnico-rehabilitacion": "Técnico/a en Rehabilitación",
        "role-facilitador-intercultural": "Facilitador/a Intercultural",
        "role-tecnico-salud": "Técnico/a de Salud",
    },
    "cat-administrativos": {
        "role-administrativo-some": "Administrativo SOME",
        "role-oirs": "Encargado/a OIRS",
        "role-estadistica-rem": "Encargado/a de Estadística (REM)",
        "role-conductor": "Conductor (Ambulancia / Traslado)",
        "role-auxiliar-servicio": "Auxiliar de Servicio",
        "role-informatico": "Informático/a (Soporte TI)",
        "role-recursos-humanos": "Recursos Humanos",
        "role-abastecimiento-finanzas": "Abastecimiento y Finanzas",
        "role-secretario-direccion": "Secretario/a de Dirección",
        "role-guardia-seguridad": "Guardia de Seguridad",
    },
}
# The cargos cargo accounts hold, one holder per post, which no person may take.
RESERVED_CARGOS = (
    "role-director-cesfam",
    "role-subdirector-jefe-tecnico",
    "role-jefe-sector-mais",
    "role-jefe-programa",
    "role-jefe-some",
    "role-jefe-farmacia",
    "role-jefe-unidad",
)
MANAGE = 31  # Groupfolders' permission bits to read, write, delete and share
# The Intranet's groups; IntraVox reaches it as Nextcloud's admin.
INTRANET = {"all-staff": MANAGE, "admin": MANAGE}
# Its advanced permissions, as Groupfolders keeps them: the bits a rule sets, here to write, create and delete, and
# those of them it allows.
CHANGES, READS = (14, 14), (14, 0)
RESTRICTED = {"all-staff": READS, "cat-jefaturas": CHANGES, "admin": CHANGES}
INTRANET_RULES = {
    "es": RESTRICTED,
    "es/inicio": RESTRICTED,
    "es/Avisos/Establecimiento": RESTRICTED,
    "es/Avisos": {"all-staff": CHANGES},
    "es/Ayuda": {"all-staff": CHANGES},
}
# The group admins an install without teams makes: the positions' cargo accounts.
POSITION_ADMINS = {
    "director": {"all-staff"},
    "subdirector": {"all-staff"},
    "jefe.farmacia": {"team-farmacia"},
    "jefe.some": {"team-some"},
    "jefe.dental": {"team-dental"},
    "jefe.oirs": {"team-oirs"},
    "jefe.estadistica-rem": {"team-estadistica-rem"},
}
# The group admins an install with TEAMS makes: a program's jefatura administers none.
TEAM_ADMINS = {
    **POSITION_ADMINS,
    "jefe.norte": {"team-norte"},
    "jefe.sur": {"team-sur"},
}
IA_APP = "ia"  # «IA»'s app, which its step installs after the connector, off the Suite manifest
WELCOME_STEP = "Página de bienvenida"
CALENDAR_STEP = "Efemérides Salud"
CALENDAR_OWNER = "efemerides-salud"  # the service account that owns the calendar


class Equipos(InstallTest):
    """«Equipos»: each sector, program and unidad the operator types becomes a team, with its folder, and each
    sector and unidad a cargo account; the unidades start with the standard five and a name that clashes is
    refused. «Revisar» follows them until «Instalar». The install hands the teams to the suite app, which makes their
    folders and groups, and creates the welcome page every staff member lands on and the cargo accounts, whose first
    passwords the passwords file lists."""

    def teams(self, **body):
        return self.browser.request("POST", "/api/teams", body)

    def folders(self):
        """Each group folder by its mount point: each group's permissions."""
        return {f["mount"]: f for f in self.suite.group_folders.values()}

    def test_each_sector_and_program_becomes_one_team_with_its_folder(self):
        status, body = self.teams(**TEAMS)
        self.assertEqual((status, body["teams"]), (200, DECLARED))
        self.assertEqual(self.browser.get("/api/state")[1]["teams"], DECLARED)

    def test_the_unidades_list_starts_with_the_standard_five_and_follows_the_operator(
        self,
    ):
        """«Equipos» shows the unidades the operator edited, saved in the wizard state: the standard five before
        any is saved, then whatever the operator keeps, adds and removes, each with its folder and its cargo
        account, a removed standard one gone."""
        self.claim()
        state = self.browser.get("/api/state")[1]
        self.assertEqual(state["teams"], STANDARD_UNITS)
        self.assertEqual(
            {account["user"] for account in state["cargo_accounts"]},
            {
                "director",
                "subdirector",
                "jefe.some",
                "jefe.farmacia",
                "jefe.dental",
                "jefe.oirs",
                "jefe.estadistica-rem",
            },
        )
        status, body = self.teams(unidades=["SOME", "Farmacia", "Vacunatorio"])
        self.assertEqual(
            (status, [team["name"] for team in body["teams"]]),
            (200, ["SOME", "Farmacia", "Vacunatorio"]),
        )
        self.assertEqual(
            {account["user"]: account["name"] for account in body["cargo_accounts"]},
            {
                "director": "Director/a de CESFAM",
                "subdirector": "Subdirector/a Médico o Jefe Técnico",
                "jefe.some": "Jefe/a de SOME",
                "jefe.farmacia": "Jefe/a de Farmacia (Director/a Técnico/a)",
                "jefe.vacunatorio": "Jefe/a de Vacunatorio",
            },
        )
        self.assertEqual(self.browser.get("/api/state")[1]["teams"], body["teams"])

    def test_each_declared_program_gets_its_jefatura_account_and_a_clash_with_a_sector_or_unidad_takes_programa_(
        self,
    ):
        """«Cardiovascular» and «Dental» next to the unidad «Dental» give jefe.cardiovascular and
        jefe.programa-dental, and a program that clashes with a sector takes the same prefix."""
        self.claim()
        status, body = self.teams(
            sectors=["Norte"],
            programs=["Cardiovascular", "Dental", "Norte"],
            unidades=["Dental"],
        )
        self.assertEqual(status, 200)
        accounts = {a["user"]: a for a in body["cargo_accounts"]}
        self.assertEqual(
            {
                user: a["name"]
                for user, a in accounts.items()
                if a["name"].startswith("Jefe/a de Programa")
            },
            {
                "jefe.cardiovascular": "Jefe/a de Programa Cardiovascular",
                "jefe.programa-dental": "Jefe/a de Programa Dental",
                "jefe.programa-norte": "Jefe/a de Programa Norte",
            },
        )
        self.assertEqual(accounts["jefe.dental"]["name"], "Jefe/a de Dental")
        self.assertEqual(accounts["jefe.norte"]["name"], "Jefe/a de Sector Norte")

    def test_a_program_whose_fallback_jefatura_is_taken_too_is_refused_naming_both_teams(
        self,
    ):
        """Sector «Programa Dental» holds jefe.programa-dental, so program «Dental» next to unidad «Dental» is
        refused on «Equipos» and changes nothing."""
        self.claim()
        status, body = self.teams(
            sectors=["Programa Dental"], programs=["Dental"], unidades=["Dental"]
        )
        self.assertEqual(status, 400)
        self.assertIn("«Sector Programa Dental»", body["error"])
        self.assertIn("«Programa Dental»", body["error"])
        self.assertNotIn(
            "Sector Programa Dental",
            json.dumps(self.browser.get("/api/state")[1]["teams"]),
        )

    def test_a_unidad_name_that_clashes_or_runs_long_is_refused_with_its_name(self):
        """A unidad name that folds onto a sector, another unidad, a fixed private unidad or Recursos Humanos is
        refused, and one over 40 characters with it: each message names it, and nothing changes."""
        self.claim()
        self.teams(
            sectors=["Norte"], programs=[], unidades=["SOME", "Farmacia", "Dental"]
        )
        for typed in (
            "Norte",
            "norte",
            "DENTAL",
            "Dirección",
            "subdirección",
            "Recursos Humanos",
            "Sector Norte",
            "x" * 41,
        ):
            status, answer = self.teams(
                sectors=["Norte"], unidades=["SOME", "Farmacia", "Dental", typed]
            )
            self.assertEqual((status, typed in answer["error"]), (400, True), typed)
        self.assertEqual(
            [team["name"] for team in self.browser.get("/api/state")[1]["teams"]],
            ["Sector Norte", "SOME", "Farmacia", "Dental"],
        )

    def test_instalar_hands_over_each_declared_unidad_s_folder_and_makes_its_cargo_account(
        self,
    ):
        """The suite app is told each declared unidad's folder, and each ends with its jefatura cargo account:
        jefe.<its slug> with the shared «Jefe/a de Unidad» and «Jefe/a de <Unidad>», SOME's and Farmacia's own.
        A removed standard unidad gets neither, and the passwords file lists each account."""
        self.claim()
        self.teams(
            sectors=["Norte"], programs=[], unidades=["SOME", "Farmacia", "Vacunatorio"]
        )
        self.install()
        self.until("done")
        self.assertEqual(
            self.handed_folders(),
            [
                "Sectores/Sector Norte",
                "Unidades/SOME",
                "Unidades/Farmacia",
                "Unidades/Vacunatorio",
            ],
        )
        self.assertIn("jefe.vacunatorio", self.suite.users)
        self.assertNotIn("jefe.dental", self.suite.users)
        self.assertEqual(
            (
                self.suite.users["jefe.vacunatorio"]["name"],
                self.suite.users["jefe.some"]["name"],
                self.suite.users["jefe.farmacia"]["name"],
            ),
            (
                "Jefe/a de Vacunatorio",
                "Jefe/a de SOME",
                "Jefe/a de Farmacia (Director/a Técnico/a)",
            ),
        )
        members = {gid: group["members"] for gid, group in self.suite.groups.items()}
        self.assertEqual(
            {gid for gid, users in members.items() if "jefe.vacunatorio" in users},
            {
                "role-jefe-unidad",
                "cat-jefaturas",
                "all-staff",
                "team-vacunatorio",
                "cargo-accounts",
            },
        )
        self.assertEqual(
            self.suite.sub_admins["jefe.vacunatorio"], {"team-vacunatorio"}
        )
        passwords = self.close()[1]["passwords"]
        self.assertIn(
            "Usuario: jefe.vacunatorio\n  Contraseña: "
            f"{self.suite.users['jefe.vacunatorio']['password']}\n",
            passwords,
        )

    def test_a_name_that_is_not_one_line_of_text_is_refused_and_changes_nothing(self):
        for body in (
            {"sectors": "Norte"},
            {"programs": [3]},
            {"unidades": [3]},
            {"sectors": ["Nor\x00te"]},
            {"programs": ["x" * 61]},
            {"unidades": ["x" * 41]},
        ):
            status, answer = self.teams(**body)
            self.assertEqual(status, 400, body)
            self.assertTrue(answer["error"], body)
        self.assertEqual(self.browser.get("/api/state")[1]["teams"], STANDARD_UNITS)

    def test_revisar_follows_the_teams_and_their_cargo_accounts_until_instalar_then_they_stay(
        self,
    ):
        self.claim()
        self.teams(**TEAMS)
        state = self.browser.get("/api/state")[1]
        self.assertEqual({a["user"] for a in state["cargo_accounts"]}, CARGO)
        self.assertEqual(self.teams(sectors=["Oriente"], programs=[])[0], 200)
        state = self.browser.get("/api/state")[1]
        self.assertEqual(
            [t["name"] for t in state["teams"]],
            ["Sector Oriente", *[unit["name"] for unit in STANDARD_UNITS]],
        )
        self.assertEqual(
            {a["user"] for a in state["cargo_accounts"]},
            CARGO
            - {
                "jefe.norte",
                "jefe.sur",
                "jefe.atencion-domiciliaria",
                "jefe.salud-mental-adulto",
            }
            | {"jefe.oriente"},
        )
        self.install()
        self.until("done")
        status, body = self.teams(**TEAMS)
        self.assertEqual(status, 409)
        self.assertIn("«Instalar»", body["error"])
        self.assertEqual(
            [t["name"] for t in self.browser.get("/api/state")[1]["teams"]],
            ["Sector Oriente", *[unit["name"] for unit in STANDARD_UNITS]],
        )

    def test_instalar_creates_the_team_groups(
        self,
    ):
        self.claim()
        self.teams(**TEAMS)
        self.install()
        self.until("done")
        made = set(self.suite.groups) - {
            "admin",
            "IntraVox Admins",
            "IntraVox Editors",
            "IntraVox Users",
        }
        self.assertEqual(
            made,
            {
                "all-staff",
                *TEAM_GROUPS,
                "service-accounts",
                "cargo-accounts",
                *CARGOS,
                *(role for roles in CARGOS.values() for role in roles),
            },
        )
        self.assertEqual(self.suite.groups["all-staff"]["name"], "Todo el personal")
        handed = json.loads(self.suite.apps["aps_suite"]["teams"])
        self.assertEqual(
            {team["kind"] for team in handed if team["group"] is None},
            {"program"},
            "a program alone has no Team group",
        )

    def test_equipos_lists_the_43_cargos_instalar_makes_their_groups_and_a_person_with_a_cargo_joins_its_category(
        self,
    ):
        self.claim("999003")
        self.teams(**TEAMS)
        cargos = {
            role: name for roles in CARGOS.values() for role, name in roles.items()
        }
        listed = self.browser.get("/api/state")[1]["groups"]
        self.assertEqual(
            [(gid, name) for gid, name in listed.items() if gid.startswith("role-")],
            list(cargos.items()),
        )
        open_to_people = {  # those a person may hold, with their category
            role: category
            for category, roles in CARGOS.items()
            for role in roles
            if role not in RESERVED_CARGOS
        }
        status, body = self.browser.request(
            "POST",
            "/api/people",
            csv_file(
                spreadsheet(
                    *(
                        f"p{n};Persona;{n};;{cargos[role]};;{'sí' if n == 0 else ''}"
                        for n, role in enumerate(open_to_people)
                    )
                )
            ),
        )
        self.assertEqual((status, body["errors"], len(body["people"])), (200, [], 36))
        self.install()
        self.until("done")
        self.assertEqual(
            {
                gid: group["name"]
                for gid, group in self.suite.groups.items()
                if gid.startswith("role-")
            },
            cargos,
        )
        for n, (role, category) in enumerate(open_to_people.items()):
            self.assertEqual(
                self.member_of(f"p{n}") - {"admin"},
                {"all-staff", category, role},
                role,
            )

    def test_the_cargo_accounts_join_their_groups_and_the_passwords_file_lists_each_first_password(
        self,
    ):
        self.claim()
        self.teams(**TEAMS)
        self.install()
        self.until("done")
        self.assertLessEqual(CARGO, set(self.suite.users))
        members = {gid: group["members"] for gid, group in self.suite.groups.items()}
        for user, groups in (
            ("director", ("role-director-cesfam", "cat-jefaturas", "all-staff")),
            (
                "jefe.farmacia",
                ("role-jefe-farmacia", "cat-jefaturas", "all-staff", "team-farmacia"),
            ),
            (
                "jefe.some",
                ("role-jefe-some", "cat-jefaturas", "all-staff", "team-some"),
            ),
            (
                "jefe.dental",
                ("role-jefe-unidad", "cat-jefaturas", "all-staff", "team-dental"),
            ),
            (
                "jefe.norte",
                (
                    "role-jefe-sector-mais",
                    "cat-jefaturas",
                    "all-staff",
                    "team-norte",
                ),
            ),
        ):
            self.assertEqual(
                {gid for gid, users in members.items() if user in users},
                {*groups, "cargo-accounts"},
                user,
            )
        self.assertEqual(
            self.suite.users["jefe.norte"]["name"], "Jefe/a de Sector Norte"
        )
        passwords = self.close()[1]["passwords"]
        for user in CARGO:
            self.assertIn(
                f"  Usuario: {user}\n  Contraseña: {self.suite.users[user]['password']}\n",
                passwords,
            )
        self.assertEqual(
            len({self.suite.users[user]["password"] for user in CARGO}), len(CARGO)
        )

    def test_instalar_makes_exactly_the_cargo_accounts_group_admins_a_sector_added_on_equipos_too(
        self,
    ):
        self.claim()
        self.teams(**TEAMS)
        self.teams(sectors=[*TEAMS["sectors"], "Oriente"], programs=TEAMS["programs"])
        self.install()
        self.until("done")
        self.assertEqual(
            self.suite.sub_admins,
            {**TEAM_ADMINS, "jefe.oriente": {"team-oriente"}},
        )

    def test_the_end_of_install_check_finds_a_missing_and_an_extra_group_admin_and_reintentar_restores_the_set(
        self,
    ):
        self.claim()
        self.teams(**TEAMS)
        self.suite.answering = False
        self.install()
        self.until_checked("Dirección de la suite")
        del self.suite.sub_admins["jefe.norte"]
        self.suite.sub_admins["director"].add("cat-clinicos")
        self.suite.sub_admins["ana"] = {"all-staff"}
        self.suite.answering = True
        status, reason = self.steps(self.until("failed"))["Cuentas de cargo"]
        self.assertEqual(status, "failed")
        self.assertIn("ana, director, jefe.norte", reason)
        self.install()
        self.until("done")
        self.assertEqual(self.suite.sub_admins, TEAM_ADMINS)

    def test_every_staff_member_lands_on_the_intranet_which_the_site_command_writes_from_the_declared_facts(
        self,
    ):
        """The step writes no page and no menu itself: of IntraVox it runs its setup and its site command alone."""
        self.claim()
        self.teams(
            sectors=["Norte"], programs=["Salud Mental"], unidades=["Farmacia", "OIRS"]
        )
        self.install(optional=["farmacia"])
        self.until("done")
        self.assertEqual(self.suite.system["defaultapp"], "intravox")
        self.assertEqual(self.folders()["Intranet"]["groups"], INTRANET)
        self.assertEqual(
            [c for c in self.suite.commands if c[0].startswith("intravox:")],
            [("intravox:setup", "--skip-demo"), ("intravox:site", "/dev/stdin")],
        )
        [facts] = self.suite.sites
        apps = set(facts.pop("apps"))
        self.assertLessEqual({"intravox", "calendar", "contacts", "farmacia"}, apps)
        self.assertEqual({"dashboard", "estadistica", "ia"} & apps, set())
        ids = {f["mount"]: str(id_) for id_, f in self.suite.group_folders.items()}
        self.assertEqual(
            facts,
            {
                "establishment": {
                    "name": "Centro de Salud Familiar Los Castaños",
                    "comuna": "Santiago",
                    "servicio": "Servicio de Salud Metropolitano Central",
                },
                "teams": [
                    {
                        "id": ids["Sectores/Sector Norte"],
                        "kind": "sector",
                        "name": "Sector Norte",
                        "jefatura": "Jefe/a de Sector Norte",
                        "folder": "Sectores/Sector Norte",
                    },
                    {
                        "id": ids["Programas/Salud Mental"],
                        "kind": "programa",
                        "name": "Programa Salud Mental",
                        "jefatura": "Jefe/a de Programa Salud Mental",
                        "folder": "Programas/Salud Mental",
                    },
                    {
                        "id": ids["Unidades/Farmacia"],
                        "kind": "unidad",
                        "name": "Farmacia",
                        "jefatura": "Jefe/a de Farmacia (Director/a Técnico/a)",
                        "folder": "Unidades/Farmacia",
                    },
                    {
                        "id": ids["Unidades/OIRS"],
                        "kind": "unidad",
                        "name": "OIRS",
                        "jefatura": "Jefe/a de OIRS",
                        "folder": "Unidades/OIRS",
                    },
                ],
                "directory": {
                    "categories": [
                        "cat-clinicos",
                        "cat-tecnicos",
                        "cat-administrativos",
                        "cat-jefaturas",
                        "cargo-accounts",
                    ],
                    "serviceAccounts": "service-accounts",
                },
                "efemerides": self.suite.calendars[CALENDAR_OWNER]["link"],
            },
        )

    def test_only_the_jefaturas_edit_inicio_the_establishments_avisos_and_the_menu(
        self,
    ):
        """Every staff member keeps each other page, a team's among them, and the templates are the jefaturas'."""
        self.claim()
        self.teams(sectors=["Norte"], programs=[], unidades=[])
        self.install()
        self.until("done")
        folders = self.folders()
        [team] = [id_ for id_, f in self.suite.group_folders.items() if f["mount"] == "Sectores/Sector Norte"]  # fmt: skip
        self.assertTrue(folders["Intranet"]["acl"])
        self.assertEqual(
            folders["Intranet"]["rules"],
            {**INTRANET_RULES, f"es/page-equipo-{team}": {"all-staff": CHANGES}},
        )
        self.assertFalse(folders["Sectores/Sector Norte"]["acl"])

    def test_the_end_of_install_check_finds_changed_permissions_in_the_intranet_and_reintentar_restores_them(
        self,
    ):
        self.claim()
        self.suite.answering = False
        self.install()
        self.until_checked("Dirección de la suite")
        held = self.folders()["Intranet"]
        declared = copy.deepcopy(held["rules"])
        held["rules"]["es/inicio"]["all-staff"] = CHANGES
        del held["rules"]["es/Avisos"]
        self.suite.answering = True
        status, reason = self.steps(self.until("failed"))[WELCOME_STEP]
        self.assertEqual(status, "failed")
        self.assertIn(": es/Avisos, es/inicio.", reason)
        self.install()
        self.until("done")
        self.assertEqual(held["rules"], declared)

    def test_the_end_of_install_check_finds_the_intranet_deleted_and_reintentar_makes_it_again(
        self,
    ):
        self.claim()
        self.suite.answering = False
        self.install()
        self.until_checked("Dirección de la suite")
        folders = self.suite.group_folders
        [intranet] = [id_ for id_, f in folders.items() if f["mount"] == "Intranet"]
        rules = folders.pop(intranet)["rules"]
        self.suite.answering = True
        status, reason = self.steps(self.until("failed"))[WELCOME_STEP]
        self.assertEqual(status, "failed")
        self.assertIn("Faltan estas carpetas de equipo: Intranet.", reason)
        self.install()
        self.until("done")
        self.assertEqual(self.folders()["Intranet"]["rules"], rules)

    def test_a_site_command_that_fails_keeps_listo_away_and_reintentar_runs_it_again(
        self,
    ):
        self.claim()
        self.suite.down = {"site"}
        self.install()
        install = self.until("failed")
        self.assertEqual(self.named(install, "failed"), {WELCOME_STEP})
        self.assertIn("intravox:site", self.steps(install)[WELCOME_STEP][1])
        self.assertEqual(self.close()[0], 409)
        self.suite.down = set()
        self.install()
        self.until("done")
        self.assertEqual(len(self.suite.sites), 1)

    def test_the_welcome_page_is_the_only_home_and_reintentar_turns_a_dashboard_turned_back_on_off_again(
        self,
    ):
        self.claim()
        self.suite.answering = False
        self.install()
        self.until_checked("Dirección de la suite")
        self.assertEqual(
            (self.suite.system["defaultapp"], self.suite.apps["dashboard"]["enabled"]),
            ("intravox", "no"),
        )
        self.suite.apps["dashboard"]["enabled"] = (
            "yes"  # an administrator turned Nextcloud's Dashboard back on
        )
        self.suite.answering = True
        steps = self.steps(install := self.until("failed"))
        self.assertEqual(self.named(install, "failed"), {WELCOME_STEP})
        self.assertIn("dashboard.enabled", steps[WELCOME_STEP][1])
        self.install()
        self.until("done")
        self.assertEqual(self.suite.apps["dashboard"]["enabled"], "no")

    def test_the_end_of_install_check_finds_a_changed_grant_on_the_intranet_and_reintentar_restores_it(
        self,
    ):
        self.claim()
        self.teams(**TEAMS)
        self.suite.answering = False
        self.install()
        self.until_checked("Dirección de la suite")
        held = self.folders()
        held["Intranet"]["groups"]["all-staff"] = 1
        held["Intranet"]["groups"]["IntraVox Users"] = MANAGE
        first = {user: self.suite.users[user]["password"] for user in CARGO}
        self.suite.answering = True
        steps = self.steps(self.until("failed"))
        self.assertEqual(steps[WELCOME_STEP][0], "failed")
        self.assertIn("Intranet", steps[WELCOME_STEP][1])
        self.install()
        self.until("done")
        self.assertEqual(self.folders()["Intranet"]["groups"], INTRANET)
        self.assertEqual(
            {user: self.suite.users[user]["password"] for user in CARGO}, first
        )

    def test_without_groupfolders_the_welcome_page_waits(self):
        self.suite.store.remove("groupfolders")
        self.claim()
        self.install()
        steps = self.steps(self.until("failed"))
        self.assertIn(NOT_INSTALLED.format("«Carpetas de equipo»"), steps[STEPS][1])
        self.assertEqual(
            steps[WELCOME_STEP],
            (
                "waiting",
                f"Espera a que se complete: «{STEPS}», «IA», «{CALENDAR_STEP}».",
            ),
        )
        self.assertEqual(self.suite.group_folders, {})

    def test_a_sector_named_as_an_absent_unidad_keeps_the_plain_jefatura(self):
        """A sector whose name a standard unidad shares takes the plain jefe.<name> when the operator removed
        that unidad; with it declared, the unidad's name is refused instead
        (test_a_unidad_name_that_clashes_or_runs_long_is_refused_with_its_name)."""
        self.claim()
        self.teams(sectors=["Farmacia", "SOME"], unidades=[])
        accounts = {
            a["user"]: a["name"]
            for a in self.browser.get("/api/state")[1]["cargo_accounts"]
        }
        self.assertLessEqual(
            {
                "jefe.farmacia": "Jefe/a de Sector Farmacia",
                "jefe.some": "Jefe/a de Sector SOME",
            }.items(),
            accounts.items(),
        )
        self.assertEqual(len(accounts), 4)

    def test_the_names_that_name_the_kind_of_establishment_follow_the_centres_type(
        self,
    ):
        self.claim("999003")
        state = self.browser.get("/api/state")[1]
        self.assertIn(
            {"user": "director", "name": "Director/a de SAPU"}, state["cargo_accounts"]
        )
        self.assertNotIn(
            "CESFAM", json.dumps(state["cargo_accounts"], ensure_ascii=False)
        )


# As Excel saves it: a byte order mark, CRLF, the empty columns and rows a sheet may carry, an email in capitals.
# The header as a spreadsheet program may write it, and a cargo typed without accents or capitals.
SPREADSHEET = (
    "\ufeff Usuario ;NOMBRE;apellidos;Correo;Cargo;SECTOR o Unidad;primer Administrador;;\r\n"
    "ana.rojas;Ana María;Rojas Núñez;Ana.Rojas@Example.org;Enfermera/o; sector NORTE ;sí;;\r\n"
    ";;;;;;;;\r\n"
    "pedro.munoz;Pedro;Muñoz  Tapia;pedro.munoz@example.org;medico general / de familia;;;;\r\n"
)
PEOPLE = [
    {
        "user": "ana.rojas",
        "name": "Ana María Rojas Núñez",
        "email": "ana.rojas@example.org",
        "cargo": "role-enfermeria",
        "team": "team-norte",
        "admin": True,
    },
    {
        "user": "pedro.munoz",
        "name": "Pedro Muñoz Tapia",
        "email": "pedro.munoz@example.org",
        "cargo": "role-medico",
        "team": None,
        "admin": False,
    },
]
PEOPLE_STEP = "Cuentas del personal"
CHANGED = people.CHANGED


def spreadsheet(*lines):
    return (
        "Usuario;Nombre;Apellidos;Correo;Cargo;Sector o unidad;Primer administrador\n"
        + "".join(f"{line}\n" for line in lines)
    )


def csv_file(text, encoding="utf-8"):
    """The upload of a spreadsheet saved as CSV in that encoding."""
    return {
        "file": "planilla-personal.csv",
        "content": base64.b64encode(text.encode(encoding)).decode(),
    }


def workbook_file(data):
    """The upload of a spreadsheet saved as an Excel workbook."""
    return {
        "file": "planilla-personal.xlsx",
        "content": base64.b64encode(data).decode(),
    }


HEADERS = [
    "Usuario",
    "Nombre",
    "Apellidos",
    "Correo",
    "Cargo",
    "Sector o unidad",
    "Primer administrador",
]
RELATIONSHIP_ID = (
    "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
)


# «IA»'s own accounts (ia@c44bb72: IaAccount, RecordingsAccount), which its repair step makes as the app is enabled.
IA_ACCOUNTS = {"ia-lectura": "IA", "ia-grabaciones": "Grabaciones de «Escriba Virtual»"}
ACCOUNTS_STEP = "Cuentas de servicio y de cargo"


class AccountGroups(UpgradeTest):
    """«Cuentas de servicio» holds the owner of «Efemérides Salud» and «IA»'s accounts, when the server has them, and
    «Cargos» the cargo accounts."""

    def with_ia(self):
        """«IA» turned on: enabling its app makes its accounts, as its repair step does."""
        occ = self.suite.occ

        def repairing(*args, **kwargs):
            answer = occ(*args, **kwargs)
            if args == ("app:enable", IA_APP):
                for user, name in IA_ACCOUNTS.items():
                    self.suite.users[user] = {"name": name, "enabled": False}
            return answer

        self.suite.occ = repairing
        self.suite.machine.update(memory_gib=local_ai.SPEECH_MEMORY_GIB)
        self.assertEqual(self.browser.request("POST", "/api/ai", {"on": True})[0], 200)

    def assert_groups(self, cargo, service):
        self.assertEqual(
            {
                (group["name"], frozenset(group["members"]))
                for gid, group in self.suite.groups.items()
                if gid in ("cargo-accounts", "service-accounts")
            },
            {
                ("Cargos", frozenset(cargo)),
                ("Cuentas de servicio", frozenset(service)),
            },
        )

    def test_each_group_holds_exactly_its_accounts_and_a_drift_fails_the_check_until_reintentar(
        self,
    ):
        self.claim()
        self.teams(**TEAMS)
        self.with_ia()
        self.suite.answering = False
        self.install()
        self.until_checked("Dirección de la suite")
        self.assert_groups(CARGO, {CALENDAR_OWNER, *IA_ACCOUNTS})
        for gid, gone in (
            ("cargo-accounts", "director"),
            ("service-accounts", "ia-lectura"),
        ):
            self.suite.groups[gid]["members"] ^= {gone, "jefa"}
        self.suite.users["jefa"] = {"name": "Jefa", "enabled": True}
        self.suite.answering = True
        status, reason = self.steps(self.until("failed"))[ACCOUNTS_STEP]
        self.assertEqual(status, "failed")
        self.assertIn("Cargos, Cuentas de servicio", reason)
        self.install()
        self.until("done")
        self.assert_groups(CARGO, {CALENDAR_OWNER, *IA_ACCOUNTS})

    def test_turning_ia_on_after_listo_puts_its_accounts_in_the_service_group(self):
        self.claim()
        self.teams(**TEAMS)
        self.install()
        self.until("done")
        self.assert_groups(CARGO, {CALENDAR_OWNER})
        self.with_ia()
        self.until("done")
        self.assert_groups(CARGO, {CALENDAR_OWNER, *IA_ACCOUNTS})

    def test_an_upgrade_gives_an_installed_server_both_groups(self):
        self.installed(teams=TEAMS)
        for gid in ("cargo-accounts", "service-accounts"):
            del self.suite.groups[gid]
        self.upgrading()
        self.until("done")
        self.assert_groups(CARGO, {CALENDAR_OWNER})

    teams = Equipos.teams


class HealthDays(UpgradeTest):
    """The calendar «Efemérides Salud»: the health days, each repeating every year with its source, which the Jefaturas
    edit and «Inicio» reads at a public link."""

    def test_instalar_makes_the_calendar_with_its_days_its_owner_its_editors_and_its_public_link(
        self,
    ):
        self.claim()
        self.install()
        self.until("done")
        [(owner, calendar)] = self.suite.calendars.items()
        self.assertEqual(owner, CALENDAR_OWNER)
        self.assertEqual(self.suite.users[owner]["name"], "Efemérides Salud")
        self.assertEqual(
            {g for g, group in self.suite.groups.items() if owner in group["members"]},
            {"service-accounts"},
        )
        self.assertEqual(calendar["name"], "Efemérides Salud")
        self.assertEqual(calendar["editors"], "cat-jefaturas")
        self.assertEqual(self.suite.sites[-1]["efemerides"], calendar["link"])
        days = {day["name"]: day for day in calendar["days"].values()}
        self.assertEqual(len(days), 199)
        for name, day in days.items():
            with self.subTest(name):
                self.assertRegex(day["rrule"], r"^FREQ=YEARLY;BYMONTH=\d+;BY")
                self.assertRegex(day["source"], r"^https?://\S+$")
        # As WHO and WABA set them: World Health Day, and the week from 1 to 7 August, which ends as the 8th begins.
        self.assertLessEqual(
            {
                "rrule": "FREQ=YEARLY;BYMONTH=4;BYMONTHDAY=7",
                "start": "2027-04-07",
                "end": "2027-04-08",
            }.items(),
            days["Día Mundial de la Salud"].items(),
        )
        self.assertLessEqual(
            {
                "rrule": "FREQ=YEARLY;BYMONTH=8;BYMONTHDAY=1",
                "start": "2027-08-01",
                "end": "2027-08-08",
            }.items(),
            days["Semana Mundial de la Lactancia Materna"].items(),
        )

    def test_an_upgrade_keeps_the_calendar_its_link_and_what_the_jefaturas_edited_or_erased(
        self,
    ):
        self.installed()
        [calendar] = self.suite.calendars.values()
        erased, edited, *_ = calendar["days"]
        del calendar["days"][erased]
        calendar["days"][edited]["name"] = "Nuestro día"
        kept = copy.deepcopy(self.suite.calendars)
        self.upgraded()
        self.assertEqual(self.suite.calendars, kept)
        self.assertEqual(self.suite.sites[-1]["efemerides"], calendar["link"])

    def assert_put_back(self, key):
        """The end-of-install check finds the calendar without `key`, and «Reintentar» gives it back, whole."""
        self.claim()
        self.suite.answering = False
        self.install()
        self.until_checked("Dirección de la suite")
        [calendar] = self.suite.calendars.values()
        days, had = copy.deepcopy(calendar["days"]), calendar[key]
        calendar[key] = ""
        self.suite.answering = True
        status, reason = self.steps(self.until("failed"))[CALENDAR_STEP]
        self.assertEqual(status, "failed")
        self.assertIn("«Efemérides Salud»", reason)
        self.install()
        self.until("done")
        self.assertTrue(calendar[key])
        self.assertEqual(calendar["days"], days)
        return had, calendar[key]

    def test_the_end_of_install_check_finds_the_calendar_not_shared_and_reintentar_shares_it(
        self,
    ):
        self.assertEqual(*self.assert_put_back("editors"))

    def test_the_end_of_install_check_finds_the_calendar_without_its_link_and_reintentar_publishes_it(
        self,
    ):
        self.assert_put_back("link")


class OpenedWorkbook:
    """A workbook as a spreadsheet program opens it: its package's relationships lead to the workbook, its sheets in
    order by name, which are hidden, and for each sheet its cells by reference, where its panes freeze and its data
    validations by the cells they cover, a list's values read from the range it references."""

    def __init__(self, data):
        self.package = zipfile.ZipFile(io.BytesIO(data))
        book = self.related("", "officeDocument")[0]
        targets = self.relations(book)
        self.strings = [
            self.text(item)
            for part in self.related(book, "sharedStrings")
            for item in self.xml(part)
        ]
        self.sheets = {
            sheet.get("name"): (
                targets[sheet.get(RELATIONSHIP_ID)][1],
                sheet.get("state") == "hidden",
            )
            for sheet in self.xml(book).iterfind(".//{*}sheet")
        }

    def xml(self, part):
        return ElementTree.fromstring(self.package.read(part))

    def relations(self, part):
        """Each relationship of a package part by its id: its type's last word and the part it points to."""
        folder, name = posixpath.split(part)
        return {
            r.get("Id"): (
                r.get("Type").rsplit("/", 1)[1],
                posixpath.normpath(posixpath.join("/", folder, r.get("Target"))).lstrip(
                    "/"
                ),
            )
            for r in self.xml(posixpath.join(folder, "_rels", f"{name}.rels"))
        }

    def related(self, part, kind):
        return [
            target for found, target in self.relations(part).values() if found == kind
        ]

    @staticmethod
    def text(item):
        return "".join(t.text or "" for t in item.iterfind(".//{*}t"))

    def cells(self, name):
        """The sheet's values by cell reference."""
        found = {}
        for cell in self.xml(self.sheets[name][0]).iterfind(".//{*}c"):
            kind, value = cell.get("t"), cell.findtext("{*}v")
            found[cell.get("r")] = (
                self.text(cell)
                if kind == "inlineStr"
                else self.strings[int(value)]
                if kind == "s"
                else value
            )
        return found

    def values(self, reference):
        """The values of a range such as Listas!$A$1:$B$2, row by row, a blank cell empty."""
        sheet, cells = reference.replace("$", "").rsplit("!", 1)
        (first, top), (last, bottom) = (
            re.fullmatch(r"([A-Z])(\d+)", end).groups() for end in cells.split(":")
        )
        found = self.cells(sheet.strip("'"))
        return [
            found.get(f"{chr(column)}{row}") or ""
            for row in range(int(top), int(bottom) + 1)
            for column in range(ord(first), ord(last) + 1)
        ]

    def rows(self, name):
        """The sheet's rows, each from column A to the sheet's last column."""
        ends = [
            re.fullmatch(r"([A-Z])(\d+)", reference).groups()
            for reference in self.cells(name)
        ]
        last = max(column for column, _ in ends)
        return [
            self.values(f"{name}!A{row}:{last}{row}")
            for row in range(1, max(int(row) for _, row in ends) + 1)
        ]

    def frozen(self, name):
        """The cell the frozen panes begin at, below the rows and right of the columns they split off, or None."""
        pane = self.xml(self.sheets[name][0]).find("{*}sheetViews/{*}sheetView/{*}pane")
        if pane is None or pane.get("state") != "frozen":
            return None
        columns, rows = (int(pane.get(split, "0")) for split in ("xSplit", "ySplit"))
        return f"{chr(ord('A') + columns)}{rows + 1}" if columns or rows else None

    def styles(self, name, row):
        """Whether the sheet is protected and, for each cell of a row from A to G, its fill's colour, None without one,
        and whether it is locked: by its own style or, for a cell the sheet leaves out, its column's."""
        sheet, styles = self.xml(self.sheets[name][0]), self.xml("xl/styles.xml")
        formats, fills = (styles.find(f"{{*}}{kind}") for kind in ("cellXfs", "fills"))
        protection = sheet.find("{*}sheetProtection")
        found = {
            chr(ord("A") + index): column.get("style", "0")
            for column in sheet.iterfind("{*}cols/{*}col")
            for index in range(
                int(column.get("min")) - 1, min(int(column.get("max")), 7)
            )
        }
        found |= {
            cell.get("r")[0]: cell.get("s", "0")
            for cell in sheet.iterfind(".//{*}c")
            if cell.get("r")[1:] == str(row)
        }
        cells = {}
        for column in "ABCDEFG":
            style = formats[int(found[column])]
            colour = fills[int(style.get("fillId"))].find("{*}patternFill/{*}fgColor")
            lock = style.find("{*}protection")
            cells[column] = (
                None if colour is None else colour.get("rgb"),
                lock is None or lock.get("locked") != "0",
            )
        return protection is not None and protection.get("sheet") == "1", cells

    def validations(self, name):
        """Each data validation of the sheet by the cells it covers: its type, its error style when it shows its error,
        its input message's title and text when it shows one, and for a list read from a range, that range's sheet and
        values."""
        found = {}
        for rule in self.xml(self.sheets[name][0]).iterfind(".//{*}dataValidation"):
            source = rule.findtext("{*}formula1") or ""
            found[rule.get("sqref")] = {
                "type": rule.get("type", "none"),
                "style": rule.get("errorStyle", "stop")
                if rule.get("showErrorMessage") in ("1", "true")
                else None,
                "message": (rule.get("promptTitle"), rule.get("prompt"))
                if rule.get("showInputMessage") in ("1", "true")
                else None,
                "list": (
                    source.replace("$", "").rsplit("!", 1)[0].strip("'"),
                    self.values(source),
                )
                if "!" in source
                else None,
            }
        return found


def filled(data, rows):
    """The workbook with these rows and no other in «Personal» below its headers, as a spreadsheet program saves them:
    inline strings, a blank cell left out."""
    book = OpenedWorkbook(data)
    part = book.sheets["Personal"][0]
    sheet = book.xml(part)
    table = sheet.find("{*}sheetData")
    del table[1:]
    namespace = table.tag.removesuffix("sheetData")
    for number, values in enumerate(rows, 2):
        row = ElementTree.SubElement(table, f"{namespace}row", r=str(number))
        for column, value in zip("ABCDEFG", values):
            if value:
                cell = ElementTree.SubElement(
                    row, f"{namespace}c", r=f"{column}{number}", t="inlineStr"
                )
                ElementTree.SubElement(
                    ElementTree.SubElement(cell, f"{namespace}is"), f"{namespace}t"
                ).text = value
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as package:
        for item in book.package.infolist():
            package.writestr(
                item.filename,
                ElementTree.tostring(sheet, encoding="utf-8")
                if item.filename == part
                else book.package.read(item),
            )
    return out.getvalue()


def package(parts):
    """A ZIP package of these parts, by path."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as made:
        for path, text in parts.items():
            made.writestr(path, text)
    return out.getvalue()


MAIN = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
LINKS = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
RELS = '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{}</Relationships>'
LINK = (
    '<Relationship Id="{}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/{}" '
    'Target="{}"/>'
)
# As Excel saves the filled workbook: «Personal» second, its rows in shared strings, one of them rich text with a
# phonetic guide, a blank cell left out, styled empty cells, an empty row, a username typed as a number, and theme,
# styles and strings taking relationship ids before the sheets.
EXCEL_PARTS = {
    "_rels/.rels": RELS.format(
        LINK.format("rId3", "extended-properties", "docProps/app.xml")
        + LINK.format("rId1", "officeDocument", "xl/workbook.xml")
    ),
    "xl/workbook.xml": f'<workbook {MAIN} {LINKS}><sheets><sheet name="Instrucciones" sheetId="1" r:id="rId4"/>'
    '<sheet name="Personal" sheetId="2" r:id="rId5"/>'
    '<sheet name="Listas" sheetId="3" state="hidden" r:id="rId6"/></sheets></workbook>',
    "xl/_rels/workbook.xml.rels": RELS.format(
        LINK.format("rId1", "theme", "theme/theme1.xml")
        + LINK.format("rId2", "styles", "styles.xml")
        + LINK.format("rId3", "sharedStrings", "sharedStrings.xml")
        + LINK.format("rId4", "worksheet", "worksheets/sheet1.xml")
        + LINK.format("rId5", "worksheet", "worksheets/sheet2.xml")
        + LINK.format("rId6", "worksheet", "worksheets/sheet3.xml")
    ),
    "xl/sharedStrings.xml": f'<sst {MAIN} count="14" uniqueCount="14">'
    + "".join(
        f"<si><t>{text}</t></si>"
        for text in (
            *HEADERS,
            "ana.rojas",
            "Ana María",
            "Rojas Núñez",
            "Enfermera/o",
            "sí",
        )
    )
    + '<si><r><t>Pedro</t></r><r><rPr><b/></rPr><t xml:space="preserve"> Pablo</t></r>'
    '<rPh sb="0" eb="5"><t>ペドロ</t></rPh></si><si><t>Muñoz</t></si></sst>',
    "xl/worksheets/sheet1.xml": f"<worksheet {MAIN}><sheetData/></worksheet>",
    "xl/worksheets/sheet3.xml": f"<worksheet {MAIN}><sheetData/></worksheet>",
    "xl/worksheets/sheet2.xml": f'<worksheet {MAIN}><sheetData><row r="1" spans="1:7">'
    + "".join(
        f'<c r="{column}1" s="1" t="s"><v>{n}</v></c>'
        for n, column in enumerate("ABCDEFG")
    )
    + "</row>"
    '<row r="2" spans="1:8"><c r="A2" t="s"><v>7</v></c><c r="B2" t="s"><v>8</v></c>'
    '<c r="C2" t="s"><v>9</v></c><c r="E2" t="s"><v>10</v></c><c r="G2" t="s"><v>11</v></c>'
    '<c r="H2" s="1"/><c r="I2" s="1"/></row>'
    '<row r="3" spans="1:6" ht="20" customHeight="1"/>'
    '<row r="4"><c r="A4"><v>2026</v></c><c r="B4" t="s"><v>12</v></c>'
    '<c r="C4" t="s"><v>13</v></c></row></sheetData></worksheet>',
}
# As LibreOffice Calc saves it, here with inline strings: the package's own relationships first, «Personal» last, behind
# the hidden «Listas», and the sheet's target from the package's root.
LIBREOFFICE_PARTS = {
    "_rels/.rels": RELS.format(
        LINK.format("rId1", "metadata/core-properties", "docProps/core.xml")
        + LINK.format("rId3", "officeDocument", "xl/workbook.xml")
    ),
    "xl/workbook.xml": f'<workbook {MAIN} {LINKS}><sheets><sheet name="Instrucciones" sheetId="1" r:id="rId2"/>'
    '<sheet name="Listas" sheetId="2" state="hidden" r:id="rId3"/>'
    '<sheet name="Personal" sheetId="3" r:id="rId4"/></sheets></workbook>',
    "xl/_rels/workbook.xml.rels": RELS.format(
        LINK.format("rId1", "styles", "styles.xml")
        + LINK.format("rId2", "worksheet", "worksheets/sheet1.xml")
        + LINK.format("rId3", "worksheet", "worksheets/sheet2.xml")
        + LINK.format("rId4", "worksheet", "/xl/worksheets/sheet3.xml")
    ),
    "xl/worksheets/sheet1.xml": f"<worksheet {MAIN}><sheetData/></worksheet>",
    "xl/worksheets/sheet2.xml": f"<worksheet {MAIN}><sheetData/></worksheet>",
    "xl/worksheets/sheet3.xml": f"<worksheet {MAIN}><sheetData>"
    + "".join(
        f'<row r="{number}">'
        + "".join(
            f'<c r="{column}{number}" s="0" t="inlineStr"><is><t>{value}</t></is></c>'
            for column, value in zip("ABCDEFG", values)
            if value
        )
        + "</row>"
        for number, values in enumerate(
            (
                HEADERS,
                ("ana.rojas", "Ana María", "Rojas Núñez", "", "Enfermera/o", "", "sí"),
                (),
                ("2026", "Pedro Pablo", "Muñoz", "", "", "", ""),
            ),
            1,
        )
    )
    + "</sheetData></worksheet>",
}
# The people both load.
SAVED = [
    {
        "user": "ana.rojas",
        "name": "Ana María Rojas Núñez",
        "email": "",
        "cargo": "role-enfermeria",
        "team": None,
        "admin": True,
    },
    {
        "user": "2026",
        "name": "Pedro Pablo Muñoz",
        "email": "",
        "cargo": None,
        "team": None,
        "admin": False,
    },
]


# Ana's surname and email corrected; Pedro's cargo moved from Médico General, a Clínico, to Médico/a Gestor/a, a Jefatura.
CORRECTED = spreadsheet(
    "ana.rojas;Ana María;Rojas Muñoz;ana.rojas@salud.example.org;Enfermera/o;;sí",
    "pedro.munoz;Pedro;Muñoz Tapia;pedro.munoz@example.org;Médico/a Gestor/a;;",
)


class PeopleTest(InstallTest):
    """A claimed centre with its teams, where the operator uploads the people spreadsheet."""

    def setUp(self):
        super().setUp()
        self.claim()
        self.browser.request("POST", "/api/teams", TEAMS)

    def upload(self, text, encoding="utf-8"):
        return self.browser.request("POST", "/api/people", csv_file(text, encoding))

    def errors(self, text):
        """The errors an upload of `text` shows, once it loads nobody."""
        status, body = self.upload(text)
        self.assertEqual((status, body["people"]), (200, []))
        return body["errors"]

    def same_rows(self, rows):
        """What a workbook made from the downloaded one and a CSV, in UTF-8 and in Windows-1252, with these rows load,
        once the three agree: the people and the errors."""
        blank = self.download()
        text = spreadsheet(*(";".join(row) for row in rows))
        loaded = [
            self.browser.request("POST", "/api/people", upload)[1]
            for upload in (
                workbook_file(filled(blank, rows)),
                csv_file(text),
                csv_file(text, "cp1252"),
            )
        ]
        self.assertEqual(
            [(body["people"], body["errors"]) for body in loaded],
            [(loaded[0]["people"], loaded[0]["errors"])] * 3,
        )
        return loaded[0]["people"], loaded[0]["errors"]


class Planilla(InstallTest):
    """«Descargar la planilla»: once the centre is chosen and «Equipos» saved, an Excel workbook built for the centre's
    type, read here as a spreadsheet program opens it: «Instrucciones» first, «Personal» with its headers, its grey rows
    and a dropdown of the cargos, named for the centre's type, and of «sí» and «no», from the hidden «Listas»."""

    def test_before_a_centre_is_chosen_the_workbook_answers_the_centro_first_error(
        self,
    ):
        status, body = self.browser.get("/api/spreadsheet")
        self.assertEqual(
            (status, body), self.browser.request("POST", "/api/address", {})
        )
        self.assertEqual(status, 409)

    def test_the_workbook_has_instrucciones_first_then_personal_with_dropdowns_of_the_centres_cargos_and_of_si_no(
        self,
    ):
        self.browser.request("POST", "/api/centre", {"code": "999003"})
        self.browser.request("POST", "/api/teams", TEAMS)
        book = OpenedWorkbook(self.download())
        self.assertEqual(
            [(name, hidden) for name, (_, hidden) in book.sheets.items()],
            [("Instrucciones", False), ("Personal", False), ("Listas", True)],
        )
        rows = book.rows("Personal")
        self.assertEqual((rows[0], book.frozen("Personal")), (HEADERS, "A2"))
        rules = {}
        for cells, rule in book.validations("Personal").items():
            column, first, last = re.fullmatch(r"([A-Z])(\d+):\1(\d+)", cells).groups()
            self.assertEqual(int(first), len(rows) + 1, "the first row below the grey")
            self.assertGreater(int(last), 8000, cells)  # a sheet of about 8,000 people
            rules[column] = rule
        self.assertEqual(sorted(rules), list("ABCDEFG"))
        self.assertEqual([rules[column]["message"][0] for column in "ABCDEFG"], HEADERS)
        for rule in rules.values():  # Excel takes no longer an input message
            self.assertIn(len(rule["message"][1]), range(1, 256), rule["message"][0])
        cargos = [
            name
            for roles in CARGOS.values()
            for role, name in roles.items()
            if role not in RESERVED_CARGOS
        ]
        self.assertEqual(len(cargos), 36)
        self.assertEqual(
            {
                column: (rule["type"], rule["style"], rule["list"])
                for column, rule in rules.items()
                if rule["type"] != "none"
            },
            {
                "E": ("list", "stop", ("Listas", cargos)),
                "F": (
                    "list",
                    "stop",
                    (
                        "Listas",
                        [
                            "Sector Norte",
                            "Sector Sur",
                            "SOME",
                            "Farmacia",
                            "Dental",
                            "OIRS",
                            "Estadística-REM",
                        ],
                    ),
                ),
                "G": ("list", "stop", ("Listas", ["sí", "no"])),
            },
        )

    def test_with_no_sector_or_unidad_the_sector_o_unidad_list_is_empty(self):
        self.browser.request("POST", "/api/centre", {"code": "999001"})
        self.browser.request("POST", "/api/teams", {"unidades": []})
        rules = OpenedWorkbook(self.download()).validations("Personal")
        (rule,) = [r for cells, r in rules.items() if cells.startswith("F")]
        self.assertEqual((rule["type"], rule["list"][1]), ("list", [""]))

    def test_instrucciones_explains_each_column_with_an_example_row_that_loads_and_how_to_save_and_upload_it(
        self,
    ):
        self.browser.request("POST", "/api/centre", {"code": "999001"})
        self.browser.request("POST", "/api/teams", {})
        data = self.download()
        heading, *rows = OpenedWorkbook(data).rows("Instrucciones")
        columns = {row[0]: dict(zip(heading, row)) for row in rows if row[0] in HEADERS}
        self.assertEqual(list(columns), HEADERS)
        self.assertEqual(
            [columns[header]["Obligatoria"] for header in HEADERS[:6]],
            ["Sí", "Sí", "Sí", "No", "No", "No"],
        )
        self.assertTrue(
            all(
                column["Qué acepta"] and column["Ejemplo"]
                for column in columns.values()
            )
        )
        self.assertIn(
            "vacío si es del equipo directivo", columns["Sector o unidad"]["Qué acepta"]
        )
        text = " ".join(" ".join(row) for row in rows)
        for told in (
            "«Personal»",
            ".xlsx",
            "CSV",
            "«Subir la planilla completa»",
            "filas grises",
        ):
            self.assertIn(told, text)
        status, body = self.browser.request(
            "POST",
            "/api/people",
            workbook_file(
                filled(data, [[columns[header]["Ejemplo"] for header in HEADERS]])
            ),
        )
        self.assertEqual((status, len(body["people"]), body["errors"]), (200, 1, []))

    def test_the_blank_workbook_loads_nobody(self):
        self.browser.request("POST", "/api/centre", {"code": "999001"})
        self.browser.request("POST", "/api/teams", {})
        status, body = self.browser.request(
            "POST", "/api/people", workbook_file(self.download())
        )
        self.assertEqual((status, body["people"], len(body["errors"])), (200, [], 1))


class People(PeopleTest):
    """The people spreadsheet on «Equipos»: the operator downloads it blank, fills it in and uploads it; every error is
    named by its line, and the people list shows everyone the install will create. The install creates each account
    with its display name, email and groups, the first administrator's admin rights among them, and a first password
    the passwords file lists, made once."""

    def test_the_people_list_shows_everyone_the_install_will_create_with_their_cargo_matched_without_accents(
        self,
    ):
        status, body = self.upload(SPREADSHEET)
        self.assertEqual((status, body["people"], body["errors"]), (200, PEOPLE, []))
        state = self.browser.get("/api/state")[1]
        self.assertEqual((state["people"], state["errors"]), (PEOPLE, []))
        self.assertEqual(state["groups"]["role-medico"], "Médico General / de Familia")

    def test_a_csv_saved_as_windows_1252_loads_exactly_like_the_same_file_in_utf_8(
        self,
    ):
        text = (
            SPREADSHEET.removeprefix("\ufeff")
            + "luis.vera;Luis;Vera;;Kinesiólogo/a;;no\r\n"
        )
        loaded = self.upload(text, "cp1252")[1]
        self.assertEqual(loaded, self.upload(text)[1])
        self.assertEqual(len(loaded["people"]), 3)
        self.assertEqual(
            self.upload(SPREADSHEET.removeprefix("\ufeff"), "cp1252")[1]["people"],
            PEOPLE,
        )

    def test_every_error_is_named_by_its_line_in_spanish_and_the_spreadsheet_loads_nobody(
        self,
    ):
        errors = self.errors(
            spreadsheet(
                "Ana Rojas;Ana;Rojas;;;;sí",  # 2
                "luis;Luis;;;;;",  # 3
                "marta;Marta;Díaz;marta@ejemplo;;;",  # 4
                "marta;Marta;Díaz;;;;",  # 5
                "jose;José;Pérez;;Cardiólogo/a;;",  # 6
                "rosa;Rosa;Soto;;;;quizás",  # 7
                "carla;Carla;Vera;;;;;extra",  # 8
                "juan;Juan Pablo de la Santísima Trinidad;González Hernández de los Ríos y Valdivieso;;;;",  # 9
                '"ema";"Ema\nLuz";Mora;;;;',  # 10 and 11
                "tomas;Tomás;Ruiz;;;;si",
            )
        )  # 12
        self.assertEqual(
            [error.split(":")[0] for error in errors],
            [
                "Línea 2",
                "Línea 3",
                "Línea 4",
                "Línea 5",
                "Línea 6",
                "Línea 7",
                "Línea 8",
                "Línea 9",
                "Línea 10",
                "Línea 12",
            ],
        )
        for line, value in (
            (2, "«ana rojas»"),
            (4, "«marta@ejemplo»"),
            (5, "línea 4"),
            (6, "«Cardiólogo/a»"),
            (7, "«quizás»"),
            (12, "línea 2"),
        ):
            self.assertIn(
                value, next(e for e in errors if e.startswith(f"Línea {line}:")), line
            )
        self.assertEqual(self.browser.get("/api/state")[1]["people"], [])
        status, body = self.install()
        self.assertEqual(status, 409)
        self.assertIn("«Equipos»", body["error"])

    def test_a_person_of_the_directorate_in_a_sector_or_unidad_is_refused_by_line_saying_why(
        self,
    ):
        ana = ["ana.rojas", "Ana", "Rojas", "", "Enfermera/o", "Sector Norte", "sí"]
        for cargo, unit in (
            ("Secretario/a de Dirección", "Sector Norte"),
            ("secretario/a de direccion", "farmacia"),
            ("Secretario/a de Dirección", "Dirección"),  # no declared unidad
        ):
            people, errors = self.same_rows(
                [ana, ["rosa.diaz", "Rosa", "Díaz", "", cargo, unit, ""]]
            )
            self.assertEqual((people, len(errors)), ([], 1), errors)
            for told in (
                f"Línea 3: «{cargo}»",
                "equipo directivo",
                "contraseña",
                "Deja vacía la columna «Sector o unidad»",
            ):
                self.assertIn(told, errors[0])
        people, errors = self.same_rows(
            [ana, ["rosa.diaz", "Rosa", "Díaz", "", cargo, "", ""]]
        )
        self.assertEqual(
            ([(person["cargo"], person["team"]) for person in people], errors),
            (
                [
                    ("role-enfermeria", "team-norte"),
                    ("role-secretario-direccion", None),
                ],
                [],
            ),
        )

    def test_a_workbook_and_a_csv_with_the_same_rows_load_the_same_people_and_the_same_errors(
        self,
    ):
        rows = [
            [
                "ana.rojas",
                "Ana María",
                "Rojas Núñez",
                "Ana.Rojas@Example.org",
                "Enfermera/o",
                "Sector Norte",
                "sí",
            ],
            [
                "pedro.munoz",
                "Pedro",
                "Muñoz Tapia",
                "pedro.munoz@example.org",
                "medico general / de familia",
                "",
                "no",
            ],
            ["luis.vera", "Luis", "Vera", "", "", "", ""],
        ]
        self.assertEqual(
            self.same_rows(rows),
            (
                [
                    *PEOPLE,
                    {
                        "user": "luis.vera",
                        "name": "Luis Vera",
                        "email": "",
                        "cargo": None,
                        "team": None,
                        "admin": False,
                    },
                ],
                [],
            ),
        )
        people, errors = self.same_rows(
            [
                *rows,
                ["jose", "José", "Pérez", "", "Cardiólogo/a", "", ""],
                ["Rosa Soto", "Rosa", "Soto", "", "TENS – Farmacia / PNAC", "", ""],
            ]
        )
        self.assertEqual(
            ([error.split(":")[0] for error in errors], people),
            (["Línea 5", "Línea 6"], []),
        )
        self.assertIn("«Cardiólogo/a»", errors[0])

    def test_a_workbook_saved_by_excel_or_by_libreoffice_loads(self):
        for name, parts in (("Excel", EXCEL_PARTS), ("LibreOffice", LIBREOFFICE_PARTS)):
            status, body = self.browser.request(
                "POST", "/api/people", workbook_file(package(parts))
            )
            self.assertEqual(
                (status, body["people"], body["errors"]), (200, SAVED, []), name
            )

    def test_a_spreadsheet_of_about_8000_people_uploads_in_base64(self):
        status, body = self.upload(
            spreadsheet(
                *(
                    f"persona.{n:04d};Nombre Segundo Nombre;Apellido Paterno Apellido Materno;persona.{n:04d}@example.org;"
                    f"Técnico/a en Rehabilitación;;{'sí' if n == 0 else 'no'}"
                    for n in range(8000)
                )
            )
        )
        self.assertEqual((status, len(body["people"])), (200, 8000))

    def test_the_first_line_must_name_the_columns(self):
        errors = self.errors(
            "Usuario,Nombre,Apellidos,Correo,Cargo,Sector o unidad,Primer administrador\nana,Ana,Rojas,,,,sí\n"
        )
        self.assertEqual(len(errors), 1)
        self.assertTrue(errors[0].startswith("Línea 1:"), errors)

    def test_exactly_one_first_administrator_is_required(self):
        none = self.errors(spreadsheet("ana;Ana;Rojas;;;;no", "pedro;Pedro;Muñoz;;;;"))
        self.assertEqual(len(none), 1)
        self.assertIn("«Primer administrador»", none[0])
        two = self.errors(spreadsheet("ana;Ana;Rojas;;;;sí", "pedro;Pedro;Muñoz;;;;Sí"))
        self.assertEqual([error.split(":")[0] for error in two], ["Línea 3"])

    def test_the_usernames_of_the_suites_administrator_and_of_every_cargo_account_are_reserved(
        self,
    ):
        cargo = [
            account["user"]
            for account in self.browser.get("/api/state")[1]["cargo_accounts"]
        ]
        self.assertEqual(set(cargo), CARGO)
        reserved = ["admin", "Director", *cargo]
        errors = self.errors(
            spreadsheet(
                "ana;Ana;Rojas;;;;sí", *(f"{user};Ana;Rojas;;;;" for user in reserved)
            )
        )
        self.assertEqual(
            [error.split(":")[0] for error in errors],
            [f"Línea {n}" for n in range(3, 3 + len(reserved))],
        )
        for user, error in zip(reserved, errors):
            self.assertIn(f"«{user.lower()}» está reservado", error)
        self.assertIn("«Jefe/a de Sector Norte»", errors[reserved.index("jefe.norte")])

    def test_a_teams_change_reads_the_spreadsheet_again_and_instalar_waits_for_one_without_errors(
        self,
    ):
        self.upload(SPREADSHEET + "jefe.oriente;Olga;Pinto;;;;\r\n")
        status, body = self.browser.request(
            "POST",
            "/api/teams",
            {"sectors": ["Norte", "Oriente"], "programs": TEAMS["programs"]},
        )
        self.assertEqual((status, body["people"]), (200, []))
        self.assertEqual([error.split(":")[0] for error in body["errors"]], ["Línea 5"])
        self.assertIn("«jefe.oriente» está reservado", body["errors"][0])
        self.assertEqual(self.install()[0], 409)
        self.assertEqual(
            self.browser.request("POST", "/api/teams", TEAMS)[1]["errors"], []
        )
        self.assertEqual(self.install()[0], 202)

    def test_there_is_no_install_without_people(self):
        self.upload("")
        status, body = self.install()
        self.assertEqual(status, 409)
        self.assertIn("planilla del personal", body["error"])
        self.assertIsNone(self.progress())

    def test_a_spreadsheet_that_is_neither_a_workbook_nor_text_is_refused_and_changes_nothing(
        self,
    ):
        self.upload(SPREADSHEET)
        renamed = {
            **LIBREOFFICE_PARTS,
            "xl/workbook.xml": LIBREOFFICE_PARTS["xl/workbook.xml"].replace(
                "Personal", "Hoja1"
            ),
        }
        # far more than a sheet of 8,000 people unpacks to, from a few kilobytes
        swollen = {
            **LIBREOFFICE_PARTS,
            "xl/worksheets/sheet3.xml": LIBREOFFICE_PARTS["xl/worksheets/sheet3.xml"]
            + " " * (20 << 20),
        }
        for content in (
            ["ana.rojas"],
            None,
            "no es base64",
            base64.b64encode(b"\x81\x8d").decode(),
            *(
                base64.b64encode(data).decode()
                for data in (
                    b"PK\x03\x04 no es un ZIP",
                    package({"planilla.txt": "ana.rojas"}),
                    package(renamed),
                    package(swollen),
                    SPREADSHEET.encode() + b'"' + b"x" * 200_000,
                )
            ),
        ):  # a quote left open
            status, body = self.browser.request(
                "POST", "/api/people", {"file": "planilla.xlsx", "content": content}
            )
            self.assertEqual(
                (status, bool(body["error"])), (400, True), str(content)[:40]
            )
        self.assertEqual(self.browser.get("/api/state")[1]["people"], PEOPLE)

    def test_instalar_puts_each_person_in_all_staff_their_cargo_and_its_category_and_the_first_administrator_in_admin(
        self,
    ):
        self.upload(SPREADSHEET)
        self.install()
        self.until("done")
        self.assertEqual(
            {
                user: (self.suite.users[user]["name"], self.suite.users[user]["email"])
                for user in ("ana.rojas", "pedro.munoz")
            },
            {
                "ana.rojas": ("Ana María Rojas Núñez", "ana.rojas@example.org"),
                "pedro.munoz": ("Pedro Muñoz Tapia", "pedro.munoz@example.org"),
            },
        )
        self.assertEqual(
            self.member_of("ana.rojas"),
            {"admin", "all-staff", "team-norte", "cat-clinicos", "role-enfermeria"},
        )
        self.assertEqual(
            self.member_of("pedro.munoz"),
            {"all-staff", "cat-clinicos", "role-medico"},
        )

    def test_several_people_may_hold_the_pharmacists_cargo_and_each_joins_clinicos(
        self,
    ):
        self.upload(
            spreadsheet(
                "quimica.uno;Química;Uno;;Químico/a Farmacéutico/a;;sí",
                "quimico.dos;Químico;Dos;;quimico/a farmaceutico/a;;",  # typed without accents or capitals
                "quimica.tres;Química;Tres;;Químico/a Farmacéutico/a;;",
            )
        )
        self.install()
        self.until("done")
        for user in ("quimica.uno", "quimico.dos", "quimica.tres"):
            self.assertEqual(
                self.member_of(user) - {"admin"},
                {
                    "all-staff",
                    "cat-clinicos",
                    "role-quimico-farmaceutico",
                },
                user,
            )

    def test_a_person_with_a_blank_cargo_is_in_the_staff_wide_groups_alone_and_in_admin_as_the_first_administrator(
        self,
    ):
        self.upload(
            spreadsheet("ana.rojas;Ana;Rojas;;;;sí", "luis.vera;Luis;Vera;;  ;;no")
        )
        self.install()
        self.until("done")
        self.assertEqual(
            (self.member_of("ana.rojas"), self.member_of("luis.vera")),
            ({"admin", "all-staff"}, {"all-staff"}),
        )

    def test_each_sector_and_unidad_gets_a_team_group_its_jefatura_administers(self):
        """Each Team group holds the people «Sector o unidad» places in it and its jefatura, which alone administers it;
        a program has none, its jefatura administers no group and no recovery group is made."""
        self.upload(
            spreadsheet(
                "ana.rojas;Ana;Rojas;;Enfermera/o;Sector Norte;sí",
                "luis.vera;Luis;Vera;;;farmacia;",
                "olga.pinto;Olga;Pinto;;;;",
            )
        )
        self.install()
        self.until("done")
        groups = self.suite.groups
        self.assertEqual(
            {gid for gid in groups if gid.startswith("team-")}, set(TEAM_GROUPS)
        )
        self.assertEqual(
            {gid: groups[gid] for gid in ("team-norte", "team-farmacia", "team-sur")},
            {
                "team-norte": {
                    "name": "Sector Norte",
                    "members": {"ana.rojas", "jefe.norte"},
                },
                "team-farmacia": {
                    "name": "Farmacia",
                    "members": {"luis.vera", "jefe.farmacia"},
                },
                "team-sur": {"name": "Sector Sur", "members": {"jefe.sur"}},
            },
        )
        self.assertNotIn("staff-recovery", groups)
        self.assertEqual(self.member_of("olga.pinto"), {"all-staff"})
        self.assertEqual(self.suite.sub_admins, TEAM_ADMINS)

    def test_a_team_that_equipos_does_not_declare_is_refused_naming_the_row(self):
        errors = self.errors(
            spreadsheet(
                "ana;Ana;Rojas;;;;sí",
                "luis;Luis;Vera;;;Sector Oriente;",
                "olga;Olga;Pinto;;;Programa Atención Domiciliaria;",
            )
        )
        self.assertEqual(
            [error.split(":")[0] for error in errors], ["Línea 3", "Línea 4"]
        )
        self.assertIn("«Sector Oriente» no es un sector ni una unidad", errors[0])

    def test_the_passwords_file_lists_each_persons_first_password(self):
        self.upload(SPREADSHEET)
        self.install()
        self.until("done")
        passwords = self.close()[1]["passwords"]
        for person in PEOPLE:
            password = self.suite.users[person["user"]]["password"]
            self.assertIn(
                f"\n{person['name']}\n  Usuario: {person['user']}\n  Contraseña: {password}\n",
                passwords,
            )
        self.assertNotEqual(
            self.suite.users["ana.rojas"]["password"],
            self.suite.users["pedro.munoz"]["password"],
        )


class GreyRows(PeopleTest):
    """The planilla's grey rows, one per cargo account of TEAMS, and one holder per post: an upload skips each grey row
    as it came, by its content, and takes no person with a cargo a cargo account holds."""

    SECTOR = "Jefe/a de Sector (Gestión MAIS)"
    UNIT = "Jefe/a de Unidad"
    ROWS: ClassVar = [
        [user, "", "", "", cargo, place, ""]
        for user, cargo, place in (
            ("director", "Director/a de CESFAM", ""),
            ("subdirector", "Subdirector/a Médico o Jefe Técnico", ""),
            ("jefe.norte", SECTOR, "Sector Norte"),
            ("jefe.sur", SECTOR, "Sector Sur"),
            ("jefe.some", "Jefe/a de SOME", "SOME"),
            ("jefe.farmacia", "Jefe/a de Farmacia (Director/a Técnico/a)", "Farmacia"),
            ("jefe.dental", UNIT, "Dental"),
            ("jefe.oirs", UNIT, "OIRS"),
            ("jefe.estadistica-rem", UNIT, "Estadística-REM"),
            ("jefe.atencion-domiciliaria", "Jefe/a de Programa", ""),
            ("jefe.salud-mental-adulto", "Jefe/a de Programa", ""),
        )
    ]
    ANA: ClassVar = ["ana.rojas", "Ana", "Rojas", "", "Enfermera/o", "", "sí"]

    def test_personal_starts_with_one_grey_locked_row_per_cargo_account_and_takes_people_below(
        self,
    ):
        book = OpenedWorkbook(self.download())
        self.assertEqual(book.rows("Personal"), [HEADERS, *self.ROWS])
        last = 1 + len(self.ROWS)
        for row in range(2, last + 1):
            self.assertEqual(
                book.styles("Personal", row),
                (True, dict.fromkeys("ABCDEFG", ("FFD9D9D9", True))),
                row,
            )
        for row in (last + 1, 8000):
            self.assertEqual(
                book.styles("Personal", row),
                (True, dict.fromkeys("ABCDEFG", (None, False))),
                row,
            )

    def test_the_planilla_waits_for_equipos_and_is_made_from_the_teams_it_saved(self):
        with provisionador.State(self.state).change() as s:
            del s["teams"]  # as «Equipos» opens the first time
        status, body = self.browser.get("/api/spreadsheet")
        self.assertEqual((status, "«Equipos»" in body["error"]), (409, True))
        self.assertIs(self.browser.get("/api/state")[1]["teams_saved"], False)
        saved = self.browser.request(
            "POST", "/api/teams", {"unidades": ["Vacunatorio"]}
        )
        self.assertIs(saved[1]["teams_saved"], True)
        book = OpenedWorkbook(self.download())
        self.assertEqual(
            [row[0] for row in book.rows("Personal")[1:]],
            ["director", "subdirector", "jefe.vacunatorio"],
        )

    def test_the_grey_rows_are_skipped_wherever_they_are_and_none_is_required(self):
        for case, rows in (
            ("untouched", [*self.ROWS, self.ANA]),
            ("below the people", [self.ANA, *self.ROWS]),
            ("some deleted", [*self.ROWS[3:], self.ANA]),
            ("an older download, without them", [self.ANA]),
        ):
            people, errors = self.same_rows(rows)
            self.assertEqual(
                ([person["user"] for person in people], errors),
                (["ana.rojas"], []),
                case,
            )
        self.assertEqual(self.install()[0], 202)
        self.until("done")
        self.assertEqual(self.member_of("jefe.norte") & {"team-norte"}, {"team-norte"})

    def test_the_grey_rows_alone_are_no_people(self):
        people, errors = self.same_rows(self.ROWS)
        self.assertEqual((people, len(errors)), ([], 1))
        self.assertIn("no tiene personas", errors[0])
        self.assertIn("debajo de las filas grises", errors[0])

    def test_an_edited_grey_row_is_refused_naming_it(self):
        norte = self.ROWS[2]
        for column, value in (
            (1, "Luna"),
            (3, "norte@example.org"),
            (4, "Enfermera/o"),
            (4, ""),
            (5, "Sector Sur"),
            (6, "no"),
        ):
            edited = [*norte[:column], value, *norte[column + 1 :]]
            people, errors = self.same_rows([edited, self.ANA])
            self.assertEqual(people, [], edited)
            self.assertIn("Línea 2: el usuario «jefe.norte» está reservado", errors[0])
            self.assertIn("fila gris", errors[0])

    def test_a_grey_row_of_no_cargo_account_is_refused_once_naming_it(self):
        """A team «Equipos» dropped after the download, or another username typed over the row's."""
        for user, cargo, place in (
            ("jefe.oriente", self.SECTOR, "Sector Oriente"),
            ("jefa.norte", self.SECTOR, "Sector Norte"),
        ):
            people, errors = self.same_rows(
                [[user, "", "", "", cargo, place, ""], self.ANA]
            )
            self.assertEqual((people, len(errors)), ([], 1), errors)
            self.assertIn(f"Línea 2: la fila gris «{user}»", errors[0])

    def test_a_grey_row_without_its_username_is_refused_naming_its_account(self):
        people, errors = self.same_rows(
            [["", "", "", "", self.SECTOR, "Sector Norte", ""], self.ANA]
        )
        self.assertEqual(people, [])
        named = [error for error in errors if "«jefe.norte»" in error]
        self.assertEqual([error[:8] for error in named], ["Línea 2:"], errors)
        self.assertNotIn("fila gris «»", " ".join(errors))

    def test_a_person_with_a_cargo_accounts_cargo_is_refused_naming_its_grey_row(self):
        for typed, unit, named in (
            ("Director/a de CESFAM", "", ["director"]),
            ("Director/a de CESFAM", "Sector Norte", ["director"]),
            ("subdirector/a medico o jefe tecnico", "", ["subdirector"]),
            (self.SECTOR, "Sector Sur", ["jefe.sur"]),
            (self.SECTOR, "", ["jefe.norte", "jefe.sur"]),
            ("Jefe/a de SOME", "Dental", ["jefe.some"]),
            ("Jefe/a de Farmacia (Director/a Técnico/a)", "", ["jefe.farmacia"]),
            (self.UNIT, "OIRS", ["jefe.oirs"]),
            (
                "Jefe/a de Programa",
                "",
                ["jefe.atencion-domiciliaria", "jefe.salud-mental-adulto"],
            ),
        ):
            people, errors = self.same_rows(
                [*self.ROWS, self.ANA, ["luz", "Luz", "Vera", "", typed, unit, ""]]
            )
            self.assertEqual((people, len(errors)), ([], 1), errors)
            self.assertIn(f"Línea 14: el cargo «{typed}»", errors[0])
            self.assertEqual(
                [row[0] for row in self.ROWS if f"«{row[0]}»" in errors[0]], named
            )

    def test_a_cargo_accounts_cargo_that_no_declared_team_brings_is_refused_too(self):
        self.browser.request("POST", "/api/teams", {"unidades": []})
        (error,) = self.errors(
            spreadsheet("ana;Ana;Rojas;;;;sí", "luz;Luz;Vera;;Jefe/a de Programa;;")
        )
        self.assertIn("Línea 3: el cargo «Jefe/a de Programa»", error)
        self.assertIn("«Equipos»", error)


class CargoHeldBefore(UpgradeTest):
    """A person an earlier release loaded with a cargo a cargo account holds, as its uploads took it."""

    DIRECTOR = "ana;Ana;Rojas;;Director/a de CESFAM;;sí"
    GROUPS: ClassVar = {"admin", "all-staff", "cat-jefaturas", "role-director-cesfam"}

    def loaded_before(self):
        """The rows of an upload an earlier release took."""
        with provisionador.State(self.state).change() as s:
            s["spreadsheet"] = [
                [n, line.split(";")]
                for n, line in enumerate(spreadsheet(self.DIRECTOR).splitlines(), 1)
            ]
            s.pop("one_holder", None)

    def test_the_install_reintentar_and_an_upgrade_keep_their_account_and_cargo(self):
        self.claim()
        self.loaded_before()
        self.suite.down = {"address"}  # another step stops the install
        self.install()
        self.until("failed")
        self.assertEqual(self.member_of("ana"), self.GROUPS)
        self.suite.down = set()
        self.assertEqual(self.install()[0], 202)
        self.until("done")
        self.assertEqual(self.member_of("ana"), self.GROUPS)
        self.close()
        self.stop()
        self.upgrading()
        self.until("done")
        self.assertEqual(self.member_of("ana"), self.GROUPS)
        state = self.browser.get("/api/state")[1]
        self.assertEqual((state["errors"], state["teams_saved"]), ([], True))

    def test_the_next_upload_is_held_to_one_holder_per_post(self):
        self.claim()
        self.loaded_before()
        self.assertEqual(self.browser.get("/api/state")[1]["errors"], [])
        body = self.browser.request(
            "POST", "/api/people", csv_file(spreadsheet(self.DIRECTOR))
        )[1]
        self.assertEqual((body["people"], len(body["errors"])), ([], 1))
        self.assertIn("«director»", body["errors"][0])


class DirectorateInATeam(UpgradeTest):
    """A server where an administrator put a person of the directorate in a sector's or unidad's Team group in «Cuentas»:
    an upgrade leaves them there and tells the administrators once."""

    PLACED: ClassVar = {
        "all-staff",
        "cat-administrativos",
        "role-secretario-direccion",
        "team-farmacia",
    }

    def test_an_upgrade_leaves_them_in_it_and_tells_the_administrators_once(self):
        self.installed()
        for group in self.PLACED:
            self.suite.groups[group]["members"].add("rosa.diaz")
        self.assertEqual(self.suite.notified, [])
        self.upgraded()
        self.assertEqual(self.member_of("rosa.diaz"), self.PLACED)
        ((subject, message),) = self.suite.notified
        self.assertIn("equipo directivo", subject)
        self.assertIn("rosa.diaz (Farmacia)", message)
        self.assertIn("«Cuentas»", message)
        self.upgraded()
        self.assertEqual(len(self.suite.notified), 1)
        self.suite.groups["team-some"]["members"].add("rosa.diaz")
        self.upgraded()  # an administrator placed them in another one since
        self.assertIn("rosa.diaz (SOME, Farmacia)", self.suite.notified[1][1])
        self.assertEqual(len(self.suite.notified), 2)

    def test_a_notice_nextcloud_refuses_waits_for_the_next_upgrade_and_stops_nothing(
        self,
    ):
        self.installed()
        for group in self.PLACED:
            self.suite.groups[group]["members"].add("rosa.diaz")
        with mock.patch.object(
            self.suite, "notify", side_effect=provisionador.Unreachable("no")
        ):
            self.upgraded()
        self.assertEqual(self.suite.notified, [])
        self.upgraded()
        self.assertEqual(len(self.suite.notified), 1)

    def test_an_upgrade_tells_nothing_of_a_directorate_in_no_sector_or_unidad(self):
        self.installed()
        for group in self.PLACED - {"team-farmacia"}:
            self.suite.groups[group]["members"].add("rosa.diaz")
        self.upgraded()
        self.assertEqual(self.suite.notified, [])


class PeopleChanges(PeopleTest):
    """From «Instalar» until «Listo», «Equipos» takes a corrected spreadsheet and «Retirar», and «Reintentar» applies
    them: names, emails and cargos follow the spreadsheet, a moved person leaves the old cargo's and category's groups,
    and a retired person's account is disabled and in no managed group, kept with its files and shares; a dropped person
    listed again is enabled. Only the groups the install manages change, and no password does. Of what an administrator
    changes in Nextcloud, the end-of-install check flags only a listed person's disabled account the install made; at
    «Listo», Nextcloud's Users page owns the people."""

    def setUp(self):
        super().setUp()
        self.upload(SPREADSHEET)

    def retire(self, *users):
        return self.browser.request("POST", "/api/retire", {"users": list(users)})

    def until_people(self):
        """«Instalar», held at its end-of-install check while the suite does not answer at its name: every account
        exists."""
        self.suite.answering = False
        self.install()
        self.until_checked("Dirección de la suite")

    def reintentar(self):
        """The suite answers: the end-of-install check finds the people changed, and «Reintentar» applies them."""
        self.suite.answering = True
        self.assertEqual(
            self.steps(self.until("failed"))[PEOPLE_STEP], ("failed", CHANGED)
        )
        self.install()
        return self.until("done")

    def passwords(self):
        return {
            user: self.suite.users[user]["password"]
            for user in ("ana.rojas", "pedro.munoz")
        }

    def test_a_corrected_spreadsheet_updates_names_emails_and_cargos_and_a_moved_person_leaves_the_old_cargo(
        self,
    ):
        self.until_people()
        first = self.passwords()
        self.suite.groups["comite-calidad"] = {
            "name": "Comité de Calidad",
            "members": {"pedro.munoz"},
        }  # an admin's
        status, body = self.upload(CORRECTED)
        self.assertEqual((status, body["errors"]), (200, []))
        self.reintentar()
        ana = self.suite.users["ana.rojas"]
        self.assertEqual(
            (ana["name"], ana["email"]),
            ("Ana María Rojas Muñoz", "ana.rojas@salud.example.org"),
        )
        self.assertEqual(
            self.member_of("pedro.munoz"),
            {
                "all-staff",
                "cat-jefaturas",
                "role-medico-gestor",
                "comite-calidad",
            },
        )
        self.assertEqual(self.passwords(), first)
        passwords = self.close()[1]["passwords"]
        self.assertIn(
            f"\nAna María Rojas Muñoz\n  Usuario: ana.rojas\n  Contraseña: {first['ana.rojas']}\n",
            passwords,
        )
        self.assertNotIn("Rojas Núñez", passwords)

    def test_a_display_name_that_starts_with_a_dash_is_set_as_written(self):
        self.until_people()
        self.upload(SPREADSHEET.replace(";Ana María;", ";-Ana María;"))
        self.reintentar()
        self.assertEqual(
            self.suite.users["ana.rojas"]["name"], "-Ana María Rojas Núñez"
        )

    def test_a_change_while_the_install_runs_holds_listo_until_reintentar_applies_it(
        self,
    ):
        """The install applies the people as they were when «Instalar» was pressed."""
        self.suite.release.clear()
        self.install()
        self.until_step("Inicio de la suite", "running")
        status, body = self.retire("pedro.munoz")
        self.assertEqual((status, body["retired"]), (200, ["pedro.munoz"]))
        self.suite.release.set()
        install = self.until("failed")
        self.assertEqual(self.steps(install)[PEOPLE_STEP], ("failed", CHANGED))
        self.assertEqual(self.named(install, "failed"), {PEOPLE_STEP})
        self.assertTrue(self.suite.users["pedro.munoz"]["enabled"])
        first = self.passwords()
        self.suite.groups["comite-calidad"] = {
            "name": "Comité de Calidad",
            "members": {"pedro.munoz"},
        }  # an admin's
        self.install()
        self.until("done")
        self.assertEqual(
            (self.suite.users["pedro.munoz"]["enabled"], self.member_of("pedro.munoz")),
            (False, {"comite-calidad"}),
            "disabled and in no managed group, the account and its files kept",
        )
        self.assertEqual(self.passwords(), first)
        self.assertNotIn("user:delete", {command[0] for command in self.suite.commands})

    def test_a_change_while_the_people_step_runs_logs_its_failure(self):
        ran, posted = threading.Event(), threading.Event()
        real = people.run

        # No seam reaches the window inside the people step: wrap the real step.
        def run(context):
            found = real(context)
            ran.set()
            posted.wait(10)
            return found

        with mock.patch.object(people, "run", run):
            self.install()
            self.assertTrue(ran.wait(10))
            self.assertEqual(self.retire("pedro.munoz")[0], 200)
            posted.set()
            install = self.until("failed")
        self.assertEqual(self.steps(install)[PEOPLE_STEP], ("failed", CHANGED))
        texts = self.texts(install)
        self.assertEqual(
            texts.count(f"Paso «{PEOPLE_STEP}»: no se completó. {CHANGED}"), 1
        )
        self.assertNotIn(f"Paso «{PEOPLE_STEP}»: completado.", texts)

    def test_a_change_while_the_people_check_runs_holds_listo_until_reintentar_applies_it(
        self,
    ):
        """The change lands once the people step's check read «Equipos», before the runner records what it found."""
        self.until_people()
        read, posted = threading.Event(), threading.Event()
        real = people.check

        # No seam reaches the window inside the people check: wrap the real check.
        def check(context):
            found = real(context)
            read.set()
            posted.wait(10)
            return found

        with mock.patch.object(people, "check", check):
            self.suite.answering = True
            self.assertTrue(read.wait(10))
            self.assertEqual(self.retire("pedro.munoz")[0], 200)
            posted.set()
            self.assertEqual(
                self.steps(self.until("failed"))[PEOPLE_STEP], ("failed", CHANGED)
            )
        self.install()
        self.until("done")
        self.assertEqual(
            (self.suite.users["pedro.munoz"]["enabled"], self.member_of("pedro.munoz")),
            (False, set()),
        )

    def test_a_retired_person_stays_retired_when_the_people_step_runs_again(self):
        self.retire("pedro.munoz")
        self.until_people()
        retired = (
            self.suite.users["pedro.munoz"]["enabled"],
            self.member_of("pedro.munoz"),
        )
        self.assertEqual(
            retired,
            (False, set()),
            "retired before «Instalar», the account is made disabled",
        )
        self.upload(CORRECTED)
        self.reintentar()
        self.assertEqual(
            (self.suite.users["pedro.munoz"]["enabled"], self.member_of("pedro.munoz")),
            retired,
        )
        self.assertEqual(
            self.suite.users["ana.rojas"]["email"], "ana.rojas@salud.example.org"
        )
        self.assertEqual(self.browser.get("/api/state")[1]["retired"], ["pedro.munoz"])

    def test_moving_the_first_administrator_takes_the_old_one_out_of_admin_and_retiring_them_out_of_every_group(
        self,
    ):
        self.suite.down = {"address"}  # another step stops the install
        self.install()
        self.until("failed")
        self.upload(
            spreadsheet(
                "ana.rojas;Ana María;Rojas Núñez;ana.rojas@example.org;Enfermera/o;;",
                "pedro.munoz;Pedro;Muñoz Tapia;pedro.munoz@example.org;Médico General / de Familia;;sí",
            )
        )
        self.install()
        self.until("failed")
        self.assertNotIn("admin", self.member_of("ana.rojas"))
        self.assertIn("admin", self.member_of("pedro.munoz"))
        self.assertEqual(self.retire("ana.rojas")[0], 200)
        self.suite.down = set()
        self.install()
        self.until("done")
        self.assertEqual(
            (self.suite.users["ana.rojas"]["enabled"], self.member_of("ana.rojas")),
            (False, set()),
        )

    def test_a_corrected_spreadsheet_that_drops_a_person_whose_account_the_install_made_retires_them(
        self,
    ):
        self.until_people()
        self.suite.groups["comite-calidad"] = {
            "name": "Comité de Calidad",
            "members": {"pedro.munoz"},
        }  # an admin's
        status, body = self.upload(spreadsheet("ana.rojas;Ana;Rojas;;Enfermera/o;;sí"))
        self.assertEqual(
            (status, body["dropped"]),
            (200, [{"user": "pedro.munoz", "name": "Pedro Muñoz Tapia"}]),
        )
        self.reintentar()
        self.assertEqual(
            (self.suite.users["pedro.munoz"]["enabled"], self.member_of("pedro.munoz")),
            (False, {"comite-calidad"}),
        )

    def test_a_dropped_person_listed_again_is_enabled_in_their_teams_unless_retirar_retired_them(
        self,
    ):
        listed = SPREADSHEET + "luis.vera;Luis;Vera Soto;;Kinesiólogo/a;;\r\n"
        self.upload(listed)
        self.retire("luis.vera")
        self.until_people()
        teams = self.member_of("pedro.munoz")
        self.upload(spreadsheet("ana.rojas;Ana;Rojas;;Enfermera/o;;sí"))
        self.suite.answering = True
        self.until("failed")
        self.suite.answering = False
        self.install()
        self.until_checked("Dirección de la suite")
        self.assertEqual(
            [
                self.suite.users[user]["enabled"]
                for user in ("pedro.munoz", "luis.vera")
            ],
            [False, False],
        )
        self.upload(listed)
        self.reintentar()
        self.assertEqual(
            (self.suite.users["pedro.munoz"]["enabled"], self.member_of("pedro.munoz")),
            (True, teams),
        )
        self.assertEqual(
            (self.suite.users["luis.vera"]["enabled"], self.member_of("luis.vera")),
            (False, set()),
        )

    def test_a_dropped_person_who_never_got_an_account_is_forgotten(self):
        self.upload(SPREADSHEET + "luis.vera;Luis;Vera;;Kinesiólogo/a;;\r\n")
        self.upload(SPREADSHEET)
        self.install()
        self.until("done")
        self.assertEqual(self.browser.get("/api/state")[1]["dropped"], [])
        self.assertNotIn("luis.vera", self.suite.users)
        self.assertFalse(
            [command for command in self.suite.commands if "luis.vera" in command]
        )

    def test_an_account_made_later_in_nextcloud_and_not_in_the_spreadsheet_is_untouched(
        self,
    ):
        self.until_people()
        self.suite.add_user("rosa.soto", "Rosa Soto", "contraseña de Rosa")
        for group in ("all-staff", "cat-tecnicos"):
            self.suite.groups[group]["members"].add("rosa.soto")
        self.upload(CORRECTED)
        self.assertEqual(self.browser.get("/api/state")[1]["dropped"], [])
        self.reintentar()
        self.assertEqual(
            (self.suite.users["rosa.soto"]["enabled"], self.member_of("rosa.soto")),
            (True, {"all-staff", "cat-tecnicos"}),
        )
        self.assertEqual(
            (self.suite.users["director"]["enabled"], self.member_of("director")),
            (
                True,
                {
                    "role-director-cesfam",
                    "cat-jefaturas",
                    "all-staff",
                    "cargo-accounts",
                },
            ),
            "a cargo account stays",
        )

    def test_retirar_takes_people_the_list_shows_and_never_the_first_administrator(
        self,
    ):
        for users in ("pedro.munoz", [], ["nadie"], [3]):
            status, body = self.browser.request("POST", "/api/retire", {"users": users})
            self.assertEqual(status, 400, users)
            self.assertTrue(body["error"], users)
        status, body = self.retire("pedro.munoz", "ana.rojas")
        self.assertEqual(status, 409)
        self.assertIn("Ana María Rojas Núñez", body["error"])
        self.assertEqual(self.browser.get("/api/state")[1]["retired"], [])
        self.retire("pedro.munoz")
        errors = self.errors(
            spreadsheet("ana.rojas;Ana;Rojas;;;;", "pedro.munoz;Pedro;Muñoz;;;;sí")
        )
        self.assertEqual([error.split(":")[0] for error in errors], ["Línea 3"])
        self.assertIn("«pedro.munoz»", errors[0])

    def test_reintentar_answers_409_while_the_spreadsheet_has_errors(self):
        self.suite.down = {"address"}  # another step stops the install
        self.install()
        self.assertEqual(self.steps(self.until("failed"))[PEOPLE_STEP], ("green", None))
        self.upload(spreadsheet("ana.rojas;Ana;Rojas;;Cardiólogo/a;;sí"))
        self.assertEqual(self.steps(self.progress())[PEOPLE_STEP], ("failed", CHANGED))
        status, body = self.install()
        self.assertEqual(status, 409)
        self.assertIn("«Equipos»", body["error"])
        self.suite.down = set()
        self.upload(CORRECTED)
        self.assertEqual(self.install()[0], 202)
        self.until("done")
        self.assertEqual(
            self.suite.users["ana.rojas"]["email"], "ana.rojas@salud.example.org"
        )

    def test_the_end_of_install_check_does_not_flag_people_added_or_changed_later_in_nextcloud(
        self,
    ):
        self.until_people()
        ana = self.suite.users["ana.rojas"]
        ana.update(name="Ana Rojas", email="ana@example.org")
        self.suite.groups["role-medico"]["members"].discard("pedro.munoz")
        self.suite.groups["role-medico-oftalmologo"]["members"].add("pedro.munoz")
        self.suite.add_user("rosa.soto", "Rosa Soto", "contraseña de Rosa")
        self.suite.groups["all-staff"]["members"].add("rosa.soto")
        self.suite.answering = True
        self.until("done")
        self.assertEqual((ana["name"], ana["email"]), ("Ana Rojas", "ana@example.org"))
        self.assertEqual(
            self.member_of("pedro.munoz"),
            {"all-staff", "cat-clinicos", "role-medico-oftalmologo"},
        )

    def test_the_end_of_install_check_flags_a_listed_persons_disabled_account_and_reintentar_enables_it(
        self,
    ):
        self.retire("pedro.munoz")
        self.upload(SPREADSHEET + "luis.vera;Luis;Vera Soto;;Kinesiólogo/a;;\r\n")
        self.until_people()
        self.suite.users["luis.vera"]["enabled"] = False
        self.suite.answering = True
        self.assertEqual(
            self.steps(self.until("failed"))[PEOPLE_STEP],
            ("failed", people.MISSING.format("luis.vera")),
        )
        self.install()
        self.until("done")
        self.assertEqual(
            [
                self.suite.users[user]["enabled"]
                for user in ("luis.vera", "pedro.munoz")
            ],
            [True, False],
        )

    def test_a_listed_persons_disabled_account_the_install_did_not_make_stays_disabled_and_listo_follows(
        self,
    ):
        self.suite.add_user("pedro.munoz", "Pedro Muñoz Tapia", "contraseña de Pedro")
        self.suite.users["pedro.munoz"]["enabled"] = False
        self.install()
        self.until("done")
        self.assertFalse(self.suite.users["pedro.munoz"]["enabled"])
        self.assertNotIn(
            "pedro.munoz",
            self.close()[1]["passwords"],
        )

    def test_at_listo_the_people_stay_as_they_are_for_nextclouds_users_page(self):
        self.install()
        self.until("done")
        for status, body in (
            self.upload(spreadsheet("luis;Luis;Vera;;;;sí")),
            self.retire("pedro.munoz"),
        ):
            self.assertEqual(status, 409)
            self.assertIn("«Cuentas»", body["error"])
        state = self.browser.get("/api/state")[1]
        self.assertEqual((state["people"], state["retired"]), (PEOPLE, []))


class Recording(InstallTest):
    """Talk recording is on, with the components, on a server with the bootstrap's floors plus one recording (about 2
    cores and a 2 GiB browser), and off on any other: the operator has nothing to choose, and «Revisar» lists it when
    it is on. The fake's server is the bootstrap's minimum until a test changes it."""

    FLOORS = bootstrap_floors()
    CPU: ClassVar[dict] = {
        "x86_64": True,
        "avx2": True,
    }  # a CPU the Model needs, as «IA» demands it
    THRESHOLD: ClassVar[dict] = {key: least + 2 for key, least in FLOORS.items()}

    def switched(self, cpus, memory_gib):
        """The optional containers AIO runs once «Instalar» finished on a server with these cores and memory."""
        self.suite.machine = {
            **self.suite.machine,
            "cpus": cpus,
            "memory_gib": memory_gib,
        }
        self.claim()
        self.install()
        self.until("done")
        return self.suite.switched

    def test_the_fake_server_is_the_bootstrap_minimum_which_does_not_record(self):
        self.assertEqual(self.suite.machine, {**self.FLOORS, **self.CPU})
        self.assertEqual(self.switched(**self.FLOORS), COMPONENTS)

    def test_a_server_at_the_threshold_records_talk_calls(self):
        self.assertEqual(
            self.switched(**self.THRESHOLD), COMPONENTS | {"talk-recording"}
        )

    def test_a_server_one_core_short_does_not(self):
        short = {**self.THRESHOLD, "cpus": self.THRESHOLD["cpus"] - 1}
        self.assertEqual(self.switched(**short), COMPONENTS)

    def test_a_server_one_gib_short_does_not(self):
        short = {**self.THRESHOLD, "memory_gib": self.THRESHOLD["memory_gib"] - 1}
        self.assertEqual(self.switched(**short), COMPONENTS)

    def test_a_limited_container_does_not_record_though_its_host_has_the_memory(self):
        """The recording threshold follows the port's memory reading: a container limited below it does not
        record, whatever its host's memory."""
        self.suite.machine = {
            **self.THRESHOLD,
            "memory_gib": self.THRESHOLD["memory_gib"] + 4,
            "limit_gib": self.THRESHOLD["memory_gib"] - 1,
        }
        self.claim()
        self.install()
        self.until("done")
        self.assertEqual(self.suite.switched, COMPONENTS)

    def test_revisar_lists_recording_only_on_a_server_that_records(self):
        self.claim()
        for cpus, listed in (
            (self.THRESHOLD["cpus"], True),
            (self.THRESHOLD["cpus"] - 1, False),
        ):
            self.suite.machine = {**self.THRESHOLD, "cpus": cpus}
            self.assertEqual(
                "Grabador de Talk" in self.browser.get("/api/state")[1]["components"],
                listed,
                cpus,
            )


class LocalAI(UpgradeTest):
    """«IA», the optional install step, off by default and changeable once «Instalar» was pressed, the one row
    «Revisar» offers: one choice installs every piece — our «ollama»
    community container with the GPU the suite port found, one request at a time under a memory cap derived from the
    server's memory, the chosen Model — of the release's list, the operator's pick of the ones the fit rule allows or
    the preselected one, E2B — pulled at its pinned digest, Nextcloud's OpenAI-compatible connector pointed at it, tuned for long documents, and the app after it with the Cargo list in its app config, so the suite has a
    text-generation provider. On a server with the Speech model's floor of memory, its «speech» community container
    runs beside Ollama's and the connector gains its speech address and model; below it, the step skips it and the
    install summary says why. Off, the containers stop, the connector and the app are disabled — the app keeps its
    data — and the model's volume stays."""

    def test_revisar_offers_it_off_and_says_which_gpu_it_found(self):
        self.claim()
        for gpu, found in (
            (None, "ninguna GPU"),
            (nvidia(), "una GPU NVIDIA"),
            (amd(), "una GPU AMD (sin probar)"),
            (intel(), "una GPU Intel (sin probar)"),
            (
                {"vendor": "nvidia-unready", "memory_gib": 0},
                # may: the kernel's own driver gives the engine a render device all the same
                "pero le falta su controlador o el NVIDIA Container Toolkit: sin eso, «IA» puede quedar en el procesador",
            ),
        ):
            self.suite.found_gpu = gpu
            ai = self.browser.get("/api/state")[1]["ai"]
            self.assertEqual(ai["chosen"], False, gpu)
            self.assertIn(found, ai["gpu"])
            self.assertEqual("sin probar" in ai["gpu"], gpu in (amd(), intel()))
            # No optional app «IA» any more: the one row carries the choice, and it says what it installs.
            self.assertNotIn(IA_APP, self.chosen())

    def test_revisar_says_whether_this_server_fits_and_whether_speech_will_run(self):
        """Before «Instalar», the row says whether this server can run «IA» and why not, and whether the Speech
        model will run and why: the choice cannot be made on a server below the minimum."""
        self.claim()
        self.suite.machine.update(memory_gib=local_ai.SPEECH_MEMORY_GIB)
        ai = self.browser.get("/api/state")[1]["ai"]
        self.assertEqual(ai["fits"], True)
        self.assertEqual(ai["speech"], {"on": True, "reason": local_ai.SPEECH_YES})
        self.suite.machine.update(memory_gib=local_ai.SPEECH_MEMORY_GIB - 1)
        ai = self.browser.get("/api/state")[1]["ai"]
        self.assertEqual(ai["speech"]["on"], False)
        self.assertEqual(
            ai["speech"]["reason"],
            local_ai.SPEECH_NO.format(
                local_ai.SPEECH_MEMORY_GIB - 1, local_ai.SPEECH_MEMORY_GIB
            ),
        )
        for below in (
            {"memory_gib": 11},
            {"memory_gib": 16, "avx2": False},
            {"memory_gib": 16, "x86_64": False},
        ):
            self.suite.machine.update(below)
            ai = self.browser.get("/api/state")[1]["ai"]
            self.assertEqual(ai["fits"], False, below)
            self.assertEqual(ai["reason"], local_ai.TOO_SMALL, below)
            self.assertNotIn("speech", ai, below)
            status, body = self.browser.request("POST", "/api/ai", {"on": True})
            self.assertEqual((status, body["error"]), (409, local_ai.TOO_SMALL), below)
            # Turning it off is never refused, even below the minimum.
            status, body = self.browser.request("POST", "/api/ai", {"on": False})
            self.assertEqual(status, 200, below)
        self.assertFalse(self.browser.get("/api/state")[1]["ai"]["chosen"])

    def test_revisar_lists_the_models_the_fit_rule_allows_and_preselects_e2b_on_cpu(
        self,
    ):
        """Before «Instalar», the row lists the Models the fit rule allows for this server, each with its
        download size, and marks the preselected one: a CPU-only server is offered E2B and E4B alone — never the
        GPU-only Qwen 3.5 9B or Gemma 4 12B — with E2B preselected at every memory the rule allows, and no word
        on graphics cards; speech comes first, so at its floor E4B no longer fits beside the Speech model's cap and
        the row keeps offering E2B with speech on."""
        self.claim()
        for memory_gib, offered in (
            (local_ai.MINIMUM_SERVER_GIB, [("gemma4:e2b", "Gemma 4 E2B", 4.6)]),
            (
                16,
                [
                    ("gemma4:e2b", "Gemma 4 E2B", 4.6),
                    ("gemma4:e4b", "Gemma 4 E4B", 6.6),
                ],
            ),
            (
                24,
                [
                    ("gemma4:e2b", "Gemma 4 E2B", 4.6),
                    ("gemma4:e4b", "Gemma 4 E4B", 6.6),
                ],
            ),
            (
                32,
                [
                    ("gemma4:e2b", "Gemma 4 E2B", 4.6),
                    ("gemma4:e4b", "Gemma 4 E4B", 6.6),
                ],
            ),
            (local_ai.SPEECH_MEMORY_GIB, [("gemma4:e2b", "Gemma 4 E2B", 4.6)]),
            # Beside the reader, one GiB over each floor is still short of E4B.
            (local_ai.MINIMUM_SERVER_GIB + 1, [("gemma4:e2b", "Gemma 4 E2B", 4.6)]),
            (local_ai.SPEECH_MEMORY_GIB + 1, [("gemma4:e2b", "Gemma 4 E2B", 4.6)]),
        ):
            with self.subTest(memory_gib):
                self.suite.machine.update(memory_gib=memory_gib)
                ai = self.browser.get("/api/state")[1]["ai"]
                self.assertEqual(
                    [(m["model"], m["name"], m["download_gb"]) for m in ai["models"]],
                    offered,
                )
                self.assertEqual(
                    [m["name"] for m in ai["models"] if m["picked"]], ["Gemma 4 E2B"]
                )
                self.assertEqual([m for m in ai["models"] if "note" in m], [])

    def test_revisar_offers_a_dedicated_gpu_the_models_its_memory_holds_as_untested_and_preselects_e2b(
        self,
    ):
        """NVIDIA's, AMD's or Intel's: beside the CPU's E2B and E4B, the larger Models whose need fits in the GPU's
        memory are offered — each need at its edge — and E2B is preselected all the same: every other one says that
        APS Conecta has not tested it on a card. A GPU too small for any Model gives the CPU's list, and so do one
        whose memory cannot be read, which the suite port reports as 0, and none: integrated graphics, which it
        reports as none."""
        self.claim()
        cpu, qwen, both = (
            ["gemma4:e2b", "gemma4:e4b"],
            ["gemma4:e2b", "gemma4:e4b", "qwen3.5:9b"],
            ["gemma4:e2b", "gemma4:e4b", "qwen3.5:9b", "gemma4:12b"],
        )
        for server, gpu_gib, offered in (
            (32, None, cpu),
            (32, 0, cpu),
            (32, 4, cpu),
            (32, 5, cpu),
            (32, 6, cpu),
            (32, 7, qwen),
            (32, 8, both),
            (32, 24, both),
            # The server's own memory only has to hold the suite, and speech when it runs.
            (local_ai.MINIMUM_SERVER_GIB, 24, both),
            (local_ai.SPEECH_MEMORY_GIB, 7, qwen),
        ):
            for dedicated in (nvidia, amd, intel):
                with self.subTest((server, gpu_gib, dedicated.__name__)):
                    self.suite.machine.update(memory_gib=server)
                    self.suite.found_gpu = (
                        None if gpu_gib is None else dedicated(gpu_gib)
                    )
                    models = self.browser.get("/api/state")[1]["ai"]["models"]
                    self.assertEqual([m["model"] for m in models], offered)
                    self.assertEqual(
                        [m["model"] for m in models if m["picked"]], ["gemma4:e2b"]
                    )
                    self.assertEqual(
                        {m["model"]: m["note"] for m in models if "note" in m},
                        dict.fromkeys(
                            offered[1:] if gpu_gib is not None else (),
                            "APS Conecta no lo ha probado en una tarjeta gráfica.",
                        ),
                    )

    def test_the_summary_says_where_ollama_runs_the_model_and_no_answer_never_stops_ia(
        self,
    ):
        """The card is there in every case: what counts is what Ollama did with it."""
        self.suite.found_gpu = intel(8)
        for placed, said in (
            ("all", "el modelo corre en la tarjeta gráfica."),
            ("part", "en parte en la tarjeta gráfica y en parte en el procesador."),
            ("none", "el modelo corre en el procesador."),
            (None, "no se pudo comprobar"),
        ):
            with self.subTest(placed):
                self.suite.placed = placed
                install = (
                    self.closed_and_upgraded()
                    if self.suite.pulls
                    else self.on(memory_gib=16)
                )
                self.assertEqual(self.steps(install)["IA"], ("green", None))
                places = [
                    text
                    for text in self.texts(install)
                    if text in local_ai.PLACES.values()
                ]
                self.assertIn(said, places[-1])  # the log keeps the earlier runs'

    def test_the_model_is_loaded_before_ollama_is_asked_where_it_runs(self):
        """A Model Ollama has not loaded has no place yet; one it cannot load leaves «IA» on, its place unknown."""
        self.suite.mute.add(threaded(PIN["model"]))
        install = self.on(memory_gib=16)
        self.assertEqual(self.steps(install)["IA"], ("green", None))
        self.assertIn(local_ai.PLACES[None], self.texts(install))

    def test_a_dedicated_gpu_of_another_vendor_reaches_the_engine_with_the_model_picked_for_it(
        self,
    ):
        self.suite.found_gpu = intel(8)
        install = self.on(memory_gib=16, model=GPU_ONLY["model"])
        self.assertEqual(self.steps(install)["IA"], ("green", None))
        self.assertEqual(
            self.suite.ollama,
            {
                "gpu": "intel",
                "memory_gib": 16
                - bootstrap_floors()["memory_gib"]
                - local_ai.SPEECH_CAP_GIB,
                "loaded": 1,
            },
        )
        self.assertEqual(self.suite.pulls, [GPU_ONLY["model"]])

    def test_a_server_that_gains_an_amd_gpu_keeps_one_engine_and_its_models(self):
        """The upgrade runs the step again on the server it finds: the engine is given the card, there is one engine
        before and after, and what Ollama holds is not pulled again."""
        self.on(memory_gib=16)
        ollama = [("nextcloud-aio-ollama", "IA (Ollama)", "running")]
        self.assertEqual(self.suite.ollama["gpu"], None)
        self.suite.found_gpu = amd(4)
        install = self.closed_and_upgraded()
        self.assertEqual(self.steps(install)["IA"], ("green", None))
        self.assertEqual(self.suite.ollama["gpu"], "amd")
        engines = [
            c for c in self.suite.containers() if c["id"] == "nextcloud-aio-ollama"
        ]
        self.assertEqual([(c["id"], c["name"], c["state"]) for c in engines], ollama)
        self.assertEqual(self.suite.pulls, [PIN["model"], VECTORS["model"]])
        self.assertEqual(self.suite.pulled[PIN["model"]], PIN["digest"])

    def test_the_model_download_shows_its_progress_in_the_log(self):
        size = PIN["download_gb"] * 10**9
        self.suite.pull_bytes = [size * part for part in (0.05, 0.42, 0.47, 1.01)]
        install = self.on(memory_gib=local_ai.SPEECH_MEMORY_GIB)
        pulled = [
            t for t in self.texts(install) if t.startswith("«IA»: descarga del modelo")
        ]
        self.assertEqual(
            pulled,
            [
                local_ai.PULLED.format(PIN["model"], 40),
                local_ai.PULLED.format(PIN["model"], 100),
            ],
        )

    def test_a_cut_download_is_tried_again_without_the_operator(self):
        self.suite.pull_failures = local_ai.PULL_TRIES - 1
        with mock.patch.object(local_ai, "PULL_PAUSE", 0):
            install = self.on(memory_gib=16)
        self.assertEqual(self.steps(install)["IA"], ("green", None))
        self.assertEqual(self.suite.pulls, [PIN["model"], VECTORS["model"]])
        retries = self.texts(install).count(local_ai.PULL_RETRY.format(PIN["model"]))
        self.assertEqual(retries, local_ai.PULL_TRIES - 1)

    def test_a_cut_image_pull_of_the_ai_container_is_tried_again_without_the_operator(
        self,
    ):
        self.suite.switch_failures = local_ai.PULL_TRIES - 1
        with mock.patch.object(local_ai, "PULL_PAUSE", 0):
            install = self.on(memory_gib=16)
        self.assertEqual(self.steps(install)["IA"], ("green", None))
        self.assertEqual(self.suite.pulls, [PIN["model"], VECTORS["model"]])
        retries = self.texts(install).count(local_ai.SWITCH_RETRY)
        self.assertEqual(retries, local_ai.PULL_TRIES - 1)

    def test_a_download_that_keeps_failing_ends_the_step_and_reintentar_runs_it_again(
        self,
    ):
        self.suite.pull_failures = local_ai.PULL_TRIES
        with mock.patch.object(local_ai, "PULL_PAUSE", 0):
            self.suite.machine.update(memory_gib=16)
            self.claim()
            self.browser.request("POST", "/api/ai", {"on": True})
            self.install()
            failed = self.until("failed")
        status, reason = self.steps(failed)["IA"]
        self.assertEqual(status, "failed")
        self.assertIn("descargar el modelo", reason)
        self.assertEqual(self.suite.pulls, [])
        self.install()
        self.assertEqual(self.steps(self.until("done"))["IA"], ("green", None))
        self.assertEqual(self.suite.pulls, [PIN["model"], VECTORS["model"]])

    def test_the_real_pull_streams_every_layers_bytes_with_no_time_limit(self):
        stream = io.StringIO(
            '{"status":"pulling a","digest":"a","total":200,"completed":50}\n'
            '{"status":"pulling a","digest":"a","total":200,"completed":200}\n'
            '{"status":"pulling b","digest":"b","total":900,"completed":100}\n'
            '{"status":"success"}\n'
        )
        run = mock.MagicMock()
        run.__enter__.return_value = run
        run.stdout, run.returncode = stream, 0
        heard = []
        with mock.patch("suite.subprocess.Popen", return_value=run) as popen:
            Suite.__new__(Suite).pull("gemma4:e2b", heard.append)
        self.assertEqual(heard, [50, 200, 300])
        self.assertNotIn("--max-time", popen.call_args.args[0])
        self.assertEqual(popen.call_args.kwargs.get("timeout"), None)

    def pull_stream(self, text):
        """What `Suite.pull` raises on a stream that exits 0 and prints `text`."""
        run = mock.MagicMock()
        run.__enter__.return_value = run
        run.stdout, run.returncode = io.StringIO(text), 0
        with (
            mock.patch("suite.subprocess.Popen", return_value=run),
            self.assertRaises(provisionador.Unreachable) as caught,
        ):
            Suite.__new__(Suite).pull("gemma4:e2b", lambda held: None)
        return str(caught.exception)

    def test_a_pull_that_ends_without_success_is_unreachable(self):
        self.assertEqual(
            self.pull_stream('{"status":"pulling","total":200,"completed":50}\n'),
            suite.OLLAMA_FAILED.format("descargar el modelo gemma4:e2b"),
        )

    def test_a_pull_that_streams_what_is_not_json_is_unreachable(self):
        self.assertEqual(self.pull_stream("not json\n"), suite.DOWN[suite.NEXTCLOUD])

    def test_speech_is_kept_when_it_rules_out_a_bigger_model(self):
        """Speech is budgeted first: at the Speech model's floor, where E4B would fit without it, the wizard
        keeps speech and offers E2B alone, and the step runs the Speech model beside E2B."""
        install = self.on(memory_gib=local_ai.SPEECH_MEMORY_GIB)
        self.assertEqual(self.steps(install)["IA"], ("green", None))
        self.assertTrue(self.suite.speech)
        self.assertEqual(self.suite.pulls, [PIN["model"]])
        ai = self.browser.get("/api/state")[1]["ai"]
        self.assertEqual(
            [m["model"] for m in ai["models"] if m["picked"]], [PIN["model"]]
        )

    def test_the_step_installs_the_operator_s_pick(self):
        """The Operator picks another fitting Model on «Revisar»: the step pulls that one at its pinned digest,
        builds the threaded model from it with this server's CPUs as its thread count, and the connector points
        at it; a Model the rule does not offer, or a pick that is not a Model tag, is refused with the reason and
        changes nothing, and a pick after «Instalar» runs the step again and moves the connector to the new
        Model."""
        install = self.on(memory_gib=16, model="gemma4:e4b")
        self.assertEqual(self.steps(install)["IA"], ("green", None))
        self.assertEqual(self.suite.pulls, ["gemma4:e4b"])
        self.assertEqual(
            self.suite.pulled["gemma4:e4b"], self.suite.registry["gemma4:e4b"]
        )
        self.assertEqual(self.suite.derives, [("gemma4:e4b", 2)])
        self.assertEqual(
            self.suite.apps["integration_openai"]["default_completion_model_id"],
            threaded("gemma4:e4b"),
        )
        self.assertIn(local_ai.READY.format("gemma4:e4b"), self.texts(install))
        ai = self.browser.get("/api/state")[1]["ai"]
        self.assertEqual(
            [m["model"] for m in ai["models"] if m["picked"]], ["gemma4:e4b"]
        )
        for pick in ("gemma4:12b", "qwen3.5:9b", "otro:1b", {}, []):
            status, body = self.browser.request("POST", "/api/ai", {"model": pick})
            self.assertEqual(status, 400, pick)
            self.assertIn("modelo", body["error"], pick)
        self.assertEqual(
            [
                m["model"]
                for m in self.browser.get("/api/state")[1]["ai"]["models"]
                if m["picked"]
            ],
            ["gemma4:e4b"],
        )
        self.assertEqual(
            self.browser.request("POST", "/api/ai", {"model": "gemma4:e2b"})[0], 200
        )
        install = self.until("done")
        self.assertEqual(
            self.suite.pulls, ["gemma4:e4b", "gemma4:e2b", VECTORS["model"]]
        )
        self.assertEqual(
            self.suite.apps["integration_openai"]["default_completion_model_id"],
            threaded("gemma4:e2b"),
        )

    def test_the_disk_check_fails_when_the_chosen_model_and_the_engine_do_not_fit(self):
        """The disk check counts the chosen Model's download and the engine images beside the program floor: with
        them the system disk has no room for the staff's files, «Almacenamiento» shows why and «Instalar» is
        refused; with «IA» off the same disk installs — the floors alone fit — as every other install of a server
        with room shows."""
        self.suite.machine.update(memory_gib=16)
        self.suite.found_disks = [dict(FakeSuite.SYSTEM_DISK, free=34 * 10**9)]
        self.claim()
        self.browser.request("POST", "/api/ai", {"on": True})
        storage = self.browser.get("/api/storage")[1]
        system = storage["disks"][0]
        self.assertFalse(system["files"])
        self.assertEqual(system["reasons"]["files"], "sin espacio suficiente")
        status, body = self.install()
        self.assertEqual(status, 409)
        self.assertIn("espacio", body["error"])
        self.assertEqual(self.suite.starts, 0)
        self.browser.request("POST", "/api/ai", {"on": False})
        status, body = self.install()
        self.assertEqual(status, 202, body)
        self.assertEqual(self.steps(self.until("done"))["IA"], ("green", None))
        # Once «Instalar» was pressed the floors no longer apply, «IA»'s room with them: a small disk still holds
        # both parts, and the choice runs the step again without a disk check.
        self.suite.found_disks[0]["free"] = 10 * 10**9
        self.browser.request("POST", "/api/ai", {"on": True})
        storage = self.browser.get("/api/storage")[1]
        self.assertTrue(storage["disks"][0]["files"])
        self.assertTrue(storage["disks"][0]["backups"])

    def test_a_server_with_room_serves_the_embedding_model_beside_the_model(self):
        """At its pinned digest and under its plain tag, with the engine set to keep both loaded, and never as a Model
        that writes; an upgrade keeps it, with no second download."""
        install = self.on(memory_gib=16)
        for run in ("install", "upgrade"):
            with self.subTest(run):
                self.assertEqual(self.steps(install)["IA"], ("green", None))
                self.assertServesVectors()
                self.assertEqual(self.suite.pulls, [PIN["model"], VECTORS["model"]])
                self.assertEqual(
                    set(self.suite.pulled),
                    {PIN["model"], threaded(PIN["model"]), VECTORS["model"]},
                )
                self.assertEqual(self.words_only(install), [])
                for offered in (
                    self.suite.apps[IA_APP]["models"],
                    self.browser.get("/api/state")[1]["ai"]["models"],
                ):
                    self.assertEqual(
                        [model["model"] for model in offered],
                        [PIN["model"], E4B["model"]],
                    )
            if run == "install":
                starts = self.suite.switch_ollama
                with mock.patch.object(
                    self.suite, "switch_ollama", side_effect=starts
                ) as started:
                    install = self.closed_and_upgraded()
                self.assertEqual(started.call_count, 1)  # nothing cuts the Model twice

    def assertServesVectors(self, serves=True):
        """Whether the engine keeps the embedding model loaded beside the Model, and «IA» holds where to ask it."""
        self.assertEqual(
            (self.suite.apps[IA_APP]["embeddings"], self.suite.ollama["loaded"]),
            (
                {
                    "url": "http://nextcloud-aio-ollama:11434/",
                    "model": VECTORS["model"],
                },
                2,
            )
            if serves
            else ([], 1),
        )
        if serves:
            self.assertEqual(self.suite.pulled[VECTORS["model"]], VECTORS["digest"])

    def words_only(self, install):
        """The log's lines saying that «Buscar en documentos» searches by words alone."""
        return [
            line for line in self.texts(install) if "busca solo por palabras" in line
        ]

    def test_the_embedding_model_takes_only_the_memory_that_the_rest_leaves(self):
        """The suite, speech, the reader and the Model come first, in the server's memory or, where the engine uses a
        card, in the card's. Elsewhere the step stays green, downloads nothing and says so."""
        for name, server, card, placed, model, serves in (
            ("E2B, 1 GiB short", 15, None, "all", PIN, False),
            ("E2B, just enough", 16, None, "all", PIN, True),
            ("E4B, 1 GiB short", 17, None, "all", E4B, False),
            ("E4B, just enough", 18, None, "all", E4B, True),
            ("a card 1 GiB short", 32, nvidia(6), "all", PIN, False),
            ("a card with just enough", 12, nvidia(7), "all", PIN, True),
            ("a card that Ollama does not use", 16, nvidia(6), "none", PIN, True),
            ("a card without its driver", 15, nvidia(24), "none", PIN, False),
        ):
            with self.subTest(name):
                self.stop()
                self.setUp()
                self.suite.found_gpu, self.suite.placed = card, placed
                install = self.on(memory_gib=server, model=model["model"])
                self.assertEqual(self.steps(install)["IA"], ("green", None))
                self.assertEqual(self.connector_model(), threaded(model["model"]))
                self.assertServesVectors(serves)
                self.assertEqual(VECTORS["model"] in self.suite.pulls, serves)
                self.assertEqual(
                    self.words_only(install), [] if serves else [local_ai.NO_VECTORS]
                )

    def test_the_engines_cap_holds_both_models_wherever_both_run_in_the_servers_memory(
        self,
    ):
        for memory_gib, model in ((16, PIN), (18, E4B)):
            with self.subTest(memory_gib):
                self.stop()
                self.setUp()
                self.on(memory_gib=memory_gib, model=model["model"])
                self.assertServesVectors()
                self.assertGreaterEqual(
                    self.suite.ollama["memory_gib"],
                    model["memory_gib"] + VECTORS["memory_gib"],
                )

    def test_the_models_offered_and_preselected_do_not_make_room_for_the_embedding_model(
        self,
    ):
        """The lists of the release before it, at every size: E4B needs 16 GiB, or 13 or 15 where it is in use, and
        a card offers what it holds."""
        e2b, e4b, qwen, g12b = (model["model"] for model in MODELS)
        on_card = {
            0: [],
            4: [],
            5: [e2b],
            6: [e2b],
            7: [e2b, e4b, qwen],
            8: [e2b, e4b, qwen, g12b],
            24: [e2b, e4b, qwen, g12b],
        }
        for memory_gib in range(12, 33):
            listed = [e2b] if memory_gib < 16 else [e2b, e4b]
            hardware = {**self.suite.hardware(), "memory_gib": memory_gib}
            for card, held in on_card.items():
                gpu = nvidia(card) if card else None
                offered = [m for m in (e2b, e4b, qwen, g12b) if m in listed + held]
                with self.subTest(memory_gib=memory_gib, card=card):
                    self.assertEqual(
                        [m["model"] for m in local_ai.fitting(hardware, gpu)], offered
                    )
                    for pick in (None, e2b, e4b, qwen, g12b, VECTORS["model"]):
                        self.assertEqual(
                            local_ai.chosen(hardware, gpu, pick)["model"],
                            pick if pick in offered else e2b,
                        )
                    in_use = local_ai.chosen(hardware, gpu, e4b, used=e4b)["model"]
                    stays = e4b in offered or memory_gib in (13, 15)
                    self.assertEqual(in_use, e4b if stays else e2b)

    def test_an_embedding_model_that_does_not_come_leaves_the_model_answering_and_the_step_green(
        self,
    ):
        """Its download cut at every try, or its tag moved off the pin: «IA» searches by words until a run gets it."""
        pin = VECTORS["digest"]

        def cut(tag, progress):
            if tag == VECTORS["model"]:
                raise provisionador.Unreachable("no")
            FakeSuite.pull(self.suite, tag, progress)

        for name in ("cut", "moved"):
            with self.subTest(name):
                self.stop()
                self.setUp()
                pull = self.suite.pull
                if name == "cut":
                    self.suite.pull = cut
                else:
                    self.suite.registry[VECTORS["model"]] = "sha256:" + "0" * 64
                with mock.patch.object(local_ai, "PULL_PAUSE", 0):
                    install = self.on(memory_gib=16)
                self.assertEqual(self.steps(install)["IA"], ("green", None))
                self.assertEqual(self.connector_model(), threaded(PIN["model"]))
                self.assertServesVectors(False)
                self.assertEqual(
                    self.words_only(install),
                    [local_ai.VECTORS_FAILED.format(VECTORS["model"])],
                )
                self.suite.pull = pull
                self.suite.registry[VECTORS["model"]] = pin
                self.closed_and_upgraded()
                self.assertServesVectors()

    def test_the_model_and_ias_page_do_not_wait_for_the_embedding_models_download(self):
        pull, ready = self.suite.pull, []

        def seen(tag, progress):
            if tag == VECTORS["model"]:
                self.suite.answer(self.connector_model())
                ready.append(self.suite.apps[IA_APP]["engine_url"])
            pull(tag, progress)

        self.suite.pull = seen
        self.on(memory_gib=16)
        self.assertEqual(ready, ["http://nextcloud-aio-ollama:11434/"])

    def test_an_engine_that_does_not_come_back_beside_the_embedding_model_is_said_so(
        self,
    ):
        switch, models = self.suite.switch_ollama, self.suite.models

        def switched(settings):
            switch(settings)
            if settings["loaded"] == 2:
                self.suite.models = mock.Mock(side_effect=provisionador.Unreachable())

        self.suite.switch_ollama = switched
        self.suite.machine.update(memory_gib=16)
        self.claim()
        self.browser.request("POST", "/api/ai", {"on": True})
        with mock.patch.object(local_ai, "WAIT", 0):
            self.install()
            install = self.until("failed")
        self.assertEqual(self.steps(install)["IA"], ("failed", local_ai.SILENT))
        self.suite.models = models
        self.suite.switch_ollama = switch
        self.install()
        self.until("done")
        self.assertServesVectors()

    def test_a_larger_model_picked_on_ias_page_takes_the_embedding_models_room_at_the_next_run(
        self,
    ):
        self.on(memory_gib=16)
        self.assertServesVectors()
        self.suite.pull(E4B["model"], lambda held: None)
        self.admin_picks(E4B["model"])
        install = self.closed_and_upgraded()
        self.assertEqual(self.connector_model(), threaded(E4B["model"]))
        self.assertServesVectors(False)
        self.assertEqual(self.words_only(install), [local_ai.NO_VECTORS])

    def test_a_boot_without_the_card_keeps_the_embedding_model_only_where_the_memory_holds_it(
        self,
    ):
        for memory_gib, card, kept in (
            (12, None, False),
            (12, {"vendor": "nvidia-unready", "memory_gib": 0}, False),
            (16, None, True),
            (12, nvidia(8), True),
        ):
            with self.subTest((memory_gib, card)):
                self.stop()
                self.setUp()
                self.suite.found_gpu = nvidia(8)
                self.on(memory_gib=memory_gib)
                served = self.suite.apps[IA_APP]["embeddings"]
                self.assertTrue(served)
                self.boot(card)
                self.assertEqual(
                    self.suite.apps[IA_APP]["embeddings"], served if kept else []
                )
                self.assertEqual(self.connector_model(), threaded(PIN["model"]))

    def test_an_embedding_model_out_of_step_turns_the_check_red_and_reintentar_serves_it_again(
        self,
    ):
        def another():
            self.suite.apps[IA_APP]["embeddings"] = {"url": "", "model": "otro:1b"}

        def gone():
            del self.suite.pulled[VECTORS["model"]]

        for change in (another, gone):
            with self.subTest(change.__name__):
                self.stop()
                self.setUp()
                self.suite.machine.update(memory_gib=16)
                self.claim()
                self.suite.down = {"address"}  # another step stops the install
                self.browser.request("POST", "/api/ai", {"on": True})
                self.install()
                self.assertEqual(
                    self.steps(self.until("failed"))["IA"], ("green", None)
                )
                change()
                self.suite.down = set()
                self.install()
                status, reason = self.steps(self.until("failed"))["IA"]
                self.assertEqual(status, "failed")
                self.assertIn(f"{IA_APP}.embeddings", reason)
                self.install()
                self.until("done")
                self.assertServesVectors()

    def test_the_disk_check_counts_the_embedding_model_where_it_may_run(self):
        """The same disk holds the files at 15 GiB of memory, without it, and not at 16, nor with a card that holds
        both or that the engine may leave unused."""
        self.suite.machine.update(memory_gib=15)
        self.claim()
        self.browser.request("POST", "/api/ai", {"on": True})
        room = self.ai_disk(15)
        self.assertEqual(self.ai_disk(16) - room, 12 * 10**8)
        self.assertEqual(self.ai_disk(32, nvidia(6)) - room, 12 * 10**8)
        self.assertEqual(self.ai_disk(12, nvidia(7)) - room, 12 * 10**8)

    def ai_disk(self, memory_gib, gpu=None):
        """The least free space, to 0.1 GB, with which the system disk may hold the files on such a server."""
        self.suite.machine.update(memory_gib=memory_gib)
        self.suite.found_gpu = gpu
        for tenths in range(300, 500):
            free = tenths * 10**8
            self.suite.found_disks = [dict(FakeSuite.SYSTEM_DISK, free=free)]
            if self.browser.get("/api/storage")[1]["disks"][0]["files"]:
                return free
        return self.fail("no free space is enough")

    def closed_and_upgraded(self):
        """The wizard closed, then the one command's upgrade, through to «Listo»."""
        self.assertEqual(self.close()[0], 200)
        self.stop()
        self.upgrading()
        return self.until("done")

    def admin_picks(self, model):
        """A Nextcloud admin points the connector at another Model, as «IA»'s admin page does after «Listo»."""
        self.suite.apps["integration_openai"]["default_completion_model_id"] = model

    def without(self, model):
        """A release whose Model list no longer carries the Model."""
        kept = [listed for listed in MODELS if listed != model]
        return mock.patch.object(local_ai, "MODELS", kept)

    def given_way(self, install):
        """The log's lines saying a Model gave way to another."""
        return [line for line in self.texts(install) if "pasa a usar" in line]

    def test_the_install_writes_into_ia_the_contract_it_switches_the_model_with(self):
        # AIO holds a time of its own, not one «IA» could have guessed: the step reads it from AIO.
        with mock.patch("steps.backups.BACKUP_TIME", "04:30"):
            install = self.on(memory_gib=16)
        self.assertEqual(self.steps(install)["IA"], ("green", None))
        held = self.suite.apps[IA_APP]
        off = {"llm_extra_params": '{"reasoning_effort": "none"}'}
        self.assertEqual(
            {
                key: held[key]
                for key in (
                    "engine_url",
                    "models",
                    "preselected_model",
                    "gpu_vendor",
                    "backup_time",
                )
            },
            {
                "engine_url": "http://nextcloud-aio-ollama:11434/",
                "models": [
                    {
                        "model": "gemma4:e2b",
                        "name": "Gemma 4 E2B",
                        "download_gb": 4.6,
                        "settings": off,
                    },
                    {
                        "model": "gemma4:e4b",
                        "name": "Gemma 4 E4B",
                        "download_gb": 6.6,
                        "settings": off,
                    },
                ],
                "preselected_model": "gemma4:e2b",
                "gpu_vendor": "",
                "backup_time": "04:30",
            },
        )

    def test_each_run_tells_ia_which_graphics_card_the_server_has(self):
        self.suite.found_gpu = amd()
        self.on(memory_gib=16)
        self.assertEqual(self.suite.apps[IA_APP]["gpu_vendor"], "amd")
        for gpu, vendor in (
            (nvidia(), "nvidia"),
            ({"vendor": "nvidia-unready", "memory_gib": 0}, ""),  # it lost its driver
            (intel(), "intel"),
            (None, ""),  # it lost the card
        ):
            with self.subTest(gpu):
                self.suite.found_gpu = gpu
                install = self.closed_and_upgraded()
                self.assertEqual(self.steps(install)["IA"], ("green", None))
                self.assertEqual(self.suite.apps[IA_APP]["gpu_vendor"], vendor)

    def test_an_upgrade_keeps_the_fitting_model_the_admin_chose(self):
        self.on(memory_gib=16)
        # A pick moved on «Revisar» is written once: the upgrade after it does not write it over the admin's.
        self.assertEqual(
            self.browser.request("POST", "/api/ai", {"model": E4B["model"]})[0], 200
        )
        self.until("done")
        self.assertEqual(
            self.browser.request("POST", "/api/ai", {"model": PIN["model"]})[0], 200
        )
        self.until("done")
        # The admin's page points at the Model's own tag; the step serves it under the one it builds.
        self.admin_picks(E4B["model"])
        install = self.closed_and_upgraded()
        self.assertEqual(self.steps(install)["IA"], ("green", None))
        self.assertEqual(self.connector_model(), threaded(E4B["model"]))
        self.assertIn(local_ai.READY.format(E4B["model"]), self.texts(install))
        self.assertEqual(self.given_way(install), [])

    def pick(self, model):
        """Another Model picked on «Revisar» once «Instalar» was pressed, through to the run's end."""
        self.assertEqual(
            self.browser.request("POST", "/api/ai", {"model": model})[0], 200
        )
        return self.until("done")

    def test_at_an_upgrade_revisar_marks_the_model_in_use_and_picking_another_changes_it(
        self,
    ):
        """While the upgrade runs too, from before the suite stopped: a larger one on a card, chosen on «IA»'s page,
        so the wizard holds no pick of it."""
        self.suite.found_gpu = nvidia(8)
        self.on(memory_gib=16)
        self.admin_picks(GPU_ONLY["model"])
        reached, go, start = threading.Event(), threading.Event(), local_ai.start

        def held(*args):
            reached.set()
            go.wait(10)
            start(*args)

        self.assertEqual(self.close()[0], 200)
        self.stop()
        with mock.patch.object(local_ai, "start", held):
            self.upgrading()
            self.assertTrue(reached.wait(10))
            during = self.marked()
            go.set()
            self.until("done")
        self.assertEqual(during, [GPU_ONLY["model"]])
        self.assertEqual(self.marked(), [GPU_ONLY["model"]])
        pulls = list(self.suite.pulls)
        self.pick(GPU_ONLY["model"])  # the marked one: nothing to change
        self.assertEqual(self.suite.pulls, pulls)
        self.assertEqual(self.connector_model(), threaded(GPU_ONLY["model"]))
        self.pick(PIN["model"])
        self.assertEqual(self.connector_model(), threaded(PIN["model"]))
        self.assertEqual(self.marked(), [PIN["model"]])

    def test_revisar_marks_the_model_an_admin_switched_to_on_ias_page(self):
        self.on(memory_gib=16)
        self.admin_picks(E4B["model"])
        self.assertEqual(self.marked(), [E4B["model"]])
        self.assertEqual(self.close()[0], 200)
        self.stop()
        self.suite.down = {"nextcloud"}
        self.upgrading()  # it reads nothing: the last pick known stays
        self.until("failed")
        self.assertEqual(self.marked(), [PIN["model"]])
        self.suite.down = set()
        self.install()
        self.until("done")
        self.assertEqual(self.marked(), [E4B["model"]])
        self.pick(PIN["model"])
        self.assertEqual(self.connector_model(), threaded(PIN["model"]))

    def test_revisar_marks_a_model_in_use_that_left_the_list_and_offers_the_others(
        self,
    ):
        self.on(memory_gib=16, model=E4B["model"])
        with self.without(E4B):
            self.closed_and_upgraded()
            models = self.browser.get("/api/state")[1]["ai"]["models"]
            self.assertEqual(
                [(m["model"], m["download_gb"], m["picked"]) for m in models],
                [
                    (PIN["model"], PIN["download_gb"], False),
                    (E4B["model"], None, True),
                ],
            )
            self.assertEqual(models[1]["name"], E4B["model"])
            self.pick(PIN["model"])
            self.assertEqual(self.connector_model(), threaded(PIN["model"]))
            self.assertEqual(self.marked(), [PIN["model"]])

    def test_revisar_marks_a_pick_that_is_still_to_be_written(self):
        self.on(memory_gib=16)
        self.suite.pull_failures = local_ai.PULL_TRIES
        with mock.patch.object(local_ai, "PULL_PAUSE", 0):
            self.browser.request("POST", "/api/ai", {"model": E4B["model"]})
            self.until("failed")
        self.assertEqual(self.connector_model(), threaded(PIN["model"]))
        self.assertEqual(self.marked(), [E4B["model"]])
        self.install()
        self.until("done")
        self.assertEqual(self.connector_model(), threaded(E4B["model"]))

    def test_a_model_off_the_list_stays_when_the_pick_needs_a_gpu_that_ollama_does_not_use(
        self,
    ):
        """While the processor can run it: beside it, the server's memory has no room for a bigger one."""
        for need, left in ((E4B["memory_gib"], E4B["model"]), (9, PIN["model"])):
            with self.subTest(need):
                self.stop()
                self.setUp()
                self.suite.found_gpu = nvidia(9)
                self.on(memory_gib=16, model=E4B["model"])
                self.suite.model_needs[E4B["model"]] = need
                with self.without(E4B):
                    self.closed_and_upgraded()
                    self.suite.placed = "none"
                    install = self.pick("qwen3.5:9b")  # for a GPU alone, too
                self.assertEqual(self.steps(install)["IA"], ("green", None))
                self.assertEqual(self.connector_model(), threaded(left))
                self.assertEqual(
                    set(self.suite.pulled) - {VECTORS["model"]}, {left, threaded(left)}
                )
                self.assertEqual(
                    self.suite.apps[IA_APP]["off_list_model"],
                    left if left == E4B["model"] else "",
                )
                self.assertIn(
                    local_ai.UNUSED_GPU.format(
                        "Qwen 3.5 9B", left if left == E4B["model"] else PIN["name"]
                    )
                    + local_ai.USE_THE_GPU,
                    self.texts(install),
                )

    def test_turning_it_off_and_on_again_keeps_the_model_the_admin_chose(self):
        self.on(memory_gib=16)
        self.admin_picks(E4B["model"])
        for turned in (False, True):
            self.assertEqual(
                self.browser.request("POST", "/api/ai", {"on": turned})[0], 200
            )
            install = self.until("done")
        self.assertEqual(self.connector_model(), threaded(E4B["model"]))
        self.assertEqual(self.given_way(install), [])

    def test_a_model_picked_while_it_is_off_is_the_one_it_serves_once_on_again(self):
        self.on(memory_gib=16)
        for change in ({"on": False}, {"model": E4B["model"]}, {"on": True}):
            self.assertEqual(
                self.browser.request("POST", "/api/ai", change)[0], 200, change
            )
            install = self.until("done")
        self.assertEqual(self.steps(install)["IA"], ("green", None))
        self.assertEqual(self.connector_model(), threaded(E4B["model"]))

    def test_with_no_backup_time_held_the_contract_carries_none(self):
        with mock.patch.object(self.suite, "nightly_backup"):
            self.suite.machine.update(memory_gib=16)
            self.claim()
            self.assertEqual(
                self.browser.request("POST", "/api/ai", {"on": True})[0], 200
            )
            self.install()
            install = self.until("failed")
        self.assertEqual(self.steps(install)["IA"], ("green", None))
        self.assertNotIn("backup_time", self.suite.apps[IA_APP])

    def test_a_model_that_no_longer_fits_gives_way_to_the_preselected_one_and_the_log_says_so(
        self,
    ):
        self.on(memory_gib=16, model=E4B["model"])
        # At the Speech model's floor E4B no longer fits beside the Speech model's cap.
        self.suite.machine.update(memory_gib=local_ai.SPEECH_MEMORY_GIB)
        install = self.closed_and_upgraded()
        self.assertEqual(self.steps(install)["IA"], ("green", None))
        self.assertEqual(self.connector_model(), threaded(PIN["model"]))
        self.assertIn(
            local_ai.GIVEN_WAY.format(E4B["model"], PIN["model"]), self.texts(install)
        )

    def test_a_model_in_use_that_the_reader_leaves_without_room_stays(self):
        """E4B in use where the reader's memory leaves it none, 13 and 15 GiB: the upgrade keeps it, listed or not and
        beside a card Ollama does not use, with its room under the engine's cap. «Revisar» and «IA» offer it still,
        until another one is in use."""
        for memory_gib, gpu, listed in (
            (13, None, True),
            (13, nvidia(8), True),
            (15, None, False),
            (15, None, True),
        ):
            with self.subTest((memory_gib, gpu, listed)):
                self.stop()
                self.setUp()
                self.suite.found_gpu, self.suite.placed = gpu, "none"
                with mock.patch.object(local_ai, "READER_CAP_GIB", 0):  # before it
                    self.on(memory_gib=memory_gib, model=E4B["model"])
                with contextlib.nullcontext() if listed else self.without(E4B):
                    install = self.closed_and_upgraded()
                    self.assertEqual(self.marked(), [E4B["model"]])
                self.assertEqual(self.steps(install)["IA"], ("green", None))
                self.assertEqual(self.connector_model(), threaded(E4B["model"]))
                self.assertEqual(self.suite.pulls, [E4B["model"]])
                self.assertEqual(self.given_way(install), [])
                self.assertNotIn("necesita la tarjeta", "\n".join(self.texts(install)))
                self.assertGreaterEqual(
                    self.suite.ollama["memory_gib"], E4B["memory_gib"]
                )
                self.assertReads()
                contract = self.suite.apps[IA_APP]
                offered = [m["model"] for m in contract["models"]]
                self.assertEqual(
                    (contract["off_list_model"], E4B["model"] in offered),
                    ("", True) if listed else (E4B["model"], False),
                )
        self.pick(E4B["model"])  # the marked one: nothing to change
        self.assertEqual(self.connector_model(), threaded(E4B["model"]))
        self.pick(PIN["model"])
        self.assertEqual(self.connector_model(), threaded(PIN["model"]))
        self.assertEqual(
            self.browser.request("POST", "/api/ai", {"model": E4B["model"]})[0], 400
        )

    def test_a_model_the_card_no_longer_holds_gives_way_to_e2b_not_to_the_next_biggest(
        self,
    ):
        self.suite.found_gpu = nvidia(8)
        self.on(memory_gib=16, model=GPU_ONLY["model"])
        self.suite.found_gpu = nvidia(7)  # it holds Qwen 3.5 9B
        self.closed_and_upgraded()
        self.assertEqual(self.connector_model(), threaded(PIN["model"]))

    def test_an_upgrade_keeps_the_model_in_use_after_it_left_the_list_and_tells_ia(
        self,
    ):
        self.on(memory_gib=16, model=E4B["model"])
        self.assertEqual(self.suite.apps[IA_APP]["off_list_model"], "")
        connector = dict(self.suite.apps["integration_openai"])
        with self.without(E4B):
            install = self.closed_and_upgraded()
        self.assertEqual(self.steps(install)["IA"], ("green", None))
        self.assertEqual(self.suite.apps["integration_openai"], connector)
        self.assertEqual(self.suite.pulls, [E4B["model"]])
        self.assertEqual(self.given_way(install), [])
        contract = self.suite.apps[IA_APP]
        self.assertEqual(contract["off_list_model"], E4B["model"])
        self.assertEqual([m["model"] for m in contract["models"]], [PIN["model"]])

    def test_a_gpu_does_not_make_up_for_a_server_below_the_minimum(self):
        """It holds the suite and nothing more: E2B, which an upgrade keeps there, is what the disk check counts."""
        below = {**self.suite.hardware(), "memory_gib": local_ai.MINIMUM_SERVER_GIB - 1}
        self.assertEqual(local_ai.chosen(below, nvidia(24), None), PIN)

    def test_a_model_off_the_list_stays_while_the_gpu_holds_it(self):
        """The server's own memory would not hold it: only the GPU's counts for it, as for one on the list."""
        biggest = MODELS[-1]
        self.suite.found_gpu = nvidia(biggest["memory_gib"])
        self.on(memory_gib=local_ai.SPEECH_MEMORY_GIB, model=biggest["model"])
        with self.without(biggest):
            install = self.closed_and_upgraded()
        self.assertEqual(self.steps(install)["IA"], ("green", None))
        self.assertEqual(self.connector_model(), threaded(biggest["model"]))
        self.assertEqual(self.given_way(install), [])
        self.assertEqual(self.suite.apps[IA_APP]["off_list_model"], biggest["model"])

    def test_a_gpu_that_ollama_does_not_use_leaves_ia_on_a_model_of_the_processors_list(
        self,
    ):
        """Or one it does not answer with. The Model made for the card goes before the other's download, for the disk was
        counted for one, and the log says what the card lacks."""
        for placed, mute in (("none", ()), ("all", {threaded(GPU_ONLY["model"])})):
            with self.subTest(placed):
                self.stop()
                self.setUp()
                self.suite.found_gpu = nvidia(8)
                self.suite.placed, self.suite.mute = placed, set(mute)
                held = self.held_at_each_pull()
                install = self.on(memory_gib=12, model=GPU_ONLY["model"])
                self.assertEqual(held[:2], [set(), set()])
                self.assertEqual(self.steps(install)["IA"], ("green", None))
                self.assertEqual(
                    self.suite.pulls[:2], [GPU_ONLY["model"], PIN["model"]]
                )
                self.assertEqual(self.connector_model(), threaded(PIN["model"]))
                self.assertEqual(
                    set(self.suite.pulled) - {VECTORS["model"]},
                    {PIN["model"], threaded(PIN["model"])},
                )
                self.assertIn(self.unused_gpu(PIN), self.texts(install))

    def test_a_pick_that_only_an_unused_gpu_holds_leaves_the_model_in_use(self):
        self.suite.found_gpu = nvidia(8)
        self.on(memory_gib=16, model=E4B["model"])
        self.suite.placed = "none"
        self.assertEqual(
            self.browser.request("POST", "/api/ai", {"model": GPU_ONLY["model"]})[0],
            200,
        )
        install = self.until("done")
        self.assertEqual(self.steps(install)["IA"], ("green", None))
        self.assertEqual(self.connector_model(), threaded(E4B["model"]))
        self.assertEqual(set(self.suite.pulled), {E4B["model"], threaded(E4B["model"])})
        self.assertIn(self.unused_gpu(E4B), self.texts(install))

    def test_a_model_in_use_gives_way_at_an_upgrade_once_ollama_leaves_the_gpu(self):
        self.suite.found_gpu = nvidia(8)
        self.on(memory_gib=16, model=GPU_ONLY["model"])
        self.assertEqual(self.connector_model(), threaded(GPU_ONLY["model"]))
        self.suite.placed = "none"
        held = self.held_at_each_pull()
        install = self.closed_and_upgraded()
        # the Model in use stays until the other one is there
        self.assertEqual(held[0], {GPU_ONLY["model"], threaded(GPU_ONLY["model"])})
        self.assertEqual(self.connector_model(), threaded(PIN["model"]))
        self.assertEqual(
            set(self.suite.pulled),
            {PIN["model"], threaded(PIN["model"]), VECTORS["model"]},
        )
        self.assertIn(self.unused_gpu(PIN), self.texts(install))
        self.assertEqual(len(self.given_way(install)), 1)

    def test_a_model_off_the_list_that_only_the_gpu_holds_gives_way_once_ollama_leaves_it(
        self,
    ):
        """The log does not send anyone to pick it in «IA», which no longer offers it."""
        self.suite.found_gpu = nvidia(8)
        self.on(memory_gib=12, model=GPU_ONLY["model"])
        self.assertEqual(self.connector_model(), threaded(GPU_ONLY["model"]))
        self.suite.placed = "none"
        self.suite.mute = {threaded(GPU_ONLY["model"])}
        with self.without(GPU_ONLY):
            install = self.closed_and_upgraded()
        self.assertEqual(self.steps(install)["IA"], ("green", None))
        self.assertEqual(self.connector_model(), threaded(PIN["model"]))
        self.assertEqual(self.suite.apps[IA_APP]["off_list_model"], "")
        self.assertEqual(len(self.given_way(install)), 1)
        self.assertEqual(set(self.suite.pulled), {PIN["model"], threaded(PIN["model"])})
        log = "\n".join(self.texts(install))
        self.assertIn(
            "«IA»: el modelo gemma4:12b necesita la tarjeta gráfica y el motor no logra usarla: queda el modelo "
            "Gemma 4 E2B.",
            log,
        )
        self.assertNotIn("elígelo en la administración", log)

    def test_one_lost_answer_at_an_upgrade_does_not_cost_the_model_in_use(self):
        self.suite.found_gpu = nvidia(8)
        self.on(memory_gib=16, model=GPU_ONLY["model"])
        answer, lost = self.suite.answer, iter(["un tropiezo"])

        def once_lost(model):
            if reason := next(lost, None):
                raise suite.Unreachable(reason)
            answer(model)

        self.suite.answer = once_lost
        install = self.closed_and_upgraded()
        self.assertEqual(self.connector_model(), threaded(GPU_ONLY["model"]))
        self.assertEqual(self.suite.pulls, [GPU_ONLY["model"]])
        self.assertNotIn(self.unused_gpu(PIN), self.texts(install))

    def test_a_model_the_gpu_holds_in_part_or_the_processor_can_run_stays(self):
        for placed, model in (("part", GPU_ONLY), ("none", E4B)):
            with self.subTest(placed):
                self.stop()
                self.setUp()
                self.suite.found_gpu, self.suite.placed = nvidia(8), placed
                install = self.on(memory_gib=16, model=model["model"])
                self.assertEqual(self.connector_model(), threaded(model["model"]))
                self.assertEqual(self.suite.pulls, [model["model"]])
                self.assertNotIn(self.unused_gpu(PIN), self.texts(install))

    def held_at_each_pull(self):
        """The Models Ollama holds as each download from here on begins."""
        held, pull = [], self.suite.pull

        def recorded(model, progress):
            held.append(set(self.suite.pulled))
            pull(model, progress)

        self.suite.pull = recorded
        return held

    @staticmethod
    def unused_gpu(left):
        """The log's line once the Model that only the GPU holds gives way to `left`."""
        return (
            local_ai.UNUSED_GPU.format(GPU_ONLY["name"], left["name"])
            + local_ai.USE_THE_GPU
        )

    def test_a_model_off_the_list_gives_way_once_the_server_cannot_hold_it(self):
        self.on(memory_gib=16, model=E4B["model"])
        self.suite.machine.update(memory_gib=local_ai.SPEECH_MEMORY_GIB)
        with self.without(E4B):
            install = self.closed_and_upgraded()
        self.assertEqual(self.connector_model(), threaded(PIN["model"]))
        self.assertEqual(self.suite.apps[IA_APP]["off_list_model"], "")
        self.assertEqual(len(self.given_way(install)), 1)

    def test_the_model_in_use_stays_until_the_one_that_replaces_it_answers(self):
        self.on(memory_gib=16, model=E4B["model"])
        old = {E4B["model"], threaded(E4B["model"])}
        self.suite.machine.update(memory_gib=local_ai.SPEECH_MEMORY_GIB)
        self.suite.mute = {threaded(PIN["model"])}
        self.assertEqual(self.close()[0], 200)
        self.stop()
        self.upgrading()
        status, reason = self.steps(self.until("failed"))["IA"]
        self.assertEqual(status, "failed")
        self.assertIn(threaded(PIN["model"]), reason)
        self.assertEqual(self.connector_model(), threaded(E4B["model"]))
        self.assertLessEqual(old, set(self.suite.pulled))
        self.suite.mute = set()
        self.install()
        install = self.until("done")
        self.assertEqual(self.connector_model(), threaded(PIN["model"]))
        self.assertEqual(old & set(self.suite.pulled), set())
        self.assertIn(PIN["model"], self.suite.pulled)
        self.assertEqual(len(self.given_way(install)), 1)

    def test_an_old_model_that_could_not_be_removed_goes_with_reintentar(self):
        self.on(memory_gib=16, model=E4B["model"])
        self.suite.machine.update(memory_gib=local_ai.SPEECH_MEMORY_GIB)
        self.assertEqual(self.close()[0], 200)
        self.stop()
        with mock.patch.object(
            self.suite, "remove_model", side_effect=provisionador.Unreachable("no")
        ):
            self.upgrading()
            self.assertEqual(self.steps(self.until("failed"))["IA"], ("failed", "no"))
        self.install()
        self.until("done")
        self.assertEqual(set(self.suite.pulled), {PIN["model"], threaded(PIN["model"])})

    def test_reintentar_after_another_steps_failure_keeps_the_model_the_admin_chose(
        self,
    ):
        self.on(memory_gib=16)
        with mock.patch.object(account_groups, "run", return_value=["no"]):
            self.browser.request("POST", "/api/ai", {"model": E4B["model"]})
            self.until("failed")
        self.assertEqual(self.connector_model(), threaded(E4B["model"]))
        self.admin_picks(threaded(PIN["model"]))
        self.install()
        self.until("done")
        self.assertEqual(self.connector_model(), threaded(PIN["model"]))

    def test_inicio_follows_ia_turned_on_after_the_install_once_ia_is_ready(self):
        self.suite.machine.update(memory_gib=16)
        self.claim()
        self.install()
        self.until("done")
        self.suite.store.remove(local_ai.IA)
        self.browser.request("POST", "/api/ai", {"on": True})
        steps = self.steps(self.until("failed"))
        self.assertEqual(
            steps[WELCOME_STEP], ("waiting", "Espera a que se complete: «IA».")
        )
        self.suite.store.add(local_ai.IA)
        self.install()
        self.until("done")
        self.assertEqual(
            [local_ai.IA in facts["apps"] for facts in self.suite.sites], [False, True]
        )

    def boot(self, gpu=None, waits=lambda: None):
        """The server boots with this GPU, or none, and its unit runs to the end; `waits` runs at each of its waits."""
        self.suite.found_gpu = gpu
        with (
            mock.patch("provisionador.time.sleep", side_effect=lambda _: waits()),
            mock.patch("sys.stderr", io.StringIO()),
        ):
            self.assertEqual(command(self.suite, "fit-model"), 0)

    def on_the_card(self, **holds):
        """«IA» on, with a Model that only the server's card runs; `holds`, what else Ollama has."""
        self.suite.found_gpu = nvidia(8)
        self.on(memory_gib=16, model=GPU_ONLY["model"])
        self.suite.pulled |= holds
        self.suite.pulls.clear()

    def test_a_boot_without_the_card_leaves_ia_a_model_the_processor_runs_and_tells_the_administrators_once(
        self,
    ):
        for name, gpu, holds in (
            ("no card, nothing to download", None, {PIN["model"]: PIN["digest"]}),
            ("no driver", {"vendor": "nvidia-unready", "memory_gib": 0}, {}),
        ):
            with self.subTest(name):
                self.stop()
                self.setUp()
                self.on_the_card(**holds)
                connector = self.suite.apps["integration_openai"]
                connector["request_timeout"] = "1200"  # an administrator's own
                before = dict(connector)
                self.boot(gpu)
                self.assertEqual(
                    connector,
                    before | {"default_completion_model_id": threaded(PIN["model"])},
                )
                self.assertEqual(self.suite.pulls, [] if holds else [PIN["model"]])
                # what a run asked before the change is still answered
                self.assertIn(threaded(GPU_ONLY["model"]), self.suite.pulled)
                ((_, message),) = self.suite.notified
                self.assertIn(f"pasa a usar {PIN['name']}", message)
                self.assertIn(GPU_ONLY["name"], message)
                self.assertEqual("descargar" in message, not holds, message)
                self.boot(gpu)
                self.boot(nvidia(8))  # the card came back
                self.assertEqual(self.connector_model(), threaded(PIN["model"]))
                self.assertEqual(len(self.suite.notified), 1)
                self.closed_and_upgraded()  # the step's next run
                self.assertEqual(self.connector_model(), threaded(PIN["model"]))
                self.assertEqual(
                    set(self.suite.pulled),
                    {PIN["model"], threaded(PIN["model"]), VECTORS["model"]},
                )

    def test_without_internet_the_old_model_stays_until_the_other_one_is_there_and_answers(
        self,
    ):
        self.on_the_card()
        self.suite.down = {"nextcloud"}  # the suite is still starting
        self.suite.pull_failures = 2 * local_ai.PULL_TRIES
        self.suite.mute = {threaded(PIN["model"])}
        seen = []

        def waits():
            seen.append((self.connector_model(), len(self.suite.notified)))
            if len(seen) == 3:
                self.suite.down = set()
            if self.suite.pulls and not self.suite.pull_failures:
                self.suite.mute = set()

        self.boot(waits=waits)
        self.assertEqual({model for model, _ in seen}, {threaded(GPU_ONLY["model"])})
        self.assertEqual([told for _, told in seen[:4]], [0, 0, 0, 1])
        self.assertGreater(len(seen), 2 * local_ai.PULL_TRIES)
        self.assertEqual(
            self.suite.mute, set(), "it did not wait for the new one's answer"
        )
        self.assertEqual(self.connector_model(), threaded(PIN["model"]))
        self.assertEqual(len(self.suite.notified), 1)

    def test_a_notice_nextcloud_refuses_does_not_keep_ia_on_the_lost_card(self):
        self.on_the_card()
        with mock.patch.object(
            self.suite, "notify", side_effect=provisionador.Unreachable("no")
        ):
            self.boot()
        self.assertEqual(self.connector_model(), threaded(PIN["model"]))

    def test_a_connector_an_admin_changes_during_the_download_stays_as_they_left_it(
        self,
    ):
        for name, change in (
            ("another Model", {"default_completion_model_id": threaded(E4B["model"])}),
            ("another server's same tag", {"url": "https://otra.example/v1"}),
            (
                "another server",
                {
                    "url": "https://otra.example/v1",
                    "default_completion_model_id": "otro",
                },
            ),
        ):
            with self.subTest(name):
                self.stop()
                self.setUp()
                self.on_the_card()
                connector = self.suite.apps["integration_openai"]
                left, pull = connector | change, self.suite.pull

                def changed(*args, pull=pull, connector=connector, change=change):
                    pull(*args)
                    connector.update(change)

                self.suite.pull = changed
                self.boot()
                self.assertEqual(self.suite.pulls, [PIN["model"]])
                self.assertEqual(connector, left)

    def test_a_suite_that_goes_down_at_the_notice_tells_the_administrators_once_it_is_back(
        self,
    ):
        self.on_the_card()
        notify = self.suite.notify

        def goes_down(*args):
            self.suite.notify = notify
            self.suite.down = {"nextcloud"}
            notify(*args)

        self.suite.notify = goes_down
        self.boot(waits=lambda: self.suite.down.clear())
        self.assertEqual(self.connector_model(), threaded(PIN["model"]))
        ((_, message),) = self.suite.notified
        self.assertNotIn("descargar", message)  # it is there by then

    def test_a_boot_changes_no_model_but_one_that_only_a_lost_card_held(self):
        def elsewhere():
            self.suite.apps["integration_openai"]["url"] = "https://otra.example/v1"

        def no_model():
            self.admin_picks("")

        def turned_off():
            self.suite.switch_ollama(None)

        def off_the_list():
            self.admin_picks(threaded("otro:7b"))
            self.suite.pulled["otro:7b"] = "sha256:" + "7" * 64
            self.suite.model_needs["otro:7b"] = 7

        for name, model, gpu, change in (
            ("the processor runs it", E4B, None, lambda: None),
            ("the processor runs it, off the list", E4B, None, off_the_list),
            ("the card is there", GPU_ONLY, nvidia(8), lambda: None),
            ("the connector is not on this server", GPU_ONLY, None, elsewhere),
            ("the connector names no Model", GPU_ONLY, None, no_model),
            ("«IA» is off", GPU_ONLY, None, turned_off),
        ):
            with self.subTest(name):
                self.stop()
                self.setUp()
                self.suite.found_gpu = nvidia(8)
                self.on(memory_gib=16, model=model["model"])
                change()
                before, held = json.dumps(self.suite.apps), dict(self.suite.pulled)
                self.boot(gpu)
                self.assertEqual(json.dumps(self.suite.apps), before)
                self.assertEqual(self.suite.pulled, held)
                self.assertEqual(self.suite.notified, [])

    def test_an_engine_that_does_not_answer_the_end_check_is_said_so(self):
        self.on(memory_gib=16)
        check = local_ai.check

        def silent(context):
            with mock.patch.object(
                self.suite, "models", side_effect=provisionador.Unreachable("no")
            ):
                return check(context)

        self.assertEqual(self.close()[0], 200)
        self.stop()
        with mock.patch.object(local_ai, "check", silent):
            self.upgrading()
            reason = self.steps(self.until("failed"))["IA"][1]
        self.assertEqual(reason, local_ai.SILENT)

    def test_a_connector_with_no_model_takes_the_operators_pick(self):
        self.suite.apps["integration_openai"] = {
            "enabled": "yes",
            "default_completion_model_id": "",
        }
        install = self.on(memory_gib=16, model=E4B["model"])
        self.assertEqual(self.connector_model(), threaded(E4B["model"]))
        self.assertEqual(self.given_way(install), [])

    def test_a_model_the_engine_does_not_hold_gives_way_to_the_preselected_one_not_the_operators_pick(
        self,
    ):
        self.on(memory_gib=16, model=E4B["model"])
        self.admin_picks("otro:1b")
        install = self.closed_and_upgraded()
        self.assertEqual(self.connector_model(), threaded(PIN["model"]))
        self.assertIn(
            local_ai.GIVEN_WAY.format("otro:1b", PIN["model"]), self.texts(install)
        )

    def on(self, model=None, **machine):
        """«IA» turned on before «Instalar», on a server with this hardware and this Model picked, through to
        «Listo»."""
        self.suite.machine.update(machine)
        self.claim()
        body = {"on": True} | ({"model": model} if model else {})
        status, answer = self.browser.request("POST", "/api/ai", body)
        self.assertEqual((status, answer["ai"]["chosen"]), (200, True), answer)
        self.install()
        return self.until("done")

    def chosen(self):
        """The optional apps «Revisar» offers, by id, ticked or not: the choices the wizard's state records."""
        return {
            app["id"]: app["chosen"]
            for app in self.browser.get("/api/state")[1]["optional_apps"]
        }

    def test_turned_on_it_runs_ollama_under_the_memory_cap_tunes_the_connector_and_installs_ia_after_it(
        self,
    ):
        self.suite.found_gpu = nvidia(8)
        install = self.on(memory_gib=16)
        self.assertEqual(self.steps(install)["IA"], ("green", None))
        # The server's memory beside the suite's own floor, the bootstrap's, and the Speech model's cap.
        self.assertEqual(
            self.suite.ollama,
            {
                "gpu": "nvidia",
                "memory_gib": 16
                - bootstrap_floors()["memory_gib"]
                - local_ai.SPEECH_CAP_GIB,
                "loaded": 2,
            },
        )
        running = {(c["id"], c["state"]) for c in self.suite.containers()}
        self.assertIn(("nextcloud-aio-ollama", "running"), running)
        # A GPU server preselects E2B too: the pin pulled, then the model built from it with the CPUs the suite may
        # run on as its thread count, which the connector points at: the engine's runner counts every CPU it can see
        # unless the model says how many.
        self.assertEqual(
            (self.suite.pulls, self.suite.derives),
            ([PIN["model"], VECTORS["model"]], [(PIN["model"], 2)]),
        )
        self.assertEqual(self.suite.pulled[PIN["model"]], PIN["digest"])
        self.assertIn(threaded(PIN["model"]), self.suite.pulled)
        self.assertEqual(
            self.suite.apps["integration_openai"],
            {
                "enabled": "yes",
                "url": "http://nextcloud-aio-ollama:11434/v1",
                "default_completion_model_id": threaded(PIN["model"]),
                "chat_endpoint_enabled": "1",
                "request_timeout": "900",
                "max_tokens": "1000",
                "llm_extra_params": '{"reasoning_effort": "none"}',
                "stt_url": f"http://{SPEECH}:8000/v1",
                "default_stt_model_id": local_ai.SPEECH_MODEL,
            },
        )
        # «IA» installs after the connector, which the suite app's steps install, from the image's code, with the Cargo list in its app
        # config, ia#12's contract: the suite's Cargo groups' ids.
        self.assertEqual(
            "Conector de la IA",
            json.loads(self.suite.apps["aps_suite"]["apps"])["integration_openai"],
        )
        self.assertLess(
            self.suite.commands.index(("aps_suite:steps",)),
            self.suite.commands.index(("app:enable", IA_APP)),
        )
        self.assertEqual(self.suite.apps[IA_APP]["enabled"], "yes")
        self.assertEqual(self.suite.apps[IA_APP]["cargos"], sorted(teams.ROLES))
        self.assertEqual(self.suite.apps[IA_APP]["preselected_model"], PIN["model"])
        self.assertIn("role-jefe-farmacia", self.suite.apps[IA_APP]["cargos"])
        self.assertIn(
            (
                "config:app:set",
                IA_APP,
                "cargos",
                "--type=array",
                f"--value={json.dumps(sorted(teams.ROLES))}",
            ),
            self.suite.commands,
        )
        # The log the install closes «IA»'s part with names the Model and that speech runs.
        self.assertIn(local_ai.READY.format(PIN["model"]), self.texts(install))
        self.assertTrue(self.browser.get("/api/state")[1]["ai"]["chosen"])

    def test_a_limited_container_reads_its_own_limit_and_the_engine_budgets_from_it(
        self,
    ):
        """An LXD box or any limited container reads its own limit, not its host's memory: Ollama's cap and the
        Speech model's follow the budget the reading leaves, and the model the engine builds carries the CPUs the
        suite may run on as its thread count."""
        install = self.on(memory_gib=32, limit_gib=16, cpus=6)
        self.assertEqual(self.steps(install)["IA"], ("green", None))
        self.assertEqual(
            self.suite.ollama,
            {
                "gpu": None,
                "memory_gib": 16
                - bootstrap_floors()["memory_gib"]
                - local_ai.SPEECH_CAP_GIB,
                "loaded": 2,
            },
        )
        self.assertEqual(self.suite.speech, {"memory_gib": local_ai.SPEECH_CAP_GIB})
        self.assertEqual(self.suite.derives, [(PIN["model"], 6)])
        self.assertEqual(
            self.suite.apps["integration_openai"]["default_completion_model_id"],
            threaded(PIN["model"]),
        )

    def test_on_the_speech_models_floor_the_speech_container_runs_and_the_connector_points_at_it(
        self,
    ):
        install = self.on(memory_gib=local_ai.SPEECH_MEMORY_GIB)
        self.assertEqual(self.steps(install)["IA"], ("green", None))
        self.assertEqual(self.suite.speech, {"memory_gib": local_ai.SPEECH_CAP_GIB})
        self.assertIn(
            (SPEECH, "running"),
            {(c["id"], c["state"]) for c in self.suite.containers()},
        )
        # The connector's speech address, its audio-to-text provider's own, and the model's name.
        self.assertEqual(
            self.suite.apps["integration_openai"],
            {
                "enabled": "yes",
                "url": "http://nextcloud-aio-ollama:11434/v1",
                "default_completion_model_id": threaded(PIN["model"]),
                "chat_endpoint_enabled": "1",
                "request_timeout": "900",
                "max_tokens": "1000",
                "llm_extra_params": '{"reasoning_effort": "none"}',
                "stt_url": f"http://{SPEECH}:8000/v1",
                "default_stt_model_id": local_ai.SPEECH_MODEL,
            },
        )

    def test_below_the_speech_models_floor_it_is_skipped_with_the_reason_and_the_connector_has_no_speech_address(
        self,
    ):
        install = self.on(memory_gib=local_ai.SPEECH_MEMORY_GIB - 1)
        self.assertEqual(self.steps(install)["IA"], ("green", None))
        self.assertFalse(self.suite.speech)
        self.assertNotIn(SPEECH, {c["id"] for c in self.suite.containers()})
        # The AI still works: Ollama and the connector are on, without the speech address.
        self.assertEqual(
            self.suite.apps["integration_openai"],
            {
                "enabled": "yes",
                "url": "http://nextcloud-aio-ollama:11434/v1",
                "default_completion_model_id": threaded(PIN["model"]),
                "chat_endpoint_enabled": "1",
                "request_timeout": "900",
                "max_tokens": "1000",
                "llm_extra_params": '{"reasoning_effort": "none"}',
            },
        )
        self.assertIn(
            local_ai.NO_SPEECH.format(
                local_ai.SPEECH_MEMORY_GIB - 1, local_ai.SPEECH_MEMORY_GIB
            ),
            self.texts(install),
        )

    def reader(self):
        """The reader's containers AIO lists, each with its state."""
        return {
            c["id"]: c["state"]
            for c in self.suite.containers()
            if c["id"].startswith(READER)
        }

    def assertReads(self):
        """Both of the reader's containers run and «IA» holds the address of the one that answers."""
        self.assertEqual(self.reader(), {READER: "running", READER_PARSER: "running"})
        self.assertEqual(
            self.suite.apps[IA_APP]["reader_url"], f"http://{READER}:8000/"
        )

    def test_the_reader_runs_wherever_ia_does_and_leaves_with_it(self):
        self.on(memory_gib=local_ai.MINIMUM_SERVER_GIB)
        self.assertReads()
        for on in (False, True):
            self.browser.request("POST", "/api/ai", {"on": on})
            self.until("done")
            if on:
                self.assertReads()
            else:
                self.assertEqual(self.reader(), {})

    def test_the_end_of_install_check_finds_either_part_of_the_reader_stopped(self):
        for part in (READER, READER_PARSER):
            with self.subTest(part):
                self.stop()
                self.setUp()
                self.suite.machine.update(memory_gib=local_ai.MINIMUM_SERVER_GIB)
                self.claim()
                self.suite.down = {"address"}  # another step stops the install
                self.browser.request("POST", "/api/ai", {"on": True})
                self.install()
                self.assertEqual(
                    self.steps(self.until("failed"))["IA"], ("green", None)
                )
                self.suite.states[part] = (part, "stopped")
                self.suite.down = set()
                self.install()
                status, reason = self.steps(self.until("failed"))["IA"]
                self.assertEqual(status, "failed")
                self.assertIn(
                    "El lector de documentos de «IA» no está en ejecución", reason
                )
                self.install()
                self.until("done")
                self.assertReads()

    def test_the_reader_s_definition_keeps_its_cap_its_scratch_volume_and_its_parser_without_network(
        self,
    ):
        """What the memory rule counts is what AIO caps, and no backup takes the documents' scratch volume."""
        definition = (
            Path(__file__).resolve().parents[2]
            / "community-containers/reader/reader.json"
        )
        parts = {
            c["container_name"]: c
            for c in json.loads(definition.read_text(encoding="utf-8"))[
                "aio_services_v1"
            ]
        }
        self.assertEqual(set(parts), {READER, READER_PARSER})
        self.assertEqual(
            sum(int(c["memory_limit"]) for c in parts.values()),
            local_ai.READER_CAP_GIB * 2**30,
        )
        self.assertEqual(parts[READER_PARSER]["internal_port"], "none")
        # AIO would ask a port whether it runs, and the reader answers one at a time: busy, it would look stopped.
        self.assertNotIn("internal_port", parts[READER])
        self.assertEqual(parts[READER]["depends_on"], [READER_PARSER])
        self.assertEqual(parts[READER]["volumes"], parts[READER_PARSER]["volumes"])
        for part in parts.values():
            self.assertTrue(part["read_only"])
            self.assertNotIn("backup_volumes", part)

    def test_the_speech_model_s_definition_asks_for_the_same_graphics_card_as_ollama_s(
        self,
    ):
        folder = Path(__file__).resolve().parents[2] / "community-containers"
        speech, ollama = (
            json.loads((folder / name / f"{name}.json").read_text(encoding="utf-8"))[
                "aio_services_v1"
            ][0]
            for name in ("speech", "ollama")
        )
        self.assertEqual(speech["devices"], ["/dev/dri"])
        self.assertTrue(speech["enable_nvidia_gpu"])
        for key in ("devices", "enable_nvidia_gpu"):
            self.assertEqual(speech[key], ollama[key])

    def test_left_off_the_install_runs_no_ollama_and_the_suite_has_no_provider(self):
        self.claim()
        self.install()
        install = self.until("done")
        self.assertEqual(self.steps(install)["IA"], ("green", None))
        self.assertEqual(
            (
                self.suite.ollama,
                self.suite.speech,
                self.suite.pulls,
                self.suite.volumes,
            ),
            (None, None, [], set()),
        )
        self.assertNotEqual(
            self.suite.apps.get("integration_openai", {}).get("enabled"), "yes"
        )
        self.assertNotIn(IA_APP, self.suite.apps)
        self.assertEqual(self.reader(), {})

    def test_turned_off_after_the_install_the_provider_is_gone_and_the_models_volume_stays(
        self,
    ):
        self.on(memory_gib=16)
        cargos = self.suite.apps[IA_APP]["cargos"]
        status, body = self.browser.request("POST", "/api/ai", {"on": False})
        self.assertEqual((status, body["ai"]["chosen"]), (200, False), body)
        install = self.until("done")
        self.assertIn("«IA»: se desactiva.", self.texts(install))
        self.assertEqual(self.suite.apps["integration_openai"]["enabled"], "no")
        # The app is disabled, its data kept.
        self.assertEqual(self.suite.apps[IA_APP]["enabled"], "no")
        self.assertEqual(self.suite.apps[IA_APP]["cargos"], cargos)
        self.assertIsNone(self.suite.ollama)
        self.assertFalse(self.suite.speech)
        listed = {c["id"] for c in self.suite.containers()}
        self.assertNotIn("nextcloud-aio-ollama", listed)
        self.assertNotIn(SPEECH, listed)
        self.assertEqual(self.suite.volumes, {"nextcloud_aio_ollama"})
        self.browser.request("POST", "/api/ai", {"on": True})
        self.until("done")
        self.assertEqual(
            self.suite.pulls,
            [PIN["model"], VECTORS["model"]],
            "the model in the kept volume was pulled again",
        )
        self.assertTrue(self.suite.speech)

    def test_an_upgrade_runs_it_again_idempotently_and_keeps_the_pins_the_settings_and_the_cargo_list(
        self,
    ):
        self.suite.found_gpu = amd(4)
        self.on(memory_gib=12)
        before = len(self.suite.commands)
        install = self.closed_and_upgraded()
        self.assertEqual(self.steps(install)["IA"], ("green", None))
        self.assertNotIn(
            ("app:enable", "integration_openai"),
            self.suite.commands[before:],
            "the upgrade enabled the connector Nextcloud kept enabled again",
        )
        self.assertNotIn(
            ("app:enable", IA_APP),
            self.suite.commands[before:],
            "an upgrade leaves «IA», already enabled, as it is",
        )
        self.assertEqual(
            self.suite.ollama,
            {
                "gpu": "amd",
                "memory_gib": 12 - bootstrap_floors()["memory_gib"],
                "loaded": 1,
            },
        )
        self.assertReads()
        self.assertEqual(
            (self.suite.pulled[PIN["model"]], self.suite.pulls),
            (PIN["digest"], [PIN["model"]]),
        )
        self.assertIn(
            threaded(PIN["model"]),
            self.suite.pulled,
            "the upgrade rebuilt the model with this server's CPUs as its thread count",
        )
        self.assertEqual(
            (
                self.suite.apps["integration_openai"]["default_completion_model_id"],
                self.suite.apps["integration_openai"]["request_timeout"],
                self.suite.apps[IA_APP]["cargos"],
            ),
            (threaded(PIN["model"]), "900", sorted(teams.ROLES)),
        )
        # The upgrade applies the Speech model's rule again: skipped below its floor, with the reason.
        self.assertFalse(self.suite.speech)
        self.assertIn(
            local_ai.NO_SPEECH.format(12, local_ai.SPEECH_MEMORY_GIB),
            self.texts(install),
        )
        # The row is the record: the choice the operator made is the wizard's state, which the upgrade keeps.
        self.assertTrue(self.browser.get("/api/state")[1]["ai"]["chosen"])

    def test_an_upgrade_runs_the_speech_model_again_under_the_same_rule(self):
        self.on(memory_gib=16)
        install = self.closed_and_upgraded()
        self.assertEqual(self.steps(install)["IA"], ("green", None))
        self.assertTrue(self.suite.speech)
        self.assertIn(
            (SPEECH, "running"),
            {(c["id"], c["state"]) for c in self.suite.containers()},
        )
        self.assertEqual(
            self.suite.apps["integration_openai"]["stt_url"], f"http://{SPEECH}:8000/v1"
        )

    def test_the_end_of_install_check_finds_the_speech_model_stopped_and_reintentar_starts_it_again(
        self,
    ):
        """The Speech model's container, stopped once its step went green, keeps «Listo» away until «Reintentar»."""
        self.suite.machine.update(memory_gib=16)
        self.claim()
        self.suite.down = {"address"}  # another step stops the install
        self.browser.request("POST", "/api/ai", {"on": True})
        self.install()
        self.assertEqual(self.steps(self.until("failed"))["IA"], ("green", None))
        self.assertTrue(self.suite.speech)
        self.suite.states.pop(SPEECH)
        self.suite.down = set()
        self.install()
        status, reason = self.steps(self.until("failed"))["IA"]
        self.assertEqual(status, "failed")
        self.assertIn("El contenedor del modelo de voz no está en ejecución", reason)
        self.install()
        self.until("done")
        self.assertTrue(self.suite.speech)

    def test_the_end_of_install_check_finds_the_speech_model_on_below_its_floor_and_reintentar_takes_it_off(
        self,
    ):
        """The Speech model's container, on below its floor, keeps «Listo» away: it belongs up only there."""
        self.suite.machine.update(memory_gib=local_ai.SPEECH_MEMORY_GIB - 1)
        self.claim()
        self.suite.down = {"address"}  # another step stops the install
        self.browser.request("POST", "/api/ai", {"on": True})
        self.install()
        self.assertEqual(self.steps(self.until("failed"))["IA"], ("green", None))
        self.assertFalse(self.suite.speech)
        self.suite.states[SPEECH] = ("IA (modelo de voz)", "running")
        self.suite.down = set()
        self.install()
        status, reason = self.steps(self.until("failed"))["IA"]
        self.assertEqual(status, "failed")
        self.assertIn(
            f"sigue instalado aunque el servidor tiene {local_ai.SPEECH_MEMORY_GIB - 1} GiB de memoria "
            f"y se requieren al menos {local_ai.SPEECH_MEMORY_GIB} GiB",
            reason,
        )
        self.install()
        self.until("done")
        self.assertFalse(self.suite.speech)

    def test_an_upgrade_at_the_minimum_installs_ia_from_a_v1_1_0_server_and_records_the_choice(
        self,
    ):
        """A v1.1.0 server with the AI on, at «IA»'s minimum server, as run.sh's upgrade path installs it: the
        upgrade's step installs «IA»'s app — at its App release, with the connector's tuning and the Cargo list —
        under the choice the wizard's state already holds: v1.1.0 offered no row to tick, and the row the upgrade
        runs with is the operator's own, so every installed app stays a default or a chosen one."""
        self.suite.found_gpu = amd(4)
        self.on(memory_gib=local_ai.MINIMUM_SERVER_GIB)
        self.assertEqual(self.close()[0], 200)
        self.stop()
        # v1.1.0 left the server with the AI on and none of what this release's «IA» adds — the app, the tuning,
        # the Cargo list were not there to keep — so the fake suite is set to what v1.1.0 left, as the ruling's
        # server stands at the upgrade, this time at the minimum.
        del self.suite.apps[local_ai.IA]
        for key in ("request_timeout", "max_tokens", "llm_extra_params"):
            self.suite.apps[local_ai.APP].pop(key)
        self.assertEqual(self.upgrade(), 0)
        self.start()
        self.browser = self.operator()
        install = self.until("done")
        self.assertEqual(self.steps(install)["IA"], ("green", None))
        self.assertIn(IA_APP, self.enabled())
        self.assertEqual(
            self.suite.apps[local_ai.APP],
            {
                "enabled": "yes",
                "url": "http://nextcloud-aio-ollama:11434/v1",
                "default_completion_model_id": threaded(PIN["model"]),
                "chat_endpoint_enabled": "1",
                "request_timeout": "900",
                "max_tokens": "1000",
                "llm_extra_params": '{"reasoning_effort": "none"}',
            },
        )
        self.assertEqual(self.suite.apps[IA_APP]["cargos"], sorted(teams.ROLES))
        # The row is the record: the choice the operator made is the wizard's state, which the upgrade keeps.
        self.assertTrue(self.browser.get("/api/state")[1]["ai"]["chosen"])

    def test_an_upgrade_below_the_minimum_server_keeps_the_engine_as_v1_1_0_left_it_and_says_why(
        self,
    ):
        """The owner's ruling of 2026-11-19: a server v1.1.0 left with the AI on, below the minimum server «IA»
        needs, keeps the engine through the upgrade exactly as v1.1.0 ran it — the suite's own floor and cap, the
        pinned model, the connector — installs no «IA» piece, and the summary the operator reads says why, naming
        the minimum."""
        self.suite.found_gpu = amd(4)
        self.on(memory_gib=local_ai.MINIMUM_SERVER_GIB)
        self.assertEqual(self.close()[0], 200)
        self.stop()
        # v1.1.0 left the server with the AI on and none of what this release's «IA» adds — the app, the tuning,
        # the Cargo list were not there to keep — so the fake suite is set to what v1.1.0 left, and the memory cut
        # below the minimum, as the ruling's server stands at the upgrade.
        del self.suite.apps[local_ai.IA]
        for key in ("request_timeout", "max_tokens", "llm_extra_params"):
            self.suite.apps[local_ai.APP].pop(key)
        self.suite.machine.update(memory_gib=10)
        # A GPU that holds the biggest Model changes nothing below the minimum: E2B stays.
        self.suite.found_gpu = nvidia(24)
        self.assertEqual(self.upgrade(), 0)
        self.start()
        self.browser = self.operator()
        install = self.until("done")
        self.assertEqual(self.steps(install)["IA"], ("green", None))
        self.assertEqual(
            self.suite.ollama,
            {
                "gpu": "nvidia",
                "memory_gib": 10 - bootstrap_floors()["memory_gib"],
                "loaded": 1,
            },
        )
        self.assertEqual(
            (self.suite.pulled[PIN["model"]], self.suite.pulls),
            (PIN["digest"], [PIN["model"]]),
        )
        self.assertEqual(
            self.suite.apps["integration_openai"],
            {
                "enabled": "yes",
                "url": "http://nextcloud-aio-ollama:11434/v1",
                "default_completion_model_id": PIN["model"],
                "chat_endpoint_enabled": "1",
            },
        )
        self.assertNotIn("ia", self.suite.apps)
        # The row stays ticked — the engine the upgrade kept is the previous release's — while the app is not
        # installed: the v1.1.0-keep is the one state where the choice is on without the app.
        self.assertTrue(self.browser.get("/api/state")[1]["ai"]["chosen"])
        note = (
            "El servidor tiene 10 GiB de memoria y «IA» necesita al menos 12 GiB: la actualización mantiene el motor "
            "tal como la versión anterior lo dejó y no instala la aplicación «IA»."
        )
        self.assertEqual(self.browser.get("/api/state")[1]["ai"]["note"], note)
        self.assertIn(note, self.texts(install))

    def test_an_upgrade_below_the_suite_s_own_floor_refuses_as_v1_1_0_did_and_shows_no_note(
        self,
    ):
        """A v1.1.0 server whose memory was cut to the suite's own floor after the AI went green: the upgrade's
        step refuses there, as v1.1.0's own refusal below its floor, with the step's below-minimum reason, and the
        summary under the choice carries no note, for the owner's ruling covers servers between the floor and the
        minimum alone."""
        floor = bootstrap_floors()["memory_gib"]
        self.suite.found_gpu = amd(4)
        self.on(memory_gib=local_ai.MINIMUM_SERVER_GIB)
        self.assertEqual(self.close()[0], 200)
        self.stop()
        self.suite.machine.update(memory_gib=floor)
        self.assertEqual(self.upgrade(), 0)
        self.start()
        self.browser = self.operator()
        status, reason = self.steps(self.until("failed"))["IA"]
        self.assertEqual(status, "failed")
        self.assertEqual(reason, local_ai.BELOW_MINIMUM)
        self.assertNotIn("note", self.browser.get("/api/state")[1]["ai"])

    def test_an_upgrade_of_a_server_that_left_the_ai_off_installs_no_ai_piece(self):
        """A v1.1.0 server with the AI off, below the minimum or above it, gets no AI piece from the upgrade: no
        container, no volume, no model pull, no connector, no «IA»."""
        self.claim()
        self.install()
        self.until("done")
        self.assertEqual(self.close()[0], 200)
        self.stop()
        self.assertEqual(self.upgrade(), 0)
        self.start()
        self.browser = self.operator()
        install = self.until("done")
        self.assertEqual(self.steps(install)["IA"], ("green", None))
        self.assertEqual(
            (self.suite.ollama, self.suite.pulls, self.suite.volumes), (None, [], set())
        )
        self.assertNotIn("ia", self.suite.apps)
        self.assertNotEqual(
            self.suite.apps.get("integration_openai", {}).get("enabled"), "yes"
        )

    def test_a_tag_the_registry_moved_off_the_pinned_digest_is_refused_and_no_provider_points_at_it(
        self,
    ):
        self.suite.registry = {PIN["model"]: "sha256:" + "f" * 64}
        self.suite.machine.update(memory_gib=16)
        self.claim()
        self.browser.request("POST", "/api/ai", {"on": True})
        self.install()
        status, reason = self.steps(self.until("failed"))["IA"]
        self.assertEqual(status, "failed")
        self.assertIn(f"El modelo {PIN['model']}", reason)
        self.assertNotIn(IA_APP, self.enabled())

    def test_a_server_below_the_minimum_server_refuses_it_naming_the_minimum_and_switches_nothing_on(
        self,
    ):
        """The minimum server is the Model's, #162's limits table: 12 GiB of memory on x86_64 with AVX2. A server
        that fell below it after the choice was made meets a step that refuses, naming the minimum, and switches
        nothing on. The bootstrap's 6 GiB floor stays the least for the rest of the suite, and the Model's cap stays
        the server's memory less it, so a server that reaches the minimum always leaves the Model its cap."""
        self.suite.machine.update(memory_gib=local_ai.MINIMUM_SERVER_GIB)
        self.claim()
        self.browser.request("POST", "/api/ai", {"on": True})
        self.suite.machine.update(memory_gib=11)  # one GiB below the minimum server
        self.install()
        status, reason = self.steps(self.until("failed"))["IA"]
        self.assertEqual(status, "failed")
        self.assertIn("12 GiB de memoria y un procesador x86_64 con AVX2", reason)
        self.assertEqual((self.suite.ollama, self.suite.pulls), (None, []))
        self.assertNotIn(IA_APP, self.enabled())
        for below in (
            {"memory_gib": 16, "avx2": False},
            {"memory_gib": 16, "x86_64": False},
        ):
            self.suite.machine.update(below)
            self.install()  # «Reintentar» runs the step again on this server
            status, reason = self.steps(self.until("failed"))["IA"]
            self.assertEqual(status, "failed", below)
            self.assertIn("x86_64 con AVX2", reason, below)
            self.assertIsNone(self.suite.ollama, below)
        self.suite.machine.update({"memory_gib": 16, "x86_64": True, "avx2": True})
        self.install()
        self.assertEqual(self.steps(self.until("done"))["IA"], ("green", None))

    def test_ia_without_its_app_in_the_image_names_it_in_red_and_sets_no_cargo_list(
        self,
    ):
        """A server whose image lacks «IA»'s app: the step names it in red and writes no Cargo list, while the connector
        and the Model answer."""
        self.suite.store.discard(local_ai.IA)
        self.suite.machine.update(memory_gib=16)
        self.claim()
        self.browser.request("POST", "/api/ai", {"on": True})
        self.install()
        status, reason = self.steps(self.until("failed"))["IA"]
        self.assertEqual(status, "failed")
        self.assertIn("«IA»: Nextcloud no pudo completar «occ app:enable ia»", reason)
        self.assertIn(
            ("nextcloud-aio-ollama", "running"),
            {(c["id"], c["state"]) for c in self.suite.containers()},
        )
        self.assertEqual(self.suite.apps["integration_openai"]["enabled"], "yes")
        self.assertNotIn("cargos", self.suite.apps.get(IA_APP, {}))

    def test_the_install_gives_ia_its_teams_and_the_cargos_that_manage_dirección_and_subdirección(
        self,
    ):
        """«IA»'s app config lists each declared team with its folder and jefatura, plus Dirección and Subdirección
        once each as equipos, and the two cargo groups that manage them."""
        self.claim()
        self.browser.request(
            "POST",
            "/api/teams",
            {"sectors": ["Norte"], "programs": ["Cardiovascular"], "unidades": []},
        )
        self.on(memory_gib=16)
        listed = [
            ("sector-norte", "sector", "Norte", "Sectores/Sector Norte", "jefe.norte"),
            (
                "prog-cardiovascular",
                "programa",
                "Cardiovascular",
                "Programas/Cardiovascular",
                "jefe.cardiovascular",
            ),
            (
                "unidad-direccion",
                "equipo",
                "Dirección",
                "Unidades/Dirección",
                "director",
            ),
            (
                "unidad-subdireccion",
                "equipo",
                "Subdirección",
                "Unidades/Subdirección",
                "subdirector",
            ),
        ]
        self.assertEqual(
            self.suite.apps[IA_APP]["escriba_teams"],
            [
                dict(zip(("id", "kind", "name", "folder", "jefatura"), row))
                for row in listed
            ],
        )
        self.assertEqual(
            self.suite.apps[IA_APP]["escriba_managers"],
            ["role-director-cesfam", "role-subdirector-jefe-tecnico"],
        )

    def delegations(self):
        """The commands that delegated «IA»'s administration, in the order the suite ran them."""
        return [c for c in self.suite.commands if c[0] == "admin-delegation:add"]

    def test_the_jefaturas_administer_ia_once_after_an_install_a_rerun_and_an_upgrade(
        self,
    ):
        self.suite.machine.update(memory_gib=16)
        self.claim()
        self.suite.down = {"address"}  # another step stops the install
        self.browser.request("POST", "/api/ai", {"on": True})
        self.install()
        self.until("failed")
        once = [("admin-delegation:add", "OCA\\Ia\\Settings\\Admin", "cat-jefaturas")]
        self.assertEqual(self.delegations(), once)
        self.assertEqual(
            self.suite.delegated, {"OCA\\Ia\\Settings\\Admin": ["cat-jefaturas"]}
        )
        self.suite.down = set()
        self.install()
        self.until("done")
        self.assertEqual(self.delegations(), once)
        # «Listo» closes once its sheet was downloaded (#411)
        self.browser.request("POST", "/api/sheet", {})
        self.assertEqual(self.browser.request("POST", "/api/close", {})[0], 200)
        self.stop()
        checked = len(self.suite.commands)
        self.assertEqual(self.upgrade(), 0)
        self.start()  # the Provisionador resumes the install by itself
        self.browser = self.operator()
        self.until("done")
        self.assertIn(
            ("admin-delegation:show", "--output=json"), self.suite.commands[checked:]
        )
        self.assertEqual(self.delegations(), once)

    def test_a_missing_delegation_turns_the_check_red_and_reintentar_gives_it_again(
        self,
    ):
        self.suite.machine.update(memory_gib=16)
        self.claim()
        self.suite.down = {"address"}  # another step stops the install
        self.browser.request("POST", "/api/ai", {"on": True})
        self.install()
        self.assertEqual(self.steps(self.until("failed"))["IA"], ("green", None))
        # Another group's delegation, an administrator's own, stays and does not stand in for the jefaturas'.
        self.suite.delegated = {local_ai.ADMINISTRATION: ["informatica"]}
        self.suite.down = set()
        self.install()
        self.assertEqual(
            self.steps(self.until("failed"))["IA"], ("failed", local_ai.UNDELEGATED)
        )
        self.install()
        self.until("done")
        self.assertEqual(
            self.suite.delegated,
            {local_ai.ADMINISTRATION: ["informatica", "cat-jefaturas"]},
        )

    def test_a_teams_list_out_of_step_turns_the_check_red_and_reintentar_writes_it_again(
        self,
    ):
        """The end-of-install check holds each key of «IA»'s app config in step, like the Cargo list."""
        self.suite.machine.update(memory_gib=16)
        self.claim()
        self.suite.down = {"address"}  # another step stops the install
        self.browser.request(
            "POST", "/api/teams", {"sectors": ["Norte"], "programs": [], "unidades": []}
        )
        self.browser.request("POST", "/api/ai", {"on": True})
        self.install()
        self.assertEqual(self.steps(self.until("failed"))["IA"], ("green", None))
        keys = ("escriba_teams", "escriba_managers", "gpu_vendor")
        right = {key: self.suite.apps[IA_APP][key] for key in keys}
        for key in keys:
            self.suite.apps[IA_APP][key] = []
        self.suite.down = set()
        self.install()
        status, reason = self.steps(self.until("failed"))["IA"]
        self.assertEqual(status, "failed")
        for key in keys:
            self.assertIn(f"{IA_APP}.{key}", reason)
        self.install()
        self.until("done")
        self.assertEqual({key: self.suite.apps[IA_APP][key] for key in keys}, right)

    def test_a_cargo_list_out_of_step_turns_the_check_red_and_reintentar_writes_it_again(
        self,
    ):
        """The end-of-install check holds the Cargo list in step with the suite's Cargo groups, and a rerun writes it
        again."""
        self.suite.machine.update(memory_gib=16)
        self.claim()
        self.suite.down = {"address"}  # another step stops the install
        self.browser.request("POST", "/api/ai", {"on": True})
        self.install()
        self.assertEqual(self.steps(self.until("failed"))["IA"], ("green", None))
        self.suite.apps[IA_APP]["cargos"] = ["role-ajena"]
        self.suite.down = set()
        self.install()
        status, reason = self.steps(self.until("failed"))["IA"]
        self.assertEqual(status, "failed")
        self.assertIn(f"{IA_APP}.{'cargos'}", reason)
        self.install()
        self.until("done")
        self.assertEqual(self.suite.apps[IA_APP]["cargos"], sorted(teams.ROLES))

    def test_a_choice_that_is_not_on_or_off_or_one_made_while_installing_is_refused_and_changes_nothing(
        self,
    ):
        self.claim()
        for on in ("sí", 1, None):
            status, body = self.browser.request("POST", "/api/ai", {"on": on})
            self.assertEqual(status, 400, on)
            self.assertIn("IA", body["error"])
        self.suite.release.clear()
        self.install()
        status, body = self.browser.request("POST", "/api/ai", {"on": True})
        self.assertEqual(status, 409)
        self.assertIn("Espera", body["error"])
        self.suite.release.set()
        self.until("done")
        self.assertFalse(self.browser.get("/api/state")[1]["ai"]["chosen"])
        self.assertIsNone(self.suite.ollama)


class InterruptedInstall(InstallTest):
    """An install that a Provisionador restart cut short resumes by itself, from AIO's own state."""

    def restart(self):
        """The Provisionador dies while AIO starts the suite, as systemd restarts it; AIO goes on."""
        port, worker = self.server.server_address[1], self.server.app.worker
        self.stop()
        self.suite.dies = True
        self.suite.release.set()
        worker.join(5)
        self.suite.dies = False
        self.start(port)

    def interrupted_start(self, states):
        self.claim()
        self.suite.release.clear()
        self.suite.states = states
        self.install()
        self.until_step("Inicio de la suite", "running")
        self.until_pressed()  # the step runs a moment before it presses AIO's start
        self.assertEqual(self.suite.starts, 1)

    def test_a_restart_while_aio_starts_waits_for_it_and_never_sends_its_start_again(
        self,
    ):
        self.interrupted_start(
            {
                "nextcloud-aio-database": ("PostgreSQL", "running"),
                "nextcloud-aio-apache": ("Apache", "stopped"),
            }
        )
        self.restart()
        self.assertEqual(
            self.until_step("Inicio de la suite", "running")["status"], "installing"
        )
        self.suite.states = {
            "nextcloud-aio-database": ("PostgreSQL", "running"),
            "nextcloud-aio-apache": ("Apache", "running"),
        }
        self.until("done")
        self.assertEqual(self.suite.starts, 1)

    def test_once_aio_started_the_suite_a_silent_log_names_the_containers_not_running_yet(
        self,
    ):
        """Apache runs as the resumed step reads the containers: AIO started them all, and the step waits for the rest."""
        clock = Clock()
        late = "Inicio de la suite: aún no están en ejecución: Talk."
        self.interrupted_start(
            {
                "nextcloud-aio-apache": ("Apache", "stopped"),
                "nextcloud-aio-talk": ("Talk", "stopped"),
            }
        )
        self.suite.states = {
            "nextcloud-aio-apache": ("Apache", "running"),
            "nextcloud-aio-talk": ("Talk", "starting"),
        }
        # No seam reaches the heartbeat's clock: the step's readings run on the fake one.
        with mock.patch.object(start, "time", clock):
            self.restart()
            install = self.until_logged(
                "Inicio de la suite: AIO inició todos los contenedores."
            )
            resumed = self.texts(install).index(
                "El Provisionador se reinició y continúa la instalación."
            )
            self.assertIn(
                "Inicio de la suite: AIO inició todos los contenedores.",
                self.texts(install)[resumed:],
            )
            self.assertTrue(clock.until_read(0))  # the step logged that line at 0
            self.assertTrue(clock.until_read(start.HEARTBEAT))
            self.assertIn(late, self.texts(self.progress()))
            self.suite.states["nextcloud-aio-talk"] = ("Talk", "running")
            self.until("done")
        self.assertEqual(self.suite.starts, 1)

    def test_a_resumed_install_says_so_in_its_log(self):
        self.interrupted_start(
            {
                "nextcloud-aio-database": ("PostgreSQL", "running"),
                "nextcloud-aio-apache": ("Apache", "stopped"),
            }
        )
        self.restart()
        self.suite.states = {
            "nextcloud-aio-database": ("PostgreSQL", "running"),
            "nextcloud-aio-apache": ("Apache", "running"),
        }
        texts = [line["text"] for line in self.until("done")["log"]]
        resumed = texts.index("El Provisionador se reinició y continúa la instalación.")
        self.assertEqual(texts.count(texts[resumed]), 1)
        self.assertEqual(texts[resumed + 1], "Paso «Inicio de la suite»: en curso.")

    def test_a_suite_aio_started_while_the_provisionador_was_down_counts_as_started(
        self,
    ):
        """Once Apache runs, AIO's login is closed: nothing is asked of AIO's page again."""
        self.interrupted_start({"nextcloud-aio-apache": ("Apache", "stopped")})
        self.suite.states = {"nextcloud-aio-apache": ("Apache", "running")}
        self.restart()
        self.assertEqual(
            self.steps(self.until("done"))["Inicio de la suite"], ("green", None)
        )
        self.assertEqual(self.suite.starts, 1)


class Clock:
    """The heartbeat's clock, which the test moves. It counts the step's readings of it, so the test waits on the step,
    never on real time."""

    def __init__(self):
        self.now, self.reads, self.changed = 0.0, 0, threading.Condition()

    def monotonic(self):
        with self.changed:
            self.reads += 1
            self.changed.notify_all()
            return self.now

    def until_read(self, now):
        """Set the time to `now`, then wait until the step read it twice: True once it did. While a container does not
        run, the step reads the clock once each reading of the containers and again after each line it logs, so with one
        thread reading, a line it logged before and its first reading at `now` are both over by then."""
        with self.changed:
            self.now, wanted = now, self.reads + 2
            return self.changed.wait_for(lambda: self.reads >= wanted, timeout=10)


class InstallLog(InstallTest):
    """«Registro de la instalación»: a timestamped Spanish line for each «Instalar» and «Reintentar», each step that
    starts, finishes or fails with its reason, and each change in AIO's reading of a container while the suite starts;
    the latest of them, newest last, the same in the Provisionador's journal. No line carries a secret."""

    START = "Inicio de la suite"

    def test_each_step_logs_when_it_starts_and_finishes_and_the_journal_has_the_same_lines(
        self,
    ):
        self.claim()
        self.install()
        install = self.until("done")
        for line in install["log"]:
            self.assertEqual(set(line), {"time", "text"})
            self.assertIsNotNone(datetime.fromisoformat(line["time"]).tzinfo)
        texts = self.texts(install)
        self.assertEqual(texts[0], "«Instalar»: comienza la instalación.")
        self.assertEqual(
            texts[-2:],
            [
                "Comienza la comprobación final de la instalación.",
                "La instalación terminó.",
            ],
        )
        for name in self.steps(install):
            started, green = f"Paso «{name}»: en curso.", f"Paso «{name}»: completado."
            self.assertEqual((texts.count(started), texts.count(green)), (1, 1), name)
            self.assertLess(texts.index(started), texts.index(green), name)
        self.assertEqual(self.journal.getvalue().splitlines(), texts)

    def test_a_failed_step_logs_its_reason_and_reintentar_adds_lines(self):
        self.claim()
        self.suite.down = {"aio"}
        self.install()
        install = self.until("failed")
        reason = self.steps(install)["Componentes"][1]
        self.assertIn(
            f"Paso «Componentes»: no se completó. {reason}", self.texts(install)
        )
        self.assertIn(
            f"Paso «{self.START}»: aún no comienza. Espera a que se complete: «Componentes», «Copias de seguridad».",
            self.texts(install),
        )
        before = len(install["log"])
        self.suite.down = set()
        self.install()
        retried = self.texts(self.until("done"))[before:]
        self.assertEqual(
            retried[0], "«Reintentar»: se repiten los pasos que no se completaron."
        )
        self.assertIn("Paso «Componentes»: completado.", retried)
        self.assertNotIn(
            "Paso «Dirección de la suite»: en curso.",
            retried,
            "a green step does not run again",
        )

    def test_each_change_in_aios_reading_of_a_container_while_the_suite_starts_is_logged(
        self,
    ):
        self.claim()
        self.suite.release.clear()
        self.suite.states = {
            "nextcloud-aio-database": ("PostgreSQL", "running"),
            "nextcloud-aio-nextcloud": ("Servidor de aplicaciones", "starting"),
            "nextcloud-aio-fulltextsearch": ("Fulltextsearch", "stopped"),
        }
        self.install()
        self.until_pressed()  # the step reads the containers once, then presses AIO's start
        self.suite.states["nextcloud-aio-fulltextsearch"] = (
            "Fulltextsearch",
            "starting",
        )
        self.until_logged("Contenedor «Búsqueda de texto completo»: iniciando.")
        self.suite.release.set()
        texts = self.texts(self.until("done"))
        start, end = (
            texts.index(f"Paso «{self.START}»: en curso."),
            texts.index(f"Paso «{self.START}»: completado."),
        )
        self.assertEqual(
            [t for t in texts[start + 1 : end] if t.startswith("Contenedor")],
            [
                "Contenedor «PostgreSQL»: en ejecución.",
                "Contenedor «Servidor de aplicaciones»: iniciando.",
                "Contenedor «Búsqueda de texto completo»: en espera.",
                "Contenedor «Búsqueda de texto completo»: AIO descarga su imagen.",
                "Contenedor «Búsqueda de texto completo»: iniciando.",
                "Contenedor «Servidor de aplicaciones»: en ejecución.",
                "Contenedor «Búsqueda de texto completo»: en ejecución.",
            ],
        )
        self.assertEqual(
            set(texts[start + 1 : end])
            - {t for t in texts if t.startswith("Contenedor")},
            {f"{self.START}: AIO inició todos los contenedores."},
        )
        self.assertEqual(
            len([t for t in texts if t.startswith("Contenedor")]),
            7,
            "only while the suite starts",
        )

    def test_as_aio_answers_its_start_the_log_names_each_container_whose_image_it_downloads(
        self,
    ):
        """In turn, by the name the progress shows, in our own words: nothing AIO wrote reaches the log."""
        self.claim()
        self.suite.states = {
            "nextcloud-aio-database": ("PostgreSQL", "running"),
            "nextcloud-aio-fulltextsearch": ("Fulltextsearch", "stopped"),
            "nextcloud-aio-apache": ("Apache & Caddy", "stopped"),
        }
        self.install()
        texts = self.texts(self.until("done"))
        start, end = (
            texts.index(f"Paso «{self.START}»: en curso."),
            texts.index(f"{self.START}: AIO inició todos los contenedores."),
        )
        self.assertEqual(
            [t for t in texts[start + 1 : end] if "imagen" in t],
            [
                "Contenedor «Búsqueda de texto completo»: AIO descarga su imagen.",
                "Contenedor «Apache & Caddy»: AIO descarga su imagen.",
            ],
        )
        self.assertEqual(
            len([t for t in texts if "imagen" in t]),
            2,
            "only while AIO's start answers",
        )
        for raw in ("Descargando", "Iniciando", "<", "&amp;"):
            self.assertNotIn(raw, "\n".join(texts))
            self.assertNotIn(raw, self.journal.getvalue())

    def test_while_aio_starts_the_suite_a_silent_log_says_how_many_containers_run(self):
        """Once the step wrote nothing for HEARTBEAT seconds while a container does not run yet."""
        clock = Clock()
        counted = f"{self.START}: AIO descarga e inicia los contenedores; 1 de 3 en ejecución."
        self.claim()
        self.suite.release.clear()
        self.suite.states = {
            "nextcloud-aio-database": ("PostgreSQL", "running"),
            "nextcloud-aio-nextcloud": ("Servidor de aplicaciones", "starting"),
            "nextcloud-aio-fulltextsearch": ("Fulltextsearch", "stopped"),
        }
        # No seam reaches the heartbeat's clock: the step's readings run on the fake one.
        with mock.patch.object(start, "time", clock):
            self.install()
            self.until_pressed()  # its last line logged at 0, the step waits for AIO's start
            self.assertTrue(clock.until_read(start.HEARTBEAT - 1))
            self.assertNotIn(counted, self.texts(self.progress()))
            self.assertTrue(clock.until_read(start.HEARTBEAT))
            self.assertIn(counted, self.texts(self.progress()))
            self.suite.release.set()
            texts = self.texts(self.until("done"))
        self.assertEqual(texts.count(counted), 1)
        self.assertLess(
            texts.index(counted),
            texts.index(f"{self.START}: AIO inició todos los contenedores."),
        )

    def test_the_log_keeps_its_latest_lines_newest_last(self):
        self.claim()
        self.suite.down = {"aio"}
        self.install()
        self.until("failed")
        for _ in range(runner.LINES):
            self.install()
            log = self.until("failed")["log"]
            if "«Instalar»: comienza la instalación." not in self.texts({"log": log}):
                break
        self.assertEqual(len(log), runner.LINES)
        self.assertEqual(
            [line["time"] for line in log], sorted(line["time"] for line in log)
        )
        self.assertIn(
            "«Reintentar»: se repiten los pasos que no se completaron.",
            self.texts({"log": log}),
        )

    def test_no_line_carries_a_password_the_passphrase_or_the_links_secret(self):
        link = self.link()
        self.browser = Browser(link.url)
        self.assertEqual(self.browser.open(link.url)[0], 200)
        self.claim()
        self.suite.down = {"nextcloud"}
        self.install()
        self.until("failed")
        self.suite.down = set()
        self.install()
        logged = "\n".join(self.texts(self.until("done")))
        passwords = [user["password"] for user in self.suite.users.values()]
        self.assertGreater(len(passwords), 1, "the install made people's accounts")
        for secret in (
            FakeSuite.PASSPHRASE,
            FakeSuite.ADMINISTRATOR,
            FakeSuite.BACKUP_PASSWORD,
            urlsplit(link.url).fragment,
            *passwords,
        ):
            self.assertNotIn(secret, logged)
            self.assertNotIn(secret, self.journal.getvalue())


TOKENS = brand.tokens()
MOTTO = "La salud que compartimos es la que mejora"


class CustomMenu(InstallTest):
    """The install hands the brand's dark violet to the Suite app, whose step paints the custom menu."""

    def test_the_brand_token_files_dark_violet_is_handed_to_the_suite_app_before_its_steps_run(
        self,
    ):
        self.claim()
        self.install()
        self.until("done")
        violet = (
            "config:app:set",
            "aps_suite",
            "menu_color",
            f"--value={TOKENS['--aps-violet-dark']}",
        )
        self.assertLess(
            self.suite.commands.index(violet),
            self.suite.commands.index(("aps_suite:steps",)),
        )


class Search(InstallTest):
    """Full-text search as AIO sets it up with its switch: the suite app builds the search index in its steps, which the
    install runs, and the files provider is the Suite manifest's fork in place of AIO's store copy. When AIO turned its
    app off, the step fails saying so and every other step goes on."""

    def test_instalar_builds_the_index_with_the_files_provider_on(
        self,
    ):
        self.claim()
        self.install()
        self.until("done")
        self.assertTrue(self.suite.indexed)
        self.assertEqual("yes", self.suite.apps["files_fulltextsearch"]["enabled"])

    def test_an_app_aio_turned_off_fails_its_step_saying_so_and_every_other_step_goes_on(
        self,
    ):
        self.suite.apps["fulltextsearch"]["enabled"] = "no"
        self.claim()
        self.install()
        steps = self.steps(install := self.until("failed"))
        self.assertIn(
            "búsqueda de texto completo porque su contenedor no respondió a tiempo",
            steps[STEPS][1],
        )
        self.assertEqual(self.named(install, "failed"), {STEPS})
        self.assertEqual(self.named(install, "green"), set(steps) - {STEPS})
        self.assertFalse(self.suite.indexed)

    def test_with_the_search_apps_off_the_handover_and_the_suite_steps_still_run(self):
        self.suite.apps["fulltextsearch"]["enabled"] = "no"
        self.claim()
        self.install()
        steps = self.steps(self.until("failed"))
        self.assertIn("búsqueda de texto completo", steps[STEPS][1])
        self.assertIn(("aps_suite:steps",), self.suite.commands)
        self.assertEqual(self.suite.apps["aps_suite"]["timezone"], "America/Santiago")

    def test_the_end_of_install_check_finds_the_search_apps_turned_off_after_their_step(
        self,
    ):
        self.claim()
        self.suite.down = {"address"}  # another step stops the install
        self.install()
        self.assertEqual(self.steps(self.until("failed"))[STEPS], ("green", None))
        self.suite.apps["fulltextsearch"]["enabled"] = "no"
        self.suite.down = set()
        self.install()
        status, reason = self.steps(self.until("failed"))[STEPS]
        self.assertEqual(status, "failed")
        self.assertIn("búsqueda de texto completo", reason)


class Listo(InstallTest):
    """«Listo» hands over the passwords file, kept root-only on the server, and the wizard closes: the link and every
    session stop working and the Provisionador stops."""

    def command(self, *args):
        r = subprocess.run(
            [
                sys.executable,
                "-B",
                str(HERE / "provisionador.py"),
                *args,
                "--state",
                str(self.state),
            ],
            capture_output=True,
            check=False,
            text=True,
            timeout=60,
        )
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def test_the_passwords_file_is_handed_over_only_at_listo(self):
        self.claim()
        self.suite.answering = False
        self.install()
        self.until_checked("Dirección de la suite")
        status, body = self.browser.request("POST", "/api/close", {})
        self.assertEqual(status, 409)
        self.assertIn("«Listo»", body["error"])
        self.assertEqual(self.browser.get("/api/state")[0], 200)

    def test_listo_hands_over_the_passwords_file_and_the_wizard_closes(self):
        self.claim()
        self.install()
        self.until("done")
        status, body = self.close()
        self.assertEqual(status, 200)
        passwords = body["passwords"]
        for text in (
            f"https://{NAME}",
            "admin",
            FakeSuite.ADMINISTRATOR,
            FakeSuite.PASSPHRASE,
        ):
            self.assertIn(text, passwords)
        kept = self.state / "contrasenas.txt"
        self.assertEqual(
            (kept.read_text(encoding="utf-8"), kept.stat().st_mode & 0o777),
            (passwords, 0o600),
        )
        self.thread.join(5)
        self.assertFalse(self.thread.is_alive(), "the Provisionador stops")

        port = self.server.server_address[1]
        self.stop()
        self.start(port)
        self.assertEqual(self.browser.get("/api/state")[0], 401)
        printed = self.command("link")
        self.assertIn(f"https://{NAME}", printed)
        self.assertIn(str(kept), printed)
        self.assertNotIn("#", printed)
        self.assertIn("se cerró", self.command("serve"))

    def test_the_passwords_file_lists_the_backup_encryption_password_aio_holds_to_restore_a_backup(
        self,
    ):
        self.suite.backup_password = "cifrado-que-aio-genero"
        self.claim()
        self.install()
        self.until("done")
        passwords = self.close()[1]["passwords"]
        self.assertIn(
            "\nCopias de seguridad: contraseña necesaria para restaurar una copia en este u otro servidor\n"
            "  Contraseña de cifrado: cifrado-que-aio-genero\n",
            passwords,
        )

    def test_without_the_backup_encryption_password_the_passwords_file_says_so_and_is_not_written(
        self,
    ):
        self.suite.backup_password = None
        self.claim()
        self.install()
        install = self.until("failed")
        failed = {"Archivo de contraseñas", "Cuentas de cargo", "Cuentas del personal"}
        self.assertEqual(self.named(install, "failed"), failed)
        reasons = {self.steps(install)[name][1] for name in failed}
        self.assertEqual(len(reasons), 1, reasons)
        reason = reasons.pop()
        self.assertIn("contraseña de cifrado de las copias de seguridad", reason)
        self.assertIn("Reintentar", reason)
        self.assertFalse((self.state / "contrasenas.txt").exists())
        self.suite.backup_password = FakeSuite.BACKUP_PASSWORD
        self.install()
        self.until("done")
        self.assertIn(
            f"  Contraseña de cifrado: {FakeSuite.BACKUP_PASSWORD}\n",
            self.close()[1]["passwords"],
        )


class RecoverySheet(InstallTest):
    """«Listo»'s Recovery sheet: the suite's address, where the backups are and their key, which the operator downloads
    before the wizard closes."""

    def listed(self, backups=None, disks=()):
        self.suite.found_disks += disks
        self.claim()
        if backups:
            self.assertEqual(self.choose(backups=backups)[0], 200)
        self.install()
        self.until("done")

    def sheet(self):
        status, body = self.browser.request("POST", "/api/sheet", {})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["file"], "hoja-de-recuperacion.html")
        return body["sheet"]

    def test_the_wizard_closes_only_once_the_sheet_was_downloaded(self):
        self.listed()
        self.assertTrue(self.progress()["sheet_pending"])
        status, body = self.browser.request("POST", "/api/close", {})
        self.assertEqual(status, 409)
        self.assertIn("hoja de recuperación", body["error"])
        self.sheet()
        self.assertFalse(self.progress()["sheet_pending"])
        self.assertEqual(self.browser.request("POST", "/api/close", {})[0], 200)

    def reach_listo_under_an_earlier_release(self):
        """«Listo» as an earlier release leaves it: no record that the sheet is pending."""
        self.listed()
        with provisionador.State(self.state).change() as s:
            s.pop("sheet_pending", None)

    def test_a_server_at_listo_from_an_earlier_release_is_not_asked(self):
        self.reach_listo_under_an_earlier_release()
        self.assertFalse(self.progress()["sheet_pending"])
        self.assertEqual(self.browser.request("POST", "/api/close", {})[0], 200)

    def test_a_later_run_does_not_ask_a_server_from_an_earlier_release(self):
        self.reach_listo_under_an_earlier_release()
        self.browser.request("POST", "/api/ai", {"on": True})
        self.until("done")
        self.assertFalse(self.progress()["sheet_pending"])

    def test_a_later_run_does_not_ask_for_a_sheet_already_handed_over(self):
        self.listed()
        self.sheet()
        self.browser.request("POST", "/api/ai", {"on": True})
        self.until("done")
        self.assertFalse(self.progress()["sheet_pending"])

    def test_no_sheet_before_listo(self):
        self.claim()
        status, body = self.browser.request("POST", "/api/sheet", {})
        self.assertEqual(status, 409)
        self.assertNotIn(FakeSuite.BACKUP_PASSWORD, json.dumps(body))

    def test_the_sheet_holds_the_address_the_backup_folder_and_the_key_and_no_other_secret(
        self,
    ):
        self.listed()
        sheet = self.sheet()
        self.assertEqual(
            recovery.fields(sheet),
            {
                "Dirección de la suite": f"https://{NAME}",
                "Carpeta": "/var/backups/aps-conecta",
                "Clave de las copias": FakeSuite.BACKUP_PASSWORD,
            },
        )
        for secret in (
            FakeSuite.ADMINISTRATOR,
            FakeSuite.PASSPHRASE,
            *(
                user["password"]
                for user in self.suite.users.values()
                if "password" in user
            ),
        ):
            self.assertNotIn(secret, sheet)
        self.assertNotIn("admin", sheet)
        for kept in ("state.json",):
            self.assertNotIn(
                FakeSuite.BACKUP_PASSWORD,
                (self.state / kept).read_text(encoding="utf-8"),
            )

    def test_the_sheet_names_the_backup_disk(self):
        self.listed({"disk": "copias"}, [disk("copias", model="Disco <A & B>")])
        sheet = self.sheet()
        self.assertNotIn("<A", sheet)
        fields = recovery.fields(sheet)
        self.assertEqual(
            (fields["Disco"], fields["Carpeta"]),
            (
                "Disco <A & B> (/dev/copias)",
                "/mnt/aps-conecta/copias/aps-conecta/copias",
            ),
        )

    def test_with_the_backup_disk_gone_the_sheet_names_its_folder_and_the_wizard_closes(
        self,
    ):
        self.listed({"disk": "copias"}, [disk("copias")])
        self.suite.found_disks.pop()
        fields = recovery.fields(self.sheet())
        self.assertNotIn("Disco", fields)
        self.assertEqual(
            fields["Carpeta"], "/mnt/aps-conecta/copias/aps-conecta/copias"
        )
        self.assertEqual(self.browser.request("POST", "/api/close", {})[0], 200)

    def test_the_sheet_names_the_other_computer_as_almacenamiento_asked_for_it(self):
        self.listed({"ssh": RemoteBackup.HOSTED})
        fields = recovery.fields(self.sheet())
        self.assertEqual(
            {
                k: fields[k]
                for k in ("Nombre o dirección", "Puerto", "Usuario", "Carpeta")
            },
            {
                "Nombre o dirección": "xyz.repo.borgbase.com",
                "Puerto": "22",
                "Usuario": "xyz",
                "Carpeta": "./repo",
            },
        )


class RestoreACopy(WizardTest):
    """«Restaurar una copia»: the copies on a disk or in a folder, opened with their key, listed with the establishment
    they are of, or refused with the reason."""

    KEY = "clave-inventada-de-las-copias"
    PLACE: ClassVar[dict] = {"folder": "/srv/copias"}
    NIGHTS = ("20261103_050000-nextcloud-aio", "20261102_050000-nextcloud-aio")

    def setUp(self):
        super().setUp()
        self.browser = self.operator()
        self.suite.copies_key = self.KEY
        self.suite.copies = {
            "archives": 2,
            "copies": [[name, size] for name, size in zip(self.NIGHTS, (3000, 2000))],
            "address": NAME,
            "code": "999001",
            "version": None,
            "release": None,
        }
        self.folder = self.register.parent / "copias"
        self.folder.mkdir()
        self.suite.copies_folders["/srv/copias"] = self.folder

    def repository(self):
        """AIO's repository in the copies' folder."""
        repository = self.folder / copies.BORG
        repository.mkdir()
        (repository / "config").write_text("[repository]\nversion = 1\n")
        return repository

    def look(self, place=None, key=KEY):
        return self.browser.request(
            "POST", "/api/copies", {"place": place or self.PLACE, "key": key}
        )

    def refused(self, message, **asked):
        """The look is refused with the message, and AIO is never asked to open the copies."""
        status, body = self.look(**asked)
        self.assertEqual((status, body), (400, {"error": message}))
        self.assertEqual(self.suite.aio_tested, [])

    def test_the_copies_are_listed_newest_first_with_their_size_and_establishment(self):
        self.repository()
        status, body = self.look()
        self.assertEqual(status, 200, body)
        self.assertEqual(
            body["copies"],
            [
                {
                    "archive": self.NIGHTS[0],
                    "time": "2026-11-03T05:00:00Z",
                    "size": 3000,
                },
                {
                    "archive": self.NIGHTS[1],
                    "time": "2026-11-02T05:00:00Z",
                    "size": 2000,
                },
            ],
        )
        self.assertEqual(
            (body["address"], body["centre"]["name"], body["centre"]["comuna"]),
            (NAME, "Centro de Salud Familiar Los Castaños", "Santiago"),
        )
        self.assertEqual(self.suite.aio_tested, [(str(self.folder), self.KEY)])

    def test_the_key_is_taken_without_the_spaces_around_it(self):
        self.repository()
        self.assertEqual(self.look(key=f" {self.KEY}\n")[0], 200)

    def test_an_establishment_outside_the_register_is_shown_by_its_address_alone(self):
        self.repository()
        self.suite.copies["code"] = "999888"
        body = self.look()[1]
        self.assertEqual((body["address"], body["centre"]), (NAME, None))

    def test_a_wrong_key_an_empty_folder_and_another_programs_backup_are_told_apart(
        self,
    ):
        self.refused(copies.EMPTY)
        (self.folder / "lost+found").mkdir()
        self.refused(copies.EMPTY)
        (self.folder / copies.BORG).mkdir()
        self.refused(copies.EMPTY)
        (self.folder / copies.BORG).rmdir()
        (self.folder / "respaldo.tib").write_text("otro programa")
        self.refused(copies.OTHER)
        (self.repository() / "config").write_text("[otro]\n")
        self.refused(copies.OTHER)
        (self.folder / copies.BORG / "config").write_text("[repository]\n")
        self.refused(copies.WRONG_KEY, key="otra-clave-inventada")
        self.assertEqual(self.look()[0], 200)
        self.assertEqual(
            len({copies.EMPTY, copies.OTHER, copies.WRONG_KEY}), 3, "three reasons"
        )

    def test_a_look_that_finds_nothing_tells_the_journal_what_it_saw(self):
        def told():
            with mock.patch("sys.stderr", io.StringIO()) as journal:
                self.refused(copies.EMPTY)
            return journal.getvalue()

        nowhere = "copies: no copy found: no repository in the folder, which holds {}\n"
        self.assertEqual(told(), nowhere.format("[]"))
        (self.folder / copies.BORG).mkdir()
        self.assertEqual(told(), nowhere.format("['borg']"))
        (self.folder / copies.BORG).rmdir()
        self.repository()
        self.suite.copies.update(archives=0, copies=[])
        self.assertEqual(
            told(), "copies: no copy found: Borg's repository holds no archive\n"
        )

    def test_what_borg_finds_is_the_suites_only_when_it_looks_like_it(self):
        self.repository()
        found = dict(self.suite.copies)
        for message, changed in (
            (copies.EMPTY, {"archives": 0, "copies": []}),
            (copies.OTHER, {"copies": []}),
            (copies.OTHER, {"address": None}),
            (copies.OTHER, {"address": "a" * 254}),
            (copies.OTHER, {"address": "<img src=x>"}),
            (copies.OTHER, {"address": ["a"]}),
            (copies.OTHER, {"code": None}),
            (copies.OTHER, {"code": {"a": 1}}),
        ):
            self.suite.copies = {**found, **changed}
            with self.subTest(changed):
                self.refused(message)
        self.suite.copies = {**found, "address": "a" * 253}
        self.assertEqual(self.look()[0], 200)
        self.suite.copies = {**found, "copies": [[self.NIGHTS[0], None]]}
        self.assertIsNone(self.look()[1]["copies"][0]["size"])

    def test_borgs_failures_other_than_the_key_say_whose_they_are(self):
        self.repository()
        for code, message in (
            (15, copies.OTHER),
            (42, copies.OTHER),
            (1, copies.UNREADABLE),
            (83, copies.UNREADABLE),
        ):
            self.suite.borg_code = code
            self.refused(message)

    def test_copies_in_use_are_refused_and_their_lock_stays(self):
        repository = self.repository()
        for lock, make in (
            ("lock.exclusive", Path.mkdir),
            ("aio-lockfile", Path.touch),
        ):
            make(repository / lock)
            self.refused(copies.LOCKED)
            self.assertTrue((repository / lock).exists(), "the wizard breaks no lock")
            shutil.rmtree(repository)
            repository = self.repository()
        self.assertEqual(self.look()[0], 200)

    def test_the_place_and_the_key_are_asked_for(self):
        for place in (
            {"folder": "srv/copias"},
            {"folder": 3},
            {"disk": ["a"]},
            {"disk": "a", "folder": "/a"},
            {"folder": RemoteBackup.REPO},
            "/srv/copias",
        ):
            self.refused(copies.NO_PLACE, place=place)
        for target in ({}, {**RemoteBackup.TARGET, "port": 0}, RemoteBackup.REPO):
            self.refused(steps_backups.NOT_A_COMPUTER, place={"ssh": target})
        for key in ("", "  ", None, 7):
            self.refused(copies.NO_KEY, key=key)
        self.assertEqual(self.suite.viewed, [])

    def test_the_disks_offered_are_every_one_but_the_systems_with_why_not(self):
        self.suite.found_disks += [
            disk("copias", usb=True),
            disk("win", filesystem="ntfs"),
        ]
        status, body = self.browser.get("/api/copies")
        self.assertEqual((status, body["folder"]), (200, "/var/backups/aps-conecta"))
        self.assertEqual(
            {found["id"]: found["reasons"]["copies"] for found in body["disks"]},
            {"copias": None, "win": "formato de Windows"},
        )
        self.refused(copies.UNFIT.format("formato de Windows"), place={"disk": "win"})
        self.refused(copies.DISK_GONE, place={"disk": "otro"})
        self.assertEqual(self.suite.viewed, [])
        self.repository()
        self.suite.copies_folders["copias"] = self.folder
        self.assertEqual(self.look({"disk": "copias"})[0], 200)

    def test_another_computers_copies_are_listed_once_it_takes_this_servers_key(self):
        place = {"ssh": RemoteBackup.TARGET}
        told = set()
        for why in ("key", "unreachable", "changed", "empty", "borg"):
            self.suite.remote_answer = why
            status, body = self.look(place)
            self.assertEqual((status, body["key"]), (400, FakeSuite.SSH_KEY), why)
            told.add(body["error"])
        self.assertEqual(len(told), 5, "a reason for each failure")
        self.suite.remote_answer = None
        self.refused(copies.WRONG_KEY, place=place, key="otra-clave-inventada")
        self.suite.borg_code = 73
        self.refused(copies.LOCKED, place=place)
        self.suite.borg_code = 0
        status, body = self.look(place)
        self.assertEqual((status, len(body["copies"])), (200, 2), body)
        self.assertEqual(set(self.suite.viewed), {RemoteBackup.REPO})
        self.assertEqual(self.suite.aio_tested, [], "AIO's test waits for the restore")
        self.assertEqual(self.suite.tested, [], "nothing is written there")

    def test_a_server_that_cannot_look_says_so_and_a_later_look_goes_on(self):
        self.repository()
        for part in ("aio", "aio-test"):
            self.suite.down = {part}
            status, body = self.look()
            self.assertEqual((status, body), (503, {"error": copies.NOT_OPENED}))
        self.suite.down = set()
        self.assertEqual(self.look()[0], 200)

    def test_one_look_at_a_time_and_the_address_waits_for_it(self):
        self.repository()
        self.browser.request("POST", "/api/centre", {"code": "999001"})
        looking, go_on = threading.Event(), threading.Event()
        read = self.suite.read_copies

        def held(*asked):
            looking.set()
            go_on.wait(20)
            return read(*asked)

        with mock.patch.object(self.suite, "read_copies", held):
            first = threading.Thread(target=self.look)
            first.start()
            self.assertTrue(looking.wait(20))
            other = self.operator()
            busy = (409, {"error": copies.BUSY})
            asked = {"place": self.PLACE, "key": self.KEY}
            self.assertEqual(other.request("POST", "/api/copies", asked), busy)
            self.assertEqual(other.request("POST", "/api/address", {}), busy)
            go_on.set()
            first.join()
        self.assertEqual(self.suite.claims, [])
        self.assertEqual(self.browser.request("POST", "/api/address", {})[0], 200)

    def test_a_server_with_its_address_opens_no_copies(self):
        self.browser.request("POST", "/api/centre", {"code": "999001"})
        self.browser.request("POST", "/api/address", {})
        self.assertEqual(self.look(), (409, {"error": copies.STARTED}))
        self.assertEqual(self.suite.viewed, [])

    def test_the_key_stays_out_of_the_state_the_journal_and_every_answer(self):
        self.repository()
        said = io.StringIO()
        with mock.patch("sys.stderr", said), mock.patch("sys.stdout", said):
            answers = [self.look()]
            self.suite.borg_code = 1
            answers.append(self.look())
            self.suite.borg_code, self.suite.down = 0, {"aio-test"}
            answers.append(self.look())
            answers.append(self.look({"ssh": RemoteBackup.TARGET}))
            self.suite.remote_answer = "key"
            answers.append(self.look({"ssh": RemoteBackup.TARGET}))
        self.assertEqual([status for status, _ in answers], [200, 400, 503, 200, 400])
        kept = [file for file in self.state.rglob("*") if file.is_file()]
        self.assertIn(self.state / "state.json", kept)
        for text in (
            said.getvalue(),
            json.dumps(answers),
            *(file.read_text(encoding="utf-8") for file in kept),
        ):
            self.assertNotIn(self.KEY, text)

    def test_what_a_look_left_behind_goes_at_the_next_start_until_the_address(self):
        closed = []
        with mock.patch.object(
            self.suite, "close_copies_view", lambda: closed.append("closed")
        ):
            self.stop()
            self.start()
            self.assertEqual(closed, ["closed"])
            self.browser = self.operator()
            self.browser.request("POST", "/api/centre", {"code": "999001"})
            self.browser.request("POST", "/api/address", {})
            self.assertEqual(closed, ["closed"] * 2, "«Dirección» makes sure again")
            self.stop()
            self.start()
            self.assertEqual(closed, ["closed"] * 2)

    def test_a_look_that_cannot_be_undone_holds_the_address_and_not_the_wizard(self):
        self.browser.request("POST", "/api/centre", {"code": "999001"})
        self.suite.down = {"copies-view"}
        self.stop()
        self.start()
        self.browser = self.operator()
        self.assertEqual(self.browser.request("POST", "/api/address", {})[0], 503)
        self.assertEqual(self.suite.claims, [])


class RestoreOntoThisServer(UpgradeTest):
    """«Restaurar esta copia»: a server that ran to «Listo» is lost, and the wizard of a new one, with a system disk, a
    data disk and the disk with the copies, restores the last copy and goes on to «Listo» without «Equipos»."""

    KEY = "clave-inventada-de-las-copias"
    ARCHIVE = "20261103_050000-nextcloud-aio"
    SIZE = 300 * 10**9
    FOLDER = "/mnt/aps-conecta/data/aps-conecta/archivos"
    NEXTCLOUD = (
        "users",
        "groups",
        "sub_admins",
        "group_folders",
        "intravox_provisioned",
        "system",
        "apps",
        "delegated",
    )

    def setUp(self):
        super().setUp()
        self.bundled = self.register.parent / "VERSION"
        self.bundled.write_text(f"{RELEASE}\n", encoding="utf-8")
        self.enterContext(mock.patch.object(provisionador, "VERSION", self.bundled))
        self.new_server()

    def new_server(self, old=None):
        """A new server, whose disk with the copies holds the last one of the `old` server's suite."""
        self.stop()
        self.state = Path(tempfile.mkdtemp(dir=self.register.parent)) / "state"
        self.suite = FakeSuite()
        publish(self.suite)
        for held in self.NEXTCLOUD if old else ():
            setattr(self.suite, held, getattr(old, held))
        self.suite.found_disks += [
            disk("data"),
            disk("copias", usb=True, model="Disco de copias"),
        ]
        folder = Path(tempfile.mkdtemp(dir=self.register.parent))
        (folder / copies.BORG).mkdir()
        (folder / copies.BORG / "config").write_text("[repository]\nversion = 1\n")
        self.suite.copies_folders["copias"] = folder
        self.suite.copies_key = self.KEY
        self.suite.copies = {
            "archives": 1,
            "copies": [[self.ARCHIVE, self.SIZE]],
            "address": NAME,
            "code": "999001",
            "version": "34.0.5",
            "release": None,
        }
        self.start()
        self.browser = self.operator()

    def settle(self):
        self.suite.restore_goes_on.set()
        super().settle()

    def ask(self, **changed):
        return self.browser.request(
            "POST",
            "/api/restore",
            {
                "place": {"disk": "copias"},
                "key": self.KEY,
                "archive": self.ARCHIVE,
                "files": "data",
                "lost": True,
                "old_server_off": True,
                **changed,
            },
        )

    def restore_now(self):
        return self.browser.get("/api/state")[1]["restore"]

    def restored(self, status="done", **changed):
        """The restore, once it ended."""
        code, body = self.ask(**changed)
        self.assertEqual((code, body["restore"]["status"]), (202, "running"), body)
        deadline = time.monotonic() + 10
        while (now := self.restore_now())["status"] == "running":
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.02)
        self.assertEqual(now["status"], status, now)
        return now

    def refused(self, message, **changed):
        """The restore is refused with the message, and this server stays as it was."""
        self.assertEqual(self.ask(**changed), (400, {"error": message}))
        self.assertEqual(
            (self.suite.restores, self.suite.mounts, self.suite.files_in),
            ([], [], None),
        )

    def address(self):
        return self.browser.request("POST", "/api/address", {})

    def finish(self, **body):
        """From the restored copy to «Listo»."""
        self.assertEqual(self.address()[0], 200)
        self.assertEqual(self.choose(backups={"disk": "copias"})[0], 200)
        self.assertEqual(self.install(**body)[0], 202)
        self.until("done")

    def test_the_copy_goes_onto_the_chosen_disk_and_the_wizard_goes_on_to_listo(self):
        done = self.restored()
        self.assertEqual((done["time"], done["reason"]), ("2026-11-03T05:00:00Z", None))
        self.assertEqual(
            self.suite.restores,
            [(str(self.suite.copies_folders["copias"]), self.KEY, self.ARCHIVE)],
        )
        self.assertEqual(self.suite.files_in, self.FOLDER)
        centre = self.browser.get("/api/state")[1]["centre"]
        self.assertEqual(centre["code"], "999001", "the centre comes from the copy")
        storage = self.browser.get("/api/storage")[1]
        self.assertEqual((storage["files"], storage["files_locked"]), ("data", True))
        self.suite.apps["aps_suite"] = {"teams": "[]"}
        self.finish()
        self.assertEqual((self.suite.freed, self.suite.claims), (["999001"],) * 2)
        self.assertEqual(self.suite.published[-1], provisionador.lan_ip())
        self.assertEqual(self.suite.files_at_start, self.FOLDER)
        self.assertTrue(self.progress()["sheet_pending"], "a new sheet for this server")

    def test_a_restored_server_keeps_off_what_the_copys_server_had_off(self):
        self.restored()
        self.suite.apps["aps_suite"] = {"teams": "[]"}
        self.suite.switched = COMPONENTS - {"talk"}  # AIO's configuration is the copy's
        self.finish()
        self.assertEqual(COMPONENTS - {"talk"}, self.suite.switched)

    def test_a_copy_on_another_computer_goes_onto_any_disk_with_room(self):
        self.suite.copies["copies"] = [[self.ARCHIVE, 10**9]]
        system = FakeSuite.SYSTEM_DISK["id"]
        self.restored(place={"ssh": RemoteBackup.TARGET}, files=system)
        self.assertEqual(
            self.suite.restores, [(RemoteBackup.REPO, self.KEY, self.ARCHIVE)]
        )
        self.assertEqual(self.address()[0], 200)

    def test_another_computer_lost_before_the_restore_begins_is_named(self):
        read, looks = self.suite.read_copies, []

        def second_fails(*asked):
            looks.append(asked)
            if len(looks) == 2:
                self.suite.remote_answer = "unreachable"
            return read(*asked)

        with mock.patch.object(self.suite, "read_copies", second_fails):
            failed = self.restored("failed", place={"ssh": RemoteBackup.TARGET})
        self.assertIn("no responde por SSH", failed["reason"])
        self.assertIsNone(failed["files"], "nothing was written over")
        self.suite.remote_answer = None
        self.restored(place={"ssh": RemoteBackup.TARGET})

    def test_a_restore_onto_the_system_disk_leaves_the_files_in_aios_own_volume(self):
        self.suite.copies["copies"] = [[self.ARCHIVE, 10**9]]
        self.restored(files=FakeSuite.SYSTEM_DISK["id"])
        self.assertEqual((self.suite.mounts, self.suite.files_in), ([], None))
        self.assertEqual(len(self.suite.restores), 1)

    def test_nothing_starts_until_the_operator_confirms_what_is_lost(self):
        for lost in (False, None, "true"):
            self.refused(copies.CONFIRM_LOST, lost=lost)

    def test_no_copy_is_read_until_the_old_server_is_said_to_be_off(self):
        """A restore that was cut asks for the word again."""
        for off in (False, None, "sí"):
            self.refused(provisionador.OLD_SERVER, old_server_off=off)
        self.assertEqual(self.suite.viewed, [])
        self.suite.down = {"aio-restore"}
        self.restored("failed")
        self.assertEqual(
            self.ask(old_server_off=False), (400, {"error": provisionador.OLD_SERVER})
        )

    def test_the_files_disk_is_one_that_may_hold_them_and_not_the_copies_own(self):
        self.suite.found_disks += [
            disk("win", filesystem="ntfs"),
            disk("mitad", drive="/dev/copias"),
        ]
        self.refused(copies.FILES_DISK, files=None)
        self.refused(copies.FILES_DISK_GONE, files="otro")
        self.refused(
            provisionador.NOT_FOR_FILES.format("formato de Windows"), files="win"
        )
        self.refused(copies.SAME_DRIVE, files="mitad")
        self.suite.copies_folders["/srv/copias"] = self.suite.copies_folders["copias"]
        self.refused(
            copies.SAME_DRIVE,
            place={"folder": "/srv/copias"},
            files=FakeSuite.SYSTEM_DISK["id"],
        )
        self.restored(place={"folder": "/srv/copias"})

    def test_a_disk_without_room_for_the_copy_is_refused_before_it_starts(self):
        data, system = self.suite.found_disks[1], self.suite.found_disks[0]
        files, program = disks.FLOORS["files"], disks.FLOORS["program"]
        no_room = copies.NO_ROOM.format(300, 21)
        data["free"] = self.SIZE + files - 1
        self.refused(no_room)
        data["free"], system["free"] = self.SIZE + files, program - 1
        self.refused(no_room)
        system["free"] = program
        self.refused(no_room, files=system["id"])
        self.suite.copies["copies"] = [[self.ARCHIVE, None]]
        self.refused(copies.NO_SIZE)
        self.suite.copies["copies"] = [[self.ARCHIVE, self.SIZE]]
        self.restored()

    def test_what_is_no_copy_s_name_never_reaches_borg(self):
        with mock.patch.object(
            self.suite, "read_copies", wraps=self.suite.read_copies
        ) as read:
            for archive in (None, 3, "otra", f"{self.ARCHIVE}\0"):
                self.refused(copies.NOT_LISTED, archive=archive)
        self.assertEqual({asked.args[2] for asked in read.call_args_list}, {""})

    def test_only_a_listed_copy_whose_address_this_wizard_gives_back_is_restored(self):
        self.refused(copies.NOT_LISTED, archive="20200101_050000-nextcloud-aio")
        self.refused(copies.WRONG_KEY, key="otra")
        self.refused(copies.NO_PLACE, place=None)
        for changed in (
            {"address": "otro.gestion.apsconecta.cl"},
            {"code": "999888"},
        ):
            held = dict(self.suite.copies)
            self.suite.copies.update(changed)
            self.refused(copies.NOT_OURS.format(self.suite.copies["address"]))
            self.suite.copies = held

    def test_files_of_another_installation_are_never_written_over(self):
        self.suite.carrying = {self.FOLDER}
        failed = self.restored("failed")
        self.assertEqual(
            (failed["reason"], failed["files"]), (copies.FILES_THERE, None)
        )
        self.suite.carrying = set()
        self.suite.restored_files = True  # in AIO's own volume
        self.assertEqual(self.restored("failed")["reason"], copies.FILES_THERE)
        self.assertEqual((self.suite.restores, self.suite.files_in), ([], None))
        self.browser.request("POST", "/api/centre", {"code": "999002"})
        self.assertEqual(self.address()[0], 200, "a new install is still open")

    def test_while_a_copy_is_restored_nothing_else_changes(self):
        self.suite.restore_goes_on.clear()
        self.assertEqual(self.ask()[0], 202)
        for path in ("/api/centre", "/api/address", "/api/copies", "/api/restore"):
            self.assertEqual(
                self.browser.request("POST", path, {"code": "999002"}),
                (409, {"error": copies.RESTORING}),
            )
        self.suite.restore_goes_on.set()

    def cut(self):
        """A restore whose Provisionador died, started again."""
        self.suite.restore_goes_on.clear()
        self.suite.restore_dies = True
        self.assertEqual(self.ask()[0], 202)
        deadline = time.monotonic() + 10
        while not self.suite.restored_files:
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.02)
        lock = self.server.app.copies_lock
        self.stop()
        self.suite.restore_goes_on.set()
        self.assertTrue(lock.acquire(timeout=10))  # its thread ended
        self.suite.restore_dies = False
        self.start()
        self.browser = self.operator()

    def test_a_restore_cut_by_a_restart_is_repeated_before_anything_else(self):
        self.suite.found_disks.append(disk("otro"))
        self.cut()
        self.assertEqual(
            self.restore_now(),
            {
                "status": "failed",
                "reason": copies.CUT,
                "time": "2026-11-03T05:00:00Z",
                "files": "data",
                "notice": None,
            },
        )
        for path in ("/api/centre", "/api/address", "/api/install"):
            self.assertEqual(
                self.browser.request("POST", path, {"code": "999001"}),
                (409, {"error": copies.UNFINISHED}),
            )
        look = {"place": {"disk": "copias"}, "key": self.KEY}
        self.assertEqual(self.browser.request("POST", "/api/copies", look)[0], 200)
        self.assertEqual(
            self.ask(files="otro"),
            (
                400,
                {"error": copies.KEEP_DISK.format("Disco de datos (/dev/data)")},
            ),
        )
        # What the cut restore wrote took the room, which the repeat writes over.
        self.suite.found_disks[1]["free"] = 10**9
        self.restored()
        self.assertEqual(len(self.suite.restores), 1)
        self.assertEqual(self.address()[0], 200)

    def test_a_restore_aio_does_not_finish_says_so_and_is_repeated(self):
        self.suite.down = {"aio-restore"}
        failed = self.restored("failed")
        self.assertEqual((failed["reason"], failed["files"]), (copies.CUT, "data"))
        self.suite.found_disks[1]["id"] = "sacado"
        for files in ("data", "sacado", None):
            self.assertEqual(
                self.ask(files=files), (400, {"error": copies.KEPT_DISK_GONE})
            )
        self.suite.found_disks[1]["id"] = "data"
        self.suite.down = set()
        self.restored()

    def test_a_restore_that_cannot_open_the_copies_leaves_the_new_install_open(self):
        test, looks = self.suite.test_copies, []

        def second_fails(*asked):
            looks.append(asked)
            if len(looks) == 2:
                raise suite.Unreachable()
            test(*asked)

        with mock.patch.object(self.suite, "test_copies", second_fails):
            failed = self.restored("failed")
        self.assertEqual((failed["reason"], failed["files"]), (copies.NOT_OPENED, None))
        self.assertIsNone(self.suite.files_in)
        self.browser.request("POST", "/api/centre", {"code": "999001"})
        self.assertEqual(self.address()[0], 200)

    def test_the_restored_centre_stays(self):
        self.restored()
        centre = {"code": "999002"}
        status, body = self.browser.request("POST", "/api/centre", centre)
        self.assertEqual((status, "Los Castaños" in body["error"]), (409, True), body)
        centre = {"code": "999001"}
        self.assertEqual(self.browser.request("POST", "/api/centre", centre)[0], 200)

    def test_the_first_backup_goes_on_in_the_old_servers_copies(self):
        self.restored()
        self.address()
        self.choose(backups={"disk": "copias"})
        self.assertIsNone(self.suite.backup)
        self.suite.repositories = {"/mnt/aps-conecta/copias/aps-conecta/copias"}
        self.suite.apps["aps_suite"] = {"teams": "[]"}
        self.assertEqual(self.install()[0], 202)
        self.until("done")
        [folder] = self.suite.repositories
        self.assertEqual(self.suite.backup, (folder, "06:00"))
        self.assertEqual(self.suite.repository, folder, "the next backup goes on there")

    def test_the_pause_and_the_hour_are_the_copy_s_and_a_copy_without_them_is_told(
        self,
    ):
        """With the pause or without it, the daily backup is on. Later what the administrator chose here stays, and an
        upgrade that finds no daily backup begins one as at an install, not as the copy had it."""
        for night, held, told in (
            ({"time": "18:30", "updates": False}, ("18:30", False), False),
            ({"time": "18:30", "updates": True}, ("18:30", True), False),
            (None, ("06:00", True), True),
        ):
            with self.subTest(night):
                self.new_server()
                self.suite.copied_night = night
                notice = self.restored().get("notice")
                self.suite.apps["aps_suite"] = {"teams": "[]"}
                self.finish()
                backup = ("/mnt/aps-conecta/copias/aps-conecta/copias", held[0])
                self.assertEqual(
                    (self.suite.backup, self.suite.automatic_updates),
                    (backup, held[1]),
                )
                self.assertEqual(notice is not None, told)
                self.assertIn("a las 06:00 UTC" if told else "", notice or "")
                self.assertEqual(self.close()[0], 200)
                self.suite.backup = (backup[0], "04:00")
                self.suite.automatic_updates = not held[1]
                self.upgrading()
                self.assertIsNone(self.restore_now()["notice"])
                self.until("done")
                self.assertEqual(
                    (self.suite.backup, self.suite.automatic_updates),
                    ((backup[0], "04:00"), not held[1]),
                )
                self.assertEqual(self.close()[0], 200)
                self.suite.backup = (backup[0], None)
                self.suite.automatic_updates = None
                self.upgraded()
                self.assertEqual(
                    (self.suite.backup, self.suite.automatic_updates),
                    ((backup[0], "06:00"), True),
                )

    def test_the_key_stays_out_of_the_state_the_journal_and_every_answer(self):
        said = io.StringIO()
        with mock.patch("sys.stderr", said), mock.patch("sys.stdout", said):
            self.suite.down = {"aio-restore"}
            answers = [self.ask(archive="otro"), self.restored("failed")]
            self.suite.down = set()
            answers.append(self.restored(place={"ssh": RemoteBackup.TARGET}))
        for text in (
            said.getvalue(),
            json.dumps(answers),
            *(f.read_text() for f in self.state.rglob("*") if f.is_file()),
        ):
            self.assertNotIn(self.KEY, text)

    def test_what_the_copy_brings_stays_and_no_planilla_is_asked_for(self):
        """The suite of a server with teams, an optional app, «IA» and what administrators changed after «Listo»."""
        self.suite.found_disks.pop()  # the first server's
        self.suite.found_disks.pop()
        self.suite.machine = {**self.suite.machine, "cpus": 8, "memory_gib": 32}
        self.assertEqual(self.browser.request("POST", "/api/ai", {"on": True})[0], 200)
        self.installed(optional=["estadistica"], teams={"sectors": ["Norte"]})
        old = self.suite
        old.sub_admins["ana"] = {"cat-clinicos"}
        folders = {f["mount"]: f["groups"] for f in old.group_folders.values()}
        folders["Intranet"]["cat-clinicos"] = MANAGE
        old.apps["deck"] = {"enabled": "yes"}
        teams_held = old.apps["aps_suite"]["teams"]
        before = json.dumps(
            [old.users, old.sub_admins, folders], default=sorted, sort_keys=True
        )
        first = json.loads((self.state / "first-passwords.json").read_text())

        self.new_server(old)
        self.suite.machine = old.machine
        self.suite.copied_containers = ["caddy", "ollama", "speech"]
        self.restored()
        self.assertTrue(self.browser.get("/api/state")[1]["ai"]["chosen"])
        self.finish()
        now = [self.suite.users, self.suite.sub_admins, folders]
        self.assertEqual(json.dumps(now, default=sorted, sort_keys=True), before)
        self.assertEqual(self.suite.apps["aps_suite"]["teams"], teams_held)
        self.assertEqual(self.suite.apps["aps_suite"]["search_index"], "built")
        self.assertIn("deck", self.enabled())
        self.assertIsNotNone(self.suite.ollama)
        shown = self.browser.get("/api/state")[1]
        self.assertIn("Sector Norte", [team["name"] for team in shown["teams"]])
        self.assertTrue(
            next(a for a in shown["optional_apps"] if a["id"] == "estadistica")[
                "chosen"
            ]
        )
        listed = self.close()[1]["passwords"]
        for user, account in first.items():
            self.assertNotIn(account["password"], listed)
            self.assertNotIn(f"Usuario: {user}\n", listed)

        self.stop()
        self.upgraded()
        now = [self.suite.users, self.suite.sub_admins, folders]
        self.assertEqual(json.dumps(now, default=sorted, sort_keys=True), before)
        self.assertIn("deck", self.enabled())

    def test_a_copy_that_names_no_teams_stops_before_any_is_changed(self):
        self.restored()
        self.address()
        self.choose(backups={"folder": True})
        self.install()
        status, reason = self.steps(self.until("failed"))["Pasos de la suite"]
        self.assertEqual((status, reason), ("failed", suite_steps.NO_TEAMS))
        self.assertEqual(self.suite.group_folders, {})

    def test_a_copy_from_before_the_suite_app_gives_its_teams_by_their_folders(self):
        """Beside the folders an administrator made after «Listo», which are no team's, and with a sector whose name is
        the longest one «Equipos» takes and one whose name repeats the word."""
        self.suite.found_disks.pop()  # the first server's
        self.suite.found_disks.pop()
        self.installed(
            optional=["recursos_humanos"],
            teams={
                "sectors": ["Norte", "A" * 60, "Sector Sector Sur"],
                "programs": ["Cardiovascular"],
                "unidades": ["SOME", "Vacunatorio"],
            },
        )
        old = self.suite
        teams_held = json.loads(old.apps.pop("aps_suite")["teams"])
        old.apps["groupfolders"]["enabled"] = "yes"
        extra = (
            "Unidades/Comité de Calidad y Seguridad del Paciente",
            "Unidades/vacunatorio",
            "Unidades/Sector Norte",
            "Unidades/Vacunatorio/Fotos",
            "Sectores/Actas",
            "Programas/Programa Mujer",
        )
        for mount in extra:
            old.occ("groupfolders:create", mount)
        accounts = set(old.users)
        self.new_server(old)
        self.restored()
        self.finish()
        now = json.loads(self.suite.apps["aps_suite"]["teams"])
        self.assertCountEqual(now, teams_held)
        self.assertEqual(set(self.suite.users), accounts)
        mounts = {f["mount"] for f in self.suite.group_folders.values()}
        self.assertLessEqual(set(extra), mounts)

    def test_a_copy_this_release_cannot_carry_on_is_refused_before_anything_changes(
        self,
    ):
        """The Suite app of this release runs on the majors its info.xml declares, and the copy's Nextcloud is the one
        that runs it first."""
        with mock.patch.object(copies, "runs_on", lambda: (34, 35)):
            for version, why in (
                ("33.0.9", copies.TOO_OLD.format(33, 34)),
                ("9.1.0", copies.TOO_OLD.format(9, 34)),
                ("36.0.0", copies.TOO_NEW.format(36, 35)),
                (None, copies.UNREADABLE),
            ):
                self.suite.copies["version"] = version
                with self.subTest(version):
                    self.refused(why)
            for version in ("34.0.0", "35.1.2"):
                self.suite.copies["version"] = version
                with self.subTest(version):
                    self.restored()
                    self.new_server()

    def test_a_copy_of_a_newer_release_is_refused_before_anything_changes(self):
        """Among releases, and among test builds. A test build comes from a main newer than the releases, whose copies
        the acceptance run restores with it."""
        for own, made in (
            ("v1.9.0", "1.10.0"),
            ("v1.9.0", "2.0.0"),
            ("v0.0.0-ci.98", "0.0.0-ci.101"),
        ):
            self.bundled.write_text(f"{own}\n", encoding="utf-8")
            self.suite.copies["release"] = made
            with self.subTest(own=own, made=made):
                self.refused(copies.NEWER_RELEASE.format(made, own[1:]))
        for own, made in (
            ("v1.10.0", "1.10.0"),
            ("v1.10.0", "1.9.3"),
            ("v0.0.0-ci.101", "0.0.0-ci.98"),
            ("v0.0.0-ci.101", "1.10.0"),
            ("v1.10.0", "0.0.0-ci.101"),
            ("v1.10.0", "otra"),
            ("v1.10.0", None),
        ):
            self.bundled.write_text(f"{own}\n", encoding="utf-8")
            self.suite.copies["release"] = made
            with self.subTest(own=own, made=made):
                self.restored()
                self.new_server()

    def with_model(self, model, memory_gib):
        """This server, with that memory, once it restored a copy whose suite ran «IA» with the Model."""
        self.new_server()
        self.suite.machine.update(memory_gib=memory_gib)
        self.suite.copied_containers = ["caddy", "ollama"]
        self.suite.apps |= {
            "aps_suite": {"teams": "[]"},
            "integration_openai": {
                "enabled": "yes",
                "default_completion_model_id": threaded(model),
            },
        }
        self.restored()

    def test_revisar_marks_the_copy_s_model_while_this_server_can_run_it(self):
        """As the «IA» step keeps it: at 15 GiB E4B fits as the Model in use alone, and 14 GiB are too few."""
        e2b, e4b = PIN["model"], E4B["model"]
        for held, memory_gib, marked in (
            (e4b, 16, e4b),
            (e4b, 15, e4b),
            (e4b, 14, e2b),
            ("otro:1b", 16, e2b),
        ):
            with self.subTest(held=held, memory_gib=memory_gib):
                self.with_model(held, memory_gib)
                self.assertEqual(self.marked(), [marked])
                self.finish()
                self.assertEqual(self.connector_model(), threaded(marked))
                self.assertEqual(self.marked(), [marked])

    def test_the_model_picked_on_revisar_of_a_restored_server_is_the_one_ia_runs(self):
        """At 15 GiB E4B fits as the copy's Model alone, and stays on offer once E2B is picked."""
        e2b, e4b = PIN["model"], E4B["model"]
        for held, memory_gib, picks in (
            (e4b, 16, [e2b]),
            (e2b, 16, [e4b]),
            (e4b, 16, [e2b, e4b]),
            (e4b, 15, [e2b, e4b]),
        ):
            with self.subTest(held=held, memory_gib=memory_gib, picks=picks):
                self.with_model(held, memory_gib)
                for pick in picks:
                    body = {"model": pick}
                    self.assertEqual(
                        self.browser.request("POST", "/api/ai", body)[0], 200
                    )
                    self.assertEqual(self.marked(), [pick])
                self.finish()
                self.assertEqual(self.connector_model(), threaded(pick))
                self.assertEqual(self.marked(), [pick])

    def test_the_majors_this_release_runs_on_are_the_suite_apps_own(self):
        image = Path(__file__).resolve().parents[1] / "images/nextcloud/Dockerfile"
        major = int(re.search(r"NEXTCLOUD_VERSION=(\d+)", image.read_text())[1])
        low, high = copies.runs_on()
        self.assertTrue(low <= major <= high, (low, high))


class Resume(WizardTest):
    def test_a_restart_keeps_the_session_the_saved_centre_and_the_certificate(self):
        link = self.link()
        browser = Browser(link.url)
        browser.open(link.url)
        browser.request("POST", "/api/centre", {"code": "999002"})
        port = self.server.server_address[1]
        self.stop()
        self.start(port)
        status, state = browser.get("/api/state")
        self.assertEqual((status, state["centre"]["code"]), (200, "999002"))
        self.assertEqual(self.link().fingerprint, link.fingerprint)

    def test_a_rerun_opens_a_fresh_session_on_the_same_state(self):
        first = self.operator()
        first.request("POST", "/api/centre", {"code": "999003"})
        second = self.operator()
        self.assertEqual(second.get("/api/state")[1]["centre"]["code"], "999003")
        self.assertEqual(first.get("/api/state")[0], 200)


class LargeRegister(WizardTest):
    REGISTER = HEADER + "".join(
        f"99{i:04},PSR,Posta de Salud Rural {i:02},Camino {i},13101,Santiago,13,Metropolitana de Santiago,"
        f"Servicio de Salud Metropolitano Central,Municipal,-33.4,-70.6\n"
        for i in range(1100, 1160)
    )

    def test_a_search_answers_the_first_fifty_rows_and_the_total(self):
        status, body = self.operator().get("/api/establishments?type=PSR")
        self.assertEqual((status, body["total"], len(body["rows"])), (200, 60, 50))


class FilesDiskUpgrade(UpgradeTest):
    """An upgrade keeps the files where the install put them; a server installed before «Almacenamiento» existed, with
    no storage choice stored, keeps them in AIO's own volume and its backup in the backup folder."""

    def test_a_server_with_no_stored_choice_keeps_aios_own_volume_and_the_backup_folder(
        self,
    ):
        self.installed()
        with provisionador.State(self.state).change() as held:
            held.pop("storage", None)
        self.suite.found_disks.append(disk("data"))
        self.upgraded()
        self.assertEqual(
            (self.suite.mounts, self.suite.files_in, self.suite.restarts), ([], None, 0)
        )
        self.assertEqual(self.suite.backup, ("/var/backups/aps-conecta", "06:00"))

    def test_the_files_disk_and_aios_data_folder_are_kept_as_they_are(self):
        self.suite.found_disks.append(disk("data"))
        self.installed("data")
        self.upgraded()
        self.assertEqual(
            (self.suite.mounts, self.suite.files_in, self.suite.restarts),
            (
                [("data", "/mnt/aps-conecta/data")],
                "/mnt/aps-conecta/data/aps-conecta/archivos",
                1,
            ),
        )

    def test_a_files_disk_now_mounted_elsewhere_never_moves_aios_data_folder(self):
        self.suite.found_disks.append(disk("data"))
        self.installed("data")
        self.suite.found_disks[-1]["mounted"] = (
            "/srv/datos"  # an administrator mounted it there after «Listo»
        )
        self.assertEqual(self.upgrade(), 0)
        self.start()
        self.browser = self.operator()
        install = self.until("failed")
        reason = self.steps(install)["Almacenamiento"][1]
        self.assertIn("/mnt/aps-conecta/data/aps-conecta/archivos", reason)
        self.assertIn("Reintentar", reason)
        self.assertEqual(
            (self.suite.files_in, self.suite.restarts),
            ("/mnt/aps-conecta/data/aps-conecta/archivos", 1),
        )


class BackupUpgrade(UpgradeTest):
    """An upgrade keeps where AIO's nightly backup goes and its time, as AIO holds them now: after «Listo» an
    administrator may have changed the destination on AIO's page and moved the ventana nocturna. The upgrade sets only
    the success notification and the automatic updates: it neither tests nor mounts that destination, and AIO's
    repository stays."""

    SSH = "ssh://copias@nas.cesfam.local:2222/volume1/aio"

    def changed_on_aios_page(self, destination):
        """After «Listo», an administrator moved the backup on AIO's page and the ventana nocturna to 03:30 UTC, and
        AIO's backup ran there once."""
        self.suite.backup, self.suite.repository = (destination, "03:30"), destination

    def test_a_destination_changed_on_aios_page_to_another_folder_is_kept_untested(
        self,
    ):
        self.installed()
        self.changed_on_aios_page("/mnt/usb/copias-aio")
        self.suite.unwritable.add(
            "/mnt/usb/copias-aio"
        )  # its disk is not plugged in while the upgrade runs
        self.upgraded()
        self.assertEqual(
            (self.suite.backup, self.suite.repository),
            (("/mnt/usb/copias-aio", "03:30"), "/mnt/usb/copias-aio"),
        )
        self.assertNotIn("/mnt/usb/copias-aio", self.suite.tested)
        self.assertIn(
            "Copia de seguridad: sigue en /mnt/usb/copias-aio, donde AIO la guarda.",
            self.texts(provisionador.State(self.state).read()["install"]),
        )

    def test_a_destination_changed_on_aios_page_to_another_computer_is_kept_untested(
        self,
    ):
        self.installed()
        self.changed_on_aios_page(self.SSH)
        self.suite.remote_answer = (
            "unreachable"  # the other computer is off while the upgrade runs
        )
        with mock.patch.object(self.suite, "back_up") as set_again:
            self.upgraded()
        set_again.assert_not_called()  # the computers AIO's backup knows stay too
        self.assertEqual(
            (self.suite.backup, self.suite.repository), ((self.SSH, "03:30"), self.SSH)
        )
        self.assertNotIn(self.SSH, self.suite.tested)

    def test_a_backup_disk_replaced_on_aios_page_and_unplugged_no_longer_holds_up_the_upgrade(
        self,
    ):
        self.suite.found_disks.append(disk("usb", usb=True))
        self.installed(FakeSuite.SYSTEM_DISK["id"], {"disk": "usb"})
        self.changed_on_aios_page("/srv/copias-aio")
        self.suite.found_disks.pop()  # the install's backup disk, unplugged
        self.upgraded()
        self.assertEqual(
            (self.suite.mounts, self.suite.backup),
            ([("usb", "/mnt/aps-conecta/usb")], ("/srv/copias-aio", "03:30")),
        )

    def reopened(self):
        """The upgrade, its Provisionador restarted and the operator's browser on the reopened wizard."""
        self.assertEqual(self.upgrade(), 0)
        self.start()
        self.browser = self.operator()

    def test_the_reopened_wizard_shows_aios_destination_and_leaves_it_to_aios_page(
        self,
    ):
        self.suite.found_disks.append(
            disk("usb", usb=True, mounted="/mnt/usb", at_boot=True)
        )
        self.installed(FakeSuite.SYSTEM_DISK["id"])
        self.changed_on_aios_page("/mnt/usb/copias-aio")
        self.reopened()
        storage = self.browser.get("/api/storage")[1]
        self.assertEqual(
            (storage["backups"], storage["backups_locked"], storage["same_disk"]),
            ({"kept": "/mnt/usb/copias-aio"}, True, False),
        )
        status, body = self.choose(backups={"folder": True})
        self.assertEqual(status, 409, body)
        self.assertIn("se cambia en «Administración de la suite»", body["error"])
        self.until("done")
        self.assertEqual(self.suite.backup, ("/mnt/usb/copias-aio", "03:30"))

    def test_a_one_disk_server_s_kept_backup_still_warns_that_it_shares_the_files_disk(
        self,
    ):
        self.installed()
        with provisionador.State(self.state).change() as held:
            held.pop("storage", None)  # installed before «Almacenamiento»
        self.reopened()
        storage = self.browser.get("/api/storage")[1]
        self.assertEqual(
            (storage["backups"], storage["same_disk"]),
            ({"kept": "/var/backups/aps-conecta"}, True),
        )
        self.until("done")


if __name__ == "__main__":
    unittest.main()
