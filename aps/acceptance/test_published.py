# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The restore check's wait for the address container's publish, on a stand-in clock and that container's log."""

import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent / "restore"))
import published

HELD, AWAY = "address published", "address not published: HTTP Error 503"


class ThePublish(unittest.TestCase):
    def wait(self, *tries):
        """What the wait printed and the seconds it took, for a log with each of `tries`, a (second, line)."""
        now = [0]
        clock = mock.Mock(
            monotonic=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s)
        )
        said = io.StringIO()
        with (
            mock.patch.object(published, "time", clock),
            contextlib.redirect_stdout(said),
        ):
            published.wait(
                lambda: "".join(f"{line}\n" for at, line in tries if at <= now[0])
            )
        return said.getvalue(), now[0]

    def test_a_publish_that_held_ends_the_wait_at_once(self):
        self.assertEqual(("", 0), self.wait((0, HELD)))

    def test_a_failed_try_that_a_later_one_mends_is_printed_and_passes(self):
        # address.py's next try comes 10 minutes after the last; a stalled one ends within its own time limit.
        for tries, took in (
            (((0, AWAY), (600, HELD)), 600),
            (((0, HELD), (0, AWAY), (600, HELD)), 600),
            (((0, AWAY), (published.WITHIN, HELD)), published.WITHIN),
        ):
            with self.subTest(tries):
                self.assertEqual((f"{AWAY}\n", took), self.wait(*tries))

    def test_an_address_not_published_in_time_fails_with_the_log(self):
        late = published.WITHIN + 5
        for tries, words in (
            ((), "published no address"),
            (((0, AWAY), (600, AWAY)), AWAY),
            (((0, HELD), (0, AWAY)), AWAY),
            (((0, AWAY), (late, HELD)), AWAY),
        ):
            with self.subTest(tries), self.assertRaisesRegex(SystemExit, words):
                self.wait(*tries)


if __name__ == "__main__":
    unittest.main()
