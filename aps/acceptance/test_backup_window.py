# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The acceptance job's start decision against the nightly backup window, 06:00 to 06:30 UTC (#207)."""

import unittest
from datetime import datetime, timedelta, timezone

import backup_window


def at(hour, minute):
    return datetime(2026, 12, 24, hour, minute, tzinfo=timezone.utc)


class BackupWindow(unittest.TestCase):
    def test_one_of_several_machines_starts_later_than_every_check_on_one_machine(self):
        """Each is the shorter run (#591, #698)."""
        part = backup_window.PART_MINUTES
        self.assertEqual(backup_window.minutes_to_wait(at(4, 44), part), 0)
        self.assertEqual(  # 04:45 + 75 min reaches 06:00
            backup_window.minutes_to_wait(at(4, 45), part), 105
        )
        self.assertEqual(backup_window.minutes_to_wait(at(6, 0), part), 30)
        self.assertEqual(backup_window.minutes_to_wait(at(4, 44)), 106)

    def test_a_start_before_the_window_that_ends_before_it_starts_at_once(self):
        self.assertEqual(
            backup_window.minutes_to_wait(at(3, 54)), 0
        )  # 03:54 + 125 min ends 05:59

    def test_a_start_before_the_window_whose_span_crosses_06_00_waits_for_its_end(self):
        self.assertEqual(
            backup_window.minutes_to_wait(at(3, 55)), 155
        )  # 03:55 + 125 min reaches 06:00
        self.assertEqual(backup_window.minutes_to_wait(at(5, 59)), 31)

    def test_a_start_inside_the_window_waits_for_its_end(self):
        self.assertEqual(backup_window.minutes_to_wait(at(6, 0)), 30)
        self.assertEqual(backup_window.minutes_to_wait(at(6, 29)), 1)

    def test_a_start_after_the_window_starts_at_once(self):
        self.assertEqual(backup_window.minutes_to_wait(at(6, 30)), 0)
        self.assertEqual(backup_window.minutes_to_wait(at(23, 59)), 0)
        self.assertEqual(backup_window.minutes_to_wait(at(0, 0)), 0)

    def test_the_clock_is_read_in_utc(self):
        chile = timezone(timedelta(hours=-3))
        self.assertEqual(backup_window.minutes_to_wait(at(5, 15).astimezone(chile)), 75)
        self.assertEqual(
            backup_window.minutes_to_wait(at(8, 15).astimezone(chile)), 0
        )  # 11:15 UTC


if __name__ == "__main__":
    unittest.main()
