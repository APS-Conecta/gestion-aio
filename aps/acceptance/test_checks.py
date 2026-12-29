# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The checks each machine of the acceptance runs (run.sh's share_of, #698): a test build's machines together, those that
aps-release.yml's matrix names, are the whole run."""

import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

import centre

HERE = Path(__file__).resolve().parent
# What each machine needs before any other check: the suite installed through the wizard.
INSTALL = ["10-mastercontainer", "15-wizard", "17-install"]
# run.sh runs them on the way back and on the upgrade path: they need a night that updates.
NIGHT_THAT_UPDATES = {"18-go-back", "18-upgrade"}
RUN = (HERE / "run.sh").read_text(encoding="utf-8")
[SHARES] = re.findall(
    r"share: .*inputs\.version == '' && '(\[.*?\])'",
    (HERE.parents[1] / ".github/workflows/aps-release.yml").read_text(encoding="utf-8"),
)
SHARES = json.loads(SHARES)  # one machine each


def bash(script, share):
    """A piece of run.sh with $1 the share, run as run.sh runs it: under its options, from the repo's root."""
    return subprocess.run(
        ["bash", "-euo", "pipefail", "-c", script, "run.sh", share],
        cwd=HERE.parents[1],
        capture_output=True,
        text=True,
        check=False,
    )


def share_of(share):
    [function] = re.findall(r"(?ms)^declare -A SHARES=.*?^}$", RUN)
    return bash(f'{function}\nshare_of "$1"', share)


def checks(share=""):
    """The names of the checks of that share in their order, each of an executable file."""
    run = share_of(share)
    assert run.returncode == 0, run.stderr
    printed = run.stdout.splitlines()
    for path in printed:
        assert (HERE.parents[1] / path).is_file(), path
    return [Path(path).stem for path in printed]


