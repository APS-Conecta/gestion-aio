# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Entrance leaves last (docs/adr/0010-*), through the page's HTTP API (seam 4), over test_removal.py's fake server:
nothing stops it before, what other programs send through it is waited for, and an uninstall that was cut ends with it
too. What it does with the wait is aps/images/entrance/test_entrance.py's."""

import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "provisionador")]
import suite
import test_cut_uninstall
import test_removal
from test_removal import MASTER, OURS, RETRY

ENTRANCE, BEFORE = "nextcloud-aio-entrance", "aps-conecta-entrance-before"
IMAGE = f"{OURS}entrance"
STEP = "Quitar la puerta de entrada"
STOPS = "docker stop --time 3660 "  # an hour, and a minute for it to end by itself
CLEARS = "docker run --rm --network host "


class Entrance(test_removal.Removal):
    def setUp(self):
        super().setUp()
        self.held["images"][f"{IMAGE}:ci"] = ["a5" * 32, "sha256:05"]
        self.save()

    def before(self):
        """The version before is ending beside it."""
        self.held["containers"][BEFORE] = [f"{OURS}entrance:old", "running"]
        self.held["policies"][BEFORE] = "no"
        self.save()

    def of_it(self):
        """The calls that change it, in short."""
        starts = ("docker exec", "docker stop", "docker run", "docker rm")
        return [
            c.split(" -c ")[0] if c.startswith(CLEARS) else c
            for c in self.calls()
            if c.startswith(starts) and "entrance" in c
        ]

    def assert_none_left(self):
        held = self.docker()
        for kind in ("containers", "volumes", "images"):
            self.assertFalse([n for n in held[kind] if "entrance" in n], kind)
        self.assertTrue(self.report()["clean"])

    def test_it_is_the_last_of_the_suite_to_go(self):
        shown = self.remove()
        calls = self.calls()
        removals = ("docker rm", "docker volume rm", "docker image rm", "systemctl dis")
        gone = [c for c in calls if c.startswith(removals)]
        at = next(i for i, c in enumerate(gone) if "entrance" in c)
        self.assertEqual(
            gone[at:],
            [
                f"docker rm --force --volumes {ENTRANCE}",
                "docker volume rm nextcloud_aio_entrance",
                *(f"docker image rm {IMAGE}{ref}" for ref in ("@sha256:05", ":ci")),
            ],
        )
        self.assertIn(f"docker rm --force --volumes {MASTER}", gone[:at])
        self.assertIn(
            {"label": STEP, "state": "green"},
            shown["steps"],
        )
        self.assert_none_left()

    def test_it_is_told_to_wait_an_hour_and_then_its_rules_go_before_it_does(self):
        self.remove()
        self.assertEqual(
            self.of_it(),
            [
                f"docker exec {ENTRANCE} sh -c echo 3600 > /run/entrance.wait",
                f"{STOPS}{ENTRANCE}",
                f"{CLEARS}--cap-add NET_ADMIN --workdir /opt/entrance --entrypoint python3 {IMAGE}",
                f"docker rm --force --volumes {ENTRANCE}",
            ],
        )
        [clears] = [c for c in self.calls() if c.startswith(CLEARS)]
        self.assertIn("entrance.clear()", clears)

    def test_the_person_reads_that_it_may_take_an_hour_before_it_does(self):
        read = []

        def docker(real, *command):
            if command[0] == "stop" and command[-1] == ENTRANCE:
                read.append(self.browser.get("/api/progress")[1])
            return real()

        with self.docker_through(docker):
            self.remove()
        [shown] = read
        self.assertIn({"label": STEP, "state": "running"}, shown["steps"])
        said = shown["log"][-1]["text"]
        self.assertIn("puerta de entrada", said)
        self.assertIn("una hora como máximo", said)

    def test_no_front_that_says_nothing_has_it_stopped_with_the_suite(self):
        del self.held["containers"]["nextcloud-aio-caddy"]
        self.before()
        self.remove()
        stops = [c for c in self.calls() if c.startswith("docker stop")]
        self.assertEqual([c for c in stops if ENTRANCE in c], [f"{STOPS}{ENTRANCE}"])
        self.assertEqual([c for c in stops if BEFORE in c], [f"docker stop {BEFORE}"])

    def test_the_version_before_ends_after_it_with_the_same_wait(self):
        """The one that runs waits for the connections of both, and has the rules that they need."""
        self.before()
        self.remove()
        calls = self.of_it()
        self.assertEqual(calls[1:3], [f"{STOPS}{ENTRANCE}", f"docker stop {BEFORE}"])
        self.assertTrue(calls[3].startswith(CLEARS), calls)
        self.assertEqual(len([c for c in calls if "exec" in c]), 1)
        self.assert_none_left()

    def test_a_version_before_that_is_alone_gets_the_wait(self):
        self.before()
        self.held["containers"][ENTRANCE][1] = "exited"
        self.save()
        self.remove()
        self.assertEqual(self.of_it()[1], f"{STOPS}{BEFORE}")
        self.assert_none_left()

    def test_one_that_ended_by_itself_leaves_no_rule_either(self):
        """A crash leaves them in the kernel, and while the uninstall runs nothing starts it again."""
        self.held["containers"][ENTRANCE][1] = "exited"
        self.save()
        self.remove()
        calls = self.of_it()
        self.assertTrue(calls[0].startswith(CLEARS), calls)
        self.assert_none_left()

    def test_one_that_does_not_take_the_wait_is_stopped_like_any_other(self):
        def docker(real, *command):
            if command[0] == "exec" and ENTRANCE in command:
                raise suite.Unreachable("no")
            return real()

        with self.docker_through(docker):
            self.remove()
        self.assertIn(f"{STOPS}{ENTRANCE}", self.calls())
        self.assert_none_left()

    def test_one_that_docker_does_not_stop_is_told_and_is_not_killed(self):
        """Killed, it would leave its rules with nothing here to take them away."""

        def docker(real, *command):
            if command[0] == "stop" and command[-1] == ENTRANCE:
                raise suite.Unreachable("no")
            return real()

        with self.docker_through(docker):
            shown = self.remove()
        self.assertIn({"label": STEP, "state": "failed"}, shown["steps"])
        self.assertIn(ENTRANCE, self.docker()["containers"])
        self.assertFalse([c for c in self.of_it() if c.startswith("docker rm")])
        self.assertIn(f"El contenedor {ENTRANCE}", self.report()["file"])

    def test_a_server_without_one_has_no_such_wait(self):
        for kind, name in (
            ("containers", ENTRANCE),
            ("volumes", "nextcloud_aio_entrance"),
            ("images", IMAGE),
            ("images", f"{IMAGE}:ci"),
        ):
            del self.held[kind][name]
        self.save()
        self.remove()
        self.assertEqual(self.of_it(), [])
        self.assertTrue(self.report()["clean"])


