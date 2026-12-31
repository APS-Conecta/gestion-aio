# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""31-place-search's wait for the place search's first data, on a stand-in clock and container."""

import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import place_search

FAILED = "places: its data was not renewed: <HTTPError 404: 'Not Found'>"
READY = "places: it answers with the data of 2026-12-27T00:00:57Z"


class TheFirstData(unittest.TestCase):
    def wait(self, *starts):
        """How often the wait restarted the container and the seconds it took; each of `starts` is what the container
        logs after that start and after how many seconds."""
        now, began, restarts = [0], [0], [0]

        def restart():
            restarts[0] += 1
            began[0] = now[0]

        def log():
            after, line = starts[restarts[0]]
            return f"{line}\n" if now[0] - began[0] >= after else ""

        clock = mock.Mock(
            monotonic=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s)
        )
        with (
            mock.patch.object(place_search, "time", clock),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            place_search.wait(lambda: READY in log(), log, restart)
        return restarts[0], now[0]

    def test_data_that_comes_ends_the_wait_with_no_restart(self):
        self.assertEqual((0, 0), self.wait((0, READY)))
        self.assertEqual((0, 60), self.wait((60, READY)))
        self.assertEqual(
            (0, place_search.WITHIN), self.wait((place_search.WITHIN, READY))
        )

    def test_a_download_that_fails_is_tried_by_a_restart_three_times_at_most(self):
        for failed in (1, 3):
            restarts, _ = self.wait(*[(0, FAILED)] * failed, (0, READY))
            self.assertEqual(failed, restarts)
        with self.assertRaisesRegex(SystemExit, "404"):
            self.wait(*[(0, FAILED)] * 4)

    def test_data_that_does_not_come_in_time_fails(self):
        with self.assertRaisesRegex(SystemExit, "minutes"):
            self.wait((place_search.WITHIN + 5, READY))


if __name__ == "__main__":
    unittest.main()
