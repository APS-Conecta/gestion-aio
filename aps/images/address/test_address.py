# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The address container's publishing, against a name service that records what it is asked: the claim in its
volume goes out as the credential headers, a missing claim sends nothing, and a refusal is logged without the
credential."""

import contextlib
import io
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import address

CREDENTIAL = "the-claims-credential"


class NameService(BaseHTTPRequestHandler):
    seen = []  # noqa: RUF012 (one server per test class run)
    status = 200

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.seen.append(
            (self.path, self.headers["X-Api-User"], self.headers["X-Api-Key"], body)
        )
        self.send_response(self.status)
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *_):
        pass


class Publishing(unittest.TestCase):
    def setUp(self):
        NameService.seen, NameService.status = [], 200
        server = HTTPServer(("127.0.0.1", 0), NameService)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.claim = Path(tmp.name) / "claim.json"
        self.url = f"http://127.0.0.1:{server.server_port}"

    def hold(self):
        self.claim.write_text(
            '{"username": "999009", "password": "%s", "url": "%s"}'
            % (CREDENTIAL, self.url),
            encoding="utf-8",
        )

    def test_the_held_claim_publishes_the_address_with_its_credential(self):
        self.hold()
        address.once(self.claim, "192.168.1.20")
        self.assertEqual(
            NameService.seen,
            [("/address", "999009", CREDENTIAL, {"address": "192.168.1.20"})],
        )

    def test_without_a_claim_nothing_is_sent(self):
        address.once(self.claim, "192.168.1.20")
        self.assertEqual(NameService.seen, [])

    def test_a_refusal_is_logged_without_the_credential_and_the_next_publish_still_goes_out(
        self,
    ):
        self.hold()
        NameService.status = 503
        logged = io.StringIO()
        with contextlib.redirect_stderr(logged):
            address.once(self.claim, "192.168.1.20")
        self.assertIn("503", logged.getvalue())
        self.assertNotIn(CREDENTIAL, logged.getvalue())
        NameService.status = 200
        address.once(self.claim, "192.168.1.21")
        self.assertEqual(len(NameService.seen), 2)


if __name__ == "__main__":
    unittest.main()
