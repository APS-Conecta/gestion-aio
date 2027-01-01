# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The place search (docs/adr/0011-*): Photon over the database in this container's volume, on port 2322, with Photon's
own API; its /status gives the date of the data. While no Photon listens, every search gets 503. It looks for a newer
database in our registry at its start and once a night, and changes over to it. Each database is a folder of the volume
named by its digest, and one that does not open is dropped. `places.py prepare` makes the database from the rows of a
Photon dump on its input. No log holds what is searched."""

import asyncio
import atexit
import contextlib
import hashlib
import http.client
import json
import os
import random
import shutil
import signal
import subprocess
import sys
import tarfile
import threading
import time
from pathlib import Path
from urllib.request import Request, urlopen

DATA = Path("/data")  # the volume, the only place this container writes in
UNFINISHED = DATA / "unfinished"  # a database half unpacked or half deleted
PORT = 2322  # Photon's own
INSIDE = 2323  # where Photon listens, for this program alone
REGISTRY = os.environ.get("PLACES_REGISTRY", "https://ghcr.io")  # a test has its own
NAME = "aps-conecta/gestion-places-data"
MANIFEST = (
    "application/vnd.oci.image.manifest.v1+json, "
    "application/vnd.docker.distribution.manifest.v2+json"
)
NOT_READY = b"HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
OPENING = 180  # seconds for Photon to answer; with all of Chile it takes 8
# times its packed size to have free for a database; it took 1.55 on 2026-12-27, 984 MB of 637
UNPACKED = 2
# bytes left for the rest of the server, as many as the installer asks for a backup (MIN_BACKUP_GB, install.sh)
SPARE = 5 * 10**9
HOUR = 3600
# UTC; the suite's own night begins at 06:00 by default and stops the containers
NIGHT = 8 * HOUR


def log(said):
    print(f"places: {said}", flush=True)


def photon(heap, *command):
    java = ("java", heap, "-XX:-UsePerfData", f"-Djava.io.tmpdir={DATA}")
    return (*java, "-jar", "/opt/photon.jar", *command)


def prepare():
    folder = DATA / "prepared" / "data"
    folder.mkdir(parents=True)
    # all of Chile was prepared with a heap of 2.5 GB, this share of a ceiling of 4 GB
    rows = ("-import-file", "-", "-country-codes", "cl")
    kept = ("-languages", "es", "-full-geometries")
    where = ("-data-dir", str(folder))
    command = photon("-XX:MaxRAMPercentage=62", "import", *where, *rows, *kept)
    os.execvp("java", command)


def serve(database):
    # with all of Chile and this heap the container takes 305 to 410 MiB of its 640
    where = ("-data-dir", str(database / "data"))
    where += ("-listen-ip", "127.0.0.1", "-listen-port", str(INSIDE))
    command = photon("-Xmx320m", "serve", *where, "-default-language", "es")
    process = subprocess.Popen(command)
    atexit.register(stop, process)
    return process


def stop(process):
    process.terminate()
    try:
        process.wait(30)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def date(process):
    """The date of the data, once Photon answers; none when it ends first or takes too long."""
    deadline = time.monotonic() + OPENING
    while process.poll() is None and time.monotonic() < deadline:
        with (
            contextlib.suppress(OSError, http.client.HTTPException),
            urlopen(f"http://127.0.0.1:{INSIDE}/status", timeout=10) as answer,
        ):
            return json.load(answer)["import_date"]
        time.sleep(0.2)
    return None


def drop(database):
    database.rename(UNFINISHED)
    shutil.rmtree(UNFINISHED)


def opened():
    """Photon on the newest database that opens, then the only one in the volume; none when no database does."""
    databases = [folder for folder in DATA.iterdir() if folder.is_dir()]
    databases.sort(key=lambda folder: folder.stat().st_mtime)
    while databases:
        newest = databases.pop()
        process = serve(newest)
        said = date(process)
        if said:
            for older in databases:
                drop(older)
            log(f"it answers with the data of {said}")
            return process
        stop(process)
        drop(newest)
        log(f"the database {newest.name} does not open, so it is dropped")
    return None


class Hashed:
    """A download, with the digest of what was read of it."""

    def __init__(self, answer):
        self.answer, self.sha256 = answer, hashlib.sha256()

    def read(self, size):
        part = self.answer.read(size)
        self.sha256.update(part)
        return part


def get(path, token=None):
    request = Request(f"{REGISTRY}/{path}", headers={"Accept": MANIFEST})
    if token:  # for the registry alone: a layer comes from another address
        request.add_unredirected_header("Authorization", f"Bearer {token}")
    return urlopen(request, timeout=60)


def downloaded():
    """Whether a newer database came to the volume. Whatever goes wrong changes nothing there."""
    try:
        with get(f"token?scope=repository:{NAME}:pull") as answer:
            token = json.load(answer)["token"]
        with get(f"v2/{NAME}/manifests/latest", token) as answer:
            [layer] = json.load(answer)["layers"]
        digest = layer["digest"].removeprefix("sha256:")
        if (DATA / digest).is_dir():
            log("its data is the newest")
            return False
        free, needed = shutil.disk_usage(DATA).free, layer["size"] * UNPACKED + SPARE
        if free < needed:
            raise OSError(
                f"{free / 1e9:.2f} GB free of the {needed / 1e9:.2f} it needs"
            )
        with get(f"v2/{NAME}/blobs/{layer['digest']}", token) as answer:
            layer = Hashed(answer)
            # unpacked as it arrives, so that the disk never holds the packed one too
            with tarfile.open(fileobj=layer, mode="r|gz") as tar:
                tar.extractall(UNFINISHED, filter="data")
            while layer.read(65536):
                pass
        if layer.sha256.hexdigest() != digest:
            raise ValueError("the download does not match its digest")
        UNFINISHED.rename(DATA / digest)
    except Exception as error:  # noqa: BLE001 any failure waits for the next look
        log(f"its data was not renewed: {error!r}")
        return False
    finally:
        shutil.rmtree(UNFINISHED, ignore_errors=True)
    log("newer data was downloaded")
    return True


def until_night(now):
    """Seconds to the next night's look, at an hour of each centre's own, so that not all of them download at once."""
    return (NIGHT - now) % (24 * HOUR) + random.random() * 2 * HOUR


def rest(seconds, process):
    while seconds > 0:
        if process and process.poll() is not None:
            # Docker starts the container again
            sys.exit("places: Photon ended by itself")
        time.sleep(min(seconds, 10))
        seconds -= 10


async def copy(reader, writer):
    with contextlib.suppress(OSError):
        while part := await reader.read(65536):
            writer.write(part)
            await writer.drain()
    writer.close()


async def answer(reader, writer):
    """A caller's connection, joined to Photon's."""
    try:
        inside, outside = await asyncio.open_connection("127.0.0.1", INSIDE)
    except OSError:
        with contextlib.suppress(OSError):
            await reader.read(65536)
        writer.write(NOT_READY)
        writer.close()
        return
    await asyncio.gather(copy(reader, outside), copy(inside, writer))


async def listen():
    server = await asyncio.start_server(answer, "0.0.0.0", PORT)
    await server.serve_forever()


def main():
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())
    threading.Thread(target=asyncio.run, args=(listen(),), daemon=True).start()
    shutil.rmtree(UNFINISHED, ignore_errors=True)
    process = opened()
    while True:
        if downloaded():
            if process:
                stop(process)
            process = opened()
        rest(until_night(time.time()) if process else HOUR, process)


if __name__ == "__main__":
    if sys.argv[1:] == ["prepare"]:
        prepare()
    main()
