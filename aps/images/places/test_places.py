# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The place search's image from outside, as a server runs it: on a network of its own without internet, with a read-only
root and a memory cap. The image prepares the small database itself, from rows made up here in the dump's own format.

Usage: PLACES_IMAGE=<image reference> python3 -I aps/images/places/test_places.py
"""

import contextlib
import http.client
import json
import os
import re
import subprocess
import time
import unittest
import urllib.error
import urllib.request
from urllib.parse import urlencode

IMAGE = os.environ.get("PLACES_IMAGE", "")
MEMORY = "640m"  # the ceiling a server gives it
DATE = "2026-12-27T00:00:57"
CONFINED = (
    *("--read-only", "--cap-drop", "NET_RAW", "--security-opt", "label:disable"),
    *("--memory", MEMORY, "--memory-swap", MEMORY, "--cpu-shares", "64"),
)


def place(number, key, value, **more):
    """One row of the dump, made up, in Valdivia."""
    content = {
        "place_id": str(number),
        "object_type": "N",
        "object_id": number,
        "osm_key": key,
        "osm_value": value,
        "categories": [f"osm.{key}.{value}"],
        "address_type": "house",
        "importance": 0.05,
        "country_code": "cl",
        "centroid": [-73.25, -39.81],
        "address": {"city": "Valdivia"},
        **more,
    }
    return {"type": "Place", "content": [content]}


ROWS = [
    {
        "type": "NominatimDumpFile",
        "content": {
            "version": "0.1.0",
            "generator": "photon",
            "database_version": "1.0.0-4",
            "data_timestamp": f"{DATE}.000+00:00",
            "features": {"sorted_by_country": True, "has_addresslines": False},
        },
    },
    place(
        1,
        "highway",
        "residential",
        address_type="street",
        name={"name": "Los Notros"},
        geometry={"type": "LineString", "coordinates": [[-73.25, -39.81], [-73, -39]]},
    ),
    place(2, "amenity", "pharmacy", name={"name": "Farmacia del Puente"}),
    place(
        3,
        "building",
        "yes",
        housenumber="1107",
        address={"street": "Los Notros", "city": "Valdivia"},
    ),
]


def docker(*args, stdin=""):
    run = subprocess.run(
        ["docker", *args], input=stdin, capture_output=True, text=True, check=False
    )
    if run.returncode:
        raise AssertionError(f"docker {args[0]} failed: {run.stdout}{run.stderr}")
    return run.stdout.strip()


class Server:
    """One place search over a volume, and what a caller on its network gets from it."""

    def __init__(self, case, rows=None):
        network = docker(
            "network", "create", "--internal", f"places-{os.urandom(4).hex()}"
        )
        case.addClassCleanup(docker, "network", "rm", network)
        volume = docker("volume", "create")
        case.addClassCleanup(docker, "volume", "rm", volume)
        run = (*CONFINED, "--network", network, "--volume", f"{volume}:/data")
        if rows:
            dump = "\n".join(map(json.dumps, rows))
            docker("run", "--rm", "--interactive", *run, IMAGE, "prepare", stdin=dump)
        self.container = docker("run", "--detach", *run, IMAGE)
        case.addClassCleanup(docker, "rm", "--force", self.container)
        self.address = self.inspect(
            "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}"
        )

    def inspect(self, what):
        return docker("inspect", "--format", what, self.container)

    def ask(self, path, **query):
        """The status and the body of an answer."""
        url = f"http://{self.address}:2322{path}?{urlencode(query)}"
        try:
            with urllib.request.urlopen(url, timeout=30) as answer:
                return answer.status, answer.read()
        except urllib.error.HTTPError as error:
            return error.code, error.read()

    def wait(self, status):
        """Until it answers `status`, for a minute."""
        found, deadline = None, time.monotonic() + 60
        while time.monotonic() < deadline:
            with contextlib.suppress(OSError, http.client.HTTPException):
                found = self.ask("/status")[0]
                if found == status:
                    return
            time.sleep(0.2)
        raise AssertionError(f"it answers {found}, not {status}: {self.log()}")

    def log(self):
        run = subprocess.run(
            ["docker", "logs", self.container],
            capture_output=True,
            text=True,
            check=False,
        )
        return run.stdout + run.stderr


class Prepared(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = Server(cls, ROWS)
        cls.server.wait(200)

    def found(self, text):
        """What the first row of a search says."""
        status, body = self.server.ask("/api", q=text, countrycode="CL", lang="es")
        self.assertEqual(status, 200, body)
        rows = json.loads(body)["features"]
        self.assertTrue(rows, f"nothing found for {text!r}")
        return rows[0]["properties"]

    def test_it_finds_a_street_with_its_city(self):
        row = self.found("los notros")
        self.assertEqual(
            (row["type"], row["name"], row["city"]),
            ("street", "Los Notros", "Valdivia"),
        )

    def test_it_finds_a_place_by_half_its_name(self):
        self.assertEqual(self.found("farm")["name"], "Farmacia del Puente")

    def test_it_finds_an_address_with_its_number(self):
        row = self.found("los notros 1107")
        self.assertEqual((row["street"], row["housenumber"]), ("Los Notros", "1107"))

    def test_it_gives_the_shape_of_a_street(self):
        _, body = self.server.ask("/api", q="los notros", geometry="true")
        shapes = [row["geometry"]["type"] for row in json.loads(body)["features"]]
        self.assertIn("LineString", shapes)

    def test_it_says_the_date_of_its_data(self):
        status, body = self.server.ask("/status")
        self.assertEqual((status, json.loads(body)["import_date"]), (200, f"{DATE}Z"))

    def test_no_log_holds_what_was_searched(self):
        self.assertEqual(self.server.ask("/api", q="farmacia zarzaparrilla")[0], 200)
        refused = {"q": "zarzaparrilla", "lang": "zarzamora"}
        self.assertEqual(self.server.ask("/api", **refused)[0], 400)
        self.assertEqual(self.server.ask("/zarzaparrilla", q="zarzamora")[0], 404)
        self.assertEqual(self.server.ask("/api", q="zarzamora" * 1500)[0], 414)
        kept = docker(
            *("exec", self.server.container, "sh", "-c"),
            "cat /data/photon_data/node_1/logs/*",
        )
        for log in (self.server.log(), kept):
            self.assertIn("Listening on", log)
            self.assertNotRegex(log, "(?i)zarza|farmacia")

    def test_it_runs_without_root_or_a_capability_under_its_ceiling(self):
        inside = ("exec", self.server.container)
        status = docker(*inside, "cat", "/proc/1/status")
        self.assertRegex(status, r"(?m)^Uid:(\t65534){4}$")
        self.assertEqual(
            re.findall(r"(?m)^Cap(?:Inh|Prm|Eff|Amb):\t(\w+)", status), ["0" * 16] * 4
        )
        # AIO starts a container without «no new privileges»: a setuid program would give root back
        setuid = "find / -xdev -type f -perm /6000 2>/dev/null || true"
        self.assertEqual(docker(*inside, "sh", "-c", setuid), "")
        events = docker(*inside, "cat", "/sys/fs/cgroup/memory.events")
        self.assertIn("oom_kill 0", events.splitlines())


class Empty(unittest.TestCase):
    def test_without_a_database_it_answers_503_and_stays_up(self):
        server = Server(type(self))
        server.wait(503)
        self.assertEqual(server.ask("/api", q="zarzaparrilla"), (503, b""))
        self.assertEqual(server.ask("/api", q="zarzamora")[0], 503)
        self.assertEqual(server.inspect("{{.State.Running}}"), "true")
        self.assertNotIn("zarza", server.log())
        docker("stop", "--time", "20", server.container)
        self.assertEqual(server.inspect("{{.State.ExitCode}}"), "0")


if __name__ == "__main__":
    if not IMAGE:
        raise SystemExit(__doc__)
    unittest.main(verbosity=2)
