# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""night.sh, against a stand-in for the VM that gives one answer to each question, and none to the first
look at its containers."""

import os
import pathlib
import subprocess
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
MACHINE = """#!/usr/bin/env bash
case "$1" in *"docker ps"*)
  [ -f "$ANSWERS.up" ] || { touch "$ANSWERS.up"; exit 255; }
  echo "nextcloud-aio-nextcloud Up 1 minute (healthy)"; exit ;;
esac
case "$(cat)" in *daily_backup_time*) touch "$ANSWERS.set"; echo 19:21; exit ;; esac
answer="$(head -1 "$ANSWERS")"
[ "$(wc -l < "$ANSWERS")" = 1 ] || sed -i 1d "$ANSWERS"
[ "$answer" != none ] || exit 255
echo "$answer"
"""


class TheWait(unittest.TestCase):
    def night(self, *answers, mode=()):
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            for name, text in (
                ("machine", MACHINE),
                ("sleep", "#!/bin/sh\n"),
                ("answers", "\n".join(answers) + "\n"),
            ):
                (root / name).write_text(text)
                (root / name).chmod(0o755)
            run = subprocess.run(
                ["bash", HERE / "night.sh", *mode],
                env={
                    "PATH": f"{root}:{os.environ['PATH']}",
                    "MACHINE": str(root / "machine"),
                    "ANSWERS": str(root / "answers"),
                },
                capture_output=True,
                text=True,
                check=False,
            )
            self.time_set = (root / "answers.set").exists()
            return run

    def test_a_night_the_one_command_began_is_waited_for_and_no_time_is_set(self):
        run = self.night("running", "none", "idle", mode=["begun"])
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        self.assertFalse(self.time_set)

    def test_the_answer_that_ends_a_wait_decides_it(self):
        run = self.night("idle", "running", "none", "running", "idle", "running")
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        self.assertTrue(self.time_set)

    def test_a_night_that_does_not_start_or_does_not_end_fails(self):
        for answers, words in (
            (("idle",), "did not start at 19:21"),
            (("none",), "did not start at 19:21"),
            (("running",), "did not end within 60 minutes"),
        ):
            with self.subTest(answers=answers):
                run = self.night(*answers)
                self.assertEqual(run.returncode, 1)
                self.assertIn(words, run.stderr)


if __name__ == "__main__":
    unittest.main()
