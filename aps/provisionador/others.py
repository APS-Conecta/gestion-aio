# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The other program of the server that has 443 or 80, which the Entrance shares with it (ADR 0010): what it answers has to
be the same beside the Entrance. The installer's trial compares it (bootstrap/entrance_trial.py), and so does «Instalar»
(steps/start.py)."""

import contextlib
import socket
import ssl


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
