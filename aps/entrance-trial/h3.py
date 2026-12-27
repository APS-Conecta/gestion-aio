#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""One question over HTTP/3. Usage: h3.py <server> <name>"""

import asyncio
import ssl
import sys

from aioquic.asyncio.client import connect
from aioquic.asyncio.protocol import QuicConnectionProtocol
from aioquic.h3.connection import H3_ALPN, H3Connection
from aioquic.h3.events import DataReceived
from aioquic.quic.configuration import QuicConfiguration

server, name = sys.argv[1:]


class Client(QuicConnectionProtocol):
    def __init__(self, *args, **options):
        super().__init__(*args, **options)
        self.http, self.body, self.done = H3Connection(self._quic), b"", asyncio.Event()

    def quic_event_received(self, event):
        for h in self.http.handle_event(event):
            if isinstance(h, DataReceived):
                self.body += h.data
                if h.stream_ended:
                    self.done.set()

    async def get(self):
        stream = self._quic.get_next_available_stream_id()
        self.http.send_headers(stream, [(b":method", b"GET"), (b":scheme", b"https"), (b":authority", name.encode()), (b":path", b"/")], end_stream=True)
        self.transmit()
        await asyncio.wait_for(self.done.wait(), 10)
        return self.body


async def main():
    configuration = QuicConfiguration(is_client=True, alpn_protocols=H3_ALPN, verify_mode=ssl.CERT_NONE, server_name=name)
    async with connect(server, 443, configuration=configuration, create_protocol=Client) as client:
        print("HTTP/3:", (await client.get()).decode())


asyncio.run(main())
