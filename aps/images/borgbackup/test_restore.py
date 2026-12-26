# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The thin Borg image from outside, as AIO runs it: a backup of made-up volumes, then a restore over the same server.
What the backup skips on purpose stays where it is: the Recordings account's home and the mastercontainer's
caddy-internal and release-before. Everything else is as on the night of the copy, and the mark that closes the suite to
the staff until the Accounts review is there. And «sudo aps-conecta»'s way back to
that copy (aps/command/go-back.sh), which runs this image as AIO's last backup did: cut half way, it still ends.

Usage: BORG_IMAGE=<image reference> python3 -I aps/images/borgbackup/test_restore.py
"""

import os
import subprocess
import time
import unittest
import uuid
from pathlib import Path

GO_BACK = Path(__file__).resolve().parents[2] / "command/go-back.sh"
IMAGE = os.environ.get("BORG_IMAGE", "")
VOLUMES = (
    "apache",
    "nextcloud",
    "database",
    "database_dump",
    "elasticsearch",
    "nextcloud_data",
    "mastercontainer",
)  # the ones AIO's backup refuses to run without
AIO = "/nextcloud_aio_volumes/nextcloud_aio_"
DATA = f"{AIO}nextcloud_data"
RECORDING = f"{DATA}/ia-grabaciones/files/1/1.wav"
FAILED = f"{AIO}mastercontainer/release-before/failed"
AUTHORITY = f"{AIO}mastercontainer/caddy-internal/root.crt"
RECORD = f"{AIO}mastercontainer/release-before/record"
REVIEW = f"{DATA}/aps-accounts-review"
REPOSITORY = "/mnt/borgbackup/borg"
# A server as AIO's backup requires it, with one staff file.
SERVER = f"""
for volume in {" ".join(VOLUMES)}; do echo x > {AIO}$volume/kept; done
mkdir -p {AIO}nextcloud/config {AIO}mastercontainer/data {DATA}/ana
echo '<?php' > {AIO}nextcloud/config/config.php
echo dump > {AIO}database_dump/database-dump.sql
echo '{{"domain": "x", "wasStartButtonClicked": true}}' > {AIO}mastercontainer/data/configuration.json
touch {DATA}/.ncdata
echo before > {DATA}/ana/acta.txt
"""
# What happened after the backup.
LATER = f"""
mkdir -p {os.path.dirname(RECORDING)} {os.path.dirname(AUTHORITY)} {os.path.dirname(RECORD)}
echo meeting > {RECORDING}
echo authority > {AUTHORITY}
echo release > {RECORD}
echo digest > {FAILED}
echo after > {DATA}/ana/acta.txt
echo after > {DATA}/ana/later.txt
mkdir -p {REVIEW}
echo older > {REVIEW}/last-used.json
"""


class Restore(unittest.TestCase):
    def setUp(self):
        self.run_id = f"aps-borg-test-{uuid.uuid4().hex[:12]}"
        self.addCleanup(self.remove_volumes)
        self.sh(SERVER)

    def remove_volumes(self):
        names = [f"{self.run_id}-{name}" for name in (*VOLUMES, "repo", "root")]
        subprocess.run(
            ["docker", "volume", "rm", "--force", *names],
            capture_output=True,
            check=False,
        )

    def container(self, *options):
        mounts = [f"{self.run_id}-{name}:{AIO}{name}" for name in VOLUMES]
        mounts += [f"{self.run_id}-repo:/mnt/borgbackup", f"{self.run_id}-root:/root"]
        volumes = [part for mount in mounts for part in ("--volume", mount)]
        return subprocess.run(
            ["docker", "run", *volumes, *options],
            capture_output=True,
            text=True,
            check=False,
        )

    def sh(self, script):
        ran = self.container("--rm", "--entrypoint", "sh", IMAGE, "-euc", script)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        return ran.stdout

    def borg(self, mode, remote, *options, ends=0):
        """AIO's Borg container in one mode, with the options containers.json gives it."""
        fuse = ("--cap-add", "SYS_ADMIN", "--device", "/dev/fuse")
        ran = self.container(
            *fuse,
            *("--security-opt", "apparmor=unconfined"),
            *("--env", f"BORG_MODE={mode}", "--env", "BORG_PASSWORD=made-up"),
            *("--env", f"BORG_REMOTE_REPO={REPOSITORY if remote else ''}"),
            *("--env", "BORG_HOST_ID=nextcloud-aio-borgbackup"),
            *(options or ("--rm",)),
            IMAGE,
        )
        self.assertEqual(ran.returncode, ends, ran.stdout + ran.stderr)

    def test_a_restore_over_the_same_server_keeps_what_the_backup_skips(self):
        for remote in (False, True):
            with self.subTest(repository="remote" if remote else "local"):
                self.borg("backup", remote)
                self.sh(LATER)
                self.borg("restore", remote)
                self.assertEqual(self.sh(f"cat {DATA}/ana/acta.txt"), "before\n")
                self.assertEqual(self.sh(f"ls {DATA}/ana"), "acta.txt\n")
                self.assertEqual(self.sh(f"cat {AUTHORITY}"), "authority\n")
                self.assertEqual(self.sh(f"cat {RECORD}"), "release\n")
                self.assertEqual(self.sh(f"cat {FAILED}"), "digest\n")
                self.assertEqual(
                    self.sh(f"cat {RECORDING} || echo deleted"), "meeting\n"
                )
                # Nextcloud's own user holds the mark; what an earlier review noted is gone.
                self.assertEqual(
                    self.sh(f"cd {REVIEW} && stat -c '%n %u' . *"), ". 33\npending 33\n"
                )

    def test_a_restore_that_cannot_close_the_suite_replaces_nothing(self):
        for remote in (False, True):
            with self.subTest(repository="remote" if remote else "local"):
                self.sh(f"rm -rf {REVIEW}")
                self.borg("backup", remote)
                self.sh(f"echo after > {DATA}/ana/acta.txt; echo x > {REVIEW}")
                self.borg("restore", remote, ends=1)
                self.assertEqual(self.sh(f"cat {DATA}/ana/acta.txt"), "after\n")

    def go_back(self, script, safety="20260102_100000-before-going-back"):
        """A script over the command's own functions, with the container of the last backup as AIO left it."""
        return subprocess.Popen(
            [
                *("bash", "-euo", "pipefail", "-c"),
                f'source "$1"; BACKUP=$2 COPY=$2-copy backup=$3 safety=$4; {script}',
                *("bash", GO_BACK, self.run_id, self.backup, safety),
            ]
        )

    def names(self):
        """The copies in the repository."""
        return self.sh(
            f"BORG_PASSPHRASE=made-up BORG_RELOCATED_REPO_ACCESS_IS_OK=yes borg list --short {REPOSITORY}"
        ).split()

    def cut(self, script, begun):
        """The step killed, as a power cut does, once its container did what `begun` looks for."""
        step = self.go_back(script)
        deadline = time.monotonic() + 60
        look = ["docker", "exec", f"{self.run_id}-copy", "sh", "-c", begun]
        while subprocess.run(look, capture_output=True, check=False).returncode:
            self.assertLess(time.monotonic(), deadline, "it did not begin")
            self.assertIsNone(step.poll(), "it ended before the cut")
        subprocess.run(["docker", "kill", f"{self.run_id}-copy"], check=True)
        self.assertNotEqual(step.wait(60), 0)

    def test_the_command_goes_back_to_the_copy_though_it_was_cut_half_way(self):
        for name in (self.run_id, f"{self.run_id}-copy"):
            self.addCleanup(subprocess.run, ["docker", "rm", "--force", name])
        self.borg("backup", False, "--name", self.run_id)
        archives = f"{AIO}mastercontainer/data/backup_archives.list"
        listed = self.sh(f"cat {archives}")
        self.backup = listed.split(",")[0]
        before = self.sh(f"cd {REPOSITORY} && find . | sort")
        self.assertEqual(self.go_back("copy_opens").wait(60), 0)
        self.assertNotEqual(self.go_back("backup=other; copy_opens").wait(60), 0)
        self.assertEqual(self.sh(f"cd {REPOSITORY} && find . | sort"), before)
        self.sh(LATER)
        self.sh(f"dd if=/dev/urandom of={DATA}/ana/big bs=1M count=600 status=none")
        locked = f"ls {REPOSITORY}/lock.exclusive"
        self.cut("save_safety_copy", locked)
        self.assertEqual(self.go_back("copy_opens").wait(60), 0)
        self.sh(f"rm {DATA}/ana/big")
        for safety in ("20260102_110000", "20260102_120000"):
            step = self.go_back(
                "break_lock; save_safety_copy", f"{safety}-before-going-back"
            )
            self.assertEqual(step.wait(120), 0)
        names = [self.backup, "20260102_120000-before-going-back"]
        self.assertEqual(self.names(), names)
        self.cut("restore_backup", "ls /tmp/borg/nextcloud_aio_volumes")
        self.assertEqual(self.go_back("break_lock; restore_backup").wait(120), 0)
        self.assertEqual(self.sh(f"ls {DATA}/ana"), "acta.txt\n")
        self.assertEqual(self.sh(f"cat {DATA}/ana/acta.txt"), "before\n")
        self.assertEqual(self.sh(f"cat {RECORD} {FAILED}"), "release\ndigest\n")
        self.assertEqual(self.sh(f"cat {archives}"), listed)
        self.assertEqual(self.names(), names)
        self.assertEqual(self.sh(f"ls {REVIEW}"), "last-used.json\n")  # no mark


if __name__ == "__main__":
    if not IMAGE:
        raise SystemExit(
            "usage: BORG_IMAGE=<image reference> python3 -I aps/images/borgbackup/test_restore.py"
        )
    unittest.main()
