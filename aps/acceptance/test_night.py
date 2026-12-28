# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""AIO's nightly job (Containers/mastercontainer/daily-backup.sh, with suite-back.sh and release-before.sh) with docker,
curl, nc, su-exec and sleep stood in: each PHP step it would run is written to a journal, so the tests read what the
night did, in order, and what the maintenance page said at each step. Docker's containers and images are a made-up
server's (SERVER), which the steps of an update change as AIO's do."""

import contextlib
import fcntl
import json
import os
import re
import subprocess
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

MASTER = Path(__file__).resolve().parents[2] / "Containers/mastercontainer"
MASTER_NAME = "nextcloud-aio-mastercontainer"
SUITE = ("caddy", "apache", "nextcloud", "database", "redis", "whiteboard")
FACTS = "domain=cesfam.example\n" + "".join(
    f"container=nextcloud-aio-{name}\n" for name in SUITE
)
# RUNNING names the containers that run, if any, and the file $ALSO_RUNNING more of them, which a test changes while the
# night runs. The night's own backup container never runs, and ends with BORG_EXIT. Nextcloud
# updates itself for the first UPDATING waits. Of the suite, until its start number FIXED_AT (BACK_AT when unset), the
# container STANDS stands still since FINISHED, with ERROR when Docker could not start it, and LOOPS restarts after every
# wait, up to LOOPS_FOR times. What it runs on the server itself goes to $ON_HOST. The front's /data is the folder $FRONT_DATA, unless FRONT_GONE.
DOCKER = """#!/bin/sh
waits="$(wc -l < "$WAITED")"
broken() { [ "$(grep -c ^Start "$JOURNAL")" -lt "${FIXED_AT:-$BACK_AT}" ]; }
case "$*" in
  "ps --all "* | "container inspect "* | "image "* | "tag "* | "create "* | "rm "*)
    [ ! -e "$STATE" ] || exec python3 -IS "$SERVER" "$@" ;;
  "run "*) echo "$*" >> "$ON_HOST" ;;
  "exec nextcloud-aio-nextcloud pgrep -f /data/update.log|occ (upgrade|app:update)") [ "$waits" -lt "$UPDATING" ] ;;
  exec*) [ -z "$FRONT_GONE" ] || exit 1
    script="$(printf %s "$5" | sed "s|/data/|$FRONT_DATA/|g")"; exec sh -c "$script" sh "$7" ;;
  *"{{.State.Error}} nextcloud-aio-$STANDS") broken && echo "exited 0 $FINISHED $ERROR" || echo "running 0 0001 " ;;
  *"{{.State.Error}} nextcloud-aio-$LOOPS")
    broken && echo "running $((waits < LOOPS_FOR ? waits : LOOPS_FOR)) 0001 " || echo "running 0 0001 " ;;
  *"{{.State.Error}} "*) echo "running 7 0001 " ;;
  *nextcloud-aio-borgbackup*ExitCode*) echo "$BORG_EXIT" ;;
  "ps --format {{.Names}}") echo "$RUNNING"; cat "$ALSO_RUNNING" ;;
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
# $ROOM GB are free on every disk.
DF = """#!/bin/sh
printf 'Filesystem\\n/dev/sda1 0 0 %s 0%% /\\n' "$((ROOM * 1048576))"
"""
SYNC = """#!/bin/sh
exit "$UNWRITTEN"
"""
SLEEP = """#!/bin/sh
echo "$1" >> "$WAITED"
"""
# The same, ending cron.sh at the last wait of its round.
ONE_ROUND = """#!/bin/sh
[ "$1" != 60 ] || { kill "$PPID"; exit; }
"""
# Each PHP step by name, with what the notice is told and whether the night's lock file is there; in $PAGE, with what the
# maintenance page reads then; in $FREE, each step at which another could take the lock of the suite's stops and starts.
# The channel's digest is the server's to say, unless OFFLINE.
# UNPULLED is a mastercontainer whose newer image could not be downloaded.
# WATCHTOWER=1 ends the script at the mastercontainer's update, as its recreation does, and
# DIES at the step it names.
SU_EXEC = """#!/bin/sh
shift
[ "$1" = php ] || exec "$@"
step="$(basename "$2" .php)"
[ "$step" != facts ] || { printf %s "$FACTS"; exit; }
[ "$step" != ChannelDigest ] || { [ -z "$OFFLINE" ] || exit 1; exec python3 -IS "$SERVER" channel "$3:$4"; }
! flock -n "$LOCK" true || echo "$step" >> "$FREE"
echo "$step $(sed 's/.*"state":"//; s/".*//' "$FRONT_DATA/aps-night.json" 2> /dev/null)" >> "$PAGE"
lock=unlocked; [ ! -e "$CONFIG/data/daily_backup_running" ] || lock=locked
echo "$step $lock failed=${BACKUP_FAILED:-} held=${UPDATE_HELD_BACK:-}" >> "$JOURNAL"
[ ! -e "$STATE" ] || python3 -IS "$SERVER" step "$step"
[ "$step" != "$DIES" ] || kill "$PPID"
[ "$step" != CreateBackup ] || exit "${BACKUP_STEP:-0}"
[ "$step" != ApplyComponents ] || exit "${APPLY_STEP:-0}"
[ "$step" != StartContainers ] || exit "${START_STEP:-0}"
[ "$step $WATCHTOWER" != "UpdateMastercontainer 1" ] || kill "$PPID"
"""
# A server's containers, its images with their references, and what each step of the night does to them, in $STATE:
# containers {name: {"ref", "id", "running"}}, images {id: {"refs", "version", "labelled"}}, the releases' images and the
# release the channel names. As Docker keeps images in containerd: an image goes only once nothing refers to it.
SERVER = r"""
import json, os, re, sys
from pathlib import Path

file = Path(os.environ["STATE"])
state = json.loads(file.read_text())
containers, images = state["containers"], state["images"]
args = sys.argv[1:]
digest = lambda image: image.replace("master", "served")  # the registry's, not the image's id
option = lambda name: args[args.index(name) + 1] if name in args else ""


def shown(template, fields):
    for field, value in fields.items():
        template = template.replace("{{" + field + "}}", str(value))
    assert "{{" not in template, template
    return template


def container(name):
    return {
        ".Names": name,
        "slice .Name 1": name,
        ".Config.Image": containers[name]["ref"],
        ".Image": containers[name]["id"],
    }


def pull(name):
    ref, image = state["releases"][state["pins"]][name]
    images.setdefault(image, {"refs": [], "version": state["pins"], "labelled": "speech" not in name})
    images[image]["refs"] = sorted({*images[image]["refs"], ref})
    return {"ref": ref, "id": image, "running": True}


def suite():
    return [each for each in state["releases"][state["pins"]] if each not in (MASTER, "nextcloud-aio-borgbackup")]


def step(name):
    if name == "CreateBackup":
        list_ = Path(os.environ["CONFIG"], "data/backup_archives.list")
        if os.environ["BORG_EXIT"] == "0":
            state["night"] += 1
            with list_.open("a") as out:
                name = f"202601{state['night']:02}_020000-nextcloud-aio"
                out.write("\n" if os.environ["UNLISTED"] else f"{name},Thu, 2026-01-{state['night']:02} 02:00:00\n")
        for each in containers.values():
            each["running"] = False
        containers["nextcloud-aio-borgbackup"] = {**pull("nextcloud-aio-borgbackup"), "running": False}
        containers[MASTER]["running"] = True
    elif name == "UpdateMastercontainer" and not os.environ["UNPULLED"]:
        state["pins"] = state["channel"]
        old = containers[MASTER]["id"]
        for image in images.values():
            image["refs"] = [ref for ref in image["refs"] if ref != MASTER_REF]
        containers[MASTER] = pull(MASTER)
        # Watchtower's cleanup, by force: only a container that has the old image keeps it
        if all(each["id"] != old for each in containers.values()):
            del images[old]
    elif name == "PullContainerImages":
        for each in suite():
            pull(each)
    elif name == "StartAndUpdateContainers":
        for each in suite()[: int(os.environ["STARTED"])]:
            containers[each] = pull(each)


MASTER = "nextcloud-aio-mastercontainer"
MASTER_REF = "ghcr.io/ours/mastercontainer:stable"
if args[0] == "step":
    step(args[1])
elif args[0] == "channel":
    ref, image = state["releases"][state["channel"]][MASTER]
    print(digest(image) if args[1] == ref else sys.exit(f"no such tag: {args[1]}"))
elif args[0] == "ps":
    wanted = option("--filter").removeprefix("name=")
    for name, each in containers.items():
        if re.search(wanted, name):
            print(each["id"][:7] + name if "--quiet" in args else shown(option("--format"), container(name)))
elif args[:2] == ["container", "inspect"]:
    for name in args[4:]:
        print(shown(option("--format"), container(name[name.index("sha256:") + 7 :] if "sha256:" in name else name)))
elif args[:2] == ["image", "inspect"]:
    label = 'index .Config.Labels "org.opencontainers.image.version"'
    digests = f"[{MASTER_REF.rpartition(':')[0]}@{digest(args[-1])}]"
    print(shown(option("--format"), {label: images[args[-1]]["version"], ".RepoDigests": digests}))
elif args[:2] == ["image", "ls"]:
    for image, each in images.items():
        if option("--filter") and not each["labelled"]:
            continue
        for ref in each["refs"]:
            tag = "<none>" if "@" in ref else ref.rpartition(":")[2]
            print(image if "--quiet" in args else shown(option("--format"), {".ID": image, ".Tag": tag}))
elif args[:2] == ["image", "rm"]:
    for image in args[3:]:
        if any(each["id"] == image and each["running"] for each in containers.values()):
            sys.exit(f"conflict: unable to delete {image}")
        del images[image]
elif args[0] == "tag":
    images[args[1]]["refs"].append(args[2])
elif args[0] == "create":
    containers[option("--name")] = {"ref": args[-1], "id": args[-1], "running": False}
elif args[0] == "rm":
    containers.pop(args[-1], None)
file.write_text(json.dumps(state))
"""


