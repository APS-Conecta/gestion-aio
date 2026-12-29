# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the Entrance's small machine (aps/acceptance/entrance/points.py) counts as time that the Entrance adds, and what
it says of a point that failed, with no machine."""

import contextlib
import io
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent / "entrance"))
with mock.patch.dict(
    os.environ, {"ENTRANCE": "entrance-image", "CADDY": "caddy", "NGINX": "nginx"}
):
    import points


def every(second, but=()):
    """A right answer each tenth of a second for ten seconds, but for those within the pauses `but`."""
    times = [n / 10 for n in range(int(second * 10) + 1)]
    return [t for t in times if not any(a < t < b for a, b in but)]


class Added(unittest.TestCase):
    def added(self, held, free):
        return round(points.added(every(10, held), every(10, free), 0, 10), 1)

    def test_a_pause_of_443_alone_is_the_entrances(self):
        self.assertEqual(self.added([(2, 5.5)], []), 3.5)

    def test_a_pause_of_both_ports_is_the_machines(self):
        self.assertLess(self.added([(2, 8)], [(2, 8)]), 0.2)

    def test_of_a_longer_pause_only_what_the_machine_does_not_explain_counts(self):
        self.assertEqual(self.added([(1, 7)], [(2, 4)]), 4)

    def test_the_machines_pauses_count_together_with_an_answer_of_the_second_port_between_them(
        self,
    ):
        self.assertLess(self.added([(1, 8)], [(1, 4.4), (4.5, 8)]), 0.2)

    def test_a_machines_pause_at_another_moment_explains_nothing(self):
        self.assertEqual(self.added([(1, 4.5)], [(6, 9.5)]), 3.5)

    def test_the_second_ports_short_waits_are_no_pauses_of_the_machine(self):
        short = [(n, n + 0.9) for n in range(10)]
        self.assertEqual(self.added([(2, 6)], short), 4)
        self.assertLess(self.added([(2, 6)], [(n, n + 1) for n in range(10)]), 0.2)

    def test_no_answer_at_all_is_one_pause(self):
        self.assertEqual(points.added([], every(10), 0, 10), 10)


class Points(unittest.TestCase):
    def tried(self, *tried):
        """The exit and the log of a machine with those points, whose every command says what it was asked."""
        said = io.StringIO()
        with (
            mock.patch.multiple(
                points, POINTS=tried, many_at_once=mock.DEFAULT, fresh=mock.DEFAULT
            ),
            mock.patch.object(
                points.command, "run", lambda _, script: (0, f"the machine: {script}")
            ),
            contextlib.redirect_stdout(said),
        ):
            try:
                points.main()
                code = 0
            except SystemExit as ended:
                code = ended.code
        return code, said.getvalue()

    def test_a_point_that_fails_is_named_with_the_rules_the_filters_and_the_entrances_lines(
        self,
    ):
        def fails():
            """A first point."""
            points.fail("a visitor got", "nothing")

        def breaks():
            """A second point."""
            raise OSError("no route")

        def passes():
            """A third point."""

        code, said = self.tried(fails, breaks, passes)
        self.assertEqual(code, "failed: fails, breaks")
        self.assertIn("a visitor got: nothing", said)
        self.assertIn("no route", said)
        self.assertRegex(said, "passed: passes")
        for asked in ("nft list ruleset", "tc -s filter show", "docker logs"):
            self.assertEqual(said.count(asked), 2, asked)

    def test_a_machine_whose_points_all_pass_ends_well(self):
        def passes():
            """A point."""

        self.assertEqual(self.tried(passes)[0], 0)


if __name__ == "__main__":
    unittest.main()
