# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The ports that the suite has on this server besides 443 and 80 (CONTEXT.md, «Stored ports»). The installer runs this
before it starts the suite's first container: each port is the usual one, or the next that nothing on the server has or,
as a container that is stopped, will ask for again.
Whoever asks for a port reads it here, and so do bootstrap/mastercontainer.sh and command/aps-conecta.sh in the file."""

import errno
import itertools
import json
import os
import socket
import subprocess
from pathlib import Path

FILE = Path("/var/lib/aps-conecta/ports")  # one <name>=<port> per line
USUAL = {
    "page": 8081,  # the wizard's, and the uninstall's page's
    "aio": 8080,  # AIO's page
    "calls": 3478,  # Talk's, for TCP and UDP
}


def stored():
    """The ports of this server; none where a release that chose none installed it, which keeps the ports it has."""
    try:
        lines = FILE.read_text(encoding="utf-8").split()
    except FileNotFoundError:
        return {}
    return {name: int(port) for name, port in (line.split("=") for line in lines)}


def of(name):
    """The port of the page that goes by `name`: the usual one on a server that chose none."""
    return stored().get(name, USUAL[name])


def free(port):
    """Whether nothing has the port, for TCP nor for UDP, at any address of the server. The kernel is asked for it, as a
    port that Docker holds for a container, or a program that only sends, may show in no list of listeners."""
    for family, address in ((socket.AF_INET, "0.0.0.0"), (socket.AF_INET6, "::")):
        for kind in (socket.SOCK_STREAM, socket.SOCK_DGRAM):
            try:
                with socket.socket(family, kind) as asked:
                    if family == socket.AF_INET6:
                        asked.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
                    if kind == socket.SOCK_STREAM:  # what a closed page left there ends
                        asked.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    asked.bind((address, port))
            except OSError as error:
                if error.errno == errno.EADDRINUSE:
                    return False  # any other error: a server without IPv6
    return True


def docker(*words, check=True):
    return subprocess.run(
        ["docker", "container", *words], stdout=subprocess.PIPE, text=True, check=check
    ).stdout.split()


def asked_for():
    """The ports that Docker's containers ask for. One that is stopped holds none, and needs its own to start again."""
    containers = docker("ls", "--all", "--quiet")
    if not containers:
        return set()
    told = "{{json .HostConfig.PortBindings}}"
    # without a check: a container may go between both questions
    listed = docker("inspect", "--format", told, *containers, check=False)
    return {
        int(binding["HostPort"])
        for bindings in map(json.loads, listed)
        for places in (bindings or {}).values()
        for binding in places or ()
        if binding["HostPort"].isdigit()
    }


def choose():
    """Stores each port: the one already stored or the usual one, or the next free one when another program has it.
    Nothing of the suite may be running."""
    held, asked = stored(), asked_for()
    chosen = {}
    for name, usual in USUAL.items():
        wanted = held.get(name, usual)
        others = {*USUAL.values(), *held.values(), *chosen.values()} - {wanted}
        chosen[name] = next(
            port
            for port in itertools.count(wanted)
            if port not in others | asked and free(port)
        )
    FILE.parent.mkdir(parents=True, exist_ok=True)
    new = FILE.with_suffix(".new")
    new.write_text("".join(f"{name}={port}\n" for name, port in chosen.items()))
    os.replace(new, FILE)


if __name__ == "__main__":
    choose()