class Job(unittest.TestCase):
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
            ("df", DF),
            ("sync", SYNC),
        ):
            (self.root / name).write_text(text)
            (self.root / name).chmod(0o755)
        for script in MASTER.glob("*.sh"):
            (self.root / script.name).write_text(
                script.read_text()
                .replace("/mnt/docker-aio-config", str(self.config))
                .replace("/mnt/suite-caddy", str(self.front))
                .replace("source /", f"source {self.root}/")
                .replace("bash /", f"bash {self.root}/")
            )
        self.journal = self.root / "journal"
        self.waited = self.root / "waited"
        self.page = self.root / "page"
        self.free = self.root / "free"
        self.on_host = self.root / "on-host"
        self.start_lock = self.root / "suite-back.sh"
        self.output = self.root / "output"
        self.also_running = self.root / "also-running"
        self.also_running.write_text("")
        (self.root / "server.py").write_text(SERVER)

    def night(self, updates=True, script="daily-backup.sh", **env):
        """The steps one run of the job takes, as cron.sh starts it."""
        for record in (
            self.journal,
            self.waited,
            self.page,
            self.free,
            self.on_host,
        ):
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
                    "ALSO_RUNNING": str(self.also_running),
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
                    "SERVER": str(self.root / "server.py"),
                    "STATE": str(self.root / "server.json"),
                    "STARTED": "99",
                    "ROOM": "50",
                    "UNWRITTEN": "0",
                    "UNLISTED": "",
                    "OFFLINE": "",
                    "UNPULLED": "",
                    "LOCK": str(self.start_lock),
                    "FREE": str(self.free),
                    "ON_HOST": str(self.on_host),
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

    def between_nights(self, **env):
        """cron.sh's first two looks between nights: at its first wait the page's state appears, unless NO_STATE, and
        BY_HAND a night's lock file; its second one ends the run."""
        (self.config / "data/daily_backup_time").write_text("never\n")
        self.lock.unlink(missing_ok=True)
        self.state.unlink(missing_ok=True)
        (self.root / "sleep").write_text(
            """#!/bin/sh
[ ! -s "$WAITED" ] || { kill "$PPID"; exit; }
echo "$1" >> "$WAITED"
[ -n "$NO_STATE" ] || echo '{"state":"failed","since":1}' > "$FRONT_DATA/aps-night.json"
[ -z "$BY_HAND" ] || touch "$CONFIG/data/daily_backup_running"
"""
        )
        return self.night(script="cron.sh", **env)

    def steps(self, journal):
        return [line.split()[0] for line in journal]

    def held_back(self):
        """When each night's update waited for a good backup, as the place's history reads it, oldest first."""
        noted = self.config / "release-before/held-back"
        return [int(at) for at in noted.read_text().split()] if noted.exists() else []


