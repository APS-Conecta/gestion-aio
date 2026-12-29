# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The centre each job of a test build's run claims a CI name for (#475): over the register's own list, thirteen
different ones whatever the run, and hardly ever the ones of another run."""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aps" / "provisionador"))

import centre

import deis

CODES = sorted(
    r["codigo"] for r in deis.Register(deis.newest(REPO / "aps" / "deis")).listed
)


class Centre(unittest.TestCase):
    def picked(self, run, attempt=1):
        """The centres the jobs of a run claim."""
        return {centre.centre(CODES, job, run, attempt) for job in centre.JOBS}

    def test_the_thirteen_installations_of_any_run_claim_thirteen_different_centres(
        self,
    ):
        self.assertEqual(
            centre.JOBS,
            (
                "certificate",
                "acceptance",
                "nights",
                "disks",
                "uninstall-ubuntu",
                "uninstall-restore",
                "strict-server",
                "restore-older",
                "empty-server",
                "restore",
                "uninstall",
                "uninstall-again",
                "way-back",
            ),
        )
        for run in range(len(CODES)):
            self.assertEqual(len(self.picked(run)), 13, run)
        self.assertEqual(len(self.picked(51698654589, attempt=2)), 13)

    def test_the_centre_an_older_build_picks_is_no_other_job_s(self):
        """The restore of an older build's copy runs that build's own 15-wizard, whose jobs may be fewer: restore-older
        stands half the list on in each."""
        for run in range(len(CODES)):
            older = CODES[(run + 1 + len(CODES) // 2) % len(CODES)]
            others = {
                centre.centre(CODES, job, run, 1)
                for job in centre.JOBS
                if job != "restore-older"
            }
            self.assertNotIn(older, others, run)

    def test_two_runs_share_a_centre_at_no_more_than_twenty_four_distances_of_the_whole_list(
        self,
    ):
        shared = [d for d in range(1, len(CODES)) if self.picked(0) & self.picked(d)]
        self.assertLessEqual(len(shared), 24, shared)

    def test_a_job_picks_the_same_centre_again_in_the_same_attempt_and_the_next_in_a_new_one(
        self,
    ):
        first, again, rerun = (
            centre.centre(CODES, "restore", 7, attempt) for attempt in (1, 1, 2)
        )
        self.assertEqual(first, again)
        self.assertEqual(CODES.index(rerun), CODES.index(first) + 1)

    def test_run_as_a_command_it_prints_the_job_s_code_for_the_run_in_the_environment(
        self,
    ):
        run = subprocess.run(
            [sys.executable, "-I", REPO / "aps/acceptance/centre.py", "certificate"],
            env={
                **os.environ,
                "GITHUB_RUN_ID": "51698654589",
                "GITHUB_RUN_ATTEMPT": "1",
            },
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(
            run.stdout, centre.centre(CODES, "certificate", 51698654589, 1) + "\n"
        )


class CutEstablishments(unittest.TestCase):
    """The centres of a release's uninstalls (#658): the workflow claimed them with APS's token before the machine, and
    the name service counts each claim."""

    SERVICE = """#!/bin/sh
echo "$*" >> "$CALLS"
printf '%s' "$ANSWER"
exit "$STATUS"
"""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        for path, text in (
            ("name-service/names.sh", self.SERVICE),
            ("acceptance/claim.json", '{"username": "999001", "password": "first"}'),
            ("acceptance/claim-again.json", '{"username": "999002"}'),
        ):
            (self.folder / path).parent.mkdir(exist_ok=True)
            (self.folder / path).write_text(text, encoding="utf-8")
        (self.folder / "name-service/names.sh").chmod(0o755)
        for patch in (
            mock.patch.object(centre, "APS", self.folder),
            mock.patch.dict(
                os.environ,
                TAG="v1.5.0",
                RUNNER_TEMP=str(self.folder),
                CALLS=str(self.folder / "calls"),
            ),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def answers(self, status, answer, does, *given):
        """What `does` returns or fails with, and prints, once the name service answers so; and what it was asked."""
        (self.folder / "calls").unlink(missing_ok=True)
        said = io.StringIO()
        with (
            mock.patch.dict(os.environ, STATUS=str(status), ANSWER=answer),
            contextlib.redirect_stdout(said),
        ):
            try:
                ended = does(*given)
            except SystemExit as failed:
                ended = failed
        return (
            ended,
            said.getvalue(),
            (self.folder / "calls").read_text(encoding="utf-8").splitlines(),
        )

    def test_each_installation_has_its_own_claim(self):
        for job, code in (
            ("uninstall-ubuntu", "999001"),
            ("uninstall-again", "999002"),
            ("acceptance", "999001"),
        ):
            self.assertIn(code, centre.claimed(job))

    def test_a_name_that_the_uninstall_freed_is_not_claimed_again(self):
        for job, code in (("uninstall", "999001"), ("uninstall-again", "999002")):
            ended, said, asked = self.answers(
                22, f'{{"error": "{code} holds no name"}}', centre.claim_again, job
            )
            self.assertIsNone(ended)
            self.assertIn("free", said)
            self.assertEqual(asked, [f"production release {code}"])

    def test_a_name_still_held_or_a_silent_name_service_fails_the_check(self):
        for status, answer, why in (
            (0, '{"released": "999001"}', "still held"),
            (22, '{"error": "no answer in time"}', "no answer in time"),
            (7, "", "cannot tell"),
        ):
            with self.subTest(why):
                ended, _, _ = self.answers(
                    status, answer, centre.claim_again, "uninstall"
                )
                self.assertIn(why, str(ended))

    def test_the_restored_centre_s_name_is_claimed_with_aps_s_token(self):
        claim = '{"username": "999001", "password": "second"}'
        ended, said, asked = self.answers(
            0, claim, centre.claim_for_the_restore, "uninstall-restore"
        )
        self.assertEqual((ended, said), (claim, ""))
        self.assertEqual(asked, ["production claim 999001"])

    def test_a_refused_claim_for_the_restore_fails_without_the_credential(self):
        for status, answer, why in (
            (22, '{"error": "too many claims"}', "too many claims"),
            (7, "", "cannot be claimed"),
        ):
            ended, _, _ = self.answers(
                status, answer, centre.claim_for_the_restore, "uninstall-restore"
            )
            self.assertIn(why, str(ended))


class Release(unittest.TestCase):
    """The codes the workflow's last step releases: the last `code=` of the step's output, or none (#479)."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.output = Path(folder.name, "output")
        self.output.touch()
        environ = mock.patch.dict(os.environ, {"GITHUB_OUTPUT": str(self.output)})
        environ.start()
        self.addCleanup(environ.stop)

    def released(self):
        lines = self.output.read_text(encoding="utf-8").splitlines()
        return dict(line.split("=", 1) for line in lines).get("code")

    def test_a_name_is_released_however_the_check_ends_once_its_claim_began(self):
        centre.release_at_the_end("999001")
        self.assertEqual(self.released(), "999001")

    def test_a_name_another_run_holds_is_not_released(self):
        centre.release_at_the_end("999001")()
        self.assertIsNone(self.released())

    def test_the_names_of_both_installations_of_a_machine_are_released(self):
        centre.release_at_the_end("999001")
        centre.release_at_the_end("999002")
        self.assertEqual(self.released(), "999001 999002")

    def test_what_the_output_held_before_stays_when_a_claim_is_refused(self):
        centre.release_at_the_end("999001")
        centre.release_at_the_end("999001")()
        self.assertEqual(self.released(), "999001")
