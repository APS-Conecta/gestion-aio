# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The place search (docs/adr/0011-*): Photon over the database in this container's volume, on port 2322, with Photon's
own API; its /status gives the date of the data. Without a database every search gets 503. `places.py prepare` makes
the database from the rows of a Photon dump on its input. No log holds what is searched."""

import os
import signal
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DATA = Path("/data")  # the volume, the only place this container writes in
PORT = 2322  # Photon's own


def photon(heap, *command):
    """Photon in this process's place, so that it hears Docker's stop."""
    java = ("java", heap, "-XX:-UsePerfData", f"-Djava.io.tmpdir={DATA}")
    os.execvp("java", [*java, "-jar", "/opt/photon.jar", *command])


def prepare():
    # all of Chile was prepared with a heap of 2.5 GB, this share of a ceiling of 4 GB
    rows = ("-import-file", "-", "-country-codes", "cl")
    kept = ("-languages", "es", "-full-geometries")
    photon("-XX:MaxRAMPercentage=62", "import", "-data-dir", str(DATA), *rows, *kept)


def serve():
    # with all of Chile and this heap the container takes 305 to 410 MiB of its 640
    where = ("-data-dir", str(DATA), "-listen-ip", "0.0.0.0", "-listen-port", str(PORT))
    photon("-Xmx320m", "serve", *where, "-default-language", "es")


class NotReady(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(503)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *_):
        """Nothing: a request holds what is searched."""


if __name__ == "__main__":
    if sys.argv[1:] == ["prepare"]:
        prepare()
    if (DATA / "photon_data" / "node_1").is_dir():
        serve()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())
    ThreadingHTTPServer(("", PORT), NotReady).serve_forever()
