# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The place search's image from outside, as a server runs it: on a network of its own without internet, with a read-only
root and a memory cap. The image prepares the small database itself, from rows made up here in the dump's own format.

Usage: PLACES_IMAGE=<image reference> python3 -I aps/images/places/test_places.py
"""

import json
import re
import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent)]  # it starts with -I
import places
from server import CONFINED, IMAGE, Server, docker, volume

DATE = "2026-12-27T00:00:57"
PHOTON = "$(cat /proc/1/task/*/children)"  # its process, in the container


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


def prepared(undo):
    """A volume with the database of ROWS, which the image prepares."""
    data = volume(undo)
    dump = "\n".join(map(json.dumps, ROWS))
    run = (*CONFINED, "--network", "none", "--volume", f"{data}:/data")
    docker("run", "--rm", "--interactive", *run, IMAGE, "prepare", stdin=dump)
    return data


class Prepared(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = Server(cls.addClassCleanup, prepared(cls.addClassCleanup))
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
            "cat /data/*/data/photon_data/node_1/logs/*",
        )
        for log in (self.server.log(), kept):
            self.assertIn("Listening on", log)
            self.assertNotRegex(log, "(?i)zarza|farmacia")

    def test_without_internet_it_says_so_in_one_line_and_goes_on(self):
        said = re.findall(r"(?m)^places: .*not renewed.*$", self.server.log())
        self.assertEqual(len(said), 1, self.server.log())
        self.assertIn("name resolution", said[0])
        self.assertEqual(self.found("farm")["name"], "Farmacia del Puente")

    def test_it_ends_when_photon_does_so_that_docker_starts_it_again(self):
        server = Server(self.addCleanup, prepared(self.addCleanup))
        # a Photon that ends before this line is a database that does not open
        server.until(lambda: "it answers with" in server.log(), "it opened")
        docker("exec", server.container, "sh", "-c", f"kill -9 {PHOTON}")
        state = "{{.State.Running}} {{.State.ExitCode}}"
        server.until(lambda: server.inspect(state) == "false 1", "it ends with 1")
        self.assertIn("places: Photon ended by itself", server.log())
        server.start()
        server.wait(200)

    def test_it_looks_for_newer_data_once_a_night_away_from_the_suites_own(self):
        """From any hour, the next look is after 08:00 and before 10:00 UTC, within a day and those two hours."""
        for hour in (0, 6, 7.99, 8, 9, 10, 23.99):
            now = 20_000 * 86_400 + hour * 3600
            looks = {now + places.until_night(now) for _ in range(50)}
            self.assertGreater(len(looks), 1)
            for look in looks:
                self.assertTrue(8 <= look % 86_400 / 3600 < 10, (hour, look))
                self.assertTrue(0 <= look - now < 26 * 3600, (hour, look))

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
        server = Server(self.addCleanup, volume(self.addCleanup))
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
