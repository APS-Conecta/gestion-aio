# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who else has 443 and 80 of the server (others.py), as the night and the end of the install ask it on the server
itself, with `docker` and `ss` faked first on PATH. What the program answers is stood in: 443 and 80 are this machine's."""

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import others

DOCKER = """#!/bin/sh
case "$*" in *"publish=$CONTAINER/tcp"*) echo web-1 ;; esac
"""
SS = """#!/bin/sh
case "$*" in *":$PROGRAM") echo "LISTEN 0 511 0.0.0.0:$PROGRAM 0.0.0.0:* users:((\\"$NAMED\\",pid=812,fd=6))" ;; esac
"""


class Holders(unittest.TestCase):
    def told(self, held, **server):
        """The lines it prints on a server where another program answers on the ports `held`."""
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name, text in (("docker", DOCKER), ("ss", SS)):
            (folder / name).write_text(text)
            (folder / name).chmod(0o755)
        env = {"PATH": f"{folder}:{os.environ['PATH']}", "CONTAINER": "", "PROGRAM": ""}
        asked = []

        def answers(address, connect):
            asked.append(connect)
            return dict.fromkeys(held, (None, None))

        with (
            mock.patch.dict("os.environ", env | server),
            mock.patch.object(others, "answers", answers),
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            others.main()
        self.assertEqual(asked, [others.past_the_entrance])
        return out.getvalue().splitlines()

    def test_each_port_that_another_program_has_is_told_with_the_name_the_installer_gives(
        self,
    ):
        for held, server, lines in (
            ((), {"PROGRAM": "443", "NAMED": "nginx"}, []),
            ((443,), {"PROGRAM": "443", "NAMED": "nginx"}, ["443 Nginx"]),
            ((443, 80), {"CONTAINER": "80", "PROGRAM": "443", "NAMED": "nginx"}, ["443 Nginx", "80 web-1"]),
            ((443,), {}, ["443 "]),
            ((443,), {"PROGRAM": "443", "NAMED": "docker-proxy"}, ["443 "]),
        ):  # fmt: skip
            with self.subTest(held=held, server=server):
                self.assertEqual(self.told(held, **server), lines)