class Shares(unittest.TestCase):
    def test_every_check_is_on_exactly_one_machine_after_the_install_of_each(self):
        shares = [share for share in SHARES if share != "empty-server"]
        given = [checks(share) for share in shares]
        for share, its in zip(shares, given):
            self.assertEqual(its[:3], INSTALL, share)
        files = {f.stem for f in (HERE / "checks").iterdir() if f.is_file()}
        self.assertEqual(
            sorted(name for its in given for name in its[3:]),
            sorted(files - set(INSTALL) - NIGHT_THAT_UPDATES),
        )

    def test_the_server_that_starts_empty_runs_them_all(self):
        self.assertEqual(checks("empty-server"), checks())

    def test_the_strict_server_runs_the_install_and_the_entrance_s_questions_alone(
        self,
    ):
        """The merge group waits for its longest machine, and every other check has a machine already (#695)."""
        self.assertEqual(
            checks("strict-server"),
            ["10-mastercontainer", "15-wizard", "install", "97-entrance"],
        )

    def test_the_way_back_is_on_one_machine_after_the_loop_over_its_checks(self):
        _, rest = RUN.split('\nfor check in "${checks[@]}"; do\n')
        before, way_back = rest.split('\nstage="go back from a release that fails"\n')
        for name in NIGHT_THAT_UPDATES:
            self.assertIn(f"check aps/acceptance/checks/{name}.py", way_back)
        [end] = re.findall(r"(?m)^\[\[ .*\$\{SHARE:-\}.*exit 0; \}$", before)
        goes_back = [
            share
            for share in ["", *SHARES]
            if not bash(f'restore="" SHARE="$1"\n{end}', share).stdout
        ]
        self.assertEqual(goes_back, ["", "way-back"])

    def test_one_machine_alone_runs_them_all_in_name_order(self):
        """A release's candidate (aps-release.yml), whose second machine would take one more certificate."""
        whole = checks()
        self.assertEqual(whole, sorted(whole))
        self.assertEqual(
            set(whole), {name for share in SHARES for name in checks(share)}
        )

    def test_a_check_that_reads_what_another_left_runs_after_it_on_its_machine(self):
        machine = {name: checks(share) for share in SHARES for name in checks(share)}
        for reads, left in (
            ("82-antivirus", "60-theme"),
            ("94-disk", "92-components"),  # the copies of its nights
            ("94-place-backups", "94-disk"),  # the empty disk the backups go to
            ("95-reboot", "94-place-backups"),  # that disk, where the backups go back
            ("95-reboot", "94-disk"),  # the disk the backups moved to
            ("96-lost-card", "95-reboot"),  # the graphics card gone with the reboot
        ):
            self.assertIn(left, machine[reads])
            self.assertLess(machine[reads].index(left), machine[reads].index(reads))
        for card in checks("disks"), checks():  # which 93-open-page needs
            self.assertLess(card.index("93-open-page"), card.index("95-reboot"))

    def test_the_checks_that_time_the_model_delete_the_digest_before_their_window(self):
        for name in ("84-ia", "95-reboot"):
            check = (HERE / f"checks/{name}.py").read_text(encoding="utf-8")
            before = check.partition("ia.off_hours(")[0]
            self.assertTrue("ia.no_digest(" in before, name)

    def test_95_reboot_finds_the_mark_of_a_failed_release_on_either_machine(self):
        """92-maintenance leaves it; on the machine without that check, run.sh does."""
        [loop] = re.findall(
            r'(?ms)^for check in "\$\{checks\[@\]\}"; do$.*?^done$', RUN
        )
        stubs = """check() { basename "$1"; }
python3() { [[ "$2" == *browser.mark_failed* ]] && echo mark; }
restore="" SHARE="$1" within=25 failed=()
checks=(checks/92-maintenance.py checks/95-reboot.py checks/96-lost-card.py)
"""
        for share, mark in (("", []), ("disks", ["mark"])):
            run = bash(stubs + loop, share)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(
                run.stdout.split(),
                ["92-maintenance.py", *mark, "95-reboot.py", "96-lost-card.py"],
            )

    def test_17_install_has_time_for_a_start_that_fails_on_the_acceptance_machine_alone(
        self,
    ):
        [loop] = re.findall(
            r'(?ms)^for check in "\$\{checks\[@\]\}"; do$.*?^done$', RUN
        )
        stubs = """check() { echo "$(basename "$1" .py) $within"; }
restore="" SHARE="$1" within=25 failed=()
checks=(checks/17-install.py checks/45-equipos.py)
"""
        for share in ("", *SHARES):
            run = bash(stubs + loop, share)
            self.assertEqual(run.returncode, 0, run.stderr)
            minutes = 60 if share == "acceptance" else 25
            self.assertEqual(
                run.stdout.splitlines(),
                [f"17-install {minutes}", "45-equipos 25"],
                share,
            )

    def test_the_strict_server_s_install_has_the_time_that_the_uninstall_s_has(self):
        [loop] = re.findall(
            r'(?ms)^for check in "\$\{checks\[@\]\}"; do$.*?^done$', RUN
        )
        stubs = """check() { echo "$(basename "$1" .py) $within"; }
restore="" SHARE="$1" within=25 failed=()
checks=(uninstall/install.py checks/97-entrance.py)
"""
        run = bash(stubs + loop, "strict-server")
        self.assertEqual(
            run.stdout.splitlines(), ["install 60", "97-entrance 25"], run.stderr
        )

    def test_the_machines_whose_checks_read_the_graphics_card_have_one(self):
        [card] = re.findall(r"(?m)^ *(\[\[ .*)\"\$MACHINE\" 'sudo mkdir /dev/dri", RUN)
        have = {
            share
            for share in SHARES
            if bash(f'restore="" SHARE="$1"\n{card}echo card', share).stdout
        }
        read = {
            share
            for share in SHARES
            if {"93-open-page", "95-reboot"} & set(checks(share))
        }
        self.assertLessEqual(read, have)
        self.assertNotIn("acceptance", have)
        self.assertEqual(
            bash(f'restore="" SHARE="$1"\n{card}echo card', "strict-server").stdout,
            "",
            "Ubuntu's kernel may have made /dev/dri itself",
        )

    def test_the_program_that_holds_the_ports_is_a_container_on_the_strict_server_alone(
        self,
    ):
        """Its name is what the installer says of it (10-mastercontainer)."""
        [comes] = re.findall(r"(?ms)^beside_another_program\(\) \{.*?^\}$", RUN)
        stubs = 'python3() { echo "$3 $BESIDE"; }; work=.\n'
        for share in ("", *SHARES, "strict-server"):
            run = bash(
                f'{stubs}SHARE="$1"\n{comes}\nbeside_another_program; wait', share
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(
                run.stdout.splitlines()[0],
                "publish otro" if share == "strict-server" else "install Nginx",
                share,
            )

    def test_each_machine_claims_a_centre_of_its_own(self):
        self.assertLessEqual({*SHARES, "strict-server"}, set(centre.JOBS))

    def test_another_share_is_refused(self):
        run = share_of("night")
        self.assertNotEqual(run.returncode, 0)
        self.assertEqual(run.stdout, "")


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

    def test_a_release_s_candidate_runs_each_uninstall_too(self):
        for system in ("debian", "ubuntu", "restore"):
            self.assertIn(
                "runs on a disposable GitHub runner",
                self.refused("v1.5.0", "uninstall", system),
            )

    def run_on(self, system):
        """What the loop over the uninstall's checks does there, in its order, with run.sh's functions only named."""
        script = (HERE / "run.sh").read_text(encoding="utf-8")
        [loop] = re.findall(r"""(?ms)^  case "\$uninstall" in\n.*?^  done$""", script)
        named = 'check() { basename "$1" .py; [ -z "$stage" ]; }; secret() { echo "$1"; }; new_secrets() { echo new_secrets; }; python3() { basename "$1" .py; echo "[$stage]"; }'
        start = "stage= RESTORE_PASSWORD= failed=() uninstall=$1"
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
        """closed.py removes the suite, and that password's file and the certificate with it (#655, #657, #658). The
        certificate is kept outside the checks: its failure has the name of its stage, which ends with it."""
        self.assertEqual(
            self.run_on("restore"),
            "15-wizard install cancel RESTORE_PASSWORD certificate [keep the suite's certificate] "
            "closed new_secrets restore_kept broken-database",
        )
        self.assertEqual(self.run_on("ubuntu"), "15-wizard install cancel closed again")
        self.assertEqual(
            self.run_on("debian"),
            "15-wizard install 70-talk taken-ports 70-talk earlier-disk cancel closed kept-after-reboot again",
        )


class StandIn(unittest.TestCase):
    """run.sh's as_a_release: a release's run that starts from a test build, for no release has the Entrance (#694)."""

    IMAGE = "ghcr.io/aps-conecta/gestion-mastercontainer"

    def as_a_release(self, tag):
        """The server's bundle after it, and what was asked of Docker, on the runner and on the server alike."""
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        installed, ours, tools = (folder / n for n in ("gestion", "ours", "bin"))
        for made in (installed / "trusted-cacerts", ours, tools):
            made.mkdir(parents=True)
        (installed / "VERSION").write_text("v0.0.0-ci.7\n")
        (installed / "images.lock").write_text(
            f"{self.IMAGE}@sha256:{'a' * 64}\nother@sha256:{'b' * 64}\n"
        )
        (ours / "services.json").write_text("of the release under test")
        if tag.startswith("v0.0.0-ci."):
            (ours / "trusted-cacerts").mkdir()
        for tool, does in (
            ("sudo", 'exec "$@"'),
            ("systemctl", ":"),
            (
                "docker",
                f"""echo "$*" >> {folder}/asked
case "$1 $2" in
"build "*) cat >> {folder}/asked ;;
"push "*) echo "ci: digest: sha256:{"c" * 64} size: 3" ;;
"image inspect") echo sha256:old ;;
esac""",
            ),
            (
                "machine",
                f'sh -c "$(sed "s|/opt/aps-conecta/gestion|{installed}|g" <<< "$1")"',
            ),
        ):
            (tools / tool).write_text(f"#!/bin/bash\n{does}\n")
            (tools / tool).chmod(0o755)
        (installed / "bootstrap").mkdir()
        (installed / "bootstrap/mastercontainer.sh").write_text(
            f"echo start $1 >> {folder}/asked\n"
        )
        script = "\n".join(
            re.search(rf"(?ms)^{name}\(\) {{.*?^}}$", RUN)[0]
            for name in ("own_services", "pushed", "as_a_release")
        )
        [installed_master] = re.findall(r"(?m)^installed_master\(\) .*$", RUN)
        subprocess.run(
            [
                "bash",
                "-euo",
                "pipefail",
                "-c",
                f"cd {folder}\n{installed_master}\n{script}\n"
                f"bundle() {{ cd {ours} && tar -cz *; }}\nas_a_release v0.0.1".replace(
                    "aps/acceptance/one-command.sh", "true"
                ),
            ],
            env={
                "PATH": f"{tools}:{os.environ['PATH']}",
                "MACHINE": str(tools / "machine"),
                "CONSOLE": "",
                "TAG": tag,
                "UPGRADE_CHANNEL": "run-only",
                "master": self.IMAGE,
            },
            check=True,
        )
        return installed, (folder / "asked").read_text()

    def test_the_test_build_s_server_becomes_one_of_a_release_before_every_other(self):
        installed, asked = self.as_a_release("v1.5.0")
        self.assertEqual((installed / "VERSION").read_text(), "v0.0.1\n")
        self.assertEqual(
            (installed / "images.lock").read_text(),
            f"{self.IMAGE}@sha256:{'c' * 64}\nother@sha256:{'b' * 64}\n",
        )
        self.assertIn(
            f"FROM {self.IMAGE}@sha256:{'a' * 64}\nLABEL org.opencontainers.image.version=v0.0.1\n",
            asked,
        )
        # its container starts from that image, and only then does the test build's go
        self.assertIn("start keep\nimage inspect", asked)
        self.assertTrue(asked.endswith("image rm --force sha256:old\n"), asked)

    def test_its_names_and_certificates_are_those_of_the_build_under_test(self):
        for tag, trusted in (("v1.5.0", False), ("v0.0.0-ci.8", True)):
            installed, _ = self.as_a_release(tag)
            self.assertEqual(
                (installed / "services.json").read_text(), "of the release under test"
            )
            self.assertEqual((installed / "trusted-cacerts").exists(), trusted, tag)
