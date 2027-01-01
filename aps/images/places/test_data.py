# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The weekly database, from both ends: data.py as its job runs it, and a centre's container that downloads what it
published. The dump's address and the registry are on this machine. The rows are made up, in the dump's own format.

Usage: PLACES_IMAGE=<image reference> python3 -I aps/images/places/test_data.py
"""

import contextlib
import functools
import hashlib
import http.server
import json
import math
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]  # it starts with -I
from data import few
from server import IMAGE, Server, docker, network, volume
from test_places import DATE, PHOTON, ROWS, place, prepared

REGISTRY = (
    "registry:3@sha256:b16f50434f3fc0f545c4b340b166b0d80f229c027859729bff1407396d006586"
)
EARLIER = "cl.apsconecta.dump.md5=earlier"
LABELS = "{{json .Image.Config.Labels}}"
SQUARE = [[[-71.4, -33], [-71.4, -33.1], [-71.5, -33.1], [-71.4, -33]]]
HOSPITAL = place(
    1,
    "amenity",
    "hospital",
    name={"name": "Hospital de Quilpué"},
    address={"city": "Quilpué"},
    geometry={"type": "Polygon", "coordinates": SQUARE},
)
PHARMACY = place(2, "amenity", "pharmacy", name={"name": "Farmacia del Puente"})
ADDRESS = place(
    3,
    "place",
    "house_number",
    housenumber="1107",
    address={"street": "General Lagos", "city": "Valdivia"},
)
CITY = place(
    4,
    "place",
    "city",
    address_type="city",
    name={"name": "Punta Arenas"},
    address={"county": "Provincia de Magallanes"},
)
STREET = [
    place(
        number,
        "highway",
        "residential",
        address_type="street",
        name={"name": "General Lagos"},
        geometry={"type": "LineString", "coordinates": [[-73.25, -39.81], [-73, -39]]},
    )
    for number in range(5, 9)
]
CHILE = [ROWS[0], HOSPITAL, PHARMACY, ADDRESS, CITY, *STREET]  # eight rows


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_):
        """Nothing: the output is the tests'."""


class Registry(unittest.TestCase):
    """A registry, and an address for the dumps."""

    @classmethod
    def setUpClass(cls):
        registry = docker(
            *("run", "--detach", "--publish", "127.0.0.1::5000"),
            *("--memory", "256m", "--cpu-shares", "64", REGISTRY),
        )
        cls.addClassCleanup(docker, "rm", "--force", "--volumes", registry)
        cls.registry = docker("port", registry, "5000")
        deadline = time.monotonic() + 60
        while True:
            with contextlib.suppress(OSError):
                urllib.request.urlopen(f"http://{cls.registry}/v2/", timeout=5).close()
                break
            if time.monotonic() > deadline:
                raise AssertionError(docker("logs", registry))
            time.sleep(0.2)
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.dumps = Path(folder.name)
        handler = functools.partial(Quiet, directory=folder.name)
        site = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.addClassCleanup(site.server_close)
        cls.addClassCleanup(site.shutdown)
        threading.Thread(target=site.serve_forever, daemon=True).start()
        cls.site = f"http://127.0.0.1:{site.server_port}"

    @classmethod
    def dump(cls, rows):
        """The dump's address, with its checksum beside it."""
        text = "\n".join(map(json.dumps, rows)).encode()
        run = subprocess.run(["zstd"], input=text, capture_output=True, check=True)
        md5 = hashlib.md5(run.stdout).hexdigest()
        file = cls.dumps / f"{md5}.jsonl.zst"
        file.write_bytes(run.stdout)
        Path(f"{file}.md5").write_text(f"{md5}  {file.name}\n", encoding="utf-8")
        return f"{cls.site}/{file.name}"

    @staticmethod
    def push(name, line):
        """An image with nothing but what `line` of a Dockerfile makes."""
        build = ("build", "--provenance=false", "--tag", name, "-")
        docker(*build, stdin=f"FROM scratch\n{line}\n")
        docker("push", name)
        docker("image", "rm", name)

    @staticmethod
    def publish(name, dump):
        """The exit code of a run of the job, and what it says."""
        run = subprocess.run(
            [sys.executable, "-I", "-B", HERE / "data.py", name, dump],
            capture_output=True,
            text=True,
            check=False,
        )
        return run.returncode, run.stdout + run.stderr


