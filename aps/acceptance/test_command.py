# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a check prints of the links «sudo aps-conecta abrir» gives it: never their secret, whatever fails."""

import contextlib
import io
import os
import tempfile
import traceback
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit, urlunsplit

import command

KEY = "k3Y" * 21 + "z"
LINKS = {
    host: f"https://{host}:8443/{KEY}"
    for host in ("cesfam.example", "192.0.2.7", "localhost")
}


class Links(unittest.TestCase):
    def test_the_log_shows_the_links_without_their_secret_and_the_check_gets_them_whole(
        self,
    ):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        machine = folder / "machine"
        said = "La página de AIO está abierta por 30 minutos."
        self.enterContext(mock.patch.dict(os.environ, MACHINE=str(machine)))
        for code in (0, 1):
            text = "\n\n    ".join([said, *LINKS.values()])
            machine.write_text(f"#!/bin/sh\ncat <<'END'\n{text}\nEND\nexit {code}\n")
            machine.chmod(0o755)
            log = io.StringIO()
            with contextlib.redirect_stdout(log):
                if code:
                    with self.assertRaises(SystemExit) as failed:
                        command.open_page()
                    print(failed.exception)
                else:
                    links = command.open_page()
            self.assertIn(said, log.getvalue())
            for host in LINKS:
                self.assertIn(f"https://{host}:8443/<secret>\n", log.getvalue())
            self.assertNotIn(KEY, log.getvalue())
            self.assertNotIn("::add-mask::", log.getvalue())
        self.assertEqual({h: urlunsplit(link) for h, link in links.items()}, LINKS)

    def test_a_link_that_does_not_open_is_told_without_its_secret(self):
        link = LINKS["localhost"]
        page = mock.Mock()
        # as Playwright words it
        page.goto.side_effect = RuntimeError(
            f"Page.goto: net::ERR_CONNECTION_REFUSED at {link}\nCall log:\n"
            f'  - navigating to "{link}", waiting until "load"\n'
        )
        with self.assertRaises(SystemExit) as failed:
            command.visit(page, urlsplit(link))
        page.goto.assert_called_once_with(link)
        self.assertIn("net::ERR_CONNECTION_REFUSED", str(failed.exception))
        self.assertNotIn(KEY, "".join(traceback.format_exception(failed.exception)))


if __name__ == "__main__":
    unittest.main()
