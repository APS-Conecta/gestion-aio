# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""AIO's nightly job (Containers/mastercontainer/daily-backup.sh, with suite-back.sh) with docker, curl, nc, su-exec and
sleep stood in: each PHP step it would run is written to a journal, so the tests read what the night did, in order, and
what the maintenance page said at each step."""

import fcntl
import json
import os
import subprocess
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

MASTER = Path(__file__).resolve().parents[2] / "Containers/mastercontainer"
SUITE = ("caddy", "apache", "nextcloud", "database", "redis", "whiteboard")
FACTS = "domain=cesfam.example\n" + "".join(
    f"container=nextcloud-aio-{name}\n" for name in SUITE
)
# RUNNING names the containers that run, if any; the backup container never does, and ends with BORG_EXIT. Nextcloud
# updates itself for the first UPDATING waits. Of the suite, until its start number FIXED_AT (BACK_AT when unset), the
# container STANDS stands still since FINISHED, with ERROR when Docker could not start it, and LOOPS restarts after every
# wait, up to LOOPS_FOR times. The front's /data is the folder $FRONT_DATA, unless FRONT_GONE.
DOCKER = """#!/bin/sh
waits="$(wc -l < "$WAITED")"
broken() { [ "$(grep -c ^Start "$JOURNAL")" -lt "${FIXED_AT:-$BACK_AT}" ]; }
case "$*" in
  "exec nextcloud-aio-nextcloud pgrep -f /data/update.log|occ (upgrade|app:update)") [ "$waits" -lt "$UPDATING" ] ;;
  exec*) [ -z "$FRONT_GONE" ] || exit 1
    script="$(printf %s "$5" | sed "s|/data/|$FRONT_DATA/|g")"; exec sh -c "$script" sh "$7" ;;
  *"{{.State.Error}} nextcloud-aio-$STANDS") broken && echo "exited 0 $FINISHED $ERROR" || echo "running 0 0001 " ;;
  *"{{.State.Error}} nextcloud-aio-$LOOPS")
    broken && echo "running $((waits < LOOPS_FOR ? waits : LOOPS_FOR)) 0001 " || echo "running 0 0001 " ;;
  *"{{.State.Error}} "*) echo "running 7 0001 " ;;
  *nextcloud-aio-borgbackup*ExitCode*) echo "$BORG_EXIT" ;;
  "ps --format {{.Names}}") echo "$RUNNING" ;;
  *nextcloud-aio-apache*Env*) echo "[APACHE_PORT=11000 PATH=/bin]" ;;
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
# The suite answers from its start number BACK_AT on, after SLOW waits.
CURL = """#!/bin/sh
[ "$(grep -c ^Start "$JOURNAL")" -ge "$BACK_AT" ] && [ "$(wc -l < "$WAITED")" -ge "$SLOW" ] || exit 7
echo '{"installed":true,"maintenance":false}'
"""
SLEEP = """#!/bin/sh
echo "$1" >> "$WAITED"
"""
# Each PHP step by name, with what the notice is told and whether the night's lock file is there; in $PAGE, with what the
# maintenance page reads then; in $FREE, each step at which another could take the lock of the suite's stops and starts.
# WATCHTOWER=1 ends the script at the mastercontainer's update, as its recreation does, and
# DIES at the step it names.
SU_EXEC = """#!/bin/sh
shift
[ "$1" = php ] || exec "$@"
step="$(basename "$2" .php)"
[ "$step" != facts ] || { printf %s "$FACTS"; exit; }
! flock -n "$LOCK" true || echo "$step" >> "$FREE"
echo "$step $(sed 's/.*"state":"//; s/".*//' "$FRONT_DATA/aps-night.json" 2> /dev/null)" >> "$PAGE"
lock=unlocked; [ ! -e "$CONFIG/data/daily_backup_running" ] || lock=locked
echo "$step $lock failed=${BACKUP_FAILED:-} held=${UPDATE_HELD_BACK:-}" >> "$JOURNAL"
[ "$step" != "$DIES" ] || kill "$PPID"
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
        self.front = self.root / "front"
        self.front.mkdir()
        self.state = self.front / "aps-night.json"
        for name, text in (
            ("docker", DOCKER),
            ("curl", CURL),
            ("nc", NC),
            ("su-exec", SU_EXEC),
            ("sleep", SLEEP),
        ):
            (self.root / name).write_text(text)
            (self.root / name).chmod(0o755)
        for script in MASTER.glob("*.sh"):
            (self.root / script.name).write_text(
                script.read_text()
                .replace("/mnt/docker-aio-config", str(self.config))
                .replace("/mnt/suite-caddy", str(self.front))
                .replace("source /", f"source {self.root}/")
            )
        self.journal = self.root / "journal"
        self.waited = self.root / "waited"
        self.page = self.root / "page"
        self.free = self.root / "free"
        self.start_lock = self.root / "suite-back.sh"
        self.output = self.root / "output"

    def night(self, updates=True, script="daily-backup.sh", **env):
        """The steps one run of the job takes, as cron.sh starts it."""
        for record in (self.journal, self.waited, self.page, self.free):
            record.write_text("")
        with self.output.open("w") as output:
            subprocess.run(
                ["bash", self.root / script],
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
                    "PAGE": str(self.page),
                    "FRONT_DATA": str(self.front),
                    "FACTS": FACTS,
                    "BACK_AT": "1",
                    "SLOW": "0",
                    "LOOPS_FOR": "1000",
                    "FINISHED": "2026-01-01T02:00:00.1Z",
                    "ERROR": "",
                    "LOCK": str(self.start_lock),
                    "FREE": str(self.free),
                    **(
                        {"AUTOMATIC_UPDATES": "1"}
                        if updates
                        else {"AUTOMATIC_UPDATES": "0", "START_CONTAINERS": "1"}
                    ),
                    **env,
                },
                stdout=output,
                stderr=subprocess.DEVNULL,
                timeout=60,
                check=False,
            )
        self.said = self.output.read_text()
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

    def test_a_mastercontainer_that_starts_again_never_stops_the_suite_the_night_started(
        self,
    ):
        self.night(WATCHTOWER="1")
        self.assertIn(
            "StopContainers", self.steps(self.night(DIES="StartAndUpdateContainers"))
        )
        self.assertEqual(
            self.steps(self.night()),
            [
                "UpdateMastercontainer",
                "PullContainerImages",
                "StartAndUpdateContainers",
                "BackupNotification",
            ],
        )

    def test_the_night_goes_on_without_a_suite_that_does_not_answer(self):
        """Apache's before the backup, Nextcloud's after it, which would keep the next nights from coming. AIO names no
        suite to ask here, so Nextcloud's container is waited for."""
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
                answering = self.night(BORG_EXIT=borg_exit, FACTS="")
                self.assertEqual(
                    self.night(
                        RUNNING="\n".join(running),
                        SILENT=silent,
                        UPDATING=updating,
                        BORG_EXIT=borg_exit,
                        FACTS="",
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

    # What the maintenance page says, and the one restart.

    def shown(self):
        return json.loads(self.state.read_text())["state"]

    def waits(self):
        return len(self.waited.read_text().split())

    def test_the_page_says_the_night_is_at_work_until_the_suite_answers(self):
        before = int(time.time())
        self.assertEqual(
            self.night(SLOW="3", DIES="CreateBackup"),
            ["CreateBackup locked failed= held="],
        )
        told = json.loads(self.state.read_text())
        self.assertEqual(told["state"], "night")
        self.assertTrue(before <= told["since"] <= time.time())
        self.lock.unlink()
        self.night(SLOW="3")
        self.assertEqual(
            self.page.read_text().splitlines(),
            [
                "CreateBackup night",
                "UpdateMastercontainer night",
                "PullContainerImages night",
                "StartAndUpdateContainers night",
                "BackupNotification ",
            ],
        )
        self.assertEqual(self.waits(), 3)
        self.assertFalse(self.state.exists())

    def test_the_new_mastercontainer_keeps_the_hour_the_night_began(self):
        self.night(WATCHTOWER="1")
        began = '{"state":"night","since":1}'
        self.state.write_text(began)
        self.night(DIES="UpdateMastercontainer")
        self.assertEqual(self.state.read_text(), began)
        self.state.unlink()  # a mastercontainer that told the page nothing
        self.night(DIES="UpdateMastercontainer")
        self.assertEqual(self.shown(), "night")

    def test_a_run_that_starts_nothing_leaves_the_page_no_state(self):
        self.night(AUTOMATIC_UPDATES="0")
        self.assertEqual(self.page.read_text(), "CreateBackup night\n")
        self.assertFalse(self.state.exists())
        self.state.write_text('{"state":"failed","since":1}')
        self.night(DAILY_BACKUP="0", AUTOMATIC_UPDATES="0", CHECK_BACKUP="1")
        self.assertEqual(self.page.read_text(), "CheckBackup failed\n")
        self.assertEqual(self.shown(), "failed")

    RESTART = ("StartAndUpdateContainers", "StopContainers", "StartAndUpdateContainers")

    def assert_one_restart(self, page):
        self.assertEqual(self.said.count("Restarting the suite, once"), 1, self.said)
        self.assertEqual(
            self.page.read_text().splitlines()[3:],
            [
                f"{self.RESTART[0]} night",
                f"{self.RESTART[1]} restarting",
                f"{self.RESTART[2]} restarting",
                f"BackupNotification {page}",
            ],
        )
        self.assertFalse(self.lock.exists())

    def test_a_container_that_stands_still_has_the_suite_restarted_once(self):
        for name in ("caddy", "apache", "nextcloud"):
            with self.subTest(name):
                self.assertEqual(
                    [line.split()[1] for line in self.night(STANDS=name, BACK_AT="2")],
                    ["locked"] * 6 + ["unlocked"],
                )
                self.assert_one_restart("")
                self.assertEqual(self.waits(), 1)
                self.assertFalse(self.state.exists())

    def test_a_suite_that_stays_down_is_restarted_once_and_the_page_says_so(self):
        """Nextcloud's container is not waited for again before the notice."""
        for failure, waits in (
            ({"STANDS": "nextcloud"}, 2),
            ({"LOOPS": "nextcloud"}, 18),
            ({}, 240),  # nothing explains it: an hour each time
        ):
            with self.subTest(failure):
                running = {"RUNNING": "nextcloud-aio-nextcloud", "SILENT": "1000"}
                self.night(BACK_AT="9", **failure, **running)
                self.assert_one_restart("failed")
                self.assertEqual(self.waits(), waits)
                self.assertEqual(self.shown(), "failed")

    def test_a_suite_that_is_still_starting_is_left_to_finish(self):
        for name, slow in (
            ("a long upgrade", {"SLOW": "119", "SILENT": "118"}),
            (
                "another container failed meanwhile",
                {
                    "SLOW": "40",
                    "SILENT": "41",
                    "STANDS": "whiteboard",
                    "FIXED_AT": "9",
                },
            ),
            (
                "restarts that ended",
                {"SLOW": "40", "LOOPS": "nextcloud", "LOOPS_FOR": "4", "FIXED_AT": "9"},
            ),
        ):
            with self.subTest(name):
                self.night(**slow)
                self.assertNotIn("Restarting the suite", self.said)
                self.assertEqual(self.waits(), int(slow["SLOW"]))
                self.assertFalse(self.state.exists())

    def test_the_address_container_the_suite_opens_without_never_counts(self):
        facts = FACTS + "container=nextcloud-aio-address\n"
        for name, failure in (
            ("no image", {"ERROR": "no such image"}),
            ("somebody stopped it", {"FINISHED": "2999-01-01T02:00:00Z"}),
        ):
            with self.subTest(name):
                self.night(
                    FACTS=facts, STANDS="address", FIXED_AT="9", SLOW="4", **failure
                )
                self.assertNotIn("Restarting the suite", self.said)
                self.assertEqual(self.waits(), 4, self.said)

    def test_an_update_of_nextcloud_is_never_cut_by_the_restart(self):
        """Whatever failed meanwhile, the restart waits for the update to end, and the hour without an answer counts from
        the last look that found one; after six hours in all the night goes on without a restart."""
        redis, loops = {"STANDS": "redis"}, {"LOOPS": "nextcloud"}
        for failure, updating, waited, restarts in (
            (redis, "50", 51, 1),
            (loops, "50", 59, 1),
            ({}, "130", 249, 1),
            ({}, "700", 720, 0),
            (redis, "2000", 720, 0),
        ):
            with self.subTest((failure, updating)):
                self.night(BACK_AT="2", SILENT="2000", UPDATING=updating, **failure)
                self.assertEqual(
                    self.said.count("Restarting the suite, once"), restarts
                )
                self.assertEqual(self.waits(), waited, self.said)
                self.assertEqual(self.state.exists(), not restarts)
                self.assertFalse(self.lock.exists())
        self.assertEqual(self.shown(), "night")
        self.night(UPDATING="130", SLOW="135", SILENT="134")
        self.assertNotIn("Restarting the suite", self.said)
        self.assertEqual(self.waits(), 135)
        self.assertFalse(self.state.exists())

    def test_a_suite_somebody_stopped_stays_stopped(self):
        """Stopped after the night's start: Docker itself starts a container that ends on its own again."""
        for name in ("nextcloud", "apache"):
            with self.subTest(name):
                steps = self.steps(
                    self.night(
                        STANDS=name, FINISHED="2999-01-01T02:00:00Z", BACK_AT="9"
                    )
                )
                self.assertNotIn("StopContainers", steps)
                self.assertEqual(steps.count("StartAndUpdateContainers"), 1)
                self.assertFalse(self.state.exists())
        self.night(
            STANDS="apache",
            FINISHED="2999-01-01T02:00:00Z",
            ERROR="could not select device driver",
            BACK_AT="2",
        )
        self.assert_one_restart("")

    def test_the_night_waits_for_whoever_stops_and_starts_the_suite(self):
        """The boot service or the repair command, which hold the same lock while they do."""
        steps = self.night()
        self.output.write_text("")
        with self.start_lock.open() as held, ThreadPoolExecutor() as pool:
            fcntl.flock(held, fcntl.LOCK_EX)
            night = pool.submit(self.night)
            deadline = time.monotonic() + 30
            while "Waiting for the suite's other start" not in self.output.read_text():
                if night.done() or time.monotonic() > deadline:
                    self.fail(f"the night did not wait: {self.journal.read_text()}")
                time.sleep(0.01)
            self.assertEqual(self.journal.read_text(), "")
            fcntl.flock(held, fcntl.LOCK_UN)
            self.assertEqual(night.result(), steps)

    def test_nobody_else_stops_or_starts_the_suite_until_the_night_brought_it_back(
        self,
    ):
        steps = self.steps(self.night(STANDS="apache", BACK_AT="2"))
        self.assertEqual(steps[-4:-1], list(self.RESTART))
        self.assertEqual(self.free.read_text().split(), ["BackupNotification"])

    def test_what_nextcloud_needs_to_start_counts_while_it_starts(self):
        for name in ("database", "redis"):
            with self.subTest(name):
                self.night(STANDS=name, BACK_AT="2", SILENT="1000")
                self.assert_one_restart("")
                self.assertEqual(self.waits(), 1)

    def test_a_mastercontainer_that_starts_again_half_way_restarts_no_second_time(self):
        for hours in (0, 2):
            with self.subTest(hours):
                self.night(STANDS="apache", BACK_AT="9", DIES="StopContainers")
                ago = time.time() - hours * 3600
                os.utime(self.lock, (ago, ago))
                steps = self.steps(self.night(STANDS="apache", BACK_AT="9"))
                self.assertNotIn("StopContainers", steps)
                self.assertEqual("CreateBackup" in steps, hours == 2)
                self.assertEqual(self.shown(), "failed")
                self.assertFalse(self.lock.exists())
        # The second mastercontainer's backup fails, which removes the lock file, and it ends while it waits.
        self.night(STANDS="apache", BACK_AT="9", DIES="StopContainers")
        ago = time.time() - 2 * 3600
        os.utime(self.lock, (ago, ago))
        (self.root / "sleep").write_text(SLEEP + 'kill "$PPID"\n')
        self.night(STANDS="apache", BACK_AT="9", BORG_EXIT="1")
        self.assertEqual(self.waits(), 1)
        self.assertIn("restarted", self.lock.read_text().splitlines())
        (self.root / "sleep").write_text(SLEEP)
        steps = self.steps(self.night(STANDS="apache", BACK_AT="9"))
        self.assertNotIn("StopContainers", steps)
        self.assertEqual(self.shown(), "failed")
        self.night(STANDS="apache", BACK_AT="2")  # the next night has its own
        self.assert_one_restart("")

    def test_the_restart_of_a_night_without_a_backup_updates_nothing(self):
        self.assertEqual(
            self.night(BORG_EXIT="1", STANDS="apache", BACK_AT="2")[1:],
            [
                "StartContainers unlocked failed=1 held=1",
                "StopContainers locked failed=1 held=1",
                "StartContainers unlocked failed=1 held=1",
                "BackupNotification unlocked failed=1 held=1",
            ],
        )

    def test_a_front_that_cannot_be_told_changes_nothing_of_the_night(self):
        healthy = self.night()
        self.assertEqual(self.night(FRONT_GONE="1"), healthy)
        self.assertIn("could not be told", self.said)

    def test_a_suite_without_the_front_is_left_as_it_started(self):
        for facts in ("", FACTS.replace("container=nextcloud-aio-caddy\n", "")):
            with self.subTest(facts):
                self.night(FACTS=facts, BACK_AT="9")
                self.assertNotIn("Restarting the suite", self.said)
                self.assertFalse(self.state.exists())

    def test_between_nights_the_page_loses_its_state_once_the_suite_answers(self):
        (self.config / "data/daily_backup_time").write_text("never\n")
        # cron.sh's first wait is when the state, and by hand a night's lock file, appear; its second one ends the test.
        (self.root / "sleep").write_text(
            """#!/bin/sh
[ ! -s "$WAITED" ] || { kill "$PPID"; exit; }
echo "$1" >> "$WAITED"
echo '{"state":"failed","since":1}' > "$FRONT_DATA/aps-night.json"
[ -z "$BY_HAND" ] || touch "$CONFIG/data/daily_backup_running"
"""
        )
        for name, env, kept in (
            ("the suite is still down", {"BACK_AT": "1"}, True),
            ("a night run by hand", {"BACK_AT": "0", "BY_HAND": "1"}, True),
            ("somebody repaired it", {"BACK_AT": "0"}, False),
        ):
            with self.subTest(name):
                self.lock.unlink(missing_ok=True)
                self.assertEqual(self.night(script="cron.sh", **env), [])
                self.assertEqual(self.state.exists(), kept)


if __name__ == "__main__":
    unittest.main()
