# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The nightly pin move (aps/release/pins/move.py), driven through its command line over releases served from a folder."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "provisionador"))
from test_provisionador import KEY, app_release, forged

MAJOR = 34
OLD, FIXED = "APS-Conecta/vieja", "APS-Conecta/fija"


class Move(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.published = {}

    def publish(self, repo, release, **flags):
        """Serve the release (from app_release) as the repo's, a draft or pre-release as the flags say."""
        tag, assets = release
        self.published.setdefault(repo, []).append(
            {"tag_name": tag, "draft": False, "prerelease": False, **flags}
        )
        served = self.tmp / repo / "releases" / "download" / tag
        served.mkdir(parents=True)
        for name, data in assets.items():
            (served / name).write_bytes(data)

    def move(self, pins):
        """The command's exit code, output and the pin file after it, over what was published."""
        for repo, listed in self.published.items():
            api = self.tmp / "api" / "repos" / repo
            api.mkdir(parents=True, exist_ok=True)
            (api / "releases").write_text(json.dumps(listed))
        (self.tmp / "pins.json").write_text(json.dumps(pins, indent=2) + "\n")
        (self.tmp / "app.pub").write_text(KEY.public)
        image = self.tmp / "aps/images/nextcloud/Dockerfile"
        image.parent.mkdir(parents=True, exist_ok=True)
        image.write_text(f"FROM aio\nENV NEXTCLOUD_VERSION={MAJOR}.0.7\n")
        run = subprocess.run(
            [sys.executable, "-I", HERE / "move.py"]
            + [self.tmp / "pins.json", self.tmp / "app.pub", self.tmp],
            capture_output=True,
            text=True,
            check=False,
            env={
                **os.environ,
                "GITHUB_API": (self.tmp / "api").as_uri(),
                "APPS_BASE": self.tmp.as_uri(),
            },
        )
        after = (self.tmp / "pins.json").read_text()
        return run.returncode, run.stdout + run.stderr, after

    def test_a_newer_release_of_one_app_moves_only_its_pin(self):
        self.publish(OLD, app_release("vieja", nextcloud=MAJOR, version="1.0.0"))
        self.publish(OLD, app_release("vieja", nextcloud=MAJOR, version="1.1.0"))
        self.publish(FIXED, app_release("fija", nextcloud=MAJOR, version="2.0.0"))
        code, out, after = self.move({OLD: "v1.0.0", FIXED: "v2.0.0"})
        self.assertEqual(code, 0, out)
        self.assertEqual(out.splitlines(), [f"{OLD}: v1.0.0 -> v1.1.0"])
        self.assertEqual(json.loads(after), {OLD: "v1.1.0", FIXED: "v2.0.0"})

    def test_nothing_newer_leaves_the_file_as_it_was(self):
        self.publish(OLD, app_release("vieja", nextcloud=MAJOR, version="1.0.0"))
        pins = {OLD: "v1.0.0"}
        code, out, after = self.move(pins)
        self.assertEqual((code, out), (0, ""))
        self.assertEqual(after, json.dumps(pins, indent=2) + "\n")

    def test_a_newer_release_is_skipped_unless_published_signed_and_admitting_the_major(
        self,
    ):
        self.publish(OLD, app_release("vieja", nextcloud=MAJOR, version="1.0.0"))
        self.publish(OLD, app_release("vieja", nextcloud=MAJOR, version="1.1.0"))
        self.publish(OLD, app_release("vieja", nextcloud=MAJOR, version="1.2.0"))
        tag, assets = app_release("vieja", nextcloud=MAJOR, version="1.3.0")
        self.publish(OLD, (tag, forged(assets)))
        self.publish(OLD, app_release("vieja", nextcloud=MAJOR + 1, version="1.4.0"))
        self.publish(
            OLD,
            app_release("vieja", nextcloud=MAJOR, version="1.5.0"),
            prerelease=True,
        )
        self.publish(
            OLD, app_release("vieja", nextcloud=MAJOR, version="1.6.0"), draft=True
        )
        code, out, after = self.move({OLD: "v1.0.0"})
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(after), {OLD: "v1.2.0"})

    def test_a_newer_release_with_no_files_is_skipped_for_the_proven_older_one(self):
        self.publish(OLD, app_release("vieja", nextcloud=MAJOR, version="1.0.0"))
        self.publish(OLD, app_release("vieja", nextcloud=MAJOR, version="1.1.0"))
        self.published[OLD].append(
            {"tag_name": "v1.3.0", "draft": False, "prerelease": False}
        )
        code, out, after = self.move({OLD: "v1.0.0"})
        self.assertEqual(code, 0, out)
        self.assertEqual(out.splitlines(), [f"{OLD}: v1.0.0 -> v1.1.0"])
        self.assertEqual(json.loads(after), {OLD: "v1.1.0"})


if __name__ == "__main__":
    unittest.main()
