# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The real suite port's answers to the name service's refusals and outages, with urlopen patched."""

import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import suite


def refusal(code):
    return urllib.error.HTTPError(
        "https://names.test/claim", code, "refused", {}, io.BytesIO(b'{"error": "no"}')
    )


class NameServiceAnswers(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        services = Path(tmp.name) / "services.json"
        services.write_text(
            json.dumps(
                {
                    "url": "https://names.test",
                    "suffix": "gestion.apsconecta.cl",
                    "acme_ca": "https://acme.test/directory",
                }
            ),
            encoding="utf-8",
        )
        self.suite = suite.Suite(services, Path(tmp.name) / "name-service.json")

    def call(self, path, outcome):
        with (
            mock.patch("suite.urllib.request.urlopen", side_effect=outcome),
            mock.patch("sys.stderr", io.StringIO()),
        ):
            return self.suite.call(path, {})

    def message(self, path, outcome):
        with self.assertRaises(suite.Unreachable) as raised:
            self.call(path, outcome)
        return str(raised.exception)

    def test_a_name_in_use_is_taken(self):
        with self.assertRaises(suite.Taken):
            self.call("/claim", refusal(409))

    def test_the_claim_limits_ask_to_retry_later_on_a_claim_only(self):
        self.assertEqual(self.message("/claim", refusal(429)), suite.LIMITED)
        self.assertEqual(
            self.message("/address", refusal(429)), suite.REFUSED.format(code=429)
        )

    def test_the_release_sends_the_stored_credential_for_its_own_name_and_drops_the_credential(
        self,
    ):
        self.suite.credential.write_text(
            json.dumps(
                {
                    "name": "cesfam-prueba.gestion.apsconecta.cl",
                    "username": "999009",
                    "password": "the-credentials-password",
                    "subdomain": "cesfam-prueba",
                    "server_url": "https://names.test",
                }
            ),
            encoding="utf-8",
        )
        seen = {}

        class Answer:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self):
                return b'{"name": "cesfam-prueba.gestion.apsconecta.cl"}'

        def urlopen(request, **_):
            seen["path"] = request.full_url
            seen["body"] = json.loads(request.data)
            seen["headers"] = {k.lower(): v for k, v in request.header_items()}
            return Answer()

        with mock.patch("suite.urllib.request.urlopen", side_effect=urlopen):
            self.assertEqual(self.suite.free(), "cesfam-prueba.gestion.apsconecta.cl")
        self.assertEqual(seen["path"], "https://names.test/release")
        self.assertEqual(seen["body"], {"code": "999009"})
        self.assertEqual(seen["headers"]["x-api-user"], "999009")
        self.assertEqual(seen["headers"]["x-api-key"], "the-credentials-password")
        self.assertFalse(self.suite.credential.exists())

    def test_a_release_without_a_stored_claim_answers_none_without_asking(self):
        with mock.patch(
            "suite.urllib.request.urlopen", side_effect=AssertionError("no request")
        ):
            self.assertIsNone(self.suite.free())

    def test_any_other_refusal_names_its_status_and_asks_to_contact_aps_conecta(self):
        for code in (400, 401, 403, 404):
            self.assertEqual(
                self.message("/claim", refusal(code)), suite.REFUSED.format(code=code)
            )
        self.assertIn("HTTP 401", suite.REFUSED.format(code=401))
        self.assertIn("Contacte a APS Conecta", suite.REFUSED.format(code=401))

    def test_a_server_error_or_a_network_failure_is_an_outage(self):
        for outcome in (
            refusal(500),
            refusal(502),
            urllib.error.URLError("no route"),
            TimeoutError("timed out"),
        ):
            self.assertEqual(
                self.message("/claim", outcome), suite.UNREACHABLE, outcome
            )


if __name__ == "__main__":
    unittest.main()
