# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The address container's publishing, against a name service that records what it is asked: the claim AIO passes it
goes out as the credential headers, a missing claim sends nothing, and what goes wrong is logged without the
credential."""

import contextlib
import io
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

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
        self.claim = {
            "ACMEDNS_USERNAME": "999009",
            "ACMEDNS_PASSWORD": CREDENTIAL,
            "ACMEDNS_SERVER_URL": f"http://127.0.0.1:{server.server_port}",
        }

    def logged(self):
        """What one publish logs."""
        with contextlib.redirect_stderr(io.StringIO()) as logged:
            address.once(self.claim, "192.168.1.20")
        return logged.getvalue()

    def test_the_claim_publishes_the_address_with_its_credential_and_logs_it(self):
        self.assertEqual(self.logged(), "address published\n")
        self.assertEqual(
            NameService.seen,
            [("/address", "999009", CREDENTIAL, {"address": "192.168.1.20"})],
        )

    def test_without_a_claim_nothing_is_sent_nor_logged(self):
        # AIO passes a secret nobody set as random text
        for claim in ({}, dict.fromkeys(self.claim, "9f0c" * 12)):
            with self.subTest(claim):
                self.claim = claim
                self.assertEqual((self.logged(), NameService.seen), ("", []))

    def test_a_refusal_is_logged_without_the_credential_and_the_next_publish_still_goes_out(
        self,
    ):
        for status in (401, 503):
            NameService.status = status
            logged = self.logged()
            self.assertIn(str(status), logged)
            self.assertNotIn(CREDENTIAL, logged)
        NameService.status = 200
        self.assertEqual(self.logged(), "address published\n")
        self.assertEqual(len(NameService.seen), 3)

    def test_a_credential_no_header_can_carry_is_neither_logged_nor_the_end(self):
        """http.client names the refused header's value in its error."""
        self.claim["ACMEDNS_PASSWORD"] = f"{CREDENTIAL}\n"
        logged = self.logged()
        self.assertIn("ValueError", logged)
        self.assertNotIn(CREDENTIAL, logged)


if __name__ == "__main__":
    unittest.main()
