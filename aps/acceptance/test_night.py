# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""AIO's nightly job (Containers/mastercontainer/daily-backup.sh) with docker, nc, su-exec and sleep stood in: each PHP
step it would run is written to a journal, so the tests read what the night did, in order."""

import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

NIGHT = (
    Path(__file__).resolve().parents[2] / "Containers/mastercontainer/daily-backup.sh"
)
# RUNNING names the containers that run, if any; the backup container never does, and ends with BORG_EXIT. Nextcloud
# updates itself for the first UPDATING waits.
DOCKER = """#!/bin/sh
case "$*" in
  *nextcloud-aio-borgbackup*ExitCode*) echo "$BORG_EXIT" ;;
  "ps --format {{.Names}}") echo "$RUNNING" ;;
  *nextcloud-aio-apache*Env*) echo "[APACHE_PORT=11000 PATH=/bin]" ;;
  "exec nextcloud-aio-nextcloud pgrep -f /data/update.log") [ "$(wc -l < "$WAITED")" -lt "$UPDATING" ] ;;
esac
"""
# Apache and Nextcloud answer, each on its own port alone, after SILENT waits of 30 seconds each; every wait is a line in
# $WAITED.
NC = """#!/bin/sh
case "$*" in
  "-z nextcloud-aio-apache 11000" | "-z nextcloud-aio-nextcloud 9000") [ "$(wc -l < "$WAITED")" -ge "$SILENT" ] ;;
  *) exit 1 ;;
