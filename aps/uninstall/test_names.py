# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The uninstall's lists (names.py) against what makes each thing, in this commit and in every release: something the
suite makes and the uninstall does not know would stay on the server, or be missing from its report."""

import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent / "provisionador")]
import names
import nvidia
from stages import set_aside

OUR_IMAGES = "ghcr.io/aps-conecta/gestion-"
# In these, something is named that is no container, unit or folder of a server's.
CODE = (
    "aps/bootstrap",
    "aps/command",
    "aps/provisionador",
    "Containers/mastercontainer",
)


def git(*command):
    run = subprocess.run(
        ["git", "-C", REPO, *command], capture_output=True, check=True, text=True
    )
    return run.stdout


class Lists(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.releases = ["HEAD", *git("tag", "--list", "v[0-9]*").split()]
        cls.releases = [r for r in cls.releases if not r.startswith("v0.0.0")]

    def services(self, release):
        """AIO's definition of each container of that release's, the community ones too."""
        listed = git(
            "ls-tree", "-r", "--name-only", release, "php", "community-containers"
        )
        for file in listed.splitlines():
            if re.fullmatch(
                r"php/containers\.json|community-containers/.+\.json", file
            ):
                yield from json.loads(git("show", f"{release}:{file}"))[
                    "aio_services_v1"
                ]

    def code(self, release):
        """The server's code of that release, without its tests."""
        listed = git("ls-tree", "-r", "--name-only", release, *CODE).splitlines()
        files = [f for f in listed if re.search(r"\.(sh|py)$|Dockerfile$", f)]
        return "\n".join(
            git("show", f"{release}:{f}") for f in files if "/test_" not in f
        )

    def test_the_releases_are_here(self):
        for release in ("v1.0.0", "v1.4.0"):
            self.assertIn(release, self.releases)

    def test_every_container_volume_and_image_that_aio_makes(self):
        for release in self.releases:
            for service in self.services(release):
                name, image = service["container_name"], service["image"]
                with self.subTest(release=release, container=name):
                    self.assertIn(name, names.CONTAINERS)
                    for volume in service.get("volumes", []):
                        if re.match(
                            r"[a-z]", volume["source"]
                        ):  # not a folder nor %A_SETTING%
                            self.assertIn(volume["source"], names.VOLUMES)
                    if name in names.COMMUNITY:
                        self.assertFalse(image.startswith(OUR_IMAGES), image)
                    elif image not in names.IMAGES:
                        self.assertIn(service["image_tag"], names.PINNED_IMAGES[image])

    def test_the_network_that_aio_makes(self):
        for release in self.releases:
            manager = git("show", f"{release}:php/src/Docker/DockerActionManager.php")
            network = re.search(
                r"function ConnectContainerIdToNetwork\([^)]*\bstring \$network = '([^']+)'",
                manager,
            )
            self.assertIsNotNone(network, release)
            self.assertIn(network[1], names.NETWORKS, release)

    def test_every_image_of_ours_that_is_built(self):
        for release in self.releases:
            built = git("show", f"{release}:.github/workflows/aps-release.yml")
            for image in set(re.findall(r"\bgestion-[a-z]+\b", built)):
                if image not in (
                    "gestion-aio",
                    "gestion-nombres",
                ):  # the repository, the name service
                    self.assertIn(f"ghcr.io/aps-conecta/{image}", names.IMAGES, release)

    def test_every_container_the_suites_own_code_starts(self):
        for release in self.releases:
            code = self.code(release)
            started = set(re.findall(r"--name (aps-conecta-[a-z-]+)", code))
            started |= set(
                re.findall(
                    r"(?m)^(?:PAGE|COPY|READER|RETURNING|BEFORE) ?= ?\"?(aps-conecta-[a-z-]+)",
                    code,
                )
            )
            self.assertLessEqual(started, set(names.HELPERS), release)
        self.assertIn('HOLDER="aps-conecta-$KEPT"', self.code("HEAD"))
        self.assertIn('KEPT="release-before"', self.code("HEAD"))

    def test_every_service_folder_and_file_outside_docker(self):
        own = (*names.FOLDERS, *names.EMPTIED, *names.FILES, names.LAUNCHER)
        folders = [*map(str, own)]
        for release in self.releases:
            code = self.code(release)
            units = re.findall(r"\b(aps-[a-z]+\.(?:service|timer))\b", code)
            self.assertLessEqual(
                set(units) - {"aps-uninstall.service"}, set(names.UNITS), release
            )
            for path in re.findall(
                r"(?<![\w/$}])/(?:opt|usr/local|var|mnt|etc)/[\w./-]*aps-conecta[\w./-]*",
                code,
            ):
                known = any(f"{path}/".startswith(f"{folder}/") for folder in folders)
                self.assertTrue(known, f"{release}: {path}")
        secrets = "\n".join(map(str, names.SECRETS))
        for name in ("contrasenas.txt", "first-passwords.json", "name-service.json"):
            self.assertIn(name, self.code("HEAD"))
            self.assertIn(name, secrets)

    def test_what_the_wizard_adds_for_an_nvidia_card(self):
        self.assertEqual(names.CARD_FILES, nvidia.files())
        self.assertEqual(names.CARD_RUNTIME, nvidia.RUNTIME)
        self.assertEqual((names.CARD_TOOLKIT,), nvidia.TOOLKIT)
        self.assertEqual(names.DOCKER_SETTINGS, nvidia.DAEMON)

    def test_the_mark_of_a_whole_export_is_aios(self):
        start = (REPO / "Containers/postgresql/start.sh").read_text(encoding="utf-8")
        self.assertIn(f"GREP_STRING='{set_aside.MARK.decode()}'", start)

    def test_all_that_is_the_entrances_and_nothing_else_goes_last(self):
        listed = names.CONTAINERS + names.VOLUMES + names.NETWORKS + names.IMAGES
        ours = [name for name in listed if "entrance" in name]
        self.assertEqual(sorted(ours), sorted(names.ENTRANCE))

    def test_a_list_names_each_thing_once_and_never_a_pattern(self):
        for listed in (
            names.CONTAINERS,
            names.VOLUMES,
            names.NETWORKS,
            names.IMAGES,
            names.UNITS,
        ):
            self.assertEqual(len(listed), len(set(listed)))
            for name in listed:
                self.assertRegex(name, r"^[a-z0-9./_-]+$")


if __name__ == "__main__":
    unittest.main()
