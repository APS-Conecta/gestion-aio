# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the suite's front tells the staff during the uninstall, through the page's HTTP API (seam 4), over
test_removal.py's fake server, whose front has the page of a closed suite."""

import os
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "provisionador")]
import front
import suite
import test_last_backup
from test_removal import CANCEL

FRONT = "nextcloud-aio-caddy"
CLOSED = '{"state":"closed"}\n'
# The uninstall's process, once the front has the state.
HOLDER = """import types, front
print(front.tell(types.SimpleNamespace()), flush=True)
input()"""


class Front(test_last_backup.Backed):
    def setUp(self):
        super().setUp()
        self.state = self.dir / "shm/aps-closed.json"
        self.state.parent.mkdir()
        (self.dir / "maintenance").mkdir()
        self.page = self.dir / "maintenance/aps-closed.json"
        self.page.symlink_to(self.state)
        self.seen = {}  # what the front has just before each kind of call

    def told(self):
        """What the front has for its page; None when it is stopped."""
        if self.docker()["containers"].get(FRONT, ["", ""])[1] != "running":
            return None
        return self.state.read_text(encoding="utf-8") if self.state.exists() else ""

    def watched(self):
        def docker(real, verb, *_):
            self.seen.setdefault(verb, []).append(self.told())
            return real()

        return self.docker_through(docker)

    def stopped(self):
        """The containers that the uninstall stopped with the suite."""
        return next(c for c in self.calls() if c.startswith("docker stop")).split()

    def assert_open_again(self):
        self.assertEqual(self.told(), "")
        self.assertEqual(self.docker()["containers"], self.held["containers"])

    def test_the_staff_read_it_from_before_the_suite_stops_until_the_address_is_free(
        self,
    ):
        self.names = lambda: self.seen.update(release=[self.told()])
        with self.watched():
            self.start_with()
            self.ended()
        self.assertEqual(self.seen["stop"][0], CLOSED)
        self.assertNotIn(FRONT, self.stopped())
        self.assertNotIn(suite.ENTRANCE, self.stopped())
        self.assertIn("nextcloud-aio-nextcloud", self.stopped())
        self.assertEqual(self.seen["run"], [CLOSED])
        self.assertEqual(self.seen["wait"], [CLOSED])  # though AIO stopped the front
        self.assertEqual(self.seen["release"], [CLOSED])
        self.assertNotIn(FRONT, self.docker()["containers"])
        gone = [c for c in self.calls() if c.endswith(suite.ENTRANCE)]
        self.assertEqual(gone[-2], f"docker stop --time 30 {suite.ENTRANCE}")
        self.assertTrue(gone[-1].startswith("docker rm "), gone)
        self.assertFalse(self.state.exists())

    def test_cancelling_takes_it_away_and_leaves_the_front_running(self):
        self.pause()
        self.assertEqual(self.told(), CLOSED)
        self.answer(CANCEL)
        self.ended("stopped")
        self.assert_open_again()

    def test_an_uninstall_that_stops_by_itself_takes_it_away(self):
        self.configure(secrets={})
        self.begin()
        self.ended("stopped")
        self.assert_open_again()

    def test_a_suite_that_could_not_be_removed_does_not_keep_it(self):
        with mock.patch("os.rename", side_effect=OSError(18, "cross-device link")):
            self.remove()
        self.assert_nothing_removed()
        self.assertEqual(self.told(), "")

    def test_it_ends_with_the_uninstalls_process_however_that_ends(self):
        with subprocess.Popen(
            [sys.executable, "-B", "-c", HOLDER],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path[:2])},
        ) as holder:
            self.assertEqual(holder.stdout.readline(), "True\n")
            self.assertEqual(self.told(), CLOSED)
            holder.send_signal(signal.SIGKILL)
        until = time.monotonic() + 30
        while self.state.exists():
            self.assertLess(time.monotonic(), until, "the state outlived its process")
        self.assertEqual(self.told(), "")

    # --- A front that does not say it stops with the suite, and the uninstall goes on

    def assert_uninstalls_without_it(self):
        with self.watched():
            shown = self.remove()
        self.assertEqual({step["state"] for step in shown["steps"]}, {"green"})
        for verb, told in self.seen.items():
            self.assertNotIn(CLOSED, told, verb)

    def test_a_front_of_a_release_without_the_page(self):
        self.page.unlink()
        self.assert_uninstalls_without_it()
        self.assertIn(FRONT, self.stopped())

    def test_a_front_that_does_not_take_it(self):
        self.state.parent.rmdir()
        self.assert_uninstalls_without_it()
        self.assertIn(FRONT, self.stopped())

    def test_a_front_that_never_answers(self):
        self.write("mute", "")
        with mock.patch.object(front, "SECONDS", 0.2):
            self.assert_uninstalls_without_it()
        self.assertIn(FRONT, self.stopped())

    def test_a_front_that_does_not_let_it_go_does_not_hold_the_uninstall(self):
        stuck = "echo held; exec tail -f /dev/null"
        with mock.patch.multiple(front, HOLD=stuck, SECONDS=2):
            self.pause()
            self.answer(CANCEL)
            self.ended("stopped")
        self.assert_open_again()

    def test_a_suite_without_a_front(self):
        del self.held["containers"][FRONT]
        self.save()
        self.assert_uninstalls_without_it()

    def the_front_does_not_start(self, times):
        """After AIO stopped it for the backup."""
        refusals = [suite.Unreachable("no arranca")] * times

        def docker(real, *command):
            if command == ("start", FRONT) and refusals:
                raise refusals.pop()
            return real()

        return self.docker_through(docker)

    def test_a_front_that_does_not_start_after_the_backup(self):
        with self.the_front_does_not_start(9):
            self.start_with()
            shown = self.ended()
        self.assertEqual({step["state"] for step in shown["steps"]}, {"green"})

    def test_cancelling_starts_a_front_that_did_not_start_after_the_backup(self):
        with self.the_front_does_not_start(1):
            self.pause()
            self.assertIsNone(self.told())
            self.answer(CANCEL)
            self.ended("stopped")
        self.assert_open_again()


if __name__ == "__main__":
    unittest.main()
