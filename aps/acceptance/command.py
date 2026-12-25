# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«sudo aps-conecta» as a person runs it on the machine: the checks type its answers and read what it says."""

import os
import re
import socket
import subprocess
import sys
from urllib.parse import urlsplit

COMMAND = "sudo aps-conecta"
MASTER = "nextcloud-aio-mastercontainer"
PAGE = (
    "aps-conecta-page"  # the container «sudo aps-conecta abrir» opens AIO's page from
)


def run(command, answer=""):
    """The exit code and the output of one command line on the machine."""
    r = subprocess.run(
        [os.environ["MACHINE"], command],
        input=answer,
        capture_output=True,
        text=True,
        check=False,
    )
    return r.returncode, r.stdout + r.stderr


def expect(code, out, wanted, *said):
    print(out)
    if code != wanted or any(s not in out for s in said):
        sys.exit(f"exit {code}, not {wanted}, or missing from the output: {said}")


def open_page():
    """The links «sudo aps-conecta abrir» prints, by their host; their secret is masked in the log before anything is
    printed."""
    code, out = run(f"{COMMAND} abrir")
    links = [urlsplit(link) for link in re.findall(r"https://\S+", out)]
    for link in links:
        print(f"::add-mask::{link.path[1:]}")
    expect(code, out, 0, "La página de AIO está abierta por 30 minutos.")
    return {link.hostname: link for link in links}


def answers_at(port):
    """Whether anything on the machine takes a connection from the runner at `port`."""
    try:
        socket.create_connection((os.environ["ADDRESS"], port), timeout=10).close()
    except OSError:
        return False
    return True
