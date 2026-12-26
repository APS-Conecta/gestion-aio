# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«sudo aps-conecta» as a person runs it on the machine: the checks type its answers and read what it says."""

import os
import re
import socket
import subprocess
import sys
from urllib.parse import urlsplit, urlunsplit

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


def redacted(text):
    """`text` with a placeholder in place of what each link in it holds after its host: the secret of «abrir»."""
    return re.sub(r"(https://[^/\s]+/)\S+", r"\1<secret>", text)


def open_page():
    """The links «sudo aps-conecta abrir» prints, by their host, whole; what it said is printed without their secret."""
    code, out = run(f"{COMMAND} abrir")
    links = [urlsplit(link) for link in re.findall(r"https://\S+", out)]
    said = "La página de AIO está abierta por 30 minutos."
    expect(code, redacted(out), 0, said)
    return {link.hostname: link for link in links}


def visit(page, link):
    """Opens one of those links in a browser's page. The browser's error names the address, so a failure is told
    without the secret."""
    try:
        page.goto(urlunsplit(link))
    except Exception as error:  # noqa: BLE001 its message carries the link
        raise SystemExit(f"the link did not open: {redacted(str(error))}") from None


def enter(page, link, passphrase):
    """Opens one of those links and signs in to AIO's page with the passphrase."""
    visit(page, link)
    page.fill("#master-password", passphrase)
    page.click("input[type=submit]")
    page.wait_for_url("**/containers", timeout=60_000)
    page.wait_for_selector("h1")


def answers_at(port):
    """Whether anything on the machine takes a connection from the runner at `port`."""
    try:
        socket.create_connection((os.environ["ADDRESS"], port), timeout=10).close()
    except OSError:
        return False
    return True
