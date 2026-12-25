# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The thin Borg image from outside, as AIO runs it: a backup of made-up volumes, then a restore over the same server.
What the backup skips on purpose stays where it is: the Recordings account's home and the mastercontainer's
caddy-internal and release-before. Everything else is as on the night of the copy.

Usage: BORG_IMAGE=<image reference> python3 -I aps/images/borgbackup/test_restore.py
"""

import os
import subprocess
import unittest
import uuid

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
            ["docker", "run", "--rm", *volumes, *options],
            capture_output=True,
            text=True,
            check=False,
        )

    def sh(self, script):
        ran = self.container("--entrypoint", "sh", IMAGE, "-euc", script)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        return ran.stdout

    def borg(self, mode, remote):
        """AIO's Borg container in one mode, with the options containers.json gives it."""
        fuse = ("--cap-add", "SYS_ADMIN", "--device", "/dev/fuse")
        ran = self.container(
            *fuse,
            *("--security-opt", "apparmor=unconfined"),
            *("--env", f"BORG_MODE={mode}", "--env", "BORG_PASSWORD=made-up"),
            *("--env", f"BORG_REMOTE_REPO={REPOSITORY if remote else ''}"),
            IMAGE,
        )
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)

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


if __name__ == "__main__":
    if not IMAGE:
        raise SystemExit(
            "usage: BORG_IMAGE=<image reference> python3 -I aps/images/borgbackup/test_restore.py"
        )
    unittest.main()