class Night(Job):
    def test_an_update_drops_the_hosts_timer_for_the_store_apps_before_the_suite_starts(
        self,
    ):
        self.night(DIES="StartAndUpdateContainers")
        self.assertEqual(
            [
                "disable --now aps-apps.timer",
                "stop aps-apps.service",
                "daemon-reload",
            ],
            re.findall(r"systemctl ([^;\n]+)", self.on_host.read_text()),
        )
        for unit in ("service", "timer"):
            self.assertIn(
                f"/etc/systemd/system/aps-apps.{unit}", self.on_host.read_text()
            )

    def test_a_night_that_updates_nothing_leaves_the_hosts_timer(self):
        """The suite it starts may be the one from before the suite app updated the store's apps."""
        for night in ({"updates": False}, {"BORG_EXIT": "1"}):
            with self.subTest(night):
                self.night(**night)
                self.assertEqual("", self.on_host.read_text())

    def test_a_good_backup_comes_before_every_update(self):
        self.assertEqual(
            self.steps(self.night()),
            [
                "CreateBackup",
                "ApplyComponents",
                "UpdateMastercontainer",
                "PullContainerImages",
                "StartAndUpdateContainers",
                "BackupNotification",
            ],
        )

    def test_a_failed_backup_updates_nothing_and_says_so(self):
        came_back = [
            "StartContainers unlocked failed=1 held=1",
            "BackupNotification unlocked failed=1 held=1",
        ]
        self.assertEqual(
            self.night(BORG_EXIT="1"),
            [
                "CreateBackup locked failed= held=",
                "ApplyComponents locked failed=1 held=",
                *came_back,
            ],
        )
        self.assertNotIn("they wait for the next night", self.said)
        # A container may still run: the components chosen wait.
        self.assertEqual(
            self.night(BACKUP_STEP="255"),
            ["CreateBackup locked failed= held=", *came_back],
        )
        self.assertIn("they wait for the next night", self.said)

    def test_a_component_that_cannot_be_turned_on_or_off_tonight_waits_and_the_suite_starts(
        self,
    ):
        for updates in (True, False):
            with self.subTest(updates=updates):
                self.assertEqual(
                    self.steps(self.night(updates=updates)),
                    self.steps(self.night(updates=updates, APPLY_STEP="255")),
                )
                self.assertIn("they wait for the next night", self.said)

    def test_a_backup_check_turns_no_component_on_or_off(self):
        steps = self.steps(self.night(DAILY_BACKUP="0", CHECK_BACKUP="1"))
        self.assertIn("CheckBackup", steps)
        self.assertNotIn("ApplyComponents", steps)

    def test_each_night_held_back_by_its_backup_is_noted_and_no_other(self):
        self.night()
        self.night(updates=False, BORG_EXIT="1")
        self.night(BORG_EXIT="1", START_STEP="255")  # it updated after all
        self.assertEqual([], self.held_back())
        began = int(time.time())
        self.night(BORG_EXIT="1")
        (at,) = self.held_back()
        self.assertTrue(began <= at <= time.time(), at)
        self.night()
        self.assertEqual([at], self.held_back())

    def test_the_last_fifty_nights_held_back_are_kept(self):
        noted = self.config / "release-before/held-back"
        noted.parent.mkdir()
        for before, kept in ((49, 50), (50, 50)):
            with self.subTest(before=before):
                noted.write_text("".join(f"{at}\n" for at in range(before)))
                self.night(BORG_EXIT="1")
                held = self.held_back()
                self.assertEqual(kept, len(held))
                self.assertEqual(before - 1, held[-2])

    def test_a_failed_backup_whose_images_are_missing_pulls_them_and_starts(self):
        self.assertEqual(
            self.night(BORG_EXIT="1", START_STEP="255")[2:],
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
            self.night(updates=False, BORG_EXIT="1")[2:],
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
            ["CreateBackup", "ApplyComponents", "UpdateMastercontainer"],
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
            [
                "CreateBackup",
                "ApplyComponents",
                "StartContainers",
                "BackupNotification",
            ],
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
                "ApplyComponents night",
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
        self.assertEqual(
            self.page.read_text(), "CreateBackup night\nApplyComponents night\n"
        )
        self.assertFalse(self.state.exists())
        self.state.write_text('{"state":"failed","since":1}')
        self.night(DAILY_BACKUP="0", AUTOMATIC_UPDATES="0", CHECK_BACKUP="1")
        self.assertEqual(self.page.read_text(), "CheckBackup failed\n")
        self.assertEqual(self.shown(), "failed")

    RESTART = ("StartAndUpdateContainers", "StopContainers", "StartAndUpdateContainers")

    def assert_one_restart(self, page):
        self.assertEqual(self.said.count("Restarting the suite, once"), 1, self.said)
        self.assertEqual(
            self.page.read_text().splitlines()[4:],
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
                    ["locked"] * 7 + ["unlocked"],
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

    def until_it_says(self, night, said):
        deadline = time.monotonic() + 30
        while said not in self.output.read_text():
            if night.done() or time.monotonic() > deadline:
                self.fail(f"the night did not wait: {self.journal.read_text()}")
            time.sleep(0.01)

    @contextlib.contextmanager
    def waiting_night(self):
        """A night that waits for whoever has the suite: its steps to come, and the held lock, to free."""
        self.output.write_text("")
        with self.start_lock.open() as held, ThreadPoolExecutor() as pool:
            fcntl.flock(held, fcntl.LOCK_EX)
            night = pool.submit(self.night)
            self.until_it_says(night, "Waiting for the suite's other start")
            yield night, held

    def test_the_night_waits_for_whoever_stops_and_starts_the_suite(self):
        """The boot service or the repair command, which hold the same lock while they do."""
        steps = self.night()
        with self.waiting_night() as (night, held):
            self.assertEqual(self.journal.read_text(), "")
            fcntl.flock(held, fcntl.LOCK_UN)
            self.assertEqual(night.result(), steps)

    def test_a_night_that_waited_for_the_page_waits_for_the_container_the_page_started(
        self,
    ):
        """The page's button frees the suite once its container has started: a backup, a restore or an update."""
        steps = self.night()
        self.assertEqual(steps[0].split()[0], "CreateBackup")
        for name in ("borgbackup", "watchtower"):
            with self.subTest(name), self.waiting_night() as (night, held):
                self.also_running.write_text(f"nextcloud-aio-{name}\n")
                try:
                    fcntl.flock(held, fcntl.LOCK_UN)
                    self.until_it_says(night, f"Waiting for {name} to stop")
                    self.assertEqual(self.journal.read_text(), "")
                finally:  # or the night never ends
                    self.also_running.write_text("")
                self.assertEqual(night.result(), steps)

    def test_nobody_else_stops_or_starts_the_suite_until_the_night_brought_it_back(
        self,
    ):
        for failed, restart in (
            ("0", list(self.RESTART)),
            # without its backup the night starts it with no lock file
            ("1", ["StartContainers", "StopContainers", "StartContainers"]),
        ):
            with self.subTest(failed):
                steps = self.steps(
                    self.night(BORG_EXIT=failed, STANDS="apache", BACK_AT="2")
                )
                self.assertEqual(steps[-4:-1], restart)
                self.assertEqual(self.free.read_text().split(), ["BackupNotification"])

    def test_the_night_the_one_command_leaves_is_whole_and_begins_at_once(self):
        """A newer install command leaves the night's lock file, empty, and starts the mastercontainer again: before any
        wait for the hour the night has the suite, from its backup to its end."""
        (self.config / "data/daily_backup_time").write_text("never\n\n")
        (self.root / "sleep").write_text(ONE_ROUND + 'echo "$1" >> "$WAITED"\n')
        self.lock.write_text("")
        journal = self.night(script="cron.sh")
        self.assertEqual(
            self.steps(journal)[:6],
            [
                "CreateBackup",
                "ApplyComponents",
                "UpdateMastercontainer",
                "PullContainerImages",
                "StartAndUpdateContainers",
                "BackupNotification",
            ],
        )
        self.assertIn("locked", journal[0])
        self.assertEqual(self.free.read_text().split()[0], "BackupNotification")
        self.assertFalse(self.lock.exists())

    def test_a_night_without_a_backup_cut_in_its_start_holds_nobody(self):
        steps = self.steps(self.night(BORG_EXIT="1", DIES="StartContainers"))
        self.assertEqual(steps, ["CreateBackup", "ApplyComponents", "StartContainers"])
        self.assertFalse(self.lock.exists())
        with self.start_lock.open() as suite:
            fcntl.flock(suite, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_whoever_asks_for_the_suite_reads_that_the_night_has_it(self):
        self.night()
        self.assertEqual(
            (self.config / "data/suite-holder").read_text(),
            "la copia de seguridad y la actualización nocturnas\n",
        )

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
            self.night(BORG_EXIT="1", STANDS="apache", BACK_AT="2")[2:],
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
        for name, env, kept in (
            ("the suite is still down", {"BACK_AT": "1"}, True),
            ("a night run by hand", {"BACK_AT": "0", "BY_HAND": "1"}, True),
            ("somebody repaired it", {"BACK_AT": "0"}, False),
        ):
            with self.subTest(name):
                self.assertEqual(self.between_nights(**env), [])
                self.assertEqual(self.state.exists(), kept)

    def test_the_night_follows_the_pause_as_it_stands_when_it_begins(self):
        """cron.sh waits up to a day for the night: a pause or its end chosen meanwhile counts that same night. With the
        daily backup turned off meanwhile, which removes AIO's switch, the night still copies and updates nothing."""
        switch = self.config / "data/daily_backup_time"
        # cron.sh's first wait is when the administrator changes AIO's switch and the night's hour comes; its last ends
        # the test.
        (self.root / "sleep").write_text(
            ONE_ROUND
            + """if [ ! -s "$WAITED" ]; then
  touch "$CONFIG/now"
  printf 'never\\n%s\\n' "$CHOSEN" > "$CONFIG/data/daily_backup_time"
  [ "$CHOSEN" != off ] || rm "$CONFIG/data/daily_backup_time"
fi
echo "$1" >> "$WAITED"
"""
        )
        (self.root / "date").write_text(
            """#!/bin/sh
[ "$*" != "+%H:%M" ] || [ ! -e "$CONFIG/now" ] || { echo never; exit; }
PATH=/usr/bin:/bin exec date "$@"
"""
        )
        (self.root / "date").chmod(0o755)
        paused, on = "automaticUpdatesAreNotEnabled", ""
        for name, before, chosen, updates in (
            ("paused in the day", on, paused, False),
            ("resumed in the day", paused, on, True),
            ("paused, daily backup turned off in the day", paused, "off", False),
        ):
            with self.subTest(name):
                (self.config / "now").unlink(missing_ok=True)
                switch.write_text(f"never\n{before}\n")
                steps = self.steps(self.night(script="cron.sh", CHOSEN=chosen))
                self.assertIn("CreateBackup", steps)
                self.assertEqual("UpdateMastercontainer" in steps, updates)
                self.assertEqual("StartAndUpdateContainers" in steps, updates)
                self.assertEqual("StartContainers" in steps, not updates)


def release(number, database=1):
    """The image of each container in the made-up release v<number>, by its container."""
    images = {
        "mastercontainer": (f"master{number}", ":stable"),
        "borgbackup": (f"borg{number}", None),
        "database": (f"database{database}", None),
        "nextcloud": (f"nextcloud{number}", None),
        "speech": (f"speech{number}", None),
    }
    return {
        f"nextcloud-aio-{name}": [
            f"ghcr.io/ours/{name}{tag or f'@sha256:{image:0<64}'}",
            f"sha256:{image:0<64}",
        ]
        for name, (image, tag) in images.items()
    }


class ReleaseBefore(Job):
    """What a server on v1 remembers of it, and the images it has, through nights on a channel that moves on."""

    V1, V2, V3 = release(1), release(2), release(3, database=3)

    def setUp(self):
        super().setUp()
        self.record = self.config / "release-before/record"
        self.server = self.root / "server.json"
        self.archives = self.config / "data/backup_archives.list"
        images = {}
        for ref, image in self.V1.values():
            images[image] = {"refs": [ref], "version": "v1"}
            images[image]["labelled"] = "speech" not in ref
        containers = {
            name: {"ref": ref, "id": image, "running": True}
            for name, (ref, image) in self.V1.items()
        }
        self.write_server(
            releases={"v1": self.V1, "v2": self.V2, "v3": self.V3},
            containers=containers,
            images=images,
            pins="v1",
            channel="v2",
            night=0,
        )

    def write_server(self, **changes):
        state = json.loads(self.server.read_text()) if self.server.exists() else {}
        self.server.write_text(json.dumps({**state, **changes}))

    def update(self, channel, **env):
        """A night on the channel, in the two mastercontainers it takes."""
        self.write_server(channel=channel)
        self.night(WATCHTOWER="1")
        self.night(**env)

    def hours_pass(self):
        ago = time.time() - 2 * 3600
        os.utime(self.lock, (ago, ago))

    def remembered(self):
        lines = [line.split("=", 1) for line in self.record.read_text().splitlines()]
        images = [value.split() for key, value in lines if key == "image"]
        rest = {key: value for key, value in lines if key != "image"}
        return {**rest, "images": {name: [ref, image] for name, ref, image in images}}

    def assert_remembers(self, version, images, night, **more):
        self.assertEqual(
            self.remembered(),
            {
                "release": version,
                "backup": f"202601{night:02}_020000-nextcloud-aio",
                "images": images,
                **more,
            },
            self.said,
        )

    def assert_server_has(self, running, before=None):
        """The images of the release that runs and of the one before it, and no other. The running one's Borg comes with
        its first backup."""
        images = set(json.loads(self.server.read_text())["images"])
        wanted = {
            image for each in (running, before or {}) for _, image in each.values()
        }
        borg = {running["nextcloud-aio-borgbackup"][1]} if before else set()
        self.assertEqual(images - borg, wanted - borg, self.said)

    def test_an_update_leaves_the_release_before_it_with_that_night_s_backup(self):
        self.update("v2")
        self.assert_remembers("v1", self.V1, 1)
        self.assert_server_has(self.V2, before=self.V1)

    def test_the_next_good_night_leaves_the_running_release_and_the_one_before(self):
        self.update("v2")
        self.night(DIES="UpdateMastercontainer")  # the older images go first
        self.assert_server_has(self.V2)
        self.night()
        self.assert_remembers("v2", self.V2, 2)
        self.assert_server_has(self.V2)

    def test_two_updates_in_a_row_leave_the_last_two_releases(self):
        self.update("v2")
        self.update("v3")
        self.assert_remembers("v2", self.V2, 2)
        self.assert_server_has(self.V3, before=self.V2)

    def test_a_night_that_fails_leaves_the_record_and_its_images(self):
        self.update("v2")
        self.write_server(channel="v3")
        self.night(BORG_EXIT="1")
        self.assert_remembers("v1", self.V1, 1)
        self.assert_server_has(self.V2, before=self.V1)

    def test_with_updates_paused_the_night_s_own_release_is_the_one_remembered(self):
        self.night(updates=False, DIES="StartContainers")
        self.assert_remembers("v1", self.V1, 1)

    def test_a_night_cut_short_before_the_suite_s_update_keeps_the_release_it_ran(self):
        """The mastercontainer is the new release's by then, and the data still the old one's."""
        self.night(WATCHTOWER="1")
        self.assert_remembers("v1", self.V1, 1, updating="yes")
        self.night(DIES="PullContainerImages")
        self.hours_pass()
        self.night(DIES="UpdateMastercontainer")
        self.assert_remembers("v1", self.V1, 2, updating="yes")
        self.assert_server_has(self.V2, before=self.V1)  # what is pulled already stays
        self.night()
        self.assert_remembers("v1", self.V1, 2)

    def test_a_failed_backup_after_a_night_cut_short_leaves_the_update_unfinished(self):
        self.night(WATCHTOWER="1")
        self.night(DIES="PullContainerImages")
        self.hours_pass()
        self.night(BORG_EXIT="1")
        self.assert_remembers("v1", self.V1, 1, updating="yes")
        self.night(DIES="UpdateMastercontainer")
        self.assert_remembers("v1", self.V1, 2, updating="yes")
        self.hours_pass()
        self.night(DIES="UpdateMastercontainer", BACK_AT="0")  # answers, not updated
        self.assert_remembers("v1", self.V1, 3, updating="yes")

    def test_nights_with_updates_paused_after_one_cut_short_leave_it_unfinished(self):
        self.night(WATCHTOWER="1")
        self.night(DIES="PullContainerImages")
        self.hours_pass()
        for night in (2, 3):
            self.night(updates=False)
            self.assert_remembers("v1", self.V1, night, updating="yes")
        self.night()
        self.assert_remembers("v1", self.V1, 4)
        self.assert_server_has(self.V2, before=self.V1)

    def test_a_night_cut_short_in_the_suite_s_update_keeps_the_backup_before_it(self):
        self.update("v2", STARTED="2", DIES="StartAndUpdateContainers")
        self.hours_pass()
        self.night()
        self.assert_remembers("v1", self.V1, 1)
        self.assert_server_has(self.V2, before=self.V1)
        self.night()
        self.assert_remembers("v2", self.V2, 3)
        self.assert_server_has(self.V2)

    def test_a_suite_the_update_left_down_keeps_the_backup_before_it(self):
        self.update("v2", BACK_AT="9")
        self.night(BACK_AT="9")
        self.assert_remembers("v1", self.V1, 1, updating="yes")
        self.archives.write_text("")  # another destination, without that backup
        self.night()
        self.assert_remembers("v2", self.V2, 3)

    def test_a_suite_that_answers_by_the_next_night_has_ended_its_update(self):
        self.update("v2", BACK_AT="9")
        self.write_server(channel="v3")
        self.night(WATCHTOWER="1", BACK_AT="0")
        self.night()
        self.assert_remembers("v2", self.V2, 2)
        self.assert_server_has(self.V3, before=self.V2)

    def test_between_nights_an_update_the_suite_recovered_from_ends(self):
        self.update("v2", BACK_AT="9")
        self.assert_remembers("v1", self.V1, 1, updating="yes")
        unfinished = self.record.read_text()
        ended = unfinished.replace("updating=yes\n", "")
        old = json.loads(self.server.read_text())["containers"]
        for name in set(self.V1) - {MASTER_NAME}:
            ref, image = self.V1[name]
            old[name] = {"ref": ref, "id": image, "running": True}
        for case, server, env, left in (
            ("the suite does not answer", {}, {"BACK_AT": "1"}, unfinished),
            ("a night run by hand", {}, {"BY_HAND": "1"}, unfinished),
            ("it never left the old images", {"containers": old}, {}, unfinished),
            ("the page has its state", {}, {}, ended),
            ("the page has no state", {}, {"NO_STATE": "1"}, ended),
        ):
            with self.subTest(case):
                kept = self.server.read_text()
                self.write_server(**server)
                self.record.write_text(unfinished)
                # it answers from the first wait on, when a night run by hand has its lock file
                self.between_nights(**{"BACK_AT": "0", "SLOW": "1", **env})
                self.assertEqual(self.record.read_text(), left, self.said)
                self.server.write_text(kept)

    def test_a_record_that_cannot_be_written_leaves_the_one_there_is(self):
        self.update("v2")
        for failure in ({"UNWRITTEN": "1"}, {"UNLISTED": "1"}):
            with self.subTest(failure):
                self.night(**failure)
                self.assert_remembers("v1", self.V1, 1)
                self.assert_server_has(self.V2, before=self.V1)
                self.assertIn("could not be noted", self.said)
                self.assertIn("Daily backup script has finished", self.said)

    # The release marked as failed on this server, by its digest in the registry, as the repair command writes it.

    FAILED = f"sha256:{'served2':0<64}"
    HELD = (
        "CreateBackup locked failed= held=failed-release",
        "ApplyComponents locked failed= held=failed-release",
        "StartContainers locked failed= held=failed-release",
        "BackupNotification unlocked failed= held=failed-release",
    )

    def mark_failed(self):
        self.mark = self.config / "release-before/failed"
        self.mark.parent.mkdir()
        self.mark.write_text(f"{self.FAILED}\n")

    def assert_marked(self):
        self.assertEqual(self.mark.read_text(), f"{self.FAILED}\n")

    def test_a_release_that_failed_here_is_skipped_until_the_channel_names_another(
        self,
    ):
        self.mark_failed()
        for night in (1, 2):
            self.assertEqual(self.night(), list(self.HELD))
            self.assertIn("failed on this server", self.said)
            self.assert_marked()
            self.assert_remembers("v1", self.V1, night)
            self.assert_server_has(self.V1)
        self.update("v3")
        self.assertFalse(self.mark.exists())
        self.assert_remembers("v1", self.V1, 3)
        self.assert_server_has(self.V3, before=self.V1)

    def test_a_server_that_starts_again_half_way_still_skips_the_failed_release(self):
        self.mark_failed()
        self.night(DIES="StartContainers")
        self.assertEqual(self.night(), list(self.HELD[2:]))
        self.assert_marked()

    def test_a_channel_that_cannot_be_read_may_still_name_the_failed_release(self):
        self.mark_failed()
        self.write_server(channel="v3")
        self.assertEqual(self.night(OFFLINE="1"), list(self.HELD))
        self.assert_marked()

    def test_a_channel_back_on_the_release_the_server_runs_leaves_the_mark(self):
        self.mark_failed()
        self.write_server(channel="v1")
        self.assertEqual(self.night()[-1], "BackupNotification unlocked failed= held=")
        self.assert_server_has(self.V1)
        self.assert_marked()
        self.write_server(channel="v2")
        self.assertEqual(self.night(), list(self.HELD))

    def saturdays_notices(self, **env):
        """The notices cron.sh sends once a Saturday's hour has come, on a server without a daily backup."""
        for name, script in (
            ("sleep", ONE_ROUND),
            (
                "date",
                '#!/bin/sh\ncase "$1" in +%H:%M) echo 04:00 ;; +%u) echo 6 ;; esac\n',
            ),
        ):
            (self.root / name).write_text(script)
            (self.root / name).chmod(0o755)
        steps = self.steps(self.night(script="cron.sh", **env))
        self.assertIn("CheckFreeDiskSpace", steps, "cron.sh went on after them")
        return [step for step in steps if step.endswith("Notification")]

    def test_no_notice_offers_the_release_that_failed_here(self):
        offered = ["UpdateNotification", "OutdatedNotification"]
        self.assertEqual(self.saturdays_notices(), offered)
        self.mark_failed()
        for name, env in (("named", {}), ("unread", {"OFFLINE": "1"})):
            with self.subTest(name):
                self.assertEqual(self.saturdays_notices(**env), [])
                self.assert_marked()
        self.write_server(channel="v3")
        self.assertEqual(self.saturdays_notices(), offered)

    def test_with_updates_paused_nothing_is_held_and_the_mark_stays(self):
        self.mark_failed()
        self.assertEqual(
            self.night(updates=False)[-1],
            "BackupNotification unlocked failed= held=",
        )
        self.assert_marked()

    def test_a_failed_backup_with_the_failed_release_keeps_the_apps_updates_off(self):
        self.mark_failed()
        self.assertEqual(
            self.night(BORG_EXIT="1"),
            [
                "CreateBackup locked failed= held=failed-release",
                "ApplyComponents locked failed=1 held=failed-release",
                "StartContainers unlocked failed=1 held=failed-release",
                "BackupNotification unlocked failed=1 held=failed-release",
            ],
        )
        self.assertEqual([], self.held_back(), "its backup is not what held it")

    def night_noted(self):
        """What the last night left of its update, which it notes with its own end; None when none ended."""
        noted = self.config / "release-before/night"
        if not noted.exists():
            return None
        ended, left = noted.read_text().removesuffix("\n").split(" ")
        noted.unlink()
        self.assertAlmostEqual(int(ended), time.time(), delta=60)
        return left

    def test_a_night_notes_its_end_and_what_its_update_left(self):
        for name, channel, env, left in (
            ("nothing newer", "v1", {}, "current"),
            ("not downloaded", "v2", {"UNPULLED": "1"}, "behind"),
            ("no internet", "v2", {"UNPULLED": "1", "OFFLINE": "1"}, "unread"),
            ("paused", "v2", {"updates": False}, ""),
            ("the backup failed", "v2", {"BORG_EXIT": "1"}, ""),
        ):
            with self.subTest(name):
                self.write_server(channel=channel)
                self.night(**env)
                self.assertEqual(self.night_noted(), left)
        self.night(WATCHTOWER="1")
        self.assertIsNone(self.night_noted(), "it goes on in the new mastercontainer")
        self.night(BACK_AT="99")  # the suite does not come back
        self.assertEqual(self.night_noted(), "current")

    def test_a_night_that_skips_the_failed_release_notes_no_missed_update(self):
        self.mark_failed()
        for env in ({}, {"OFFLINE": "1"}):
            with self.subTest(env):
                self.night(**env)
                self.assertEqual(self.night_noted(), "")

    def test_the_weekly_notice_leaves_an_automatic_update_to_the_suite_app(self):
        """Run without AIO's libraries, the notice ends well only where it stops before anything else."""
        notice = MASTER.parents[1] / "php/src/Cron/UpdateNotification.php"
        for daily, automatic, silent in (("1", "1", True), ("1", "0", False), ("0", "1", False)):  # fmt: skip
            with self.subTest(daily=daily, automatic=automatic):
                env = {**os.environ, "DAILY_BACKUP": daily, "AUTOMATIC_UPDATES": automatic}  # fmt: skip
                run = subprocess.run(["php", notice], env=env, capture_output=True, check=False)  # fmt: skip
                self.assertEqual(silent, run.returncode == 0)

    def test_a_backup_check_is_no_night(self):
        self.night(DAILY_BACKUP="0", CHECK_BACKUP="1", AUTOMATIC_UPDATES="0")
        self.assertIsNone(self.night_noted())

    def test_no_night_runs_while_the_command_goes_back_from_the_running_release(self):
        going = self.config / "release-before/going-back"
        going.parent.mkdir()
        going.write_text(f"step=restoring\nfrom={self.V1[MASTER_NAME][1]}\n")
        self.lock.touch()
        self.assertEqual(self.night(), [])
        self.assertIn("The server is going back", self.said)
        self.assertFalse(self.lock.exists())
        going.write_text("step=returning\nfrom=sha256:other\n")
        self.assertIn("CreateBackup", self.steps(self.night()))

    def test_a_disk_with_little_room_loses_the_release_before_ahead_of_the_backup(self):
        self.update("v2")
        self.night(ROOM="5", DIES="CreateBackup")
        self.assert_remembers("v1", self.V1, 1)
        self.lock.unlink()
        self.night(ROOM="4", DIES="CreateBackup")
        self.assertFalse(self.record.exists())
        self.assert_server_has(self.V2)

    def test_a_disk_with_little_room_keeps_the_way_back_of_an_unfinished_update(self):
        self.update("v2", BACK_AT="9")
        self.night(ROOM="4", DIES="CreateBackup")
        self.assert_remembers("v1", self.V1, 1, updating="yes")
        self.assert_server_has(self.V2, before=self.V1)


if __name__ == "__main__":
    unittest.main()