class CutWhileItWaits(test_cut_uninstall.CutUninstall):
    """The uninstall's process ended, and the Entrance and Docker did not."""

    def test_it_is_waited_for_once_more_and_nothing_stops_it_sooner(self):
        self.cut("stages.remove_entrance", "before")
        held = self.docker()
        held["containers"][ENTRANCE][1] = "running"
        self.write("docker.json", json.dumps(held))
        self.write("calls", "")
        self.goes_on()
        stops = [c for c in self.calls() if c.startswith("docker stop")]
        self.assertEqual(stops, [f"{STOPS}{ENTRANCE}"])
        self.assertFalse([c for c in self.calls() if c.startswith("docker start")])
        self.assertNotIn(ENTRANCE, self.docker()["containers"])

    def test_one_cut_as_the_suite_goes_does_not_stop_it_either(self):
        self.cut("stages.remove_suite", 5)
        held = self.docker()
        self.assertNotIn("nextcloud-aio-caddy", held["containers"])
        held["containers"][ENTRANCE][1] = "running"
        self.write("docker.json", json.dumps(held))
        self.write("calls", "")
        self.goes_on()
        stops = [c for c in self.calls() if c.startswith("docker stop")]
        self.assertEqual(
            [c for c in stops if ENTRANCE in c], [f"{STOPS}{ENTRANCE}"], stops
        )

    def test_docker_that_is_down_when_it_goes_on_is_waited_for(self):
        self.cut("stages.remove_entrance", "before")
        self.write("silent", "")
        shown = self.goes_on("paused")
        self.assertIn("Docker no responde", shown["question"]["why"])
        (self.dir / "silent").unlink()
        self.answer(RETRY)
        self.ended()
        self.assertNotIn(ENTRANCE, self.docker()["containers"])
        self.assertTrue(self.report()["clean"])


if __name__ == "__main__":
    unittest.main()
