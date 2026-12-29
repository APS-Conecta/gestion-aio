# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What neighbour.py counts as a question that the web server left unanswered, and for how long nobody got an answer."""

import contextlib
import io
import json
import signal
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import neighbour

RIGHT = "otro 192.168.77.1"


class Asked(unittest.TestCase):
    def test_a_visitor_without_a_name_gives_the_address_as_browsers_do(self):
        """Nginx refuses an IPv6 address without its brackets since a version newer than Debian 12's."""
        for server, host in (
            ("192.0.2.1", "192.0.2.1"),
            ("2001:db8::1", "[2001:db8::1]"),
        ):
            connection = mock.MagicMock()
            connection.__enter__.return_value.recv.side_effect = [b""]
            with mock.patch.object(neighbour, "connected", return_value=connection):
                neighbour.asked(None, server=server)
            [question] = connection.__enter__.return_value.sendall.call_args.args
            self.assertIn(f"\r\nHost: {host}\r\n".encode(), question)


class During(unittest.TestCase):
    """What of a visitor's questions and download counts as cut, over answers and connections made here."""

    def download(self, *parts):
        connection = mock.MagicMock()
        connection.__enter__.return_value.recv.side_effect = [*parts, b""]
        with (
            mock.patch.multiple(
                neighbour, LONG=100, connected=lambda *_, **__: connection
            ),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            return neighbour.Download().whole()

    def test_a_download_is_whole_when_all_of_it_arrives(self):
        self.assertTrue(self.download(b"h" * 20, b"x" * 60, b"x" * 40))

    def test_one_that_ends_early_or_is_cut_is_not(self):
        self.assertFalse(self.download(b"x" * 99))
        self.assertFalse(self.download(b"x" * 110, ConnectionResetError()))

    def missed(self, beside):
        answers = {
            443: [(10, 11, RIGHT), (20, 26, "nothing")],
            80: [(10, 11, RIGHT)],
            444: beside,
        }
        visitors = {
            port: SimpleNamespace(answers=told, right=RIGHT.__eq__)
            for port, told in answers.items()
        }
        return [(port, got) for _, port, got in neighbour.missed(visitors)]

    def test_a_question_without_an_answer_counts_unless_the_machine_answered_nobody(
        self,
    ):
        self.assertEqual(self.missed([(20, 21, RIGHT)]), [(443, "nothing")])
        self.assertEqual(self.missed([(5, 11, "nothing")]), [(443, "nothing")])
        self.assertEqual(self.missed([(25, 31, "nothing")]), [])


class AskUntilTold(unittest.TestCase):
    def lost(self, second, beside=RIGHT):
        """What it leaves in the file, and its exit, when the first question on 443 gets nothing for 6 seconds, 444
        answers, and the second question on 443 gets `second`, with `beside` on 444 then; it is told to stop once port
        80 answered."""
        now = [1_000_000.0]
        given = [(443, 6.03, "nothing (TimeoutError)"), (444, 0.01, RIGHT)]
        given += [(443, 0.01, second)]
        given += [(444, 0.01, beside)] if second != RIGHT else []
        given += [(80, 0.01, RIGHT)]

        def passes(seconds):
            now[0] += seconds

        def asked(_name, port=443):
            wanted, seconds, answer = given.pop(0)
            self.assertEqual(port, wanted)
            passes(seconds)
            if not given:
                signal.raise_signal(signal.SIGTERM)
            return answer

        clock = SimpleNamespace(
            time=lambda: now[0],
            sleep=passes,
            strftime=time.strftime,
            gmtime=time.gmtime,
        )
        self.addCleanup(signal.signal, signal.SIGTERM, signal.getsignal(signal.SIGTERM))
        file = Path(self.enterContext(tempfile.TemporaryDirectory()), "web-server.json")
        exit_code = 0
        with (
            mock.patch.multiple(neighbour, asked=asked, time=clock),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            try:
                neighbour.ask_until_told(file)
            except SystemExit as ended:
                exit_code = ended.code
        self.assertGreater(now[0], 1_000_009)
        return json.loads(file.read_text(encoding="utf-8")), exit_code

    def test_a_question_answered_the_second_time_is_not_lost_however_long_the_first_hung(
        self,
    ):
        self.assertEqual(self.lost(RIGHT), ([], 0))

    def test_a_question_without_the_right_answer_twice_is_lost_and_fails_the_run(self):
        lost, exit_code = self.lost("nothing (ConnectionResetError)")
        self.assertEqual(
            [(port, got) for _, port, got in lost],
            [(443, "nothing (TimeoutError), then nothing (ConnectionResetError)")],
        )
        self.assertTrue(exit_code)

    def test_a_machine_that_went_off_between_both_questions_lost_none(self):
        off = "nothing (TimeoutError)"
        self.assertEqual(self.lost(off, beside=off), ([], 0))


class Longest(unittest.TestCase):
    def test_the_machines_own_pause_counts_only_while_it_lasts(self):
        def asking(*missing):
            """Who asked each second for 20 and got the right answer but at the seconds in `missing`."""
            one = neighbour.Unpaused.__new__(neighbour.Unpaused)
            one.right = RIGHT.__eq__
            one.answers = [
                (t, t, "nothing (TimeoutError)" if t in missing else RIGHT)
                for t in range(1, 20)
            ]
            return one

        entrance, now = asking(5, 6, 7, 8), SimpleNamespace(time=lambda: 20)
        with mock.patch.object(neighbour, "time", now):
            self.assertEqual(entrance.longest(0), 5)
            self.assertEqual(entrance.longest(0, asking(12, 13, 14)), 4)
            self.assertEqual(entrance.longest(0, asking(5, 6, 7)), 1)

    def test_a_visitor_who_waited_has_the_answer_when_it_came_not_when_they_asked(self):
        """As the visitors of a frozen Entrance, who are all answered in the end."""
        now = [1000.0]

        def hangs():
            now[0] += 4
            return RIGHT

        with mock.patch.object(neighbour, "time", SimpleNamespace(time=lambda: now[0])):
            program = neighbour.Unpaused(hangs, RIGHT.__eq__, every=3600).stop()
            self.assertEqual(program.longest(999.0), 5)