class WeeklyDatabase(Registry):
    def setUp(self):
        self.name = f"{self.registry}/{self._testMethodName}:latest"

    def last(self, rows):
        """An earlier database under the name, of so many rows; its digest."""
        self.push(self.name, f"LABEL {EARLIER} cl.apsconecta.rows={rows}")
        return self.published("{{.Manifest.Digest}}")

    def published(self, what):
        return docker("buildx", "imagetools", "inspect", self.name, "--format", what)

    def assertRefused(self, dump, why):
        """The run fails saying why, and the name keeps its earlier content."""
        before = self.published("{{.Manifest.Digest}}")
        status, said = self.publish(self.name, dump)
        self.assertEqual(status, 1, said)
        self.assertIn(why, said)
        self.assertEqual(self.published("{{.Manifest.Digest}}"), before)

    def test_it_publishes_the_database_of_a_new_dump_once(self):
        earlier = self.last(rows=10)  # of which the dump has just the 80 %
        dump = self.dump(CHILE)
        status, said = self.publish(self.name, dump)
        self.assertEqual(status, 0, said)
        digest = self.published("{{.Manifest.Digest}}")
        self.assertNotEqual(digest, earlier)
        self.assertIn(digest, said)
        labels = json.loads(self.published(LABELS))
        self.assertEqual(labels["org.opencontainers.image.version"], f"{DATE}Z")
        self.assertEqual(labels["org.opencontainers.image.licenses"], "ODbL-1.0")
        self.assertIn(
            "© OpenStreetMap contributors",
            labels["org.opencontainers.image.description"],
        )
        self.assertEqual(labels["cl.apsconecta.rows"], "8")

        status, said = self.publish(self.name, dump)
        self.assertEqual((status, "already published" in said), (0, True), said)
        self.assertEqual(self.published("{{.Manifest.Digest}}"), digest)

    def test_a_database_that_misses_a_known_search_is_not_published(self):
        self.last(rows=8)
        searches = (
            (HOSPITAL, "hospital de quilp"),
            (PHARMACY, "farm"),
            (ADDRESS, "general lagos 1107"),
            (CITY, "punta arenas"),
        )
        for missing, search in searches:
            with self.subTest(search):
                dump = self.dump([row for row in CHILE if row is not missing])
                self.assertRefused(dump, f"known searches miss: {search}\n")

    def test_a_database_much_smaller_than_the_last_one_is_not_published(self):
        self.last(rows=11)
        self.assertRefused(self.dump(CHILE), "8 rows are too few: the last had 11")

    def test_without_a_last_one_a_database_under_a_million_rows_is_not_published(self):
        status, said = self.publish(self.name, self.dump(CHILE))
        self.assertEqual(status, 1, said)
        self.assertIn("8 rows", said)
        with self.assertRaisesRegex(AssertionError, "not found"):
            self.published(LABELS)
        self.assertEqual((few(999_999, {}), few(1_000_000, {})), (True, False))

    def test_a_dump_that_does_not_match_its_checksum_is_not_published(self):
        self.last(rows=8)
        dump = self.dump(CHILE)
        with (self.dumps / dump.rsplit("/", 1)[1]).open("ab") as file:
            file.write(b"more")
        self.assertRefused(dump, "checksum")

    def test_a_dump_cut_before_its_checksum_was_made_is_not_published(self):
        """Photon ends well with the rows before the cut."""
        self.last(rows=8)
        dump = self.dump(CHILE)
        file = self.dumps / dump.rsplit("/", 1)[1]
        file.write_bytes(file.read_bytes() + file.read_bytes()[:-8])
        md5 = hashlib.md5(file.read_bytes()).hexdigest()
        Path(f"{file}.md5").write_text(md5, encoding="utf-8")
        self.assertRefused(dump, "not prepared")

    def test_an_import_that_fails_is_not_published(self):
        self.last(rows=8)
        dump = self.dump([{"type": "nothing", "content": []}])
        self.assertRefused(dump, "not prepared")

    def test_a_registry_that_does_not_answer_is_not_one_without_a_last_database(self):
        self.name = "127.0.0.1:1/places:latest"
        status, said = self.publish(self.name, self.dump(CHILE))
        self.assertEqual(status, 1, said)
        self.assertIn("connection refused", said)


