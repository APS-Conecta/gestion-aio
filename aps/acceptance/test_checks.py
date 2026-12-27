# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The checks each machine of the acceptance runs (run.sh's half_of, #591): the two halves together are the whole run."""

import os
import re
import subprocess
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
# What each machine needs before any other check: the suite installed through the wizard.
INSTALL = ["10-mastercontainer", "15-wizard", "17-install"]
# run.sh runs them after the suite's half and on the upgrade path: they need a night that updates.
NIGHT_THAT_UPDATES = {"18-go-back", "18-upgrade"}


def half_of(half):
    """run.sh's own function, run as run.sh runs it: under its options, from the repo's root."""
    script = (HERE / "run.sh").read_text(encoding="utf-8")
    [function] = re.findall(r"(?ms)^NIGHTS=.*?^}$", script)
    return subprocess.run(
        ["bash", "-euo", "pipefail", "-c", f'{function}\nhalf_of "$1"', "run.sh", half],
        cwd=HERE.parents[1],
        capture_output=True,
        text=True,
        check=False,
    )


def checks(half=""):
    """The names of the checks of that half in their order, each of an executable file."""
    run = half_of(half)
    assert run.returncode == 0, run.stderr
    printed = run.stdout.splitlines()
    for path in printed:
        assert (HERE.parents[1] / path).is_file(), path
    return [Path(path).stem for path in printed]


class Halves(unittest.TestCase):
    def test_every_check_belongs_to_exactly_one_machine_after_the_install_of_each(self):
        suite, nights = checks("suite"), checks("nights")
        self.assertEqual((suite[:3], nights[:3]), (INSTALL, INSTALL))
        files = {f.stem for f in (HERE / "checks").iterdir() if f.is_file()}
        self.assertEqual(
            sorted(suite[3:] + nights[3:]),
            sorted(files - set(INSTALL) - NIGHT_THAT_UPDATES),
        )
        # Those two are the suite's: the nights' machine ends between the loop over its checks and the way back.
        run = (HERE / "run.sh").read_text(encoding="utf-8")
        _, rest = run.split('\nfor check in "${checks[@]}"; do\n')
        end, way_back = rest.split('\nstage="go back from a release that fails"\n')
        self.assertRegex(end, r'"\$\{HALF:-\}" != nights \]\] \|\| \{ .*exit 0; \}\n')
        for name in NIGHT_THAT_UPDATES:
            self.assertIn(f"check aps/acceptance/checks/{name}.py", way_back)

    def test_one_machine_alone_runs_them_all_in_name_order(self):
        """A release's candidate (aps-release.yml), whose second machine would take one more certificate."""
        whole = checks()
        self.assertEqual(whole, sorted(whole))
        self.assertEqual(set(whole), set(checks("suite") + checks("nights")))

    def test_a_check_that_reads_what_another_left_runs_after_it_on_its_machine(self):
        nights = checks("nights")
        for reads, left in (
            ("92-maintenance", "92-components"),  # it leaves the last night's record
            ("94-disk", "92-maintenance"),  # the copies of its nights
            ("94-place-backups", "94-disk"),  # the empty disk the backups go to
            ("95-reboot", "94-place-backups"),  # that disk, where the backups go back
            ("95-reboot", "92-maintenance"),  # the mark of a release that failed
            ("95-reboot", "94-disk"),  # the disk the backups moved to
            ("96-lost-card", "95-reboot"),  # the graphics card gone with the reboot
        ):
            self.assertLess(nights.index(left), nights.index(reads))
        self.assertLess(nights.index("93-open-page"), nights.index("95-reboot"))
        suite = checks("suite")
        self.assertLess(suite.index("60-theme"), suite.index("82-antivirus"))

    def test_another_half_is_refused(self):
        run = half_of("night")
        self.assertEqual((run.returncode, run.stdout), (2, ""))


class Uninstall(unittest.TestCase):
    """The system of the machine that run.sh removes the suite from (#650)."""

    def refused(self, *given):
        """Why run.sh refuses, before it touches anything: it runs on a GitHub runner alone."""
        run = subprocess.run(
            [HERE / "run.sh", *given],
            env={"PATH": os.environ["PATH"]},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual((run.returncode, run.stdout), (2, ""))
        return run.stderr

    def test_it_is_debian_or_ubuntu_and_has_no_default(self):
        for system in ("debian", "ubuntu"):
            self.assertIn(
                "runs on a disposable GitHub runner",
                self.refused("v0.0.0-ci.1", "uninstall", system),
            )
        for given in ([], ["fedora"]):
            self.assertIn(
                "usage: ", self.refused("v0.0.0-ci.1", "uninstall", *given), given
            )

    def test_a_release_uninstalls_on_neither(self):
        for system in ("debian", "ubuntu"):
            self.assertIn(
                "no release offers the uninstall yet",
                self.refused("v1.5.0", "uninstall", system),
            )

    def run_on(self, system):
        """What the loop over the uninstall's checks does there, in its order, with run.sh's functions only named."""
        script = (HERE / "run.sh").read_text(encoding="utf-8")
        [loop] = re.findall(r"""(?ms)^  case "\$uninstall" in\n.*?^  done$""", script)
        named = 'check() { basename "$1" .py; }; secret() { echo "$1"; }; new_secrets() { echo new_secrets; }'
        start = "RESTORE_PASSWORD= failed=() uninstall=$1"
        run = subprocess.run(
            [
                "bash",
                "-euo",
                "pipefail",
                "-c",
                f"{named}\n{start}\n{loop}",
                "run.sh",
                system,
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        return " ".join(run.stdout.split())

    def test_the_restore_has_the_password_that_was_read_before_the_suite_went(self):
        """closed.py removes the suite, and that password's file with it (#655, #657)."""
        self.assertEqual(
            self.run_on("restore"),
            "15-wizard install cancel RESTORE_PASSWORD closed new_secrets restore_kept",
        )
        self.assertEqual(self.run_on("ubuntu"), "15-wizard install cancel closed again")
        self.assertEqual(
            self.run_on("debian"),
            "15-wizard install earlier-disk cancel closed kept-after-reboot again",
        )
