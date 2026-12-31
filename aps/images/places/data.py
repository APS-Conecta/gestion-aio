# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Chile's streets and places for every centre's place search (docs/adr/0011-*). It prepares the database from the dump
GraphHopper publishes for Photon, starts the image on it as a server does, runs known searches, and publishes it in a
registry under one name, which always means the newest. The database is the image's /data, one layer; its digest is its
checksum, and the name of its folder in a centre's volume (places.py). When the dump is the one already published it does nothing. When anything is wrong it fails and publishes
nothing, so the name keeps its earlier content. Only the dump's address and the registry are asked.

Usage: PLACES_IMAGE=<image reference> python3 -I aps/images/places/data.py <name> <the dump's address>
"""

import contextlib
import hashlib
import json
import re
import sys
import tempfile
import urllib.request
from pathlib import Path
from subprocess import PIPE, STDOUT, Popen

sys.path[:0] = [str(Path(__file__).resolve().parent)]  # it starts with -I
from server import IMAGE, Server, docker, volume

DUMP = "cl.apsconecta.dump.md5"  # the label that says which dump a database is of
ROWS = "cl.apsconecta.rows"
LEAST = (
    1_000_000  # rows, with no last database to compare; Chile had 1.27 million in 2026
)
SHARE = 0.8  # of the last one's rows
MEMORY = "4g"  # to prepare all of Chile: Photon's heap is a share of it
VALDIVIA = {"bbox": "-73.412,-40.032,-72.92,-39.636"}  # the Comuna's extent
KNOWN = (
    (
        {"q": "general lagos 1107", **VALDIVIA},
        {"street": "General Lagos", "housenumber": "1107"},
    ),
    ({"q": "farm", **VALDIVIA}, {"osm_value": "pharmacy", "city": "Valdivia"}),
    ({"q": "hospital de quilp"}, {"name": "Hospital de Quilpué"}),
    (
        {"q": "punta arenas"},
        {"name": "Punta Arenas", "county": "Provincia de Magallanes"},
    ),
)  # each search, and what one of its rows says


def get(address):
    with urllib.request.urlopen(address, timeout=60) as answer:
        return answer.read()


def published(name):
    """The labels of the last database; none when the name has nothing yet."""
    what = ("--format", "{{json .Image.Config.Labels}}")
    try:
        return json.loads(docker("buildx", "imagetools", "inspect", name, *what))
    except AssertionError as error:
        if str(error).rstrip().endswith(": not found"):
            return {}
        raise


def slim(line):
    """A line of the dump without the shape of what is not a street. The image leaves out the names in other languages."""
    row = json.loads(line)
    if row["type"] == "Place":
        for place in row["content"]:
            if place["osm_key"] != "highway":
                place.pop("geometry", None)
    return json.dumps(row).encode() + b"\n"


def prepare(dump, data):
    """The database in the volume `data`, from the file `dump`; how many rows Photon says it has."""
    photon = (
        *("docker", "run", "--rm", "--interactive", "--network", "none"),
        *("--memory", MEMORY, "--memory-swap", MEMORY, "--cpu-shares", "64"),
        *("--volume", f"{data}:/data", IMAGE, "prepare"),
    )
    with tempfile.TemporaryFile("w+") as log:
        # a broken pipe is Photon ending early: its log says why
        with (
            contextlib.suppress(BrokenPipeError),
            Popen(("zstd", "-dc", dump), stdout=PIPE) as rows,
            Popen(photon, stdin=PIPE, stdout=log, stderr=STDOUT) as database,
        ):
            for line in rows.stdout:
                database.stdin.write(slim(line))
        log.seek(0)
        said = log.read()
    print(said)
    found = re.search(r"Finished import of (\d+) photon documents", said)
    if rows.returncode or database.returncode or not found:
        sys.exit("the dump was not prepared")
    return int(found[1])


def few(rows, last):
    """Whether a database of so many rows is much smaller than the last one, given by its labels."""
    if ROWS in last:
        return rows / int(last[ROWS]) < SHARE
    return rows < LEAST


def misses(server):
    """Each known search that does not find its place."""
    for search, wanted in KNOWN:
        _, body = server.ask("/api", countrycode="CL", lang="es", **search)
        rows = json.loads(body).get("features", [])
        if not any(wanted.items() <= row["properties"].items() for row in rows):
            yield search["q"]


def main(name, address):
    md5 = get(f"{address}.md5").decode().split()[0]
    last = published(name)
    if last.get(DUMP) == md5:
        print(f"the dump {md5} is already published")
        return
    with contextlib.ExitStack() as stack, tempfile.TemporaryDirectory() as folder:
        undo = stack.callback
        dump = get(address)
        if hashlib.md5(dump).hexdigest() != md5:
            sys.exit("the dump does not match its checksum")
        file = Path(folder) / "dump.jsonl.zst"
        file.write_bytes(dump)
        data = volume(undo)
        rows = prepare(file, data)
        if few(rows, last):
            sys.exit(f"{rows} rows are too few: the last had {last.get(ROWS, 'none')}")
        server = Server(undo, data)
        server.wait(200)
        missed = list(misses(server))
        if missed:
            sys.exit(f"known searches miss: {', '.join(missed)}")
        date = json.loads(server.ask("/status")[1])["import_date"]
        labels = {
            "org.opencontainers.image.version": date,
            "org.opencontainers.image.licenses": "ODbL-1.0",
            "org.opencontainers.image.description": "Streets and places of Chile for the place search. "
            "© OpenStreetMap contributors, https://www.openstreetmap.org/copyright",
            "org.opencontainers.image.source": "https://github.com/APS-Conecta/gestion-aio",
            DUMP: md5,
            ROWS: rows,
        }
        docker("stop", "--time", "60", server.container)
        docker("cp", f"{server.container}:/data/prepared/data", folder)
        docker(
            *("build", "--platform", "linux/amd64", "--provenance=false"),
            *(w for key, said in labels.items() for w in ("--label", f"{key}={said}")),
            *("--tag", name, "--file", "-", f"{folder}/data"),
            stdin="FROM scratch\nCOPY --chown=65534:65534 . /data\n",
        )
        undo(docker, "image", "rm", name)
        print(docker("push", name))


if __name__ == "__main__":
    if not IMAGE or len(sys.argv) != 3:
        sys.exit(__doc__)
    main(*sys.argv[1:])