NAME = "aps-conecta/gestion-places-data"  # what a centre asks ghcr.io for
# another clock for the container's Python: six times faster, just before the night's look, or with no pauses
FAST = "import time; real = time.monotonic; time.monotonic = lambda: real() * 6"
HURRIED = "import time; real = time.sleep; time.sleep = lambda s: real(s / 500)"
NIGHT = "import random, time; random.random = float; time.time = lambda: 8 * 3600 - 5"
# a disk of /data with one byte less than the {} it needs, and with them once the file is there
FULL = (
    "; import os, shutil, types; shutil.disk_usage = lambda path: "
    "types.SimpleNamespace(free={} - (not os.path.exists('/dev/shm/room'))) if str(path) == '/data' else None"
)
MODIFIED = (
    "; import runpy; runpy.run_path('/opt/places/places.py', run_name='__main__')"
)


class Ghcr(http.server.BaseHTTPRequestHandler):
    """ghcr.io as a server meets it, in front of the registry: a token for whoever asks, nothing without it, and a layer
    at another address, which refuses the token. Its server keeps what it holds, its fault and what it was asked."""

    def do_GET(self):
        ghcr = self.server
        ghcr.asked.append((self.path, set(self.headers)))
        if self.path == f"/token?scope=repository:{NAME}:pull":
            return self.reply(200, b'{"token": "anyone"}')
        layer = self.path.startswith("/layer/")
        if self.headers["Authorization"] != (None if layer else "Bearer anyone"):
            return self.reply(401)
        if not ghcr.holds:
            return self.reply(404)
        what = self.path.removeprefix("/layer/").removeprefix(f"/v2/{NAME}/")
        if what.startswith("blobs/") and not layer:
            return self.reply(307, Location=f"/layer/{what}")
        url = f"http://{ghcr.registry}/v2/{ghcr.holds}/{what}"
        asked = urllib.request.Request(url, headers={"Accept": self.headers["Accept"]})
        with urllib.request.urlopen(asked, timeout=60) as answer:
            body = answer.read()
        if layer and ghcr.fault == "altered":  # the date in gzip's header
            body = body[:4] + bytes([body[4] ^ 1]) + body[5:]
        half = len(body) // 2 if layer and ghcr.fault in ("cut", "slow") else None
        self.reply(200, body[:half], **{"Content-Length": len(body)})
        if half and ghcr.fault == "slow":
            self.wfile.flush()
            ghcr.halfway.set()
            ghcr.over.wait()

    def reply(self, status, body=b"", **headers):
        self.send_response(status)
        for name, value in ({"Content-Length": len(body)} | headers).items():
            self.send_header(name, str(value))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        """Nothing: the output is the tests'."""