esac
"""
SLEEP = """#!/bin/sh
echo "$1" >> "$WAITED"
"""
# Each PHP step by name, with what the notice is told and whether the night's lock file is there. WATCHTOWER=1 ends the
# script at the mastercontainer's update, as its recreation does.
SU_EXEC = """#!/bin/sh
shift
[ "$1" = php ] || exec "$@"
step="$(basename "$2" .php)"
lock=unlocked; [ ! -e "$CONFIG/data/daily_backup_running" ] || lock=locked
echo "$step $lock failed=${BACKUP_FAILED:-} held=${UPDATE_HELD_BACK:-}" >> "$JOURNAL"
[ "$step" != CreateBackup ] || exit "${BACKUP_STEP:-0}"
[ "$step" != StartContainers ] || exit "${START_STEP:-0}"
[ "$step $WATCHTOWER" != "UpdateMastercontainer 1" ] || kill "$PPID"
"""


class Night(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.config = self.root / "config"
        (self.config / "data").mkdir(parents=True)
        (self.config / "session").mkdir()
        (self.config / "data/configuration.json").write_text(
            '{"wasStartButtonClicked":1}'
        )
        self.lock = self.config / "data/daily_backup_running"
        for name, text in (
            ("docker", DOCKER),
            ("nc", NC),
            ("su-exec", SU_EXEC),
            ("sleep", SLEEP),
        ):
            (self.root / name).write_text(text)
            (self.root / name).chmod(0o755)
        self.script = self.root / "daily-backup.sh"
        self.script.write_text(
            NIGHT.read_text().replace("/mnt/docker-aio-config", str(self.config))
        )
        self.journal = self.root / "journal"
        self.waited = self.root / "waited"

    def night(self, updates=True, **env):
        """The steps one run of the job takes, as cron.sh starts it."""
        self.journal.write_text("")
        self.waited.write_text("")
        self.said = subprocess.run(
            ["bash", self.script],
            env={
                "PATH": f"{self.root}:{os.environ['PATH']}",
                "CONFIG": str(self.config),
                "JOURNAL": str(self.journal),
                "DAILY_BACKUP": "1",
                "LOCK_FILE_PRESENT": "1" if self.lock.exists() else "0",
                "BORG_EXIT": "0",
                "WATCHTOWER": "0",
                "RUNNING": "",
                "SILENT": "0",
                "UPDATING": "0",
                "WAITED": str(self.waited),
                **(
                    {"AUTOMATIC_UPDATES": "1"}
                    if updates
                    else {"AUTOMATIC_UPDATES": "0", "START_CONTAINERS": "1"}
                ),
                **env,
            },
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        ).stdout
        return self.journal.read_text().splitlines()

    def steps(self, journal):
        return [line.split()[0] for line in journal]

    def test_a_good_backup_comes_before_every_update(self):
        self.assertEqual(
            self.steps(self.night()),
            [
                "CreateBackup",
                "UpdateMastercontainer",
                "PullContainerImages",
                "StartAndUpdateContainers",
                "BackupNotification",
            ],
        )

    def test_a_failed_backup_updates_nothing_and_says_so(self):
        for failure in ({"BORG_EXIT": "1"}, {"BACKUP_STEP": "255"}):
            with self.subTest(failure):
                self.assertEqual(
                    self.night(**failure),
                    [
                        "CreateBackup locked failed= held=",
                        "StartContainers unlocked failed=1 held=1",
                        "BackupNotification unlocked failed=1 held=1",
                    ],
                )

    def test_a_failed_backup_whose_images_are_missing_pulls_them_and_starts(self):
        self.assertEqual(
            self.night(BORG_EXIT="1", START_STEP="255")[1:],
            [
                "StartContainers unlocked failed=1 held=1",
                "StartAndUpdateContainers unlocked failed=1 held=",
                "BackupNotification unlocked failed=1 held=",
            ],
        )

    def test_with_updates_paused_a_failed_backup_brings_the_suite_back_with_none_held(
        self,
    ):
        self.assertEqual(
            self.night(updates=False, BORG_EXIT="1")[1:],
            [
                "StartContainers locked failed=1 held=",
                "BackupNotification unlocked failed=1 held=",
            ],
        )

    def test_a_run_without_a_backup_stops_the_containers_after_the_pull(self):
        self.assertEqual(
            self.steps(self.night(DAILY_BACKUP="0")),
            [
                "UpdateMastercontainer",
                "PullContainerImages",
                "StopContainers",
                "StartAndUpdateContainers",
            ],
        )
        self.assertEqual(
            self.steps(self.night(DAILY_BACKUP="0", WATCHTOWER="1")),
            ["UpdateMastercontainer"],
        )

    def test_the_new_mastercontainer_goes_on_with_the_night_without_a_second_backup(
        self,
    ):
        self.assertEqual(
            self.steps(self.night(WATCHTOWER="1")),
            ["CreateBackup", "UpdateMastercontainer"],
        )
        # Caddy, which the old mastercontainer left up through the backup, stops here when its image changed
        self.assertEqual(
            self.steps(self.night()),
            [
                "UpdateMastercontainer",
                "PullContainerImages",
                "StopContainers",
                "StartAndUpdateContainers",
                "BackupNotification",
            ],
        )

    def test_the_night_goes_on_without_a_suite_that_does_not_answer(self):
        """Apache's before the backup, Nextcloud's after it, which would keep the next nights from coming."""
        apache, nextcloud = "nextcloud-aio-apache", "nextcloud-aio-nextcloud"
        for running, silent, updating, borg_exit, waited in (
            ([apache], "3", "0", "0", 3),
            ([apache], "2000", "0", "0", 120),
            ([apache], "2000", "130", "0", 130),
            ([apache], "2000", "2000", "0", 720),
            ([nextcloud], "120", "0", "0", 120),
            ([nextcloud], "2000", "0", "0", 120),
            ([apache, nextcloud], "2000", "0", "0", 240),
            ([apache, nextcloud], "2000", "0", "1", 240),
        ):
            with self.subTest((running, silent, updating, borg_exit)):
                answering = self.night(BORG_EXIT=borg_exit)
                self.assertEqual(
                    self.night(
                        RUNNING="\n".join(running),
                        SILENT=silent,
                        UPDATING=updating,
                        BORG_EXIT=borg_exit,
                    ),
                    answering,
                )
                self.assertEqual(
                    self.waited.read_text().split(), ["30"] * waited, self.said
                )
                for container in running:
                    self.assertEqual(
                        f"{container} did not answer in time" in self.said,
                        silent == "2000",
                    )
                self.assertFalse(self.lock.exists())
                self.assertIn("Daily backup script has finished", self.said)

    def test_a_good_backup_of_an_earlier_night_does_not_count(self):
        self.night(WATCHTOWER="1")
        hours_ago = time.time() - 2 * 3600
        os.utime(self.lock, (hours_ago, hours_ago))
        self.assertEqual(
            self.steps(self.night(BORG_EXIT="1")),
            ["CreateBackup", "StartContainers", "BackupNotification"],
        )

    def test_the_new_mastercontainer_backs_up_again_after_a_failed_backup(self):
        self.lock.write_text("")
        self.assertEqual(self.steps(self.night())[0], "CreateBackup")


if __name__ == "__main__":
    unittest.main()
