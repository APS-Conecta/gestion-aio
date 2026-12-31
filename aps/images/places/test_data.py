# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The weekly database (data.py) as its job runs it: a dump behind an HTTP address, the image, and a registry, both on
this machine. The rows are made up, in the dump's own format.

Usage: PLACES_IMAGE=<image reference> python3 -I aps/images/places/test_data.py
"""

import contextlib
import functools
import hashlib
import http.server
import json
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
from server import IMAGE, Server, docker, volume
from test_places import DATE, ROWS, place

REGISTRY = (
    "registry:3@sha256:b16f50434f3fc0f545c4b340b166b0d80f229c027859729bff1407396d006586"
)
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


class WeeklyDatabase(unittest.TestCase):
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

    def setUp(self):
        self.name = f"{self.registry}/{self._testMethodName}:latest"

    def dump(self, rows):
        """The dump's address, with its checksum beside it."""
        text = "\n".join(map(json.dumps, rows)).encode()
        run = subprocess.run(["zstd"], input=text, capture_output=True, check=True)
        file = self.dumps / f"{self._testMethodName}.jsonl.zst"
        file.write_bytes(run.stdout)
        md5 = hashlib.md5(run.stdout).hexdigest()
        Path(f"{file}.md5").write_text(f"{md5}  {file.name}\n", encoding="utf-8")
        return f"{self.site}/{file.name}"

    def last(self, rows):
        """An earlier database under the name, of so many rows; its digest."""
        labels = (f"cl.apsconecta.rows={rows}", "cl.apsconecta.dump.md5=earlier")
        docker(
            *("build", "--provenance=false", "--tag", self.name),
            *(word for label in labels for word in ("--label", label)),
            "-",
            stdin="FROM scratch\nLABEL earlier=1\n",
        )
        docker("push", self.name)
        docker("image", "rm", self.name)
        return self.published("{{.Manifest.Digest}}")

    def published(self, what):
        return docker("buildx", "imagetools", "inspect", self.name, "--format", what)

    def publish(self, dump):
        """The exit code of a run of the job, and what it says."""
        run = subprocess.run(
            [sys.executable, "-I", "-B", HERE / "data.py", self.name, dump],
            capture_output=True,
            text=True,
            check=False,
        )
        return run.returncode, run.stdout + run.stderr

    def assertRefused(self, dump, why):
        """The run fails saying why, and the name keeps its earlier content."""
        before = self.published("{{.Manifest.Digest}}")
        status, said = self.publish(dump)
        self.assertEqual(status, 1, said)
        self.assertIn(why, said)
        self.assertEqual(self.published("{{.Manifest.Digest}}"), before)

    def test_it_publishes_the_database_of_a_new_dump_once(self):
        earlier = self.last(rows=10)  # of which the dump has just the 80 %
        dump = self.dump(CHILE)
        status, said = self.publish(dump)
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

        status, said = self.publish(dump)
        self.assertEqual((status, "already published" in said), (0, True), said)
        self.assertEqual(self.published("{{.Manifest.Digest}}"), digest)

        # what another machine downloads answers searches, with the shape of streets only
        data = volume(self.addCleanup)
        self.addCleanup(docker, "image", "rm", self.name)
        fill = docker("create", "--volume", f"{data}:/data", self.name, "nothing")
        docker("rm", fill)
        server = Server(self.addCleanup, data)
        server.wait(200)
        for text, shape in (("general lagos", "LineString"), ("quilpue", "Point")):
            _, body = server.ask("/api", q=text, geometry="true")
            shapes = {row["geometry"]["type"] for row in json.loads(body)["features"]}
            self.assertIn(shape, shapes)
            self.assertNotIn("Polygon", shapes)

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
        status, said = self.publish(self.dump(CHILE))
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
        status, said = self.publish(self.dump(CHILE))
        self.assertEqual(status, 1, said)
        self.assertIn("connection refused", said)


if __name__ == "__main__":
    if not IMAGE:
        raise SystemExit(__doc__)
    unittest.main(verbosity=2)