class Renewal(Registry):
    """A centre's container. The database it starts with has a pharmacy, and the published one a hospital."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.push(f"{cls.registry}/damaged", "WORKDIR /data/photon_data/node_1")
        chile = f"{cls.registry}/chile"
        cls.push(chile, f"LABEL {EARLIER} cl.apsconecta.rows=8")
        status, said = cls.publish(chile, cls.dump(CHILE))
        if status:
            raise AssertionError(said)
        cls.network = network(cls.addClassCleanup)
        gateway = "{{(index .IPAM.Config 0).Gateway}}"
        gateway = docker("network", "inspect", "--format", gateway, cls.network)
        cls.ghcr = http.server.ThreadingHTTPServer((gateway, 0), Ghcr)
        cls.addClassCleanup(cls.ghcr.server_close)
        cls.addClassCleanup(cls.ghcr.shutdown)
        cls.ghcr.registry = cls.registry
        threading.Thread(target=cls.ghcr.serve_forever, daemon=True).start()

    def setUp(self):
        self.ghcr.holds, self.ghcr.fault, self.ghcr.asked = "chile", "", []
        self.ghcr.halfway, self.ghcr.over = threading.Event(), threading.Event()
        self.addCleanup(self.ghcr.over.set)

    def serve(self, data, clock=""):
        """A place search on the volume `data`, whose registry is this machine's; `clock` changes its Python's clock."""
        address = f"http://{self.ghcr.server_address[0]}:{self.ghcr.server_port}"
        options = ("--env", f"PLACES_REGISTRY={address}")
        command = ()
        if clock:
            options, command = (*options, "--entrypoint", "python3"), ("-c",)
            command += (clock + MODIFIED,)
        return Server(
            *(self.addCleanup, data, *options), net=self.network, command=command
        )

    def found(self, server, text):
        """The first place a search finds, if any."""
        status, body = server.ask("/api", q=text, lang="es")
        rows = json.loads(body)["features"] if status == 200 else []
        return rows[0]["properties"]["name"] if rows else None

    def databases(self, server):
        """The folders with a database in the volume, a part of one included, by whatever path."""
        # a folder can vanish under find, which then fails
        find = "find /data -name node_1 2>/dev/null; true"
        return docker("exec", server.container, "sh", "-c", find).split()

    def assertRenewed(self, server):
        """It finds what only the published database has, and that is the one on the disk."""
        server.until(lambda: self.found(server, "quilpue"), "it has the new data")
        self.assertEqual(self.found(server, "quilpue"), "Hospital de Quilpué")
        self.assertIsNone(self.found(server, "los notros"))
        server.until(lambda: len(self.databases(server)) == 1, "one database is left")
        entries = ("exec", server.container, "ls", "/data")
        server.until(lambda: docker(*entries).count("\n") == 0, "nothing else is left")

    def assertKept(self, server, why):
        """It says why in one line, and goes on with the database it had, which is alone on the disk."""
        server.until(lambda: why in server.log(), f"it says {why!r}")
        said = [line for line in server.log().splitlines() if why in line]
        self.assertEqual(len(said), 1, said)
        self.assertRegex(said[0], "^places: ")
        server.until(lambda: self.found(server, "los notros"), "it answers")
        self.assertIsNone(self.found(server, "quilpue"))
        server.until(lambda: len(self.databases(server)) == 1, "one database is left")

    def test_an_empty_volume_ends_up_answering_searches(self):
        self.ghcr.fault = "slow"
        server = self.serve(volume(self.addCleanup))
        self.assertTrue(self.ghcr.halfway.wait(60), server.log())
        server.wait(503)
        docker("kill", server.container)
        self.ghcr.fault, self.ghcr.asked = "", []
        server.start()
        server.wait(503)

        def ready():
            try:
                status = server.ask("/status")[0]
            except OSError as error:
                self.fail(f"no 503 before it is ready: {error}")
            self.assertIn(status, (200, 503))
            return status == 200

        server.until(ready, "it answers")
        # the half that the stop left was never tried as a database
        self.assertNotIn("does not open", server.log())
        self.assertRenewed(server)
        for text, shape in (("general lagos", "LineString"), ("quilpue", "Point")):
            _, body = server.ask("/api", q=text, geometry="true")
            shapes = {row["geometry"]["type"] for row in json.loads(body)["features"]}
            self.assertIn(shape, shapes)
            self.assertNotIn("Polygon", shapes)
        # what it sent: the download's own requests, with nothing of the centre
        paths = [path.split("sha256:")[0] for path, _ in self.ghcr.asked]
        wanted = [f"/token?scope=repository:{NAME}:pull"]
        wanted += [
            f"/v2/{NAME}/manifests/latest",
            f"/v2/{NAME}/blobs/",
            "/layer/blobs/",
        ]
        self.assertEqual(paths, wanted)
        usual = {"Accept", "Accept-Encoding", "Authorization", "Connection", "Host"}
        for _, headers in self.ghcr.asked:
            self.assertLessEqual(headers, usual | {"User-Agent"})

    def test_a_newer_database_is_changed_over_at_night(self):
        self.ghcr.holds = ""
        server = self.serve(prepared(self.addCleanup), NIGHT)
        self.assertKept(server, "HTTPError 404")
        self.ghcr.holds, self.ghcr.fault = "chile", "slow"
        self.assertTrue(self.ghcr.halfway.wait(60), server.log())
        self.assertEqual(self.found(server, "los notros"), "Los Notros")
        server.until(lambda: len(self.databases(server)) == 2, "two are on the disk")
        self.ghcr.fault = ""
        self.ghcr.over.set()  # it ends cut, and the next night brings all of it
        most = []

        def renewed():
            most.append(len(self.databases(server)))
            return self.found(server, "quilpue")

        server.until(renewed, "it has the new data")
        self.assertLessEqual(max(most), 2)
        self.assertRenewed(server)
        asked = len(self.ghcr.asked)
        server.until(lambda: len(self.ghcr.asked) >= asked + 4, "two more nights pass")
        layers = [
            path for path, _ in self.ghcr.asked[asked:] if "manifests" not in path
        ]
        self.assertFalse([path for path in layers if "token" not in path])

    def test_without_room_on_the_disk_nothing_is_downloaded_until_there_is(self):
        what = ("--raw", f"{self.registry}/chile")
        [layer] = json.loads(docker("buildx", "imagetools", "inspect", *what))["layers"]
        needed = math.ceil(layer["size"] * 1.6 + 5 * 10**9)
        server = self.serve(prepared(self.addCleanup), NIGHT + FULL.format(needed))
        self.assertKept(server, "GB free of the 5.00 it needs")
        self.assertFalse([path for path, _ in self.ghcr.asked if "blobs" in path])
        docker("exec", server.container, "touch", "/dev/shm/room")
        self.assertRenewed(server)

    def test_a_download_that_fails_leaves_the_earlier_one_answering(self):
        for fault, why in (("cut", "not renewed"), ("altered", "digest")):
            with self.subTest(fault):
                self.ghcr.fault = fault
                self.assertKept(self.serve(prepared(self.addCleanup)), why)

    def test_a_database_that_does_not_open_leaves_the_earlier_one_answering(self):
        self.ghcr.holds = "damaged"
        self.assertKept(self.serve(prepared(self.addCleanup)), "does not open")

    def test_a_photon_that_never_answers_is_a_database_that_does_not_open(self):
        server = self.serve(prepared(self.addCleanup), FAST)
        server.until(lambda: "downloaded" in server.log(), "it downloaded")
        starts = "Start up database cluster"
        server.until(lambda: server.log().count(starts) == 2, "the new one starts")
        docker("exec", server.container, "sh", "-c", f"kill -STOP {PHOTON}")
        self.assertKept(server, "does not open")

    def test_stopped_in_the_middle_of_the_change_it_starts_again_and_answers(self):
        server = self.serve(prepared(self.addCleanup))
        server.until(lambda: "downloaded" in server.log(), "it downloaded")
        docker("kill", server.container)
        server.start()
        self.assertRenewed(server)
        docker("stop", "--time", "60", server.container)
        self.assertEqual(server.inspect("{{.State.ExitCode}}"), "0")

    def test_without_a_database_it_tries_again_within_the_day(self):
        self.ghcr.holds = ""
        server = self.serve(volume(self.addCleanup), HURRIED)
        server.until(lambda: server.log().count("404") >= 2, "it tried twice")
        server.wait(503)
        self.ghcr.holds = "chile"
        self.assertRenewed(server)

    def test_a_damaged_database_with_no_other_is_downloaded_again(self):
        data = volume(self.addCleanup)
        folder = "/data/prepared/data/photon_data/node_1"
        run = ("run", "--rm", "--volume", f"{data}:/data", "--entrypoint", "mkdir")
        docker(*run, IMAGE, "-p", folder)
        self.assertRenewed(self.serve(data))


if __name__ == "__main__":
    if not IMAGE:
        raise SystemExit(__doc__)
    unittest.main(verbosity=2)
