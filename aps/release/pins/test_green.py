# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""When the nightly pin move merges its pull request (aps/release/pins/green.py), driven through its command line over
fake lists of checks."""

import json
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
HEAD = "a" * 40
# the checks of a green group/ pull request (APS-Conecta/gestion-aio#507), as GitHub listed them
QUICK = (
    "agent-rules / Agent rules",
    "voice / Voice check",
    "PR title is an English Conventional Commit",
    "Static gates",
    "Suite app seam",
    "Only APS workflows are active",
    "Analyze (python)",
    "CodeQL",
    "Build our images from the release commit",
)
CLEAN_MACHINE = (
    "The one command on a fresh runner",
    "The Speech model image on amd64, through its HTTP API",
    "The Speech model image on arm64, through its HTTP API",
    "A staging certificate through the name service, with no open port",
    "Clean-machine acceptance / The one command on a fresh Debian 12 VM",
    "Clean-machine restore from a backup onto a new server / The one command on a fresh Debian 12 VM",
    "A machine below the minimum is refused before it is changed",
)
SKIPPED = (
    "Clean-machine upgrade from the previous release",
    "A candidate that did not pass is withdrawn with its tag, so the version can be cut again",
)
GREEN = {
    **dict.fromkeys(QUICK + CLEAN_MACHINE, "SUCCESS"),
    **dict.fromkeys(SKIPPED, "SKIPPED"),
}


class Green(unittest.TestCase):
    def verdict(self, checks, head=HEAD, twice=()):
        """What the command answers for the checks, by name: how each ended, or None while it runs. `twice` lists more
        of them, as a second run of their workflow does."""
        listed = [
            {
                "name": name,
                "status": "COMPLETED" if ended else "IN_PROGRESS",
                "conclusion": ended or "",
            }
            for name, ended in (*checks.items(), *twice)
        ]
        run = subprocess.run(
            [sys.executable, "-I", HERE / "green.py", HEAD],
            input=json.dumps({"headRefOid": head, "statusCheckRollup": listed}),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        return run.stdout.strip()

    def test_every_check_green_merges(self):
        self.assertEqual(self.verdict(GREEN), "green")

    def test_the_quick_checks_alone_wait(self):
        self.assertEqual(self.verdict(dict.fromkeys(QUICK, "SUCCESS")), "wait")
        self.assertEqual(self.verdict({}), "wait")

    def test_a_missing_or_running_check_waits(self):
        for name in ("Static gates", "Suite app seam", *CLEAN_MACHINE):
            if "Speech" not in name:  # its two architectures register together
                missing = {k: v for k, v in GREEN.items() if k != name}
                with self.subTest(missing=name):
                    self.assertEqual(self.verdict(missing), "wait")
            with self.subTest(running=name):
                self.assertEqual(self.verdict({**GREEN, name: None}), "wait")

    def test_a_red_or_cancelled_check_never_merges_and_is_named(self):
        for name in (
            "CodeQL",
            "Clean-machine acceptance / The one command on a fresh Debian 12 VM",
        ):
            for ended in ("FAILURE", "CANCELLED", "TIMED_OUT"):
                with self.subTest(name=name, ended=ended):
                    self.assertEqual(
                        self.verdict({**GREEN, name: ended}), f"red: {name}"
                    )

    def test_a_red_check_does_not_wait_for_the_rest(self):
        checks = {**dict.fromkeys(QUICK, "SUCCESS"), "Static gates": "FAILURE"}
        self.assertEqual(self.verdict(checks), "red: Static gates")

    def test_a_check_that_ran_twice_is_green_only_when_both_are(self):
        for first, second, verdict in (
            ("SUCCESS", "SUCCESS", "green"),
            ("FAILURE", "SUCCESS", "red: Static gates"),
            ("SUCCESS", "FAILURE", "red: Static gates"),
            ("SUCCESS", None, "wait"),
        ):
            with self.subTest(first=first, second=second):
                checks = {**GREEN, "Static gates": first}
                again = [("Static gates", second)]
                self.assertEqual(self.verdict(checks, twice=again), verdict)

    def test_a_skipped_clean_machine_check_never_merges(self):
        for name in CLEAN_MACHINE:
            with self.subTest(name=name):
                self.assertEqual(
                    self.verdict({**GREEN, name: "SKIPPED"}), f"red: {name}"
                )

    def test_the_checks_of_an_earlier_head_wait(self):
        self.assertEqual(self.verdict(GREEN, head="b" * 40), "wait")


if __name__ == "__main__":
    unittest.main()
