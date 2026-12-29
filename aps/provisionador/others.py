# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The other program of the server that has 443 or 80, which the Entrance shares with it (ADR 0010): what it answers has to
be the same beside the Entrance. The installer's trial compares it (bootstrap/entrance_trial.py), and so does «Instalar»
(steps/start.py).

Run on the server itself, it prints a line for each of the two ports that another program has: the port and the name of
who has it, none when the server does not tell. The end of «Instalar» and each night keep them
(Containers/mastercontainer/release-before.sh, note_others)."""

import contextlib
import socket
import ssl
import subprocess
import sys
from pathlib import Path

PROVISIONADOR = Path(__file__).resolve().parent
INSTALLER = PROVISIONADOR.parent / "bootstrap/install.sh"


def answers(address, connect=None):
    """What another program answers on 443 and 80 at that address of the server, by port: its certificate and the first
    line of its page, as far as it gives them. No port that nothing has. `connect` opens each connection, in place of
    the server itself, with the address and the port, and the seconds that it may take."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    question = f"GET / HTTP/1.1\r\nHost: {address}\r\nConnection: close\r\n\r\n"
    found = {}
    for port in (443, 80):
        certificate = line = None
        try:
            raw = (connect or socket.create_connection)((address, port), timeout=3)
        except OSError:
            continue
        with contextlib.suppress(OSError), raw:
            asked = context.wrap_socket(raw) if port == 443 else raw
            with asked:
                if port == 443:
                    certificate = asked.getpeercert(binary_form=True)
                asked.sendall(question.encode())
                line = asked.makefile("rb").readline(200)
        found[port] = (certificate, line)
    return found


def past_the_entrance(place, timeout):
    """A connection of the server's own that the Entrance leaves alone, by its mark (images/entrance/entrance.nft)."""
    s = socket.socket()
    try:
        s.settimeout(timeout)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_MARK, 0x4152)
        s.connect(place)
    except OSError:
        s.close()
        raise
    return s


def holder(port):
    """Who has that port, as the installer names it: by its own function."""
    script = 'eval "$(sed -n "/^holder() {/,/^}/p" "$1")" && holder "$2"'
    return subprocess.run(
        ["bash", "-c", script, "bash", INSTALLER, str(port)],
        stdout=subprocess.PIPE,
        text=True,
        timeout=60,
        check=True,
    ).stdout.strip()


def main():
    sys.path[:0] = [str(PROVISIONADOR)]
    from page import lan_ip

    for port in answers(lan_ip(), past_the_entrance):
        print(port, holder(port))


if __name__ == "__main__":
    main()
