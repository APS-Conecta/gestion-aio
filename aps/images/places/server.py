# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The place search's image from outside, as a server runs it: on a network of its own without internet, with a read-only
root and a memory cap. For what tries it: the image's test and the weekly database (data.py)."""

import contextlib
import http.client
import os
import subprocess
import time
import urllib.error
import urllib.request
from urllib.parse import urlencode

IMAGE = os.environ.get("PLACES_IMAGE", "")
MEMORY = "640m"  # the ceiling a server gives it
CONFINED = (
    *("--read-only", "--cap-drop", "NET_RAW", "--security-opt", "label:disable"),
    *("--memory", MEMORY, "--memory-swap", MEMORY, "--cpu-shares", "64"),
)


def docker(*args, stdin=""):
    run = subprocess.run(
        ["docker", *args], input=stdin, capture_output=True, text=True, check=False
    )
    if run.returncode:
        raise AssertionError(f"docker {args[0]} failed: {run.stdout}{run.stderr}")
    return run.stdout.strip()


def volume(undo):
    name = docker("volume", "create")
    undo(docker, "volume", "rm", name)
    return name


def network(undo):
    name = f"places-{os.urandom(4).hex()}"
    docker("network", "create", "--internal", name)
    undo(docker, "network", "rm", name)
    return name


class Server:
    """One place search over a volume, and what a caller on its network gets from it."""

    def __init__(self, undo, data, *options, net="", command=()):
        """`undo` keeps what to call at the end, as unittest's addCleanup does; `data` is the volume; `options` are
        Docker's, and `net` is a network that is there already."""
        run = (*CONFINED, "--network", net or network(undo), *options)
        self.container = docker(
            "create", *run, "--volume", f"{data}:/data", IMAGE, *command
        )
        undo(docker, "rm", "--force", self.container)
        self.start()

    def start(self):
        docker("start", self.container)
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
        """Until it answers `status`, for two minutes."""
        self.until(lambda: self.ask("/status")[0] == status, f"it answers {status}")

    def until(self, check, what):
        """Until `check` holds, for two minutes; `what` says it."""
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            with contextlib.suppress(OSError, http.client.HTTPException):
                if check():
                    return
            time.sleep(0.2)
        raise AssertionError(f"not in two minutes: {what}: {self.log()}")

    def log(self):
        run = subprocess.run(
            ["docker", "logs", self.container],
            capture_output=True,
            text=True,
            check=False,
        )
        return run.stdout + run.stderr
