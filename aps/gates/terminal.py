# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A terminal for the tests of what the operator runs, which asks at /dev/tty."""

import contextlib
import os
import subprocess


def run_at_terminal(typed, command, **options):
    """`subprocess.run` of a command in a session of its own, at a terminal where somebody `typed` this, or without one
    (None). It returns the run and what the terminal showed."""
    if typed is None:
        return subprocess.run(
            command, check=False, start_new_session=True, **options
        ), ""
    person, held = os.openpty()
    name = os.ttyname(held)
    os.write(person, typed.encode())
    try:
        run = subprocess.run(
            command,
            check=False,
            start_new_session=True,
            timeout=60,  # a question nobody answers
            # a session's first terminal becomes its own
            preexec_fn=lambda: os.close(os.open(name, os.O_RDWR)),
            **options,
        )
        os.close(held)
        shown = b""
        with contextlib.suppress(OSError):  # the end of a terminal nobody holds
            while part := os.read(person, 4096):
                shown += part
    finally:
        os.close(person)
    return run, shown.decode()
