# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Behaviour of the static gates and the release bundle, driven through their command lines."""

import contextlib
import hashlib
import http.server
import json
import os
import re
import runpy
import shlex
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import textwrap
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import ClassVar
from unittest import mock

GATES = Path(__file__).resolve().parent
REPO = GATES.parents[1]
sys.path[:0] = [str(GATES)]
from terminal import run_at_terminal


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def write(folder, files):
    for name, text in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


class Repo:
    """A throwaway git repo: an 'upstream' base commit, then fork changes on top."""

    def __init__(self, files):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name)
        git(self.path, "init", "-q")
        git(self.path, "config", "user.email", "t@example.org")
        git(self.path, "config", "user.name", "t")
        self.write(files)
        self.base = self.commit()
        git(self.path, "tag", "v0.0.1")

    def write(self, files):
        write(self.path, files)

    def delete(self, name):
        git(self.path, "rm", "-q", name)

    def commit(self):
        git(self.path, "add", "-A")
        git(self.path, "commit", "-q", "-m", "x")
        return git(self.path, "rev-parse", "HEAD")

    def keep_list(self, *entries, base=None):
        lines = (
            [f"# base: {base or self.base} upstream fixture v0.0.1"]
            + list(entries)
            + ["aps/ APS layer"]
        )
        self.write({"aps/keep-list.txt": "\n".join(lines) + "\n"})

    def close(self):
        self._tmp.cleanup()


def write_suite_back(path, volume):
    """The suite's lock and checks (suite-back.sh) at `path`, with the folder `volume` as AIO's configuration volume."""
    text = (REPO / "Containers/mastercontainer/suite-back.sh").read_text(
        encoding="utf-8"
    )
    path.write_text(
        text.replace("/mnt/docker-aio-config", str(volume)), encoding="utf-8"
    )


def hold_suite(test, suite_back, who):
    """A process that has the suite as the task `who`, until it is killed or its input ends."""
    holder = subprocess.Popen(
        [
            "bash",
            "-c",
            f"source {suite_back} && take_suite wait '{who}' && echo held && exec cat",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    test.assertEqual(holder.stdout.readline(), "held\n")
    return holder


def run_gate(name, repo, *extra):
    r = subprocess.run(
        [sys.executable, "-I", str(GATES / name), "--repo", str(repo.path), *extra],
        capture_output=True,
        check=False,
        text=True,
    )
    return r.returncode, r.stdout + r.stderr


class ConformanceGate(unittest.TestCase):
    def setUp(self):
        self.repo = Repo({"php/a.php": "a\n", "php/b.php": "b\n", "readme.md": "r\n"})
        self.addCleanup(self.repo.close)

    def test_undeclared_change_to_an_upstream_file_fails_naming_it(self):
        self.repo.write({"php/a.php": "changed\n"})
        self.repo.keep_list()
        self.repo.commit()
        code, out = run_gate(
            "conformance.py", self.repo, "--upstream", str(self.repo.path)
        )
        self.assertEqual(code, 1, out)
        self.assertIn("M php/a.php", out)

    def test_undeclared_deletion_of_an_upstream_file_fails_naming_it(self):
        self.repo.delete("php/b.php")
        self.repo.keep_list()
        self.repo.commit()
        code, out = run_gate(
            "conformance.py", self.repo, "--upstream", str(self.repo.path)
        )
        self.assertEqual(code, 1, out)
        self.assertIn("D php/b.php", out)

    def test_changes_declared_by_file_or_directory_entries_pass(self):
        self.repo.write(
            {"php/a.php": "changed\n", "readme.md": "ours\n", "aps/tool.py": "x\n"}
        )
        self.repo.delete("php/b.php")
        self.repo.keep_list("php/ PHP rebranding", "readme.md APS front page")
        self.repo.commit()
        code, out = run_gate(
            "conformance.py", self.repo, "--upstream", str(self.repo.path)
        )
        self.assertEqual(code, 0, out)

    def test_entry_that_matches_no_difference_fails_as_stale(self):
        self.repo.keep_list("readme.md APS front page")
        self.repo.commit()
        code, out = run_gate(
            "conformance.py", self.repo, "--upstream", str(self.repo.path)
        )
        self.assertEqual(code, 1, out)
        self.assertIn("stale", out)
        self.assertIn("readme.md", out)

    def test_entry_without_a_reason_fails(self):
        self.repo.write({"readme.md": "ours\n"})
        self.repo.keep_list("readme.md")
        self.repo.commit()
        code, out = run_gate(
            "conformance.py", self.repo, "--upstream", str(self.repo.path)
        )
        self.assertEqual(code, 1, out)
        self.assertIn("no reason", out)

    def test_base_that_is_not_the_named_upstream_tag_fails(self):
        self.repo.write({"php/a.php": "changed\n"})
        fork_commit = self.repo.commit()
        self.repo.keep_list("php/a.php PHP rebranding", base=fork_commit)
        self.repo.commit()
        code, out = run_gate(
            "conformance.py", self.repo, "--upstream", str(self.repo.path)
        )
        self.assertEqual(code, 1, out)
        self.assertIn("is not upstream tag v0.0.1", out)

    def test_keep_list_without_a_base_commit_fails(self):
        self.repo.write({"aps/keep-list.txt": "aps/ APS layer\n"})
        self.repo.commit()
        code, out = run_gate(
            "conformance.py", self.repo, "--upstream", str(self.repo.path)
        )
        self.assertEqual(code, 1, out)
        self.assertIn("no '# base", out)
        self.assertNotIn("Traceback", out)


# Fixture codes only: the gate itself proves no real register code is named here.
CODE, OTHER_CODE = "999999", "999998"
REGISTER = "aps/deis/establecimientos-deis-2026-07-23.csv"


class DeisCodeCheck(unittest.TestCase):
    def setUp(self):
        self.repo = Repo(
            {
                "readme.md": "r\n",
                REGISTER: f"codigo,tipo,nombre\n{CODE},CESFAM,Uno\n{OTHER_CODE},SAPU,Dos\n",
            }
        )
        self.addCleanup(self.repo.close)

    def test_tracked_file_naming_a_register_code_fails_with_its_location(self):
        self.repo.write(
            {"aps/sites/demo.sh": "SITE_NOMBRE=x\nSITE_DEIS=" + CODE + "\n"}
        )
        self.repo.commit()
        code, out = run_gate("deis_codes.py", self.repo)
        self.assertEqual(code, 1, out)
        self.assertIn("aps/sites/demo.sh:2", out)

    def test_a_code_without_a_deis_label_fails(self):
        self.repo.write(
            {
                "docs.md": "El centro "
                + OTHER_CODE
                + " queda en la comuna\nsites/"
                + CODE
                + "/site.sh\n"
            }
        )
        self.repo.commit()
        code, out = run_gate("deis_codes.py", self.repo)
        self.assertEqual(code, 1, out)
        for n in (1, 2):
            self.assertIn(f"docs.md:{n}:", out)

    def test_numbers_that_are_not_register_codes_pass(self):
        self.repo.write(
            {
                "notes.md": "DEIS 2026-07\nDEIS 123456\nport 8443\n1" + CODE + "\n"
                "sha256:ab" + CODE + "cd\n"
            }
        )
        self.repo.commit()
        code, out = run_gate("deis_codes.py", self.repo)
        self.assertEqual(code, 0, out)

    def test_the_register_and_untracked_files_are_not_scanned(self):
        self.repo.write({"aps/sites/local.sh": "SITE_DEIS=" + CODE + "\n"})
        code, out = run_gate("deis_codes.py", self.repo)
        self.assertEqual(code, 0, out)

    def test_a_tree_without_the_register_fails(self):
        self.repo.delete(REGISTER)
        self.repo.commit()
        code, out = run_gate("deis_codes.py", self.repo)
        self.assertNotEqual(code, 0, out)
        self.assertIn("no DEIS register", out)


PINNED = [
    {
        "id": "inicio",
        "name": "Inicio",
        "source": "fork",
        "repo": "APS-Conecta/inicio",
        "tag": "v1.2.3",
    },
    {
        "id": "propia",
        "name": "Propia",
        "source": "own",
        "repo": "APS-Conecta/propia",
        "tag": "v0.1.0",
    },
    {"id": "tienda", "name": "De la tienda", "source": "store"},
    {
        "id": "opcional",
        "name": "Opcional",
        "source": "own",
        "repo": "APS-Conecta/opcional",
        "tag": "v2.0.0",
        "optional": True,
        "summary": "Lo que «Revisar» dice de ella.",
    },
    {
        "id": "ia",
        "name": "IA",
        "source": "own",
        "repo": "APS-Conecta/ia",
        "tag": "v0.2.0",
        "ai": True,
    },
]


class AppPinsGate(unittest.TestCase):
    def check(self, pins):
        repo = Repo(
            {"aps/pins.json": pins if isinstance(pins, str) else json.dumps(pins)}
        )
        self.addCleanup(repo.close)
        return run_gate("app_pins.py", repo)

    def test_own_fork_store_and_optional_apps_and_ia_pass(self):
        code, out = self.check(PINNED)
        self.assertEqual(code, 0, out)

    def test_each_planted_defect_fails_naming_its_app(self):
        defects = {
            "a version": (
                {**PINNED[1], "version": "la última"},
                "unknown fields ['version']",
            ),
            "no tag": (
                {k: v for k, v in PINNED[1].items() if k != "tag"},
                "None is not a release tag",
            ),
            "a branch for a tag": (
                {**PINNED[1], "tag": "main"},
                "'main' is not a release tag",
            ),
            "a store app with a tag": (
                {**PINNED[2], "tag": "v1.0.0"},
                "a store app has no repo and no tag",
            ),
            "an id that is not an app id": (
                {**PINNED[2], "id": "Tienda"},
                "not a Nextcloud app id",
            ),
            "an id listed twice": (
                {**PINNED[2], "id": "inicio"},
                "id is listed twice",
            ),
            "no name": ({**PINNED[2], "name": " "}, "no Spanish name"),
            "an unknown source": (
                {**PINNED[2], "source": "zip"},
                "not own, fork or store",
            ),
            "an own app without its repo": (
                {k: v for k, v in PINNED[1].items() if k != "repo"},
                "an own app needs its APS-Conecta repo",
            ),
            "a repo outside the org": (
                {**PINNED[1], "repo": "nextcloud/propia"},
                "an own app needs its APS-Conecta",
            ),
            "a repo listed twice": (
                {**PINNED[1], "repo": "APS-Conecta/inicio"},
                "repo is listed twice",
            ),
            "a store app with a repo": (
                {**PINNED[2], "repo": "APS-Conecta/tienda"},
                "a store app has no repo",
            ),
            "optional off": (
                {**PINNED[3], "optional": False},
                "optional is true or left out",
            ),
            "an optional app without its summary": (
                {k: v for k, v in PINNED[3].items() if k != "summary"},
                "needs the summary",
            ),
            "a default app with a summary": (
                {**PINNED[1], "summary": "x"},
                "only an optional app has a summary",
            ),
        }
        for defect, (app, message) in defects.items():
            with self.subTest(defect):
                code, out = self.check([PINNED[0], app, PINNED[4]])
                self.assertEqual(code, 1, out)
                self.assertIn(f"app 2 ({app.get('id')}): ", out)
                self.assertIn(message, out)

    def test_ia_is_marked_once(self):
        for pins in (PINNED[:4], [*PINNED[:4], {**PINNED[4], "ai": False}]):
            with self.subTest(pins):
                code, out = self.check(pins)
                self.assertEqual(code, 1, out)
                self.assertIn("ai is true for one app", out)

    def test_a_pin_file_that_is_not_a_list_of_apps_fails(self):
        for pins in ("[{", {"APS-Conecta/ia": "v1.0.0"}, [], ["inicio"]):
            with self.subTest(pins):
                code, out = self.check(pins)
                self.assertEqual(code, 1, out)
                self.assertNotIn("Traceback", out)


# Fixture colours only: the gate itself proves no brand colour is written here.
TOKENS = """:root {
  --aps-violet: #123abc;
  --aps-gold: #F28;
  --aps-paper: white;
}
"""


class BrandGate(unittest.TestCase):
    """Every brand colour comes from the brand token file, and our own stylesheets carry no colour literal at all."""

    def setUp(self):
        self.repo = Repo(
            {
                "aps/brand/tokens.css": TOKENS,
                "aps/provisionador/www/app.css": ".header { background: var(--aps-violet); color: var(--aps-paper); }\n",
                "aps/theme/core/css/server.css": "#header { background: var(--aps-violet); }\n",
                "php/public/style.css": ":root { --color-primary-element: var(--aps-violet); --color-error: #db0606; }\n",
                "php/public/img/logo.svg": '<svg><path fill="#ffffff" stroke="var(--aps-gold)"/></svg>\n',
            }
        )
        self.addCleanup(self.repo.close)

    def test_a_tree_whose_brand_colours_all_come_from_the_token_file_passes(self):
        code, out = run_gate("brand.py", self.repo)
        self.assertEqual(code, 0, out)

    def test_a_stray_brand_colour_fails_naming_where_in_any_case_or_notation(self):
        self.repo.write(
            {
                "php/public/img/logo.svg": '<svg>\n<path fill="#123ABC"/>\n</svg>\n',
                "php/templates/page.twig": '<p style="color: rgba(18, 58, 188, .5)">\n',
                "aps/brand/favicon.svg": '<svg><rect fill="#ff2288"/></svg>\n',
                "php/templates/alpha.twig": '<i style="color: #123abc80">\n<b style="color: #F288">\n',
                "aps/uninstall/www/index.html": '<b style="color: #123abc">\n',
                "aps/uninstall/mockup/build.py": 'V = "#123abc"\n',
            }
        )
        self.repo.commit()
        code, out = run_gate("brand.py", self.repo)
        self.assertEqual(code, 1, out)
        for where in (
            "php/public/img/logo.svg:2",
            "php/templates/page.twig:1",
            "aps/brand/favicon.svg:1",
            "php/templates/alpha.twig:1",
            "php/templates/alpha.twig:2",
            "aps/uninstall/www/index.html:1",
        ):
            self.assertIn(where, out)
        self.assertNotIn("mockup", out)

    def test_a_colour_literal_in_our_own_stylesheets_fails_and_upstreams_are_left_alone(
        self,
    ):
        self.repo.write(
            {
                "aps/provisionador/www/app.css": ".pin { border: 4px solid #fff; }\n"
                ".map { color: color(srgb 0.1 0.2 0.3); }\n",
                "aps/theme/core/css/server.css": "body { --blur: rgba(255, 255, 255, .9); }\n",
                "aps/uninstall/www/uninstall.css": "h2 { color: black; background: #eee; }\n",
            }
        )
        self.repo.commit()
        code, out = run_gate("brand.py", self.repo)
        self.assertEqual(code, 1, out)
        self.assertIn("aps/provisionador/www/app.css:1", out)
        self.assertIn("aps/provisionador/www/app.css:2", out)
        self.assertIn("aps/theme/core/css/server.css:1", out)
        self.assertIn("aps/uninstall/www/uninstall.css:1", out)
        self.assertNotIn("php/public/style.css", out)

    def test_a_tree_without_the_brand_token_file_fails(self):
        self.repo.delete("aps/brand/tokens.css")
        self.repo.commit()
        code, out = run_gate("brand.py", self.repo)
        self.assertNotEqual(code, 0, out)
        self.assertIn("no brand token file", out)


NOTES = REPO / "aps/release/novedades.sh"


class NovedadesGate(unittest.TestCase):
    """Each line of a notes file in aps/novedades/ names its audience."""

    def setUp(self):
        self.repo = Repo(
            {"aps/novedades/one.txt": "Novedades: Ahora puede ver su agenda.\n"}
        )
        self.addCleanup(self.repo.close)

    def test_lines_marked_for_staff_or_administrators_pass(self):
        self.repo.write(
            {
                "aps/novedades/two.txt": "Administración: La copia de seguridad avisa.\n\n"
            }
        )
        self.repo.commit()
        code, out = run_gate("novedades.py", self.repo)
        self.assertEqual(code, 0, out)

    def test_a_line_with_no_audience_mark_fails_naming_its_place(self):
        self.repo.write(
            {"aps/novedades/two.txt": "Novedades: Una.\nSin marca: Otra.\nDos\n"}
        )
        self.repo.commit()
        code, out = run_gate("novedades.py", self.repo)
        self.assertEqual(code, 1, out)
        self.assertIn("aps/novedades/two.txt:2", out)
        self.assertIn("aps/novedades/two.txt:3", out)
        self.assertNotIn("one.txt", out)

    def test_a_file_the_release_would_miss_or_cannot_read_fails_naming_it(self):
        files = ("two.md", "sub/three.txt", "año.txt", "with space.txt")
        self.repo.write({f"aps/novedades/{f}": "Novedades: Una.\n" for f in files})
        self.repo.commit()
        code, out = run_gate("novedades.py", self.repo)
        self.assertEqual(code, 1, out)
        for file in files:
            self.assertIn(f"aps/novedades/{file}: ", out)
        self.assertNotIn("one.txt", out)


class NovedadesNotes(unittest.TestCase):
    """The release's notes: the lines of the files added since the previous release, grouped by audience."""

    def setUp(self):
        self.repo = Repo({"aps/novedades/old.txt": "Novedades: Una línea de antes.\n"})
        self.addCleanup(self.repo.close)

    def notes(self, *args):
        return subprocess.run(
            ["bash", str(NOTES), *args],
            cwd=self.repo.path,
            capture_output=True,
            check=True,
            text=True,
        ).stdout

    def test_two_lines_added_since_the_previous_release_are_both_in_the_notes(self):
        self.repo.write(
            {
                "aps/novedades/a.txt": "Novedades: Primera para el personal.\n",
                "aps/novedades/b.txt": "Administración: Segunda para administradores.\n",
            }
        )
        self.repo.commit()
        out = self.notes("v0.0.1")
        self.assertIn("- Primera para el personal.", out)
        self.assertIn("- Segunda para administradores.", out)
        self.assertNotIn("de antes", out)

    def test_a_file_like_a_deleted_one_is_in_the_notes_and_a_renamed_one_is_not(self):
        line = "Novedades: Ahora puede ver en la agenda de su equipo las horas de cada persona"
        self.repo.write(
            {
                "aps/novedades/deleted.txt": f"{line} libres.\n",
                "aps/novedades/renamed.txt": "Administración: La copia avisa.\n",
            }
        )
        self.repo.commit()
        self.repo.delete("aps/novedades/deleted.txt")
        self.repo.delete("aps/novedades/renamed.txt")
        self.repo.write(
            {
                "aps/novedades/similar.txt": f"{line} ocupadas.\n",
                "aps/novedades/moved.txt": "Administración: La copia avisa.\n",
            }
        )
        self.repo.commit()
        out = self.notes("HEAD~1")
        self.assertIn("ocupadas.", out)
        self.assertNotIn("libres.", out)
        self.assertNotIn("La copia avisa.", out)

    def test_with_no_previous_release_every_line_is_in_the_notes(self):
        self.assertIn("- Una línea de antes.", self.notes(""))

    def test_no_new_line_gives_no_notes(self):
        self.assertEqual(self.notes("v0.0.1"), "")

    def run_without_argument(self, gh_script):
        bindir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, bindir)
        gh = bindir / "gh"
        gh.write_text(f"#!/bin/sh\n{gh_script}\n")
        gh.chmod(0o755)
        return subprocess.run(
            ["bash", str(NOTES)],
            check=False,
            cwd=self.repo.path,
            capture_output=True,
            text=True,
            env={
                **os.environ,
                "PATH": f"{bindir}:{os.environ['PATH']}",
                "GITHUB_REPOSITORY": "o/r",
            },
        )

    def test_a_gh_failure_other_than_404_fails_with_no_notes(self):
        result = self.run_without_argument("echo 'gh: HTTP 500' >&2\nexit 1")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")

    def test_the_latest_release_from_gh_is_the_previous_release(self):
        self.repo.write(
            {"aps/novedades/a.txt": "Novedades: Primera para el personal.\n"}
        )
        self.repo.commit()
        result = self.run_without_argument("echo v0.0.1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("- Primera para el personal.", result.stdout)
        self.assertNotIn("de antes", result.stdout)

    def test_no_latest_release_puts_every_line_in_the_notes(self):
        result = self.run_without_argument("echo 'gh: HTTP 404' >&2\nexit 1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("- Una línea de antes.", result.stdout)

    def test_a_file_with_no_final_newline_does_not_run_into_the_next(self):
        self.repo.write(
            {
                "aps/novedades/a.txt": "Novedades: Primera para el personal.",
                "aps/novedades/b.txt": "Administración: Segunda para administradores.\n",
            }
        )
        self.repo.commit()
        out = self.notes("v0.0.1")
        self.assertIn("Novedades para el personal\n- Primera para el personal.\n", out)
        self.assertIn("Para administradores\n- Segunda para administradores.\n", out)


JOBS, IMAGE = "aps/suite/lib/Steps/0002-jobs.php", "aps/images/nextcloud/Dockerfile"
WINDOW = {
    JOBS: "\t$settings->system('maintenance_window_start', 1);\n",
    IMAGE: "FROM nextcloud\nENV NEXTCLOUD_MAINTENANCE_WINDOW=1\n",
}


class MaintenanceWindowGate(unittest.TestCase):
    """The jobs step of the Suite app and the thin Nextcloud image name one maintenance-window hour, the same one."""

    def setUp(self):
        self.repo = Repo(WINDOW)
        self.addCleanup(self.repo.close)

    def test_the_same_hour_in_both_passes(self):
        code, out = run_gate("maintenance_window.py", self.repo)
        self.assertEqual(code, 0, out)

    def test_hours_that_differ_fail_naming_each(self):
        self.repo.write({IMAGE: "FROM nextcloud\nENV NEXTCLOUD_MAINTENANCE_WINDOW=5\n"})
        code, out = run_gate("maintenance_window.py", self.repo)
        self.assertEqual(code, 1, out)
        self.assertIn(f"{JOBS}: 1", out)
        self.assertIn(f"{IMAGE}: 5", out)

    def test_a_file_that_names_no_hour_fails_naming_it(self):
        for path, text in ((JOBS, "<?php\n"), (IMAGE, "FROM nextcloud\n")):
            with self.subTest(path):
                repo = Repo({**WINDOW, path: text})
                self.addCleanup(repo.close)
                code, out = run_gate("maintenance_window.py", repo)
                self.assertEqual(code, 1, out)
                self.assertIn(f"{path} names no maintenance-window hour", out)


DIGEST = "sha256:" + "a" * 64


def services(*images):
    """A container definition file running each (image, image_tag)."""
    return json.dumps(
        {
            "aio_services_v1": [
                {"container_name": f"c{n}", "image": image, "image_tag": tag}
                for n, (image, tag) in enumerate(images)
            ]
        }
    )


PINS = {
    "aps/keep-list.txt": "# base: 0 upstream fixture\ncommunity-containers/ollama/ IA\n",
    "php/containers.json": services(
        ("ghcr.io/nextcloud-releases/aio-apache", DIGEST),
        ("ghcr.io/aps-conecta/gestion-nextcloud", "%AIO_CHANNEL%"),
    ),
    "community-containers/ollama/ollama.json": services(("ollama/ollama", DIGEST)),
    "community-containers/jellyfin/jellyfin.json": services(
        ("jellyfin/jellyfin", "latest")
    ),  # never run
}


class PinsGate(unittest.TestCase):
    """Every image the suite runs but our own, and every Model «IA» may pull, is pinned by digest: the official
    images and the community containers the keep-list declares, and each Model of the list — never a bare tag —
    checked against Ollama's registry, so a tag that moved off its pin fails the gate before a release ships."""

    LIST: ClassVar[list] = [
        {"model": "gemma4:e2b", "digest": DIGEST},
        {"model": "gemma4:e4b", "digest": "sha256:" + "b" * 64},
    ]

    def gate(self, models=None, moved=None, first=(), **files):
        """Runs the pins gate, as aps/gates/run.sh does, on a repo whose Model list is `models` (the class's when none)
        and files `files` changed, against a stand-in for Ollama's registry that serves each tag at the digest the list
        pins — `moved` overrides what one tag serves, or makes the registry answer nothing (HTTP 404), and the first
        Model's tag gets the statuses `first` before that; returns the exit code and what the gate printed."""
        models = self.LIST if models is None else models
        repo = Repo(
            {
                **PINS,
                **files,
                "aps/provisionador/model.json": json.dumps(models),
            }
        )
        self.addCleanup(repo.close)
        answers = {}
        for model in models:
            if not isinstance(model, dict) or ":" not in str(model.get("model")):
                continue  # a shape the gate fails on before it asks the registry
            name, version = str(model["model"]).rsplit(":", 1)
            answers[("HEAD", f"/v2/library/{name}/manifests/{version}")] = (
                200,
                {
                    "ollama-content-digest": str(model.get("digest")).removeprefix(
                        "sha256:"
                    )
                },
                b"",
            )
        for tag, digest in (moved or {}).items():
            name, version = tag.rsplit(":", 1)
            answers[("HEAD", f"/v2/library/{name}/manifests/{version}")] = (
                (404, {}, b"")
                if digest is None
                else (
                    200,
                    {"ollama-content-digest": digest.removeprefix("sha256:")},
                    b"",
                )
            )
        if first:
            asked = next(iter(answers))
            answers[asked] = [*((status, {}, b"") for status in first), answers[asked]]
        code, out, self.waits = run_as_ci(
            self, "pins.py", repo, "--registry", serve(self, answers)
        )
        return code, out

    def test_the_committed_tree_passes(self):
        models = json.loads(
            (REPO / "aps" / "provisionador" / "model.json").read_text(encoding="utf-8")
        )
        code, out = self.gate(models)
        self.assertEqual(code, 0, out)

    def test_images_by_digest_ours_by_release_and_each_model_with_its_digest_pass(self):
        code, out = self.gate()
        self.assertEqual(code, 0, out)

    def test_an_image_by_tag_fails_naming_its_file_and_container(self):
        for path in ("php/containers.json", "community-containers/ollama/ollama.json"):
            with self.subTest(path):
                code, out = self.gate(
                    **{
                        path: services(
                            ("ollama/ollama", DIGEST), ("ollama/ollama", "0.40.16")
                        )
                    }
                )
                self.assertEqual(code, 1, out)
                self.assertIn(
                    f"{path}: c1 runs ollama/ollama:0.40.16, not pinned by digest", out
                )

    def test_a_bare_model_tag_or_a_model_without_its_digest_fails_naming_it(self):
        for model, digest in (
            ("gemma4:e2b", None),
            ("gemma4:e2b", "e2b"),
            ("gemma4", DIGEST),
        ):
            with self.subTest((model, digest)):
                entry = {"model": model, **({"digest": digest} if digest else {})}
                code, out = self.gate([entry, self.LIST[1]])
                self.assertEqual(code, 1, out)
                self.assertIn(
                    f"aps/provisionador/model.json: {model} is not pinned by its tag and digest",
                    out,
                )

    def test_a_tag_the_registry_moved_off_its_pinned_digest_fails_naming_the_model(
        self,
    ):
        """The gate asks Ollama's registry what digest each Model's tag serves: one that moved off the pin fails
        the gate naming the Model and the digest the registry serves now, while the Model still pinned passes."""
        moved = "sha256:" + "c" * 64
        code, out = self.gate(moved={"gemma4:e4b": moved})
        self.assertEqual(code, 1, out)
        self.assertIn("gemma4:e4b moved", out)
        self.assertIn(moved, out)
        self.assertIn(self.LIST[1]["digest"], out)

    def test_the_embedding_model_of_the_committed_list_is_checked_as_every_model(self):
        models = json.loads(
            (REPO / "aps" / "provisionador" / "model.json").read_text(encoding="utf-8")
        )
        (tag,) = (model["model"] for model in models if model.get("embedding"))
        code, out = self.gate(models, moved={tag: "sha256:" + "c" * 64})
        self.assertEqual(code, 1, out)
        self.assertIn(f"{tag} moved", out)

    def test_a_tag_the_registry_no_longer_serves_fails_naming_the_model(self):
        code, out = self.gate(moved={"gemma4:e4b": None})
        self.assertEqual(code, 1, out)
        self.assertIn("gemma4:e4b", out)
        self.assertEqual(self.waits, [], out)

    def test_a_registry_that_refuses_or_drops_a_request_is_asked_again(self):
        for status, why in ((429, "429"), (500, "500"), (None, "closed connection")):
            with self.subTest(status):
                code, out = self.gate(first=[status])
                self.assertEqual(code, 0, out)
                self.assertRegex(
                    out, f"try 2 of 3 .*gemma4:e2b: .*did not answer: .*{why}"
                )
                self.assertEqual(self.waits, ["120"])

    def test_a_pin_that_is_wrong_fails_at_once_though_another_request_was_refused(self):
        moved = "sha256:" + "c" * 64
        code, out = self.gate(moved={"gemma4:e4b": moved}, first=[429])
        self.assertEqual(code, 1, out)
        self.assertIn("gemma4:e4b moved", out)
        self.assertIn("gemma4:e2b: Ollama's registry did not answer", out)
        self.assertEqual(self.waits, [], out)

    def test_a_registry_that_does_not_answer_fails_the_gate_naming_it(self):
        repo = Repo({**PINS, "aps/provisionador/model.json": json.dumps(self.LIST)})
        self.addCleanup(repo.close)
        code, out = run_gate("pins.py", repo, "--registry", "http://127.0.0.1:1")
        self.assertEqual(code, 1, out)
        self.assertIn("did not answer", out)


class StandIn(http.server.BaseHTTPRequestHandler):
    """The services two gates and the images' build ask, each serving what its test set up: the app store's list of apps for the store gate,
    and Ollama's registry for the pins gate's Models; and the host of the App releases the image ships. The answers live on the server each test starts, in its
    `answers`: (method, path): (status, headers, body), or a list of them, each given once; a status of None cuts the
    connection with no answer."""

    def log_message(self, *args):
        pass  # the stand-in answers, not chats

    def _answer(self):
        answer = self.server.answers.get(
            (self.command, self.path.split("?", 1)[0]), (404, {}, b"")
        )
        status, headers, body = answer.pop(0) if isinstance(answer, list) else answer
        if status is None:
            return
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD" and body:
            self.wfile.write(body)

    do_GET = do_HEAD = _answer


def serve(test, answers):
    """The address of a StandIn that gives these answers until the test ends."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), StandIn)
    server.answers = answers
    threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
    test.addCleanup(server.server_close)
    # before the close: a server that still serves on its closed socket spins, and slows every later test
    test.addCleanup(server.shutdown)
    return f"http://127.0.0.1:{server.server_address[1]}"


def without_sleep(test):
    """The environment in which `sleep` waits for nothing, and the file that lists the seconds it was asked for."""
    tools = tempfile.TemporaryDirectory()
    test.addCleanup(tools.cleanup)
    waits = Path(tools.name) / "waits"
    waits.touch()
    sleep = Path(tools.name) / "sleep"
    sleep.write_text(f'#!/bin/sh\necho "$1" >> "{waits}"\n', encoding="utf-8")
    sleep.chmod(0o755)
    return {**os.environ, "PATH": f"{tools.name}:{os.environ['PATH']}"}, waits


def run_as_ci(test, name, repo, *extra):
    """The exit code and output of the gate as aps/gates/run.sh runs it, on the repo, and the seconds it waited."""
    run = (GATES / "run.sh").read_text(encoding="utf-8").splitlines()
    [command] = [line for line in run if f"aps/gates/{name}" in line]
    env, waits = without_sleep(test)
    r = subprocess.run(
        [*command.split(), "--repo", str(repo.path), *extra],
        cwd=REPO,
        env=env,
        capture_output=True,
        check=False,
        text=True,
    )
    return r.returncode, r.stdout + r.stderr, waits.read_text(encoding="utf-8").split()


class StoreGate(unittest.TestCase):
    """The store gate: the store never offers the id of an own or fork app above the release the pin file pins, for
    the Nextcloud version the release's thin image runs. The suite app's nightly job leaves our ids alone, but AIO's
    Nextcloud entrypoint runs `occ app:update --all` when it moves Nextcloud to a newer version, and Nextcloud replaces
    any app whose id the store offers above the version installed, wherever that copy came from: the gate — on every PR
    and nightly — is the alarm that an app needs a release above the store's."""

    # The thin image's Dockerfile: its base image, which holds Nextcloud 34.0.5, and the version it ships.
    IMAGE = (
        "FROM ghcr.io/nextcloud-releases/aio-nextcloud:20261029_150718"
        "@sha256:4e955a9bd3e34d66dd2cd7a30ad0c21559848fa3b9d6304b065c5a1253dbd2ac\n"
        "ENV NEXTCLOUD_VERSION=34.0.7\n"
    )
    PINS: ClassVar[list] = [
        {
            "id": "intravox",
            "name": "Inicio",
            "source": "fork",
            "repo": "APS-Conecta/IntraVox",
            "tag": "v3.2.3",
        },
        {
            "id": "epidemiologia",
            "name": "Epidemiología",
            "source": "own",
            "repo": "APS-Conecta/epidemiologia",
            "tag": "v0.13.1",
        },
        {"id": "groupfolders", "name": "Carpetas de equipo", "source": "store"},
    ]

    def gate(self, store, image=IMAGE, apps_url=None, first=()):
        """Runs the store gate, as aps/gates/run.sh does, on a repo whose pin file is PINS and whose thin image is
        `image`, against a local stand-in for the store (the list `store`, once it gave the statuses `first`);
        `apps_url` overrides where the store's list is asked. Returns the exit code and what the gate
        printed."""
        repo = Repo(
            {
                "aps/pins.json": json.dumps(self.PINS),
                "aps/images/nextcloud/Dockerfile": image,
            }
        )
        self.addCleanup(repo.close)
        answers = {
            ("GET", "/apps.json"): [
                *((status, {}, b"") for status in first),
                (200, {}, json.dumps(store).encode()),
            ]
        }
        code, out, self.waits = run_as_ci(
            self,
            "store.py",
            repo,
            "--apps-url",
            apps_url or f"{serve(self, answers)}/apps.json",
        )
        return code, out

    def release(self, version, spec=">=32 <=35", nightly=False):
        return {
            "version": version,
            "rawPlatformVersionSpec": spec,
            "isNightly": nightly,
        }

    def test_the_store_below_the_pin_passes(self):
        code, out = self.gate(
            [{"id": "intravox", "releases": [self.release("3.2.0")]}],
        )
        self.assertEqual(code, 0, out)

    def test_an_app_the_store_does_not_list_passes(self):
        code, out = self.gate(
            [{"id": "groupfolders", "releases": [self.release("9.0.4")]}],
        )
        self.assertEqual(code, 0, out)

    def test_the_store_above_the_pin_fails_naming_it_and_both_versions(
        self,
    ):
        code, out = self.gate(
            [{"id": "intravox", "releases": [self.release("3.3.0")]}],
        )
        self.assertEqual(code, 1, out)
        for expected in ("intravox", "3.3.0", "v3.2.3", "34.0.7"):
            self.assertIn(expected, out)

    def test_the_store_above_an_own_apps_pin_fails_naming_it(self):
        code, out = self.gate(
            [{"id": "epidemiologia", "releases": [self.release("0.14.0")]}],
        )
        self.assertEqual(code, 1, out)
        for expected in ("epidemiologia", "0.14.0", "v0.13.1"):
            self.assertIn(expected, out)

    def test_a_release_the_nextcloud_version_does_not_admit_never_counts(self):
        # the store's 4.0.0 starts at Nextcloud 35: the release's 34.0.7 does not see it
        code, out = self.gate(
            [{"id": "intravox", "releases": [self.release("4.0.0", spec=">=35 <=35")]}],
        )
        self.assertEqual(code, 0, out)

    def test_the_upper_bound_nextcloud_ignores_does_not_save_the_app(self):
        # Nextcloud's fetcher reads the platform's lower bound alone, so a release bounded "<=33" still comes to 34
        code, out = self.gate(
            [{"id": "intravox", "releases": [self.release("3.4.0", spec=">=32 <=33")]}],
        )
        self.assertEqual(code, 1, out)

    def test_a_prerelease_or_a_nightly_above_the_pin_never_counts(self):
        releases = [
            self.release("3.4.0-rc.1"),
            self.release("3.3.0", nightly=True),
        ]
        code, out = self.gate(
            [{"id": "intravox", "releases": releases}],
        )
        self.assertEqual(code, 0, out)

    def test_a_store_that_does_not_answer_fails_the_gate_naming_it(self):
        code, out = self.gate(
            [{"id": "intravox", "releases": [self.release("3.2.0")]}],
            apps_url="http://127.0.0.1:9/apps.json",
        )
        self.assertEqual(code, 1, out)
        self.assertIn("the app store did not answer", out)

    def test_a_store_that_refuses_or_drops_a_request_is_asked_again(self):
        for status, why in ((429, "429"), (500, "500"), (None, "closed connection")):
            with self.subTest(status):
                code, out = self.gate([], first=[status])
                self.assertEqual(code, 0, out)
                self.assertRegex(out, f"try 2 of 3 .*did not answer: .*{why}")
                self.assertEqual(self.waits, ["120"])

    def test_a_store_that_answers_an_error_of_the_request_is_asked_once(self):
        code, out = self.gate([], first=[404])
        self.assertEqual(code, 1, out)
        self.assertIn("the app store answered: HTTP Error 404", out)
        self.assertEqual(self.waits, [], out)

    def test_an_image_that_names_no_nextcloud_version_fails(self):
        code, out = self.gate([], image="FROM scratch\n")
        self.assertEqual(code, 1, out)
        self.assertIn("aps/images/nextcloud/Dockerfile names no Nextcloud version", out)


class UpdatesOn(unittest.TestCase):
    """What Nextcloud's start asks AIO before it updates the store's apps: only an answer that says that automatic
    updates are on lets it. A stand-in for curl keeps what it was given and serves AIO's answer, or none."""

    CURL = """#!/usr/bin/env bash
printf '%s\\n' "$@" > "$SEEN/arguments"; cat > "$SEEN/input"
[ -n "$ANSWER" ] || exit 7
printf '%s' "$ANSWER"
"""

    def test_only_aios_switch_on_lets_the_start_update_store_apps(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), {"curl": self.CURL})
            (Path(tmp) / "curl").chmod(0o755)
            for answer, updates in (
                ('{"daily_backup_time":"05:00","automatic_updates":true}', True),
                ('{"daily_backup_time":"05:00","automatic_updates":false}', False),
                ("", False),
            ):
                with self.subTest(answer):
                    run = subprocess.run(
                        [str(REPO / "aps/images/nextcloud/updates-on.sh")],
                        env={
                            "PATH": f"{tmp}:{os.environ['PATH']}",
                            "SEEN": tmp,
                            "ANSWER": answer,
                            "AIO_TOKEN": "token-de-prueba",
                        },
                        capture_output=True,
                        check=False,
                    )
                    self.assertEqual(updates, run.returncode == 0)
                    given = (Path(tmp) / "input").read_text()
                    self.assertEqual("X-APS-Token: token-de-prueba\n", given)
                    self.assertNotIn(
                        "token-de-prueba", (Path(tmp) / "arguments").read_text()
                    )


class ServerRelease(unittest.TestCase):
    """The thin Nextcloud image's build takes Nextcloud's release only if the signature of the pinned key verifies it
    and it is the version asked for; it then replaces the server's code and keeps what AIO's image added. A stand-in
    for curl serves the release, signed by a key made for the test."""

    IMAGE = REPO / "aps/images/nextcloud"
    CURL = """#!/usr/bin/env bash
while [ "$#" -gt 1 ]; do [ "$1" != -o ] || to=$2; shift; done
cp "$SERVED/${1##*/}" "$to"
"""
    OLD: ClassVar[dict] = {
        "version.php": "$OC_VersionString = '34.0.5';\n",
        "occ": "old",
        "lib/changed.php": "old",
        "lib/dropped.php": "old",
        "config/config.sample.php": "old",
    }
    AIO: ClassVar[dict] = {
        "apps/nextcloud-aio/appinfo/info.xml": "AIO's",
        "config/aio.config.php": "AIO's",
        "custom_apps/kept": "AIO's",
        "data/kept": "AIO's",
    }
    NEW: ClassVar[dict] = {
        "version.php": "$OC_VersionString = '34.0.7';\n",
        "occ": "new",
        "lib/changed.php": "new",
        "lib/added.php": "new",
        "config/config.sample.php": "new",
    }

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.served = self.tmp / "served"
        self.server = self.tmp / "server"
        write(self.server, self.OLD | self.AIO)
        (self.server / "occ").chmod(0o755)
        write(self.tmp / "bin", {"curl": self.CURL})
        (self.tmp / "bin/curl").chmod(0o755)
        self.key = self.signer("release")
        self.serve(self.key, self.NEW)

    def gpg(self, home, *args):
        return subprocess.run(
            ["gpg", "--homedir", str(home), "--batch", *args],
            capture_output=True,
            check=True,
            text=True,
        ).stdout

    def signer(self, name):
        """A new signing key: its gpg home, which holds its public key in `key.asc`."""
        home = self.tmp / name
        home.mkdir(mode=0o700)
        self.addCleanup(
            subprocess.run, ["gpgconf", "--homedir", str(home), "--kill", "all"]
        )
        self.gpg(home, "--passphrase", "", "--quick-gen-key", name, "ed25519", "sign")
        (home / "key.asc").write_text(self.gpg(home, "--armor", "--export"))
        return home

    def fingerprint(self, home):
        listed = self.gpg(home, "--with-colons", "--list-keys")
        return re.search(r"(?m)^fpr:+(\w+):", listed)[1]

    def serve(self, home, files):
        """Serves `files` as the release 34.0.7, signed by the key in `home`."""
        shutil.rmtree(self.served, ignore_errors=True)
        write(self.served / "nextcloud", files)
        archive = self.served / "nextcloud-34.0.7.tar.bz2"
        with tarfile.open(archive, "w:bz2") as tar:
            tar.add(self.served / "nextcloud", "nextcloud")
        self.gpg(home, "--armor", "--detach-sign", str(archive))

    def held(self):
        return {
            str(path.relative_to(self.server)): path.read_text()
            for path in self.server.rglob("*")
            if path.is_file()
        }

    def build(self, key=None):
        """Runs the build's step with the pinned fingerprint of the release key and the key file of `key`."""
        r = subprocess.run(
            [
                self.IMAGE / "server-release.sh",
                "34.0.7",
                (key or self.key) / "key.asc",
                self.fingerprint(self.key),
                self.server,
            ],
            env={
                **os.environ,
                "PATH": f"{self.tmp / 'bin'}:{os.environ['PATH']}",
                "SERVED": str(self.served),
                "LC_ALL": "C",
            },
            capture_output=True,
            check=False,
            text=True,
        )
        return r.returncode, r.stdout + r.stderr

    def refused(self, said, key=None, left=OLD | AIO):
        code, out = self.build(key)
        self.assertNotEqual(code, 0, out)
        self.assertIn(said, out)
        self.assertEqual(self.held(), left)

    def test_the_release_replaces_the_code_and_keeps_what_aio_added(self):
        code, out = self.build()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.held(), self.NEW | self.AIO)
        self.assertTrue(os.access(self.server / "occ", os.X_OK))

    def test_an_archive_that_is_not_the_signed_one_is_refused(self):
        with (self.served / "nextcloud-34.0.7.tar.bz2").open("ab") as archive:
            archive.write(b"x")
        self.refused("BAD signature")

    def test_a_signature_of_another_key_is_refused_even_with_that_key_in_the_file(self):
        other = self.signer("other")
        self.serve(other, self.NEW)
        self.refused("No public key")
        self.refused("not signed by the pinned key", key=other)

    def test_another_release_signed_by_the_pinned_key_is_refused(self):
        self.serve(self.key, self.OLD)
        self.refused("the archive is not Nextcloud 34.0.7")

    def test_a_release_that_does_not_download_is_refused(self):
        (self.served / "nextcloud-34.0.7.tar.bz2.asc").unlink()
        self.refused("nextcloud-34.0.7.tar.bz2.asc")

    def test_a_server_newer_than_the_release_is_refused(self):
        newer = (
            self.OLD | self.AIO | {"version.php": "$OC_VersionString = '34.0.10';\n"}
        )
        write(self.server, newer)
        self.refused("Nextcloud 34.0.10, newer than 34.0.7", left=newer)

    def test_a_server_already_at_the_release_is_accepted(self):
        write(self.server, {"version.php": self.NEW["version.php"]})
        code, out = self.build()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.held(), self.NEW | self.AIO)

    def test_the_repo_holds_nextclouds_release_key_which_the_image_pins(self):
        listed = subprocess.run(
            ["gpg", "--homedir", self.key, "--with-colons", "--show-keys", self.IMAGE / "nextcloud.asc"],
            capture_output=True, check=True, text=True,
        ).stdout  # fmt: skip
        held = re.findall(r"(?m)^pub:.*\nfpr:+(\w+):", listed)
        upstream = (REPO / "Containers/nextcloud/Dockerfile").read_text()
        self.assertEqual(held, re.findall(r"--recv-keys (\w{40});", upstream))
        self.assertIn(f" {held[0]} ", (self.IMAGE / "Dockerfile").read_text())


class AioStartAnswer(unittest.TestCase):
    """The suite port reads AIO's start answer for the text AIO writes as it begins to download a container's image:
    once AIO writes another text, the gates fail instead of the install's log going quiet."""

    def test_aio_writes_before_each_image_download_the_text_the_suite_port_reads(self):
        port = REPO / "aps" / "provisionador" / "suite.py"
        with mock.patch("sys.path", [str(port.parent), *sys.path]):
            text = runpy.run_path(str(port))["DOWNLOADING"]
        pull = (REPO / "php" / "src" / "Docker" / "DockerActionManager.php").read_text(
            encoding="utf-8"
        )
        self.assertEqual(
            pull.count(f'$addToStreamingResponseBody("{text}", $container);'),
            1,
            f"DockerActionManager::PullImage no longer writes «{text}»",
        )


class LostCard(unittest.TestCase):
    """The suite without the graphics card AIO gave it, once the card or its driver is gone: AIO's own code over a
    stand-in for Docker, and the mastercontainer's service at boot over fake commands."""

    # AIO's DockerActionManager with its settings and Docker's API stood in for. Docker refuses what `refused` names
    # ("create", "start") to a container that asks for the card, or to any when `always`. It prints each call, with
    # whether that container asks for the card, then the error AIO ends with, if any.
    PHP = r"""
namespace GuzzleHttp { class Client { public function __construct(array $options) {} } }
namespace GuzzleHttp\Exception {
    class RequestException extends \RuntimeException {
        public function getResponse() { return $this; }
        public function getBody() { return $this; }
        public function getContents() { return $this->getMessage(); }
    }
}
namespace Psr\Http\Message { interface ResponseInterface {} }
namespace AIO\Data {
    class ConfigurationManager {
        public bool $nextcloudEnableDriDevice;
        public string $driDeviceGid = '44';
        public bool $enableNvidiaGpu;
        public function __construct() {
            $this->nextcloudEnableDriDevice = $this->enableNvidiaGpu = \Docker::$case['given'];
        }
        public function setAioVariables(array $variables): void {}
        public function replaceEnvPlaceholders(string $text): string { return $text; }
    }
}
namespace {
    [, $root, $case] = $argv;
    spl_autoload_register(fn($name) => require $root . '/php/src/' . strtr(substr($name, 4), '\\', '/') . '.php');
    ini_set('error_log', '/dev/null');
    final class Docker {
        public static array $case;
        public static bool $card = false;
        public static array $running = []; // the labels of the container that runs
        public static array $made = [];
    }
    Docker::$case = json_decode($case, true);
    readonly class Answer implements Psr\Http\Message\ResponseInterface {
        public function __construct(private string $body = '') {}
        public function getBody() { return $this->body; }
    }
    readonly class Aio extends AIO\Docker\DockerActionManager {
        protected function sendHttpRequest(string $method, string $url, array $options = []): Psr\Http\Message\ResponseInterface {
            if ($method === 'GET') { // the containers that run and have every label asked for
                parse_str(parse_url($url, PHP_URL_QUERY), $query);
                $asked = json_decode($query['filters'], true)['label'];
                return new Answer(json_encode(array_diff($asked, array_keys(Docker::$running)) === [] ? [['Id' => 'c']] : []));
            }
            $call = $method === 'DELETE' ? 'delete' : (str_ends_with($url, '/start') ? 'start' : 'create');
            if ($call === 'create') {
                $host = $options['json']['HostConfig'];
                Docker::$card = isset($host['Runtime']) || isset($host['DeviceRequests']) || isset($host['GroupAdd'])
                    || in_array('/dev/dri', array_column($host['Devices'] ?? [], 'PathOnHost'), true);
                Docker::$made = $options['json']['Labels'];
            }
            echo $call, $call !== 'delete' && Docker::$card ? ' with the card' : '', "\n";
            if (in_array($call, Docker::$case['refused'], true) && (Docker::$card || Docker::$case['always'])) {
                throw new GuzzleHttp\Exception\RequestException('refused', 500);
            }
            if ($call === 'start') {
                Docker::$running = Docker::$made;
            }
            return new Answer();
        }
    }
    $new = fn(string $class) => (new ReflectionClass($class))->newInstanceWithoutConstructor();
    $aio = new Aio(new AIO\Data\ConfigurationManager(), $new(AIO\ContainerDefinitionFetcher::class),
        $new(AIO\Docker\DockerHubManager::class), $new(AIO\Docker\GitHubContainerRegistryManager::class));
    $container = new AIO\Container\Container('nextcloud-aio-ollama', 'IA', 'ollama', 'unless-stopped', 0,
        new AIO\Container\ContainerPorts(), '', new AIO\Container\ContainerVolumes(),
        new AIO\Container\ContainerEnvironmentVariables(), [], '', Docker::$case['devices'], Docker::$case['nvidia'], [], [],
        0, false, [], [], false, [], true, 'latest', new AIO\Container\AioVariables(), '', false, $aio);
    try {
        $aio->CreateContainer($container);
        $aio->StartContainer($container);
    } catch (Exception $e) {
        echo $e->getMessage(), "\n";
    }
    if (Docker::$case['page']) {
        echo $aio->RunsWithoutCard() ? 'the page: without the card' : 'the page: the settings', "\n";
    }
}
"""

    def aio(
        self,
        *refused,
        devices=("/dev/dri",),
        nvidia=False,
        always=False,
        given=True,
        page=False,
    ):
        """What AIO asks of Docker, and says, for a container with these devices; `given`, whether AIO's own settings
        have the server's card; `page`, whether to end with what AIO's page then says of the card."""
        case = {
            "given": given,
            "refused": refused,
            "devices": devices,
            "nvidia": nvidia,
            "always": always,
            "page": page,
        }
        r = subprocess.run(
            ["php", "-r", self.PHP, "--", str(REPO), json.dumps(case)],
            capture_output=True,
            check=False,
            text=True,
        )
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        return r.stdout.splitlines()

    def test_a_container_docker_does_not_start_with_the_card_starts_without_it(self):
        for card in ({}, {"devices": (), "nvidia": True}, {"nvidia": True}):
            with self.subTest(card):
                self.assertEqual(
                    self.aio("start", **card),
                    [
                        "create with the card",
                        "start with the card",
                        "delete",
                        "create",
                        "start",
                    ],
                )

    def test_a_container_docker_does_not_create_with_the_card_is_made_without_it(self):
        # as Docker answers once the NVIDIA Container Toolkit is removed
        self.assertEqual(
            self.aio("create", devices=(), nvidia=True),
            ["create with the card", "create", "start"],
        )

    def test_the_card_stays_while_docker_takes_it(self):
        self.assertEqual(self.aio(), ["create with the card", "start with the card"])

    def test_aio_s_page_reads_from_docker_whether_the_suite_runs_without_the_card(self):
        for name, says, refused, case in (
            ("not started with it", "without the card", ["start"], {}),
            ("not created with it", "without the card", ["create"], {"nvidia": True}),
            ("the card is there", "the settings", [], {}),
            ("AIO gives no card", "the settings", [], {"given": False}),
            ("nothing runs", "the settings", ["start"], {"always": True}),
        ):
            with self.subTest(name):
                self.assertEqual(
                    self.aio(*refused, page=True, **case)[-1], f"the page: {says}"
                )

    def test_a_refusal_the_card_does_not_explain_is_still_an_error(self):
        self.assertEqual(
            self.aio("start", always=True),
            [
                "create with the card",
                "start with the card",
                "delete",
                "create",
                "start",
                "Could not start container nextcloud-aio-ollama: refused",
            ],
        )
        for no_card in ({"devices": ("/dev/fuse",)}, {"nvidia": True, "given": False}):
            with self.subTest(no_card):
                self.assertEqual(
                    self.aio("start", always=True, **no_card),
                    [
                        "create",
                        "start",
                        "Could not start container nextcloud-aio-ollama: refused",
                    ],
                )

    def boot(self, *containers, night=False, made=True):
        """What the mastercontainer's service runs through AIO at boot, over the containers that do not run, each as its
        start's error and what it asks for; `made`, whether the mastercontainer started before."""
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            text = (REPO / "Containers/mastercontainer/lost-card.sh").read_text(
                encoding="utf-8"
            )
            shared = (REPO / "Containers/mastercontainer/suite-back.sh").read_text(
                encoding="utf-8"
            )
            for path, there in (
                ("/mnt/docker-aio-config/data/daily_backup_running", night),
                ("/mnt/docker-aio-config/data/suite-holder", False),
                ("/made", made),
                ("/suite-back.sh", True),
            ):
                self.assertTrue(path in text or path in shared, path)
                own = tmp / Path(path).name
                text = text.replace(path, str(own))
                shared = shared.replace(path, str(own))
                if there:
                    own.touch()
            (tmp / "suite-back.sh").write_text(shared, encoding="utf-8")
            (tmp / "lost-card.sh").write_text(text, encoding="utf-8")
            template = (
                "{{if .State.Error}}{{range .HostConfig.DeviceRequests}}{{.Driver}} {{end}}"
                "{{range .HostConfig.Devices}}{{.PathOnHost}} {{end}}{{end}}"
            )
            stopped = "ps --all --quiet --filter name=nextcloud-aio- --filter status=created --filter status=exited"
            shown = "\n".join(asked if error else "" for error, asked in containers)
            (tmp / "bin").mkdir()
            for name, body in (
                (
                    "docker",
                    f"""case "$*" in
{shlex.quote(stopped)}) echo {" ".join("c" * len(containers))} ;;
{shlex.quote(f"inspect --format {template}")}" c"*) printf "%s\\n" {shlex.quote(shown)} ;;
*) echo "fake: unexpected call: $*" >&2 ;;
esac""",
                ),
                ("su-exec", f'printf "%s\\n" "$*" >> {tmp}/calls'),
            ):
                (tmp / "bin" / name).write_text(f"#!/bin/sh\n{body}\n")
                (tmp / "bin" / name).chmod(0o755)
            (tmp / "calls").touch()
            r = subprocess.run(
                ["bash", str(tmp / "lost-card.sh")],
                env={"PATH": f"{tmp / 'bin'}:{os.environ['PATH']}"},
                capture_output=True,
                check=False,
                text=True,
            )
            self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
            self.assertTrue((tmp / "made").exists())
            return [
                call.removeprefix("www-data php /var/www/docker-aio/php/src/Cron/")
                for call in (tmp / "calls").read_text().splitlines()
            ]

    def test_a_boot_without_the_card_starts_the_suite_again_once(self):
        for asked in ("/dev/dri", "nvidia"):
            with self.subTest(asked):
                self.assertEqual(
                    self.boot(("", ""), ("gone", asked)),
                    ["StopContainers.php", "StartContainers.php"],
                )

    def test_a_night_the_boot_cut_short_goes_on_and_starts_the_suite_itself(self):
        """It waits for Apache, and Apache for the Nextcloud that did not start: stopping them is enough."""
        self.assertEqual(
            self.boot(("gone", "/dev/dri"), night=True), ["StopContainers.php"]
        )

    def test_a_boot_with_nothing_to_mend_leaves_the_suite_alone(self):
        lost = ("gone", "/dev/dri")
        for name, stopped, made in (
            ("every container runs", (), True),
            ("a person stopped the suite", (("", "/dev/dri"),), True),
            ("another failure", (("no network", "/dev/fuse"),), True),
            ("no card, whatever Docker's own runtime", (("no network", ""),), True),
            ("the wizard or the night just made it", (lost,), False),
        ):
            with self.subTest(name):
                self.assertEqual(self.boot(*stopped, made=made), [])

    def test_the_mastercontainer_runs_that_service(self):
        folder = REPO / "Containers/mastercontainer"
        start = (folder / "start.sh").read_text(encoding="utf-8").splitlines()[-1]
        self.assertTrue(start.startswith("exec dinit "), start)
        self.assertEqual(
            set(start.split(" --container ")[1].split()),
            {path.name for path in (folder / "dinit.d").iterdir()},
        )
        service = (folder / "dinit.d/lost-card").read_text(encoding="utf-8")
        for line in (
            "type = scripted",
            "command = /lost-card.sh",
            "start-timeout = 0",
        ):  # dinit's own limit, a minute, would cut it between the stop and the start
            self.assertIn(line, service.splitlines())


# AIO's DockerController over a stand-in for Docker, whose `running` containers run and which has no image of `refused`. It
# prints each container AIO starts or stops, or whose image it downloads early (`pull`), then the error AIO ends with, if
# any.
AIO_CONTROLLER = r"""
namespace DI { class Container { public function get(string $class) { return \Docker::$aio; } } }
namespace AIO\Data {
    class ConfigurationManager {
        public array $aioCommunityContainers = ['caddy', 'ollama'];
        public function getRegisteredSecret(string $secret): string { return \Docker::$case['claim']; }
        public function getDailyBackupTime(): string { return ''; }
        public function getLastBackupTime(): string { return \Docker::$case['last']; }
        public function areAutomaticUpdatesEnabled(): bool { return true; }
        public OfficeSuite $officeSuite = OfficeSuite::Eurooffice;
        public function __get(string $name): mixed { return str_starts_with($name, 'is') ? false : ''; }
        public string $aioToken = '';
        public string $aioUnblockLoginPrivateKey = '';
        public string $aioUnblockLoginPublicKey = '';
        public function registerSecret(string $secret): void {}
        public function isDesecDomain(): bool { return false; }
        public function __set(string $name, mixed $value): void { echo "set $name\n"; }
        public function __call(string $name, array $arguments): void {}
    }
}
namespace AIO\Controller {
    // what the night wrote beside AIO's configuration, by file name
    function file(string $path, int $flags = 0): array|false { return \Docker::$case['files'][basename($path)] ?? false; }
    // what the Entrance wrote in its volume
    function shell_exec(string $command): ?string { return \Docker::$case['entrance'] ?? null; }
}
namespace GuzzleHttp { class Client { public function __construct(array $options) {} } }
namespace {
    [, $root, $case] = $argv;
    spl_autoload_register(fn($name) => require $root . '/php/src/' . strtr(substr($name, 4), '\\', '/') . '.php');
    ini_set('error_log', '/dev/null');
    if (!function_exists('apcu_fetch')) {
        function apcu_fetch(string $key): bool { return false; }
        function apcu_add(string $key, mixed $value): bool { return true; }
    }
    final class Docker {
        public static array $case;
        public static object $aio;
        public static array $held = []; // the token and the private key Nextcloud's container was made with
    }
    Docker::$case = json_decode($case, true);
    readonly class Aio extends AIO\Docker\DockerActionManager {
        public function __construct() {}
        public function StopContainer(AIO\Container\Container $c, bool $force = false): void { echo "stop $c->identifier\n"; }
        public function GetContainerRestartingState(AIO\Container\Container $c): AIO\Container\ContainerState {
            return in_array($c->identifier, Docker::$case['restarting'], true)
                ? AIO\Container\ContainerState::Restarting : AIO\Container\ContainerState::NotRestarting;
        }
        public function GetContainerRunningState(AIO\Container\Container $c): AIO\Container\ContainerState {
            if (Docker::$case['silent']) {
                throw new Exception('Docker does not answer');
            }
            return in_array($c->identifier, Docker::$case['running'], true)
                ? AIO\Container\ContainerState::Running : AIO\Container\ContainerState::Stopped;
        }
        public function DeleteContainer(AIO\Container\Container $c): void {}
        public function ChangeEntrance(AIO\Container\Container $c, bool $pull, ?\Closure $say = null): void {}
        public function GetBackupcontainerExitCode(): int { return Docker::$case['ended']; }
        public function CreateVolumes(AIO\Container\Container $c): void {}
        public function PullImage(AIO\Container\Container $c, bool $pull = true, ?\Closure $say = null): void {
            if ($c->identifier === Docker::$case['refused']) {
                throw new Exception('no image of ' . $c->identifier);
            }
            echo (Docker::$case['asked'] ?? null) === 'pull' ? $c->identifier . "\n" : '';
        }
        public function GetLogs(string $id, string $since = ''): string {
            if (Docker::$case['log'] === null) {
                throw new Exception('Docker does not answer');
            }
            // Docker's own order; each line holds its time, and `since` leaves out the older ones.
            $lines = array_filter(Docker::$case['log'], fn($line) => time() - $line[0] * 60 >= (int)$since);
            return implode('', array_map(fn($line) => "2026-12-26T03:00:00.000000000Z {$line[1]}\r\n", $lines));
        }
        public function CreateContainer(AIO\Container\Container $c, bool $withCard = true): void {
            if ($c->identifier === 'nextcloud-aio-nextcloud') {
                global $config;
                Docker::$held = [$config->aioToken, $config->aioUnblockLoginPrivateKey];
            }
        }
        public function StartContainer(AIO\Container\Container $c, ?\Closure $say = null, bool $withCard = true): void {
            echo $c->identifier, "\n";
            if ($c->identifier === 'nextcloud-aio-database') {
                Docker::$case['running'] = array_diff(Docker::$case['running'], [Docker::$case['stops']]);
            }
        }
        public function ConnectContainerToNetwork(AIO\Container\Container $c): void {}
    }
    Docker::$aio = new Aio();
    $config = new AIO\Data\ConfigurationManager();
    $definitions = new AIO\ContainerDefinitionFetcher($config, new DI\Container());
    $controller = new AIO\Controller\DockerController(Docker::$aio, $definitions, $config,
        new AIO\Desec\DesecManager($config));
    try {
        // act
    } catch (Exception $e) {
        echo $e->getMessage(), "\n";
    }
}
"""


class AioStart(unittest.TestCase):
    """The address container and the place search come with Caddy, whose definition holds them, so any list of AIO's with
    Caddy starts them, a backup's from before them too, and the suite opens without either; what keeps the claimed name from holding the address is
    told to the suite app. A second start leaves Nextcloud its sign-in to AIO. AIO's own start, early download, settings
    route and definitions over a stand-in for Docker."""

    ADDRESS, CADDY = "nextcloud-aio-address", "nextcloud-aio-caddy"
    PLACES = "nextcloud-aio-places"
    MAY_BE_MISSING = (ADDRESS, PLACES)
    PHP = AIO_CONTROLLER.replace(
        "// act",
        r"""if (Docker::$case['asked'] === 'pull') {
            $controller->PullAllContainerImages();
            exit;
        }
        if (in_array(Docker::$case['asked'], ['address_fault', 'containers', 'night', 'entrance'], true)) {
            $config->aioToken = 'token';
            $suite = new AIO\Controller\ApsSuiteController(new AIO\Auth\AuthManager($config), $config, Docker::$aio, $definitions, new AIO\Data\ApsComponents($config));
            echo json_encode($suite->ReadSettings('token')[Docker::$case['asked']]), "\n";
            exit;
        }
        $controller->startTopContainer(true);
        // a second start, beside the containers that run by then, in a PHP of its own, which has no private key
        if (Docker::$case['then'] !== null) {
            $first = Docker::$held;
            Docker::$case['running'] = Docker::$case['then'];
            $config->aioUnblockLoginPrivateKey = '';
            $controller->startTopContainer(true);
            // as the button in «Vista general» signs, and the suite's own app asks
            [$token, $key] = Docker::$held;
            $url = SODIUM_BASE64_VARIANT_URLSAFE_NO_PADDING;
            $signature = sodium_bin2base64(sodium_crypto_sign((string)time(), sodium_base642bin($key, $url)), $url);
            $auth = new AIO\Auth\AuthManager($config);
            echo json_encode([
                'the button' => $auth->checkSignature($signature),
                'the token' => $auth->CheckToken($token),
                'kept' => [$first[0] === $token, $first[1] === $key],
            ]), "\n";
        }""",
    )

    def started(
        self,
        running=(),
        refused=None,
        then=None,
        stops=None,
        asked="start",
        claim="https://n.test",
        log=(),
        restarting=(),
        silent=False,
        files=None,
        entrance=None,
    ):
        """What AIO's start of the suite stops and starts, in order, beside the `running` containers, with no image of
        `refused`; with `then`, a second start follows beside those containers, and last comes whether what Nextcloud
        holds signs in to AIO; `stops` runs no more once the database starts. Or, as `asked`, the images AIO downloads
        early (`pull`), or the answer its settings route gives under that name: the `address_fault` with this `claim` and
        container's `log`, whether the `containers` run, some of them `restarting` or with Docker `silent`, or the `night`
        with these `files` of its own, or the `entrance` with these and what it wrote."""
        case = json.dumps(
            {
                "running": running,
                "refused": refused,
                "then": then,
                "stops": stops,
                "asked": asked,
                "claim": claim,
                "log": log,
                "restarting": restarting,
                "silent": silent,
                "files": files,
                "entrance": entrance,
                "last": "",
                "ended": -1,
            }
        )
        r = subprocess.run(
            ["php", "-d", "apc.enable_cli=1", "-r", self.PHP, "--", str(REPO), case],
            capture_output=True,
            check=False,
            text=True,
        )
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        return r.stdout.splitlines()

    def test_a_list_with_caddy_alone_starts_what_comes_with_it(self):
        everything = self.started()
        self.assertLessEqual({*self.MAY_BE_MISSING}, {*everything})
        self.assertEqual(everything[-1], "nextcloud-aio-apache")

    def test_what_comes_with_caddy_starts_beside_the_one_the_night_left_running(self):
        started = self.started(running=[self.CADDY])
        self.assertLessEqual({*self.MAY_BE_MISSING}, {*started})
        self.assertNotIn(self.CADDY, started)

    def test_the_suite_opens_without_the_address_container_or_the_place_search_alone(
        self,
    ):
        everything = self.started()
        for missing in self.MAY_BE_MISSING:
            self.assertEqual(
                self.started(refused=missing), [c for c in everything if c != missing]
            )
        self.assertEqual(
            self.started(refused=self.CADDY)[-1], f"no image of {self.CADDY}"
        )

    def test_a_nextcloud_that_keeps_running_still_signs_in_to_aio_after_a_second_start(
        self,
    ):
        """The button in «Vista general» (APS-Conecta/gestion-aio#524); a Nextcloud made again gets a new key."""
        nextcloud = "nextcloud-aio-nextcloud"
        everything = self.started()
        for name, then, stops, kept in (
            ("the whole suite runs", everything, None, True),
            ("only Nextcloud runs", [nextcloud], None, True),
            ("it stops before its turn", [nextcloud], nextcloud, False),
            ("only Nextcloud is stopped", [*{*everything} - {nextcloud}], None, False),
            ("a full stop came between", [], None, False),
        ):
            with self.subTest(name):
                self.assertEqual(
                    json.loads(self.started(then=then, stops=stops)[-1]),
                    {"the button": True, "the token": True, "kept": [kept, kept]},
                )

    def test_the_image_of_what_may_be_missing_stops_no_other_early_download_and_another_does(
        self,
    ):
        everything = self.started(asked="pull")
        self.assertEqual(everything[-1], "nextcloud-aio-apache")
        for missing in self.MAY_BE_MISSING:
            self.assertIn(missing, everything)
            self.assertEqual(
                self.started(refused=missing, asked="pull"),
                [c for c in everything if c != missing],
            )
        self.assertEqual(
            self.started(refused=self.CADDY, asked="pull")[-1],
            f"no image of {self.CADDY}",
        )

    def test_aio_tells_the_suite_app_what_keeps_the_claimed_name_from_its_address(self):
        refused, done = "address not published: HTTP Error 503", "address published"
        for case, running, log, fault in (
            ("missing", [], [], "missing"),
            ("not tried yet", [self.ADDRESS], [], None),
            ("published", [self.ADDRESS], [(12, refused), (2, done)], None),
            ("failed", [self.ADDRESS], [(12, done), (2, refused)], "not published"),
            ("an older release's log", [self.ADDRESS], [(16, refused)], None),
            ("unknown, with the settings answered", [self.ADDRESS], None, None),
        ):
            with self.subTest(case):
                told = self.started(running=running, asked="address_fault", log=log)
                self.assertEqual([json.dumps(fault)], told)

    def test_aio_tells_of_no_fault_without_a_claim(self):
        # AIO makes up a random secret where nobody set one.
        told = self.started(asked="address_fault", claim="9f0c" * 12)
        self.assertEqual(["null"], told)

    def test_aio_tells_the_suite_app_which_of_its_containers_run(self):
        everything = [line for line in self.started() if not line.startswith("stop ")]
        down, loops = "nextcloud-aio-eurooffice", "nextcloud-aio-ollama"
        running = [name for name in everything if name != down]
        [told] = self.started(running=running, restarting=[loops], asked="containers")
        self.assertEqual(
            {name: name not in (down, loops) for name in everything}, json.loads(told)
        )
        self.assertNotIn("nextcloud-aio-clamav", told, "a component not chosen")
        self.assertEqual(["null"], self.started(silent=True, asked="containers"))

    def test_aio_tells_the_suite_app_when_the_last_night_ended(self):
        for files, night in (
            (None, None),
            ({"night": ["1798000000 behind"]}, [1798000000, "behind"]),
            ({"night": ["1798000000 "]}, [1798000000, None]),
        ):
            with self.subTest(files):
                [told] = self.started(files=files, asked="night")
                night = night and dict(zip(("ended", "update"), night, strict=True))
                self.assertEqual(night, json.loads(told))

    def test_aio_tells_the_suite_app_who_shares_the_ports_and_when_the_entrance_let_them_go(
        self,
    ):
        shares = "Este servidor comparte sus puertos con {}.".format
        some = " Quien entra por una VPN o una línea PPP llega al otro programa, no a la suite."
        everybody = " Todos entran por una VPN o una línea PPP, así que llegan al otro programa y nadie puede abrir la suite."
        for others, wrote, told in (
            (None, None, (None, False, None)),
            (["443 Nginx", "80 Nginx"], "", (shares("Nginx"), False, None)),
            (["443 Nginx", "80 web-1"], "no", (shares("Nginx y web-1"), False, None)),
            (["443 ", "80 "], '{"apart": ""}', (shares("otro programa"), False, None)),
            (["443 web-1"], '{"apart": "some"}', (shares("web-1") + some, True, None)),
            (["443 Nginx"], '{"apart": "all"}', (shares("Nginx") + everybody, True, None)),
            (["80 Nginx"], '{"apart": "all"}', (shares("Nginx"), False, None)),
            (None, '{"apart": "some"}', (None, False, None)),
            (None, '{"stopped": [1798000000, 12]}', (None, False, {"at": 1798000000, "seconds": 12})),
            (None, '{"stopped": ["soon"]}', (None, False, None)),
        ):  # fmt: skip
            with self.subTest(others=others, wrote=wrote):
                [read] = self.started(
                    files={"others": others}, entrance=wrote, asked="entrance"
                )
                told = dict(zip(("shares", "apart", "stopped"), told, strict=True))
                self.assertEqual(json.loads(read), told)

    def test_the_address_container_holds_the_credential_caddy_holds(self):
        text = (REPO / "community-containers/caddy/caddy.json").read_text()
        caddy, address, entrance, _ = json.loads(text)["aio_services_v1"]
        self.assertEqual(address["container_name"], self.ADDRESS)
        self.assertLessEqual(set(address["environment"]), set(caddy["environment"]))
        self.assertEqual(
            [f"{name}=%{name}%" for name in address["secrets"]], address["environment"]
        )
        # caddy publishes nothing: the Entrance has 443 and 80, starts first and shares only the socket's folder
        self.assertNotIn("ports", caddy)
        self.assertIn(entrance["container_name"], caddy["depends_on"])
        self.assertEqual(entrance["internal_port"], "host")
        self.assertEqual(entrance["cap_add"], ["NET_ADMIN", "NET_RAW"])
        self.assertEqual(entrance["environment"], ["NC_DOMAIN=%NC_DOMAIN%"])
        self.assertNotIn("secrets", entrance)
        self.assertIn(entrance["volumes"][0], caddy["volumes"])
        self.assertEqual(len(entrance["volumes"]), 1)

    def test_the_place_search_is_closed_in_and_its_volume_is_in_no_backup(self):
        text = (REPO / "community-containers/caddy/caddy.json").read_text()
        places = json.loads(text)["aio_services_v1"][-1]
        self.assertEqual(places["container_name"], self.PLACES)
        self.assertEqual(places["internal_port"], "2322")  # by the suite's network
        self.assertTrue(places["read_only"])
        self.assertEqual(places["memory_limit"], str(640 * 2**20))
        [volume] = places["volumes"]
        self.assertEqual(volume["destination"], "/data")
        for key in ("ports", "backup_volumes", "secrets", "environment", "cap_add"):
            self.assertNotIn(key, places)


class EntranceState(unittest.TestCase):
    """What the install's start reads of the Entrance (suite.py's CONTAINERS): AIO's own code over a stand-in for
    Docker's API, whose other containers do not run."""

    PHP = r"""
namespace Psr\Http\Message { interface ResponseInterface {} }
namespace AIO { class DependencyInjection { public static function GetContainer() {
    return new class { public function get(string $class) { return $GLOBALS['definitions']; } };
} } }
""" + AIO_CONTROLLER.replace(
        "// act",
        r"""Docker::$aio = new readonly class extends AIO\Docker\DockerActionManager {
            public function __construct() {}
            protected function sendHttpRequest(string $method, string $url, array $options = []): Psr\Http\Message\ResponseInterface {
                $state = str_ends_with($url, '/nextcloud-aio-entrance/json') ? Docker::$case['state'] : ['Running' => false];
                return new class(json_encode(['State' => $state])) implements Psr\Http\Message\ResponseInterface {
                    public function __construct(private string $body) {}
                    public function getBody() { return $this->body; }
                };
            }
        };
        // read""",
    )

    def read(self, **state):
        port = REPO / "aps" / "provisionador" / "suite.py"
        with mock.patch("sys.path", [str(port.parent), *sys.path]):
            containers = runpy.run_path(str(port))["CONTAINERS"]
        reading, required = re.subn(r"(?m)^require .*$", "", containers)
        self.assertEqual(required, 1)
        r = subprocess.run(
            [
                *("php", "-r", self.PHP.replace("// read", reading)),
                *("--", str(REPO), json.dumps({"state": state})),
            ],
            capture_output=True,
            check=False,
            text=True,
        )
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        return {c["id"]: c["state"] for c in json.loads(r.stdout)}[
            "nextcloud-aio-entrance"
        ]

    def test_an_entrance_that_ends_again_and_again_does_not_run(self):
        for restarting, health, read in (
            (True, "starting", "starting"),
            (True, "unhealthy", "starting"),
            (True, "healthy", "starting"),  # it was, before it ended
            (False, "starting", "starting"),  # the moment between two starts
            (False, "unhealthy", "starting"),
            (False, "healthy", "running"),
        ):
            with self.subTest(restarting=restarting, health=health):
                state = {
                    "Running": True,
                    "Restarting": restarting,
                    "Health": {"Status": health},
                }
                self.assertEqual(self.read(**state), read)

    def test_one_that_stopped_is_told_as_stopped(self):
        self.assertEqual(self.read(Running=False, Restarting=False), "stopped")


class EntranceWatch(unittest.TestCase):
    """Containers/mastercontainer/entrance-watch.sh over a stand-in for Docker, for three looks."""

    def done(self, state, ended=""):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name, text in (
            ("sleep", f"echo >> {folder}/slept; [ $(wc -l < {folder}/slept) -le 3 ]"),
            (
                "docker",
                f"""case "$1" in container) echo "{state}"; exit ;; ps) echo "{ended}" ;; esac
echo "$*" >> {folder}/calls""",
            ),
        ):
            (folder / name).write_text(f"#!/bin/bash\n{text}\n")
            (folder / name).chmod(0o755)
        subprocess.run(
            ["bash", str(REPO / "Containers/mastercontainer/entrance-watch.sh")],
            env={**os.environ, "PATH": f"{folder}:{os.environ['PATH']}"},
            capture_output=True,
            check=True,
            timeout=30,
        )
        calls = folder / "calls"
        return set(calls.read_text().splitlines()) if calls.exists() else set()

    def test_an_entrance_that_stands_still_goes_on_and_any_other_is_left_alone(self):
        for state, done in (
            ("running starting", set()),
            ("exited unhealthy", set()),
            ("", set()),
            ("paused unhealthy", {"unpause nextcloud-aio-entrance"}),
            ("running unhealthy", {"restart --time 1 nextcloud-aio-entrance"}),
        ):
            with self.subTest(state):
                self.assertEqual(self.done(state), done)

    def test_beside_one_that_serves_the_version_before_goes_once_it_ended(self):
        asked = "ps --all --quiet --filter name=^aps-conecta-entrance-before$ --filter status=exited"
        self.assertEqual(self.done("running healthy"), {asked})
        self.assertEqual(
            self.done("running healthy", ended="abc"), {asked, "rm --volumes abc"}
        )


class EntranceVersion(unittest.TestCase):
    """AIO's start and stop beside an Entrance that runs: AIO's own code and Containers/mastercontainer/entrance-change.sh
    over a stand-in for Docker, which keeps each container's image, state and restart policy."""

    ENTRANCE, BEFORE = "nextcloud-aio-entrance", "aps-conecta-entrance-before"
    # `serves`: the state of a container of the new image once it started
    DOCKER = r"""
import json, os, sys
path, (verb, *args) = os.environ["DOCKER_STATE"], sys.argv[1:]
server = json.load(open(path))
there, name, out = server["containers"], args[-1], ""
server["calls"].append(" ".join([verb, *args]))
code = 0 if name in there or verb in ("create", "rename") else 1
if verb == server["refuses"]:
    code = 1
elif verb == "container" and name in there:
    out = there[name]["state"] if "--format" in args else "{}"
elif verb == "create":
    there[name] = {"image": "new", "state": "created", "restart": "unless-stopped"}
elif verb == "rename":
    there[name] = there.pop(args[0])
elif verb == "rm" and name in there:
    del there[name]
elif verb in ("start", "restart", "stop") and name in there:
    one = there[name]
    serves = server["serves"] if one["image"] == "new" else "running healthy"
    one["state"] = "exited" if verb == "stop" else serves
elif verb == "update":
    there[name]["restart"] = args[1]
json.dump(server, open(path, "w"))
print(out)
sys.exit(code)
"""
    PHP = r"""
namespace Psr\Http\Message { interface ResponseInterface {} }
namespace AIO\Docker {
    function exec(string $command, ?array &$output = null, ?int &$result_code = null): string|false {
        return \exec('bash ' . \Docker::$case['scripts'] . $command, $output, $result_code);
    }
}
""" + AIO_CONTROLLER.replace(
        "// act",
        r"""Docker::$aio = new readonly class extends AIO\Docker\DockerActionManager {
            public function __construct() {}
            public function GetCurrentChannel(): string { return 'stable'; }
            public function GetContainerUpdateState(AIO\Container\Container $c): AIO\Container\VersionState {
                return AIO\Container\VersionState::Different;
            }
            public function PullImage(AIO\Container\Container $c, bool $pull = true, ?\Closure $say = null): void {
                echo 'pull ', $pull ? 'now' : 'nothing', "\n";
            }
            public function CreateContainer(AIO\Container\Container $c, bool $withCard = true): void {
                exec("docker create $c->identifier");
            }
            public function StartContainer(AIO\Container\Container $c, ?\Closure $say = null, bool $withCard = true): void {
                exec("docker start $c->identifier");
            }
            protected function sendHttpRequest(string $method, string $url, array $options = []): Psr\Http\Message\ResponseInterface {
                $there = json_decode(file_get_contents(getenv('DOCKER_STATE')), true)['containers'];
                preg_match('~/(containers|images)/([^/]+)/(json|stop)~', $url, $asked);
                [, $kind, $name, $what] = $asked;
                if ($kind === 'images' && Docker::$case['refuses'] === 'pull') {
                    throw new Exception('No such image');
                }
                if ($method === 'POST') {
                    echo "$what $name\n";
                }
                $told = $kind === 'images' ? ['Id' => 'new'] : [
                    'State' => ['Running' => true], 'Image' => $there[$name]['image'] ?? 'its own',
                ];
                return new class(json_encode($told)) implements Psr\Http\Message\ResponseInterface {
                    public function __construct(private string $body) {}
                    public function getBody() { return $this->body; }
                };
            }
        };
        $definitions = new AIO\ContainerDefinitionFetcher($config, new DI\Container());
        $controller = new AIO\Controller\DockerController(Docker::$aio, $definitions, $config,
            new AIO\Desec\DesecManager($config));
        Docker::$case['asked'] === 'stop' ? $controller->stopTopContainer()
            : $controller->startTopContainer(Docker::$case['asked'] === 'update');""",
    )

    def after(
        self, asked="update", serves="running healthy", refuses=None, **containers
    ):
        """The containers once AIO did what is `asked`, by name, as (image, state, restart policy), with a Docker that
        `refuses` one verb; what AIO printed stays in `said`, and what Docker was asked and each `sleep` in `calls`."""
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name, text in (
            ("docker", f"#!{sys.executable}{self.DOCKER}"),
            ("sleep", '#!/bin/sh\nexec docker sleep "$@"\n'),
        ):
            (folder / name).write_text(text)
            (folder / name).chmod(0o755)
        state = folder / "state.json"
        names = {"entrance": self.ENTRANCE, "before": self.BEFORE}
        there = {
            names[name]: dict(zip(("image", "state", "restart"), one, strict=True))
            for name, one in containers.items()
        }
        state.write_text(
            json.dumps(
                {"containers": there, "serves": serves, "refuses": refuses, "calls": []}
            )
        )
        scripts = str(REPO / "Containers/mastercontainer")
        case = json.dumps({"asked": asked, "scripts": scripts, "refuses": refuses})
        r = subprocess.run(
            ["php", "-d", "apc.enable_cli=1", "-r", self.PHP, "--", str(REPO), case],
            env={
                **os.environ,
                "PATH": f"{folder}:{os.environ['PATH']}",
                "DOCKER_STATE": str(state),
            },
            capture_output=True,
            check=False,
            text=True,
        )
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        told = json.loads(state.read_text())
        self.said, self.calls = r.stdout.splitlines(), told["calls"]
        return {name: tuple(one.values()) for name, one in told["containers"].items()}

    OLD = ("old", "running healthy", "unless-stopped")
    NEW = ("new", "running healthy", "unless-stopped")

    def test_aio_stops_no_entrance_that_runs(self):
        self.assertEqual(
            self.after("stop", entrance=self.OLD), {self.ENTRANCE: self.OLD}
        )
        self.assertNotIn(f"stop {self.ENTRANCE}", self.said)
        self.assertIn("stop nextcloud-aio-apache", self.said)

    def test_one_of_the_same_version_goes_on(self):
        self.assertEqual(self.after(entrance=self.NEW), {self.ENTRANCE: self.NEW})
        self.assert_only_looked()

    def assert_only_looked(self):
        """Docker was asked no verb but `container`, and nobody waited."""
        self.assertEqual({call.split()[0] for call in self.calls}, {"container"})

    def test_a_change_that_was_cut_is_judged_at_the_next_start(self):
        for state in ("running starting", "running unhealthy"):
            for before in ("exited", "running healthy"):
                with self.subTest(state, before=before):
                    after = self.after(
                        entrance=("new", state, "unless-stopped"),
                        before=("old", before, "no"),
                    )
                    self.assertEqual(after, {self.ENTRANCE: self.OLD})

    def test_a_change_that_was_cut_stands_when_the_new_version_serves(self):
        before = ("old", "exited", "no")
        self.assertEqual(
            self.after(entrance=self.NEW, before=before),
            {self.ENTRANCE: self.NEW, self.BEFORE: before},
        )

    def test_with_no_version_before_there_is_nothing_to_judge(self):
        starting = ("new", "running starting", "unless-stopped")
        self.assertEqual(self.after(entrance=starting), {self.ENTRANCE: starting})
        self.assert_only_looked()

    def test_a_new_version_starts_beside_the_one_that_runs_which_docker_does_not_start_again(
        self,
    ):
        for asked, pull in (("update", "pull now"), ("start", "pull nothing")):
            with self.subTest(asked):
                self.assertEqual(
                    self.after(asked, entrance=self.OLD),
                    {
                        self.ENTRANCE: self.NEW,
                        self.BEFORE: ("old", "running healthy", "no"),
                    },
                )
                self.assertIn(pull, self.said)
                self.assertFalse([c for c in self.calls if c.startswith("stop")])
                order = [c.split()[0] for c in self.calls if c[:9] != "container"]
                self.assertEqual(order, ["update", "rename", "create", "start"])

    def test_a_new_version_that_does_not_work_goes_and_the_one_that_ran_stays(self):
        for serves in ("running starting", "running unhealthy", "restarting starting"):
            with self.subTest(serves):
                after = self.after(serves=serves, entrance=self.OLD)
                self.assertEqual(after, {self.ENTRANCE: self.OLD})
                kept = self.calls.index(f"rename {self.BEFORE} {self.ENTRANCE}")
                self.assertLess(self.calls.index(f"stop {self.ENTRANCE}"), kept)

    def test_one_that_stands_still_goes_at_once_so_that_nobody_starts_it_again(self):
        for state in ("running unhealthy", "paused unhealthy"):
            with self.subTest(state):
                hung = ("old", state, "unless-stopped")
                self.assertEqual(self.after(entrance=hung), {self.ENTRANCE: self.NEW})
                self.assertEqual(self.calls[2], f"rm --force {self.ENTRANCE}")

    def test_after_one_that_stood_still_a_new_version_is_dockers_to_try_again(self):
        hung, serves = (
            ("old", "running unhealthy", "unless-stopped"),
            "running starting",
        )
        self.assertEqual(
            self.after(serves=serves, entrance=hung),
            {self.ENTRANCE: ("new", serves, "unless-stopped")},
        )

    def test_the_one_that_runs_goes_on_when_docker_refuses_a_step(self):
        for refuses in ("pull", "update", "rename", "create", "start"):
            with self.subTest(refuses):
                after = self.after(refuses=refuses, entrance=self.OLD)
                self.assertEqual(after, {self.ENTRANCE: self.OLD})

    def test_the_one_that_runs_goes_on_when_an_earlier_one_cannot_be_removed(self):
        after = self.after(
            refuses="rm", entrance=self.OLD, before=("older", "running unhealthy", "no")
        )
        self.assertEqual(
            after, {self.ENTRANCE: self.OLD, self.BEFORE: ("older", "exited", "no")}
        )
        self.assertFalse([c for c in self.calls if c.startswith("create")])

    def test_the_version_before_an_earlier_change_ends_before_the_next_one(self):
        earlier = ("older", "running unhealthy", "no")
        self.assertEqual(
            self.after(entrance=self.OLD, before=earlier),
            {self.ENTRANCE: self.NEW, self.BEFORE: ("old", "running healthy", "no")},
        )
        self.assertIn(f"stop {self.BEFORE}", self.calls)


class AioBackup(unittest.TestCase):
    """What AIO's routes tell the suite app of the backup, and what they hand to the server, over a stand-in for AIO's
    settings, Docker and on-server.sh."""

    # The script of on-server.sh is the case's: it prints its arguments and its standard input, or fails.
    PHP = r"""
namespace AIO\Controller {
    function proc_open(array $command, array $pipes, ?array &$opened): mixed {
        $command[0] = $command[0] === '/aps/on-server.sh' ? \Docker::$case['server'] : '/bin/false';
        return \proc_open($command, $pipes, $opened);
    }
}
""" + AIO_CONTROLLER.replace(
        "// act",
        r"""$config->aioToken = 'token';
        foreach (Docker::$case['settings'] as $name => $value) {
            $config->$name = $value;
        }
        $suite = new AIO\Controller\ApsSuiteController(new AIO\Auth\AuthManager($config), $config, Docker::$aio, $definitions, new AIO\Data\ApsComponents($config));
        [$method, $arguments] = Docker::$case['ask'];
        echo json_encode($suite->$method(...$arguments)), "\n";""",
    ).replace(
        "public string $aioToken = '';",
        "public string $aioToken = '', $backupMode = '', $borgBackupHostLocation = '', $borgRemoteRepo = '';",
    )

    def answer(self, method, *arguments, last="", ended=0, server="", **settings):
        case = {
            "ask": [method, arguments],
            "settings": settings,
            "server": server,
            "last": last,
            "ended": ended,
            "claim": "",
            "running": (),
            "restarting": (),
            "silent": False,
            "files": None,
        }
        r = subprocess.run(
            ["php", "-r", self.PHP, "--", str(REPO), json.dumps(case)],
            capture_output=True,
            check=False,
            text=True,
        )
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        return json.loads(r.stdout)

    def server(self, body):
        script = Path(self.enterContext(tempfile.TemporaryDirectory()), "server")
        script.write_text(f"#!/bin/sh\n{body}\n")
        script.chmod(0o755)
        return str(script)

    def test_the_destination_is_told_without_a_password(self):
        for settings, told in (
            ({}, ""),
            ({"borgBackupHostLocation": "/mnt/copias"}, "/mnt/copias"),
            ({"borgRemoteRepo": "ssh://a@b.cl:22/./c"}, "ssh://a@b.cl:22/./c"),
            ({"borgRemoteRepo": "ssh://a:x@y/z@b.cl:22/c"}, "ssh://a@b.cl:22/c"),
            ({"borgRemoteRepo": "a@b.cl:c"}, "a@b.cl:c"),
        ):
            with self.subTest(told):
                read = self.answer("ReadSettings", "token", **settings)
                self.assertEqual(told, read["backup_destination"])

    def test_the_last_backup_is_told_as_aios_page_says_it(self):
        last, at = "2026-12-26 06:00:12", 1798264812  # `date --utc --date` of it
        for name, case, told in (
            ("good", {"last": last}, {"at": at, "failed": False}),
            ("failed", {"last": last, "ended": 2}, {"at": at, "failed": True}),
            ("failed with none", {"ended": 1}, {"at": None, "failed": True}),
            ("none yet", {"ended": -1}, {"at": None, "failed": False}),
            (
                "a failed check",
                {"last": last, "ended": 1, "backupMode": "check"},
                {"at": at, "failed": False},
            ),
        ):
            with self.subTest(name):
                read = self.answer(
                    "ReadSettings", "token", **{"backupMode": "backup", **case}
                )
                self.assertEqual(told, read["last_backup"])

    def test_a_destination_reaches_the_server_by_its_standard_input_alone(self):
        server = self.server(
            r"""printf '{"arguments": "%s", "asked": %s}\n' "$*" "$(cat)" """
        )
        asked = '{"ssh": {"host": "$(reboot)"}}'
        self.assertEqual(
            {"arguments": "destination.py move", "asked": json.loads(asked)},
            self.answer("MoveBackup", "token", asked, server=server),
        )
        server = self.server(r"""printf '{"places": ["%s"]}\n' "$*" """)
        self.assertEqual(
            {"places": ["destination.py list"]},
            self.answer("BackupPlaces", "token", server=server),
        )

    def test_nothing_runs_without_the_token_and_a_failure_is_no_answer(self):
        ran = Path(self.enterContext(tempfile.TemporaryDirectory()), "ran")
        server = self.server(f"touch {ran}; echo {{}}; exit 1")
        for ask in (("BackupPlaces", "wrong"), ("MoveBackup", "wrong", "{}")):
            self.assertIsNone(self.answer(*ask, server=server))
        self.assertFalse(ran.exists())
        self.assertIs(False, self.answer("MoveBackup", "token", "{}", server=server))
        self.assertTrue(ran.exists())
        self.assertIs(
            False, self.answer("BackupPlaces", "token", server=self.server("echo no"))
        )


class PageTakesItsTurn(unittest.TestCase):
    """AIO's page while Nextcloud updates itself, or while another task has the suite: its buttons, over the
    mastercontainer's own lock and checks (suite-back.sh) and a stand-in for Docker."""

    # What the page shows, each wait and, once the button is done, its HTTP status, printed; a container that starts or
    # stops while nobody holds the suite's lock says so. The lock and the checks are a copy of the repo's, in $SUITE_BACK.
    PHP = r"""
namespace Psr\Http\Message {
    interface ServerRequestInterface {}
    interface ResponseInterface {}
}
namespace Slim\Psr7 {
    class NonBufferedBody {
        public function write(string $html): void { echo trim(strip_tags($html)), "\n"; }
    }
}
namespace AIO\Controller {
    function exec(string $command, ?array &$output = null, ?int &$result_code = null): string|false {
        return \exec(str_replace('/suite-back.sh', getenv('SUITE_BACK'), $command), $output, $result_code);
    }
    function proc_open(array $command, array $spec, ?array &$pipes): mixed {
        return \proc_open(str_replace('/suite-back.sh', getenv('SUITE_BACK'), $command), $spec, $pipes);
    }
    function sleep(int $seconds): void { echo "wait $seconds\n"; }
}
""" + AIO_CONTROLLER.replace(
        "// act",
        r"""$request = new class implements Psr\Http\Message\ServerRequestInterface {
            public function getParsedBody(): array { return ['selected_restore_time' => '']; }
            public function getUri(): object {
                return new class { public function getHost(): string { return 'x'; } public function getPort(): int { return 8080; } };
            }
        };
        $response = new class implements Psr\Http\Message\ResponseInterface {
            public object $body;
            public function withBody(object $body): static { $this->body = $body; return $this; }
            public function withHeader(string $name, string $value): static { return $this; }
            public function getBody(): object { return $this->body; }
        };
        $controller->{Docker::$case['button']}($request, $response, []);
        echo 'status ', http_response_code() ?: 200, "\n";
        passthru('flock -w 1 "$SUITE_BACK" echo the suite is free'); // its holder ends a moment after the button""",
    ).replace(
        '{ echo "stop $c->identifier\\n"; }',
        '{ echo "stop $c->identifier\\n"; passthru(\'flock -n "$SUITE_BACK" echo without its turn\'); }',
    )
    PHP = PHP.replace(
        'echo $c->identifier, "\\n";',
        """echo $c->identifier, "\\n"; passthru('flock -n "$SUITE_BACK" echo without its turn');""",
    )
    # An update that has run for $UPDATING seconds, none when empty, as pgrep in Nextcloud's container finds it.
    DOCKER = """#!/bin/sh
case "$*" in
  "exec nextcloud-aio-nextcloud pgrep -f /data/update.log|occ (upgrade|app:update)") [ -n "$UPDATING" ] ;;
  "exec nextcloud-aio-nextcloud pgrep -O "*" -f /data/update.log|occ (upgrade|app:update)")
    [ "${UPDATING:-0}" -ge "$5" ] ;;
  "container inspect --format {{.Image}} nextcloud-aio-mastercontainer") [ -z "$HANGS" ] || sleep 60; echo sha256:failed ;;
  *) echo "unexpected: docker $*" >&2; exit 99 ;;
esac
"""
    NIGHT = "la copia de seguridad y la actualización nocturnas"
    HUNG = "sudo aps-conecta destrabar"
    # Every button that starts or stops the suite, its backup container or the mastercontainer.
    BUTTONS = (
        "StartContainer",
        "StopContainer",
        "StartWatchtowerContainer",
        "StartBackupContainerBackup",
        "StartBackupContainerRestore",
        "StartBackupContainerTest",
        "StartBackupContainerCheck",
        "StartBackupContainerCheckRepair",
        "StartBackupContainerList",
    )

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.folder / "data").mkdir()
        (self.folder / "release-before").mkdir()
        self.suite_back = self.folder / "suite-back.sh"
        write_suite_back(self.suite_back, self.folder)

    @contextlib.contextmanager
    def held(self, who):
        """The suite, held by the task of that name until the block ends, when it is killed."""
        with hold_suite(self, self.suite_back, who) as holder:
            yield
            holder.kill()

    def press(self, button, updating="", hangs=""):
        """What the button did, line by line."""
        case = json.dumps(
            {"running": [], "silent": False, "refused": None, "button": button}
        )
        with tempfile.TemporaryDirectory() as folder:
            for name, text in (
                ("docker", self.DOCKER),
                # each limit, a hundredth of what it is
                (
                    "timeout",
                    f'#!/bin/sh\nlimit="$1"\nshift\nexec {shutil.which("timeout")} "$(printf "0.%02d" "$limit")" "$@"\n',
                )
                if hangs
                else ("unused", ""),
            ):
                Path(folder, name).write_text(text)
                Path(folder, name).chmod(0o755)
            r = subprocess.run(
                ["php", "-r", self.PHP, "--", str(REPO), case],
                capture_output=True,
                check=False,
                text=True,
                env={
                    "PATH": f"{folder}:{os.environ['PATH']}",
                    "SUITE_BACK": str(self.suite_back),
                    "UPDATING": updating,
                    "HANGS": hangs,
                },
                timeout=30,
            )
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        return [line for line in r.stdout.splitlines() if line]

    def test_the_buttons_that_stop_the_suite_leave_an_update_to_end_for_an_hour(self):
        for button in (
            "StopContainer",
            "StartBackupContainerBackup",
            "StartBackupContainerRestore",
        ):
            with self.subTest(button):
                said = self.press(button, "3599")
                self.assertIn("La suite se está actualizando", said[0])
                self.assertIn("Espera unos minutos", said[0])
                self.assertEqual(said[1:], self.REFUSED)
                for updating in ("", "3600"):
                    done = self.press(button, updating)
                    self.assertIn("stop nextcloud-aio-nextcloud", done)
                    self.assertNotIn("La suite se está actualizando", "".join(done))

    # After the reason: time to read it, a status the wizard tells from an answer, and nothing started or stopped.
    REFUSED: ClassVar = [
        "La página se recargará automáticamente en 10 s.",
        "wait 10",
        "status 409",
        "the suite is free",
    ]

    def test_a_button_has_the_suite_until_it_is_done(self):
        for button in self.BUTTONS:
            with self.subTest(button):
                done = self.press(button)
                self.assertEqual(done[-2:], ["status 200", "the suite is free"])
                self.assertTrue(any("nextcloud-aio-" in line for line in done), done)
                self.assertNotIn("without its turn", done)

    def test_a_button_is_refused_while_another_has_the_suite_and_says_who(self):
        for button in self.BUTTONS:
            with self.subTest(button), self.held("el comando sudo aps-conecta"):
                self.assertEqual(
                    self.press(button),
                    [
                        "Hay otra tarea en curso: el comando sudo aps-conecta. Espera a que termine y vuelve a intentarlo.",
                        *self.REFUSED[:-1],
                    ],
                )

    def test_a_task_that_died_holds_nobody_though_its_name_stays(self):
        with self.held(self.NIGHT):
            pass
        self.assertEqual(
            (self.folder / "data/suite-holder").read_text(), f"{self.NIGHT}\n"
        )
        self.assertIn("stop nextcloud-aio-apache", self.press("StopContainer"))

    def test_after_a_hung_night_the_page_gives_the_command_s_instruction(self):
        with self.held(self.NIGHT):
            said = self.press("StartContainer")[0]
        self.assertIn(self.NIGHT, said)
        self.assertIn(self.HUNG, said)
        page = (REPO / "php/templates/containers.twig").read_text(encoding="utf-8")
        self.assertIn(f"<strong>{self.HUNG}</strong>", page)
        self.assertNotIn("rm /mnt/docker-aio-config", page)

    def test_a_button_is_refused_while_the_server_goes_back_even_after_a_cut(self):
        going = self.folder / "release-before/going-back"
        for hangs in ("", "yes"):  # a Docker that does not answer keeps nobody waiting
            for image, refused in (("failed", True), ("before", bool(hangs))):
                with self.subTest(image=image, hangs=hangs):
                    going.write_text(f"step=restoring\nfrom=sha256:{image}\n")
                    said = self.press("StartContainer", hangs=hangs)
                    self.assertEqual(
                        "volviendo a la versión anterior" in said[0], refused
                    )
                    if refused:
                        self.assertIn(
                            "ejecuta «sudo aps-conecta» en el servidor", said[0]
                        )
                        self.assertEqual(said[1:], self.REFUSED)
                    else:
                        self.assertIn("nextcloud-aio-apache", said)


class AppsAfterACut(unittest.TestCase):
    """The apps a Nextcloud's update turns off, once somebody stopped it half way: the start of the thin image, which is
    upstream's entrypoint with the edit of aps/images/nextcloud/Dockerfile, up to where its update ends. occ, the
    app store, Redis and rsync are stood in."""

    APPS: ClassVar = {
        "intravox": "yes",
        "totem": '["Dirección","SOME"]',
        "deck": "no",
        "territorio": "yes",
    }
    # occ over the server's apps in $STATE; at the call $CUT names, counted from 1 (`app:update 2`), everything is killed.
    OCC = """#!{python} -IS
import json, os, signal, sys
if not sys.argv[1].endswith("/occ"):
    os.execv({php!r}, ["php", *sys.argv[1:]])
state = json.load(open(os.environ["STATE"]))
args = sys.argv[2:]
state["calls"].append(args[0])
json.dump(state, open(os.environ["STATE"], "w"))
if f"{{args[0]}} {{state['calls'].count(args[0])}}" == os.environ["CUT"]:
    os.killpg(0, signal.SIGKILL)
apps, code = state["apps"], 0
if args[0] == "config:app:get":
    print(apps[args[1]])
elif args[0] == "app:disable":
    apps[args[1]] = "no"
elif args[0] == "app:enable" and args[1] in apps:
    if args[1] == state["broken"]:
        code = 1
    elif apps[args[1]] == "no":
        apps[args[1]] = "yes"
elif args[0] == "config:app:set" and args[2] == "enabled":
    apps[args[1]] = args[3].removeprefix("--value=")
json.dump(state, open(os.environ["STATE"], "w"))
sys.exit(code)
"""

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.html, self.data = self.root / "html", self.root / "ncdata"
        self.source, tools = self.root / "source", self.root / "bin"
        for folder in (self.html / "data", self.data, self.source, tools):
            folder.mkdir(parents=True)
        for app in self.APPS:
            (self.html / "custom_apps" / app).mkdir(parents=True)
        (self.source / "custom_apps").mkdir()
        self.version(self.html, 5)
        self.version(self.source, 7)
        for name, body in (
            ("php", self.OCC.format(python=sys.executable, php=shutil.which("php"))),
            ("curl", "#!/bin/sh\necho 200\n"),
            ("nc", "#!/bin/sh\n"),
            (  # Nextcloud's code changes last with its version
                "rsync",
                f'#!/bin/sh\n[ "$3" != /version.php ] || cp {self.source}/version.php {self.html}/\n',
            ),
        ):
            (tools / name).write_text(body)
            (tools / name).chmod(0o755)
        self.state = self.root / "state.json"
        self.state.write_text(
            json.dumps({"apps": self.APPS, "calls": [], "broken": ""})
        )
        self.entrypoint = self.root / "entrypoint.sh"
        shutil.copy(REPO / "Containers/nextcloud/entrypoint.sh", self.entrypoint)
        image = REPO / "aps/images/nextcloud"
        for run in re.findall(
            r"^RUN ((?:.*\\\n)*.*\n)", (image / "Dockerfile").read_text(), re.MULTILINE
        ):
            if "apps-after-cut.sh" in run:
                edit = run.replace("/entrypoint.sh", str(self.entrypoint))
                subprocess.run(["bash", "-c", edit], check=True, capture_output=True)
        text, rest = self.entrypoint.read_text().split(
            '\nif [ -z "$OBJECTSTORE_S3_BUCKET" ]', 1
        )
        self.assertIn("Applying", rest)
        text = text.replace("/apps-after-cut.sh", str(self.root / "apps-after-cut.sh"))
        self.entrypoint.write_text(self.moved(text))
        if (script := image / "apps-after-cut.sh").exists():
            (self.root / script.name).write_text(self.moved(script.read_text()))

    def moved(self, text):
        return text.replace("/var/www/html", str(self.html))

    @staticmethod
    def version(folder, patch):
        (folder / "version.php").write_text(f"<?php $OC_Version = [34, 0, {patch}, 1];")

    def start(self, cut=""):
        """The container's start, killed at that call of occ; its exit code."""
        state = json.loads(self.state.read_text())
        self.state.write_text(json.dumps(state | {"calls": []}))
        return subprocess.run(
            ["bash", str(self.entrypoint)],
            capture_output=True,
            check=False,
            start_new_session=True,
            timeout=60,
            env={
                "PATH": f"{self.root / 'bin'}:{os.environ['PATH']}",
                "STATE": str(self.state),
                "CUT": cut,
                "NEXTCLOUD_DATA_DIR": str(self.data),
                "SOURCE_LOCATION": str(self.source),
                "NEXTCLOUD_SKIP_DATABASE_OPTIMIZATION": "yes",
            },
        ).returncode

    def apps(self):
        return json.loads(self.state.read_text())["apps"]

    def test_an_update_leaves_the_apps_as_they_were_and_no_note(self):
        self.assertEqual(self.start(), 0)
        self.assertEqual(self.apps(), self.APPS)
        self.assertEqual(list(self.data.iterdir()), [])

    def test_the_start_after_a_cut_leaves_the_apps_as_they_were(self):
        for cut in (
            "app:disable 2",  # some off and some on
            "app:update 1",  # every one off, on the old version
            "app:update 2",  # every one off, on the new version
            "config:app:set 1",  # some on again
            "app:update 3",
        ):
            with self.subTest(cut):
                self.setUp()
                self.assertEqual(self.start(cut), -signal.SIGKILL)
                self.assertEqual(self.start(), 0)
                self.assertEqual(self.apps(), self.APPS)
                self.assertEqual(list(self.data.iterdir()), [])
                calls = json.loads(self.state.read_text())["calls"]
                self.assertEqual(
                    "upgrade" in calls, cut in ("app:disable 2", "app:update 1")
                )

    def test_a_copy_made_after_a_cut_and_restored_under_a_newer_version_has_its_apps_on(
        self,
    ):
        """AIO's restore leaves skip.update (Containers/borgbackup/backupscript.sh), so the first start updates nothing."""
        for cut in ("app:disable 2", "app:update 1", "app:update 3"):
            with self.subTest(cut):
                self.setUp()
                self.assertEqual(self.start(cut), -signal.SIGKILL)
                held = (self.html / "version.php").read_text()
                self.version(self.source, 9)
                (self.data / "skip.update").touch()
                self.assertEqual(self.start(), 0)
                self.assertEqual(self.apps(), self.APPS)
                self.assertEqual([f.name for f in self.data.iterdir()], ["skip.update"])
                self.assertEqual((self.html / "version.php").read_text(), held)
                (self.data / "skip.update").unlink()  # as the start's end does
                self.assertEqual(self.start(), 0)
                self.assertEqual(self.apps(), self.APPS)
                self.assertNotEqual((self.html / "version.php").read_text(), held)

    def test_an_app_that_cannot_be_turned_on_leaves_the_others_on(self):
        self.start("app:update 2")
        state = json.loads(self.state.read_text())
        self.state.write_text(json.dumps(state | {"broken": "totem"}))
        self.assertEqual(self.start(), 0)
        self.assertEqual(self.apps(), self.APPS | {"totem": "no"})

    def test_a_cut_of_the_database_s_update_still_asks_for_a_restore(self):
        self.start("upgrade 1")
        self.assertEqual(self.start(), 1)
        self.assertTrue((self.data / "update.failed").exists())


DEIS = GATES.parent / "provisionador" / "deis.py"
HEADER = "codigo,tipo,nombre,direccion,comuna_codigo,comuna,region_codigo,region,servicio_salud,dependencia,latitud,longitud\n"


def slug_table(rows, tests=(), cuts=(), command="slugs"):
    """Runs a slug-table command, `slugs`, `tests` or `cuts`, on a register of `rows` (code, type, name,
    comuna), with the test establishments `tests` and the cut establishments `cuts` beside it."""

    def csv(rows):
        return HEADER + "".join(
            f"{c},{t},{n},Calle 1,13101,{comuna},13,Metropolitana,Servicio,Municipal,-33.4,-70.6\n"
            for c, t, n, comuna in rows
        )

    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, "establecimientos-deis-2026-07-23.csv").write_text(csv(rows))
        if tests:
            Path(tmp, "establecimientos-prueba.csv").write_text(csv(tests))
        if cuts:
            Path(tmp, "establecimientos-corte.csv").write_text(csv(cuts))
        r = subprocess.run(
            [sys.executable, "-I", str(DEIS), command, tmp],
            capture_output=True,
            check=False,
            text=True,
        )
    return r.returncode, r.stdout, r.stderr


class SlugTable(unittest.TestCase):
    def test_each_code_gets_its_short_name_folded_and_hyphenated(self):
        code, out, err = slug_table(
            [
                (
                    "999001",
                    "CESFAM",
                    "Centro de Salud Familiar Los Castaños",
                    "Santiago",
                ),
                (
                    "999002",
                    "CECOSF",
                    "Centro Comunitario de Salud Familiar Estrecho",
                    "Punta Arenas",
                ),
                ("999003", "SAPU", "SAPU Rapa Nui", "Isla de Pascua"),
                (
                    "999004",
                    "CESFAM",
                    "Centro de Salud Familiar Dr. Juan Pérez (ex Ñuble)",
                    "Santiago",
                ),
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(
            json.loads(out),
            {
                "999001": "cesfam-los-castanos",
                "999002": "cecosf-estrecho",
                "999003": "sapu-rapa-nui",
                "999004": "cesfam-dr-juan-perez-ex-nuble",
            },
        )

    def test_short_names_that_fold_the_same_add_their_comuna(self):
        code, out, err = slug_table(
            [
                ("999001", "CESFAM", "Centro de Salud Familiar Bellavista", "Tomé"),
                ("999002", "CESFAM", "CESFAM Bellavista", "La Florida"),
                (
                    "999003",
                    "CESFAM",
                    "Centro de Salud Familiar Bellavista Norte",
                    "Tomé",
                ),
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(
            json.loads(out),
            {
                "999001": "cesfam-bellavista-tome",
                "999002": "cesfam-bellavista-la-florida",
                "999003": "cesfam-bellavista-norte",
            },
        )

    def test_two_codes_left_with_one_slug_fail_naming_both(self):
        code, out, err = slug_table(
            [
                ("999001", "CESFAM", "Centro de Salud Familiar Bellavista", "Tomé"),
                ("999002", "CESFAM", "CESFAM Bellavista", "Tome"),
            ]
        )
        self.assertEqual(code, 1, out + err)
        self.assertIn("cesfam-bellavista-tome", err)
        self.assertIn("999001", err)
        self.assertIn("999002", err)
        self.assertEqual(out, "")

    def test_test_establishments_get_a_table_of_their_own_apart_from_the_listed_ones(
        self,
    ):
        rows = [
            ("999001", "CESFAM", "Centro de Salud Familiar Los Castaños", "Santiago")
        ]
        tests = [("999009", "CESFAM", "Centro de Salud Familiar Prueba", "Santiago")]
        cuts = [
            (
                "999019",
                "CESFAM",
                "Centro de Salud Familiar Prueba Instalación",
                "Santiago",
            )
        ]
        for command, table in (
            ("slugs", {"999001": "cesfam-los-castanos"}),
            ("tests", {"999009": "cesfam-prueba"}),
            ("cuts", {"999019": "cesfam-prueba-instalacion"}),
        ):
            code, out, err = slug_table(rows, tests, cuts, command)
            self.assertEqual((code, json.loads(out)), (0, table), err)

    def test_a_cut_establishment_with_a_test_or_register_code_fails_the_tables(self):
        rows = [
            ("999001", "CESFAM", "Centro de Salud Familiar Los Castaños", "Santiago")
        ]
        tests = [("999009", "CESFAM", "Centro de Salud Familiar Prueba", "Santiago")]
        for cuts, named in (
            (
                [
                    (
                        "999009",
                        "CESFAM",
                        "Centro de Salud Familiar Prueba Actualización",
                        "Santiago",
                    )
                ],
                "cut establishments that are test ones: 999009",
            ),
            (
                [
                    (
                        "999001",
                        "CESFAM",
                        "Centro de Salud Familiar Prueba Instalación",
                        "Santiago",
                    )
                ],
                "test or cut establishments with a DEIS code: 999001",
            ),
        ):
            for command in ("slugs", "tests", "cuts"):
                code, out, err = slug_table(rows, tests, cuts, command)
                self.assertEqual((code, out), (1, ""), err)
                self.assertIn(named, err)

    def test_a_test_establishment_with_a_register_code_or_a_listed_slug_fails_either_table(
        self,
    ):
        rows = [
            ("999001", "CESFAM", "Centro de Salud Familiar Los Castaños", "Santiago")
        ]
        for tests, named in (
            (
                [("999001", "CESFAM", "Centro de Salud Familiar Prueba", "Santiago")],
                "999001",
            ),
            (
                [("999009", "CESFAM", "CESFAM Los Castaños", "Santiago")],
                "cesfam-los-castanos",
            ),
        ):
            for command in ("slugs", "tests"):
                code, out, err = slug_table(rows, tests, command=command)
                self.assertEqual((code, out), (1, ""), err)
                self.assertIn(named, err)


class ReleaseBundle(unittest.TestCase):
    """aps/release/package.sh: only a test build's bundle carries Let's Encrypt's staging roots, one per file, for the
    server to trust; a release's bundle carries what it always did, with production's services alone."""

    PINS: ClassVar[list] = [
        f"ghcr.io/aps-conecta/{image}@sha256:{n * 64}"
        for image, n in (
            ("gestion-mastercontainer", "0"),
            ("gestion-nextcloud", "1"),
            ("gestion-caddy", "2"),
            ("gestion-speech", "3"),
            ("gestion-reader", "6"),
            ("gestion-borgbackup", "4"),
            ("gestion-address", "5"),
            ("gestion-entrance", "7"),
            ("gestion-places", "8"),
        )
    ]
    ROOTS = re.findall(
        rb"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----\n",
        (REPO / "aps" / "acceptance" / "letsencrypt-staging-roots.pem").read_bytes(),
        re.DOTALL,
    )

    def bundle(self, tag):
        """Each file of the bundle package.sh makes for the tag, by its path, with its bytes."""
        out = tempfile.TemporaryDirectory()
        self.addCleanup(out.cleanup)
        subprocess.run(
            [str(REPO / "aps" / "release" / "package.sh"), tag, *self.PINS, out.name],
            cwd=REPO,
            check=True,
            capture_output=True,
        )
        self.installer = (Path(out.name) / "install.sh").read_text(encoding="utf-8")
        with tarfile.open(Path(out.name) / f"gestion-aio-{tag}.tar.gz") as tar:
            return {
                m.name: tar.extractfile(m).read()
                for m in tar.getmembers()
                if m.isfile()
            }

    def test_a_releases_one_command_differs_from_a_test_builds_in_its_tag_and_checksum_alone(
        self,
    ):
        """So a release offers all that a test build does, the uninstall too (#658)."""
        told = []
        for tag in ("v0.0.0-ci.1", "v1.5.0"):
            self.bundle(tag)
            checksum = re.search(r'\nBUNDLE_SHA256="(\w{64})"\n', self.installer)[1]
            told.append(self.installer.replace(checksum, "").replace(tag, ""))
        self.assertEqual(*told)

    WORKFLOW = REPO / ".github" / "workflows" / "aps-release.yml"

    def taken(self):
        """The tracked files the bundle and our images are made of, read from what makes them: what package.sh packs
        and names, what each step that builds an image names, itself or in the scripts of aps/release it runs, and what
        the image's Dockerfile copies from the checkout."""
        workflow = self.WORKFLOW.read_text(encoding="utf-8")
        named = [
            step
            for step in workflow.split("\n      - ")
            if "aps/release/build-image.sh" in step
        ] + ["aps/release/package.sh"]
        for text in named[:]:
            named += [
                (REPO / script).read_text(encoding="utf-8")
                for script in re.findall(r"aps/release/[\w-]+\.(?:sh|py)", text)
            ]
        sources = {f"aps/{name}" for name in self.bundle("v1.0.0")}
        for text in named:
            sources |= set(re.findall(r"(?<![\w./$-])[A-Za-z][\w.*-]*/[\w./*-]+", text))
        for dockerfile, context in re.findall(
            r'build-image\.sh "\$\w+" (\S+) (\S+)', workflow
        ):
            for copied in re.findall(
                r"(?m)^COPY (?!.*--from=)(?:--\S+ )*(.+) \S+$",
                (REPO / dockerfile).read_text(encoding="utf-8"),
            ):
                sources |= {f"{context}/{source}" for source in copied.split()}
        return git(REPO, "ls-files", "--", *sources).splitlines()

    def test_each_file_the_bundle_or_an_image_takes_starts_the_release_workflow(self):
        [listed] = re.findall(
            r"\n    paths:.*\n((?:      - .+\n)+)",
            self.WORKFLOW.read_text(encoding="utf-8"),
        )
        patterns = listed.replace("      - ", "").splitlines()
        taken = self.taken()

        def left_out(patterns):
            """The files no pattern names: a path, or a folder that ends in /**."""
            folders = tuple(p[:-2] for p in patterns if p.endswith("/**"))
            return [f for f in taken if f not in patterns and not f.startswith(folders)]

        self.assertEqual(left_out(patterns), [])
        for dropped in (
            "aps/deis/**",  # package.sh packs it
            "aps/suite/**",  # a named context of the Nextcloud image
            "aps/novedades/**",  # a script the Nextcloud image's step runs reads it
            "community-containers/**",  # the mastercontainer's Dockerfile copies it
        ):
            with self.subTest(dropped=dropped):
                kept = [p for p in patterns if p != dropped]
                self.assertNotEqual(left_out(kept), [])

    def test_a_release_carries_no_staging_root_and_names_production_alone(self):
        files = self.bundle("v1.0.0")
        self.assertEqual(
            {name.split("/")[0] for name in files},
            {
                "VERSION",
                "images.lock",
                "services.json",
                "pins.json",
                "bootstrap",
                "command",
                "provisionador",
                "deis",
                "brand",
                "suite",
                "uninstall",
            },
        )
        self.assertFalse([name for name in files if "mockup" in name])
        self.assertLessEqual(
            {
                "bootstrap/install.sh",
                "bootstrap/mastercontainer.sh",
                "command/launcher.sh",
                "suite/appinfo/info.xml",
                "suite/lib/groups.json",
                "suite/lib/folders.json",
                "uninstall/open.sh",
                "uninstall/uninstall.py",
                "uninstall/www/index.html",
            },
            set(files),
        )
        self.assertFalse([r for r in self.ROOTS for t in files.values() if r in t])
        self.assertEqual(
            json.loads(files["services.json"]),
            {
                "url": "https://gestion-nombres.apsconecta.workers.dev",
                "suffix": "gestion.apsconecta.cl",
                "acme_ca": "https://acme-v02.api.letsencrypt.org/directory",
                "test_build": False,
            },
        )

    def test_images_lock_pins_each_of_our_images_by_digest_the_address_container_among_them(
        self,
    ):
        lock = self.bundle("v1.0.0")["images.lock"].decode().splitlines()
        self.assertEqual(lock[: len(self.PINS)], self.PINS)

    def test_a_test_build_carries_each_staging_root_the_test_browser_trusts_in_a_file_of_its_own(
        self,
    ):
        files = self.bundle("v0.0.0-ci.1")
        trusted = {
            name: text
            for name, text in files.items()
            if name.startswith("trusted-cacerts/")
        }
        self.assertEqual(len(self.ROOTS), 4)
        self.assertTrue(all(name.endswith(".crt") for name in trusted), trusted.keys())
        self.assertEqual(sorted(trusted.values()), sorted(self.ROOTS))
        self.assertIn(b"acme-staging-v02", files["services.json"])
        self.assertIn(b'"test_build": true', files["services.json"])


class ReleaseWorkflowGate(unittest.TestCase):
    """aps/gates/release.py: the release workflow, as committed and with one defect planted, makes a release «Latest»
    only once every check of that candidate passed and every file it carries is attached, and creates every release as a
    pre-release kept from «Latest»."""

    WORKFLOW = REPO / ".github" / "workflows" / "aps-release.yml"
    BUILDER = REPO / "aps" / "release" / "build-image.sh"
    PUBLISH = (
        "needs: [images, release, bootstrap, host-checks, speech, reader, places, entrance, graphics-card, acceptance, acceptance-strict, acceptance-uninstall, acceptance-upgrade]\n"
        "    if: inputs.version != ''\n"
    )

    def gate(self, old="", new="", others=None, builder=None):
        """The gate's exit code and output on a workflows folder holding the committed release workflow with `old`
        replaced by `new`, and `others` ({file name: text}) beside it; `builder` replaces the committed aps/release/build-image.sh."""
        text = self.WORKFLOW.read_text(encoding="utf-8")
        if old:
            self.assertEqual(text.count(old), 1, f"the workflow holds {old!r} once")
            text = text.replace(old, new)
        with tempfile.TemporaryDirectory() as planted:
            (Path(planted) / self.WORKFLOW.name).write_text(text, encoding="utf-8")
            (Path(planted) / "build-image.sh").write_text(
                builder or self.BUILDER.read_text(encoding="utf-8"), encoding="utf-8"
            )
            for name, other in (others or {}).items():
                (Path(planted) / name).write_text(other, encoding="utf-8")
            r = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    str(GATES / "release.py"),
                    "--workflows",
                    planted,
                    "--builder",
                    str(Path(planted) / "build-image.sh"),
                ],
                capture_output=True,
                check=False,
                text=True,
            )
        return r.returncode, r.stdout + r.stderr

    def test_the_committed_workflow_passes(self):
        code, out = self.gate()
        self.assertEqual(code, 0, out)

    def test_a_builder_that_tags_an_image_before_signing_it_fails(self):
        script = self.BUILDER.read_text(encoding="utf-8")
        for planted in (
            script.replace('cosign sign --yes "$1"', "true"),
            script.replace('cosign sign --yes "$1"', "true").replace(
                'echo "$image@$digest"',
                'cosign sign --yes "$image@$digest" >&2\necho "$image@$digest"',
            ),
        ):
            self.assertNotEqual(planted, script)
            code, out = self.gate(builder=planted)
            self.assertEqual(code, 1, out)
            self.assertIn(
                "build-image.sh does not sign an image before it tags it", out
            )

    def test_an_images_job_that_cannot_sign_fails(self):
        for old, new, message in (
            (
                "      id-token: write # cosign signs each image keyless, as this workflow\n",
                "",
                "images builds our images without id-token: write",
            ),
            (
                "sigstore/cosign-installer@",
                "example/not-cosign@",
                "images builds our images without installing cosign",
            ),
        ):
            code, out = self.gate(old, new)
            self.assertEqual(code, 1, out)
            self.assertIn(message, out)

    def test_a_step_that_pushes_an_image_without_the_builder_fails(self):
        code, out = self.gate(
            "      - name: Build the thin Borg image\n",
            "      - run: docker push ghcr.io/aps-conecta/gestion-borgbackup:x\n"
            "      - name: Build the thin Borg image\n",
        )
        self.assertEqual(code, 1, out)
        self.assertIn("pushes an image without build-image.sh", out)

    def test_a_step_that_reads_an_image_before_its_build_ended_fails_naming_it(self):
        """The builds run in the background: read too early, an image's digest is empty and nothing would say so."""
        read = "      - run: echo ${{ steps.late.outputs.pinned }}\n      - wait-all:\n"
        for waited, early in (
            ("", ["nextcloud", "caddy", "speech", "reader"]),
            ("      - wait: speech\n", ["nextcloud", "caddy", "reader"]),
            (
                "      - name: A late build\n        id: late\n        run: echo\n        background: true\n"
                + read,
                ["late"],
            ),
            (
                "      - name: A late build\n        background: true\n        run: echo\n        id: late\n"
                + read,
                ["late"],
            ),
        ):
            code, out = self.gate("      - wait-all:\n", waited)
            self.assertEqual(code, 1, out)
            said = r"(?m)^(\w+) is read before the background step that builds it ended"
            self.assertEqual(re.findall(said, out), early)

    def test_latest_before_the_acceptance_run_passed_fails_naming_it(self):
        for check in (
            "acceptance-strict",
            "acceptance-uninstall",
            "acceptance-upgrade",
            "graphics-card",
        ):
            with self.subTest(check):
                code, out = self.gate(
                    self.PUBLISH, self.PUBLISH.replace(f", {check}", "")
                )
                self.assertEqual(code, 1, out)
                self.assertIn(
                    f"publish makes a release «Latest» without waiting for {check}\n",
                    out,
                )

    CARD = "    if: inputs.version != '' # a release alone: the card costs money\n"

    def test_the_graphics_card_is_tried_for_a_release_alone(self):
        for condition in (
            "",
            "    if: github.event_name != 'pull_request'\n",
            "    if: inputs.version != '' || github.event_name == 'schedule'\n",
            "    if: always() && inputs.version != ''\n",
        ):
            with self.subTest(condition):
                code, out = self.gate(self.CARD, condition)
                self.assertEqual(code, 1, out)
                self.assertIn("graphics-card is not for a release alone: if: ", out)

    def test_no_other_job_reaches_the_graphics_card_s_machine(self):
        job = (
            "jobs:\n  other:\n    runs-on: ubuntu-24.04\n    steps:\n      - run: {}\n"
        )
        for command in (
            "gh api repos/APS-Conecta/release-gpu/dispatches",
            "aps/acceptance/graphics-card/release.sh start",
        ):
            with self.subTest(command):
                code, out = self.gate(others={"aps-other.yml": job.format(command)})
                self.assertEqual(code, 1, out)
                self.assertIn("aps-other.yml other reaches the graphics card", out)
        code, out = self.gate(
            "  publish:\n",
            "  late:\n    runs-on: release-gpu\n    steps:\n      - run: true\n\n  publish:\n",
        )
        self.assertEqual(code, 1, out)
        self.assertIn("aps-release.yml late reaches the graphics card", out)

    def test_the_graphics_card_s_answer_is_waited_for_with_a_limit(self):
        for old, new, message in (
            (
                "release.sh start",
                "release.sh wait",
                "graphics-card does not start the card's run",
            ),
            (
                "release.sh wait",
                "release.sh start",
                "graphics-card does not wait for the card's answer",
            ),
            (
                "    timeout-minutes: 130 # up to 50 for a machine with a card, then up to 57 for its answer\n",
                "",
                "graphics-card waits for the card without a limit",
            ),
        ):
            with self.subTest(message):
                code, out = self.gate(old, new)
                self.assertEqual(code, 1, out)
                self.assertIn(message, out)

    def test_the_bot_s_tokens_for_the_graphics_card_are_for_its_repository_s_contents(
        self,
    ):
        text = self.WORKFLOW.read_text(encoding="utf-8")
        job = runpy.run_path(str(GATES / "release.py"))["jobs"](text)["graphics-card"]
        tokens = re.findall(
            r"create-github-app-token@.*?(?=\n      - )", job["text"], re.DOTALL
        )
        self.assertEqual(len(tokens), 2)
        for token, permission in zip(tokens, ("write", "read")):
            self.assertIn("\n          repositories: release-gpu\n", token)
            self.assertEqual(
                re.findall(r"permission-.*", token),
                [f"permission-contents: {permission}"],
            )

    BLOCK_NEEDS = (
        "needs: # the checks of the candidate\n"
        "      - images\n      - release\n      - bootstrap # on a fresh runner\n      - host-checks\n      - speech\n      - reader\n      - places\n      - entrance\n      - graphics-card\n"
        "      # the clean machine's own\n"
        "      - acceptance\n      - acceptance-strict\n      - acceptance-uninstall\n      - acceptance-upgrade\n"
        "    if: inputs.version != ''\n"
    )

    def test_a_check_named_only_in_a_comment_of_needs_fails_naming_it(self):
        one_line = self.PUBLISH.replace(", acceptance-upgrade]", "]")
        block = self.BLOCK_NEEDS.replace("      - acceptance-upgrade\n", "")
        for form, needs in (
            (
                "one line",
                one_line.replace("]\n", "] # acceptance-upgrade\n"),
            ),
            (
                "block, on the key's line",
                block.replace(
                    "needs: # the checks of the candidate",
                    "needs: # images, release, bootstrap, host-checks, speech, reader, entrance, acceptance, acceptance-upgrade",
                ),
            ),
            (
                "block, after a job",
                block.replace("- acceptance\n", "- acceptance # acceptance-upgrade\n"),
            ),
            (
                "block, on its own line",
                block.replace(
                    "- acceptance-uninstall\n",
                    "- acceptance-uninstall\n      # - acceptance-upgrade\n",
                ),
            ),
        ):
            with self.subTest(form=form):
                self.assertEqual(needs.count("acceptance-upgrade"), 1)
                code, out = self.gate(self.PUBLISH, needs)
                self.assertEqual(code, 1, out)
                self.assertIn(
                    "publish makes a release «Latest» without waiting for acceptance-upgrade\n",
                    out,
                )

    def test_needs_with_a_comment_beside_every_check_passes(self):
        for form, needs in (
            ("one line", self.PUBLISH.replace("]\n", "] # every check\n")),
            ("block", self.BLOCK_NEEDS),
        ):
            with self.subTest(form=form):
                code, out = self.gate(self.PUBLISH, needs)
                self.assertEqual(code, 0, out)

    def test_what_only_a_comment_names_counts_for_nothing(self):
        """A job whose id has a comment beside it is still a job."""
        text = self.WORKFLOW.read_text(encoding="utf-8")
        stable, ci = (
            next(l for l in text.splitlines() if f'$MASTERCONTAINER:{channel}"' in l)
            for channel in ("stable", "ci")
        )
        for old, new, message in (
            (stable, "          #" + stable, "«Latest» without moving stable"),
            (ci, "          #" + ci, "move-ci does not move ci"),
            (
                '          gh release edit "$TAG"',
                '          # gh release edit "$TAG"',
                "no job makes a release «Latest»",
            ),
            (
                "      id-token: write # cosign",
                "      # id-token: write # cosign",
                "images builds our images without id-token: write",
            ),
            (
                "      - uses: sigstore/cosign-installer@",
                "      # - uses: sigstore/cosign-installer@",
                "images builds our images without installing cosign",
            ),
            (
                " --prerelease --latest=false \\\n",
                " # --prerelease --latest=false\n",
                "is not created as a pre-release kept from «Latest»",
            ),
            (
                "  move-ci:\n",
                "  mover: # after the release\n    runs-on: ubuntu-24.04\n    steps:\n"
                + self.CHANNEL_MOVE.format(channel="stable")
                + "\n  move-ci:\n",
                "mover moves the stable channel",
            ),
        ):
            with self.subTest(message=message):
                code, out = self.gate(old, new)
                self.assertEqual(code, 1, out)
                self.assertIn(message, out)
        script = self.BUILDER.read_text(encoding="utf-8")
        code, out = self.gate(
            builder=script.replace("\n  cosign sign", "\n  # cosign sign")
        )
        self.assertEqual(code, 1, out)
        self.assertIn("build-image.sh does not sign an image before it tags it", out)

    def test_a_comment_that_names_a_defect_passes(self):
        for old, new in (
            (
                "    timeout-minutes: 60\n",
                "    timeout-minutes: 60 # continue-on-error: true would hide a red\n",
            ),
            (
                "      - name: Build the thin Borg image\n",
                "      # never docker push, nor gh release create, here\n      - name: Build the thin Borg image\n",
            ),
            (self.PUBLISH, self.PUBLISH[:-1] + " # never always()\n"),
            (
                self.MOVE_CI_NEEDS,
                self.MOVE_CI_NEEDS[:-1] + " # the nightly run\n",
            ),
            (
                "  cancel-in-progress: ${{ inputs.version == '' }}\n",
                "  cancel-in-progress: ${{ inputs.version == '' }} # the newer wins\n",
            ),
        ):
            with self.subTest(new=new):
                code, out = self.gate(old, new)
                self.assertEqual(code, 0, out)

    def test_a_hash_inside_quotes_or_a_word_is_no_comment(self):
        for condition in (
            "\"inputs.version != ' # ' || always()\"",
            "'inputs.version != '' # '' || always()'",
            "inputs.version != '#1' || always()",
            "inputs.version != 'v#1' || always()",
        ):
            with self.subTest(condition=condition):
                code, out = self.gate(
                    self.PUBLISH,
                    self.PUBLISH.replace("inputs.version != ''", condition),
                )
                self.assertEqual(code, 1, out)
                self.assertIn(
                    "publish makes a release «Latest» even when a check failed", out
                )
        code, out = self.gate(
            " --prerelease --latest=false ",
            ' --title "a \\" # ${TAG#v}" --discussion-category gestion#1 --prerelease --latest=false ',
        )
        self.assertEqual(code, 0, out)

    def test_latest_before_an_image_s_own_checks_passed_fails_naming_them(self):
        for job in ("speech", "reader", "places", "entrance"):
            with self.subTest(job):
                code, out = self.gate(
                    self.PUBLISH, self.PUBLISH.replace(f" {job},", "")
                )
                self.assertEqual(code, 1, out)
                self.assertIn(
                    f"publish makes a release «Latest» without waiting for {job}", out
                )

    def test_latest_before_a_later_attaching_job_fails_naming_it(self):
        """Whatever attaches files to the release — none does today, the acceptance run's screenshots were the
        last (#220) — publish waits for, so «Latest» carries everything."""
        code, out = self.gate(
            "  publish:\n",
            (
                "  late-files:\n"
                "    runs-on: ubuntu-24.04\n"
                "    steps:\n"
                '      - run: gh release upload "$TAG" late.png --repo "$GITHUB_REPOSITORY" --clobber\n\n'
                "  publish:\n"
            ),
        )
        self.assertEqual(code, 1, out)
        self.assertIn(
            "publish makes a release «Latest» before late-files attaches its files", out
        )

    def test_latest_whatever_the_checks_did_fails(self):
        code, out = self.gate(
            self.PUBLISH, self.PUBLISH.replace("if: ", "if: always() && ")
        )
        self.assertEqual(code, 1, out)
        self.assertIn("publish makes a release «Latest» even when a check failed", out)

    def test_latest_under_a_block_scalar_if_that_runs_whatever_the_checks_did_fails(
        self,
    ):
        code, out = self.gate(
            self.PUBLISH,
            self.PUBLISH.replace("if: ", "if: >-\n      always() &&\n      "),
        )
        self.assertEqual(code, 1, out)
        self.assertIn("publish makes a release «Latest» even when a check failed", out)

    def test_latest_after_an_explicit_success_passes(self):
        code, out = self.gate(
            self.PUBLISH, self.PUBLISH.replace("if: ", "if: success() && ")
        )
        self.assertEqual(code, 0, out)

    def test_a_check_that_passes_when_it_fails_fails(self):
        code, out = self.gate(
            "    timeout-minutes: 60\n",
            "    timeout-minutes: 60\n    continue-on-error: true\n",
        )
        self.assertEqual(code, 1, out)
        self.assertIn("bootstrap passes even when it fails", out)

    def test_a_check_of_a_release_that_can_be_skipped_fails_naming_the_job(self):
        """A job a check needs counts too: skipped, it skips the check with it."""
        image = "    name: Build our images from the release commit\n"
        group = "    if: github.event_name != 'pull_request' || startsWith(github.head_ref, 'group/')\n"
        command = "    name: The one command on a fresh runner\n"
        for job, old, new in (
            ("images", image, image + "    if: github.event_name == 'pull_request'\n"),
            ("release", group, "    if: startsWith(github.head_ref, 'group/')\n"),
            ("bootstrap", command, command + "    if: inputs.version == ''\n"),
        ):
            with self.subTest(job=job):
                code, out = self.gate(old, new)
                self.assertEqual(code, 1, out)
                self.assertIn(f"{job} can skip a check of a release", out)

    def test_a_release_created_that_could_become_latest_fails(self):
        code, out = self.gate(" --prerelease --latest=false ", " --prerelease ")
        self.assertEqual(code, 1, out)
        self.assertIn("is not created as a pre-release kept from «Latest»", out)

    def test_a_workflow_that_never_makes_a_release_latest_fails(self):
        code, out = self.gate(" --prerelease=false --latest ", " ")
        self.assertEqual(code, 1, out)
        self.assertIn("no job makes a release «Latest»", out)

    CHANNEL_MOVE = '      - run: docker buildx imagetools create --tag "$MASTERCONTAINER:{channel}" "$PINNED"\n'

    def test_the_publishing_job_moves_stable_and_no_other_job_does(self):
        text = self.WORKFLOW.read_text(encoding="utf-8")
        job = text.split("\n  publish:\n")[1].split("\n  withdraw:\n")[0]
        self.assertIn(":stable", job)
        self.assertEqual(text.count(":stable"), job.count(":stable"))

    def test_a_job_other_than_the_publishing_one_moving_stable_or_ci_fails_naming_it(
        self,
    ):
        for channel in ("stable", "ci"):
            with self.subTest(channel=channel):
                code, out = self.gate(
                    "  publish:\n",
                    "  mover:\n    runs-on: ubuntu-24.04\n    steps:\n"
                    + self.CHANNEL_MOVE.format(channel=channel)
                    + "\n  publish:\n",
                )
                self.assertEqual(code, 1, out)
                self.assertIn(f"mover moves the {channel} channel", out)

    def test_the_publishing_job_moving_ci_fails(self):
        code, out = self.gate(
            "      - name: Publish the release as «Latest»\n",
            self.CHANNEL_MOVE.format(channel="ci")
            + "      - name: Publish the release as «Latest»\n",
        )
        self.assertEqual(code, 1, out)
        self.assertIn("publish moves the ci channel", out)

    def test_a_test_build_runs_each_share_on_a_machine_and_a_release_runs_all_on_one(
        self,
    ):
        """A release runs every share on one machine: a second one would need one more cut establishment, name and
        certificate than the register gives a cut (#218, #658). A share that fails must not cancel the others (#591)."""
        gate = runpy.run_path(str(GATES / "release.py"))
        acceptance = gate["jobs"](gate["read"](self.WORKFLOW))["acceptance"]["text"]
        self.assertIn(
            """    strategy:
      fail-fast: false
      matrix:
        share: ${{ fromJSON(inputs.version == '' && '["acceptance", "nights", "disks", "way-back", "empty-server"]' || '[""]') }}
""",
            acceptance,
        )
        self.assertIn("      share: ${{ matrix.share }}\n", acceptance)

    def test_every_build_uninstalls_the_suite_on_debian_and_on_ubuntu_and_restores_it(
        self,
    ):
        """Each on a machine of its own, and one that fails must not cancel the other (#650)."""
        gate = runpy.run_path(str(GATES / "release.py"))
        uninstall = gate["jobs"](gate["read"](self.WORKFLOW))["acceptance-uninstall"]
        self.assertIn(
            """    strategy:
      fail-fast: false
      matrix:
        system: [debian, ubuntu, restore]
""",
            uninstall["text"],
        )
        self.assertIn("      uninstall: ${{ matrix.system }}\n", uninstall["text"])
        self.assertEqual(uninstall["if"], "", "a release's candidate too (#658)")

    EVERY_CHECK_NEEDS = (
        "    needs: [bootstrap, host-checks, speech, reader, places, entrance, certificate, acceptance, acceptance-strict, acceptance-restore, acceptance-restore-older, acceptance-uninstall]\n"
        "    if: inputs.version == ''\n"
    )
    MOVE_CI = "  move-ci:\n"

    def test_the_entrance_is_tried_on_both_systems_within_20_minutes_when_it_changed(
        self,
    ):
        """On machines of its own, which take no turn of the CI name service's queue and no name (#735)."""
        gate = runpy.run_path(str(GATES / "release.py"))
        job = gate["jobs"](gate["read"](self.WORKFLOW))["entrance"]
        self.assertIn(
            """    strategy:
      fail-fast: false
      matrix:
        system: [debian-12, ubuntu-24.04]
        part: [points, installer]
""",
            job["text"],
        )
        self.assertIn("\n    timeout-minutes: 20\n", job["text"])
        self.assertEqual(
            re.findall(r"(?m)^ +if: (.*)", job["text"]),
            ["needs.already-passed.outputs.entrance == 'true'"],
        )
        self.assertEqual(job["if"], "", "a release's candidate too")
        self.assertNotIn("name-service", job["text"])
        for image in ("ENTRANCE", "CADDY"):
            self.assertIn(
                f"          {image}: ${{{{ needs.images.outputs.{image.lower()} }}}}\n",
                job["text"],
            )

    def test_the_suite_is_installed_on_the_strict_server_when_the_entrance_changed(
        self,
    ):
        """By the one rule of aps/gates/passed.py. A build that does not install it there says so in the job's name, and
        the job passes with no machine and no turn: a skipped one would skip every-check with it (#695)."""
        gate = runpy.run_path(str(GATES / "release.py"))
        job = gate["jobs"](gate["read"](self.WORKFLOW))["acceptance-strict"]
        changed = "needs.already-passed.outputs.entrance"
        self.assertEqual(job["needs"], ["already-passed", "images", "release"])
        self.assertEqual(job["if"], "", "a release's candidate too")
        for line in (
            f"    name: Clean-machine acceptance of the strict-server${{{{ {changed} != 'true' && ' (the Entrance did not change, not tried)' || '' }}}}\n",
            f"      tag: ${{{{ {changed} == 'true' && needs.images.outputs.tag || '' }}}}\n",
            "      share: strict-server\n",
        ):
            self.assertIn(line, job["text"])
        machine = gate["jobs"](
            gate["read"](self.WORKFLOW.with_name("aps-acceptance.yml"))
        )
        self.assertEqual(machine["clean-machine"]["if"], "inputs.tag != ''")
        self.assertEqual(
            machine["turn"]["if"], "", "one job of the workflow always ends green"
        )

    MOVE_CI_NEEDS = (
        "    needs: [images, every-check]\n    if: github.event_name == 'schedule'\n"
    )

    def test_the_nightly_jobs_move_ci_and_no_other_job_does(self):
        text = self.WORKFLOW.read_text(encoding="utf-8")
        job = text.split(self.MOVE_CI)[1].split("\n  withdraw:\n")[0]
        self.assertIn(":ci", job)
        self.assertEqual(text.count(':ci"'), job.count(':ci"'))

    def test_the_nightly_job_moving_ci_before_every_check_passed_fails(self):
        code, out = self.gate(
            self.MOVE_CI_NEEDS, self.MOVE_CI_NEEDS.replace(", every-check", "")
        )
        self.assertEqual(code, 1, out)
        self.assertIn(
            "move-ci moves the ci channel without waiting for every-check", out
        )

    def test_a_build_that_counts_as_passed_without_a_check_fails_naming_it(self):
        """A later nightly run tests nothing on its word, and move-ci moves the channel (#698)."""
        for check in (
            "entrance",
            "acceptance-strict",
            "acceptance-restore",
            "acceptance-restore-older",
            "acceptance-uninstall",
        ):
            with self.subTest(check=check):
                code, out = self.gate(
                    self.EVERY_CHECK_NEEDS,
                    re.sub(rf", {check}(?=[],])", "", self.EVERY_CHECK_NEEDS),
                )
                self.assertEqual(code, 1, out)
                self.assertIn(f"every-check passes without waiting for {check}\n", out)
        code, out = self.gate(
            self.EVERY_CHECK_NEEDS,
            self.EVERY_CHECK_NEEDS.replace("if: ", "if: always() && "),
        )
        self.assertEqual(code, 1, out)
        self.assertIn("every-check passes even when a check failed", out)

    def test_a_run_other_than_the_nightly_one_that_can_test_nothing_fails(self):
        code, out = self.gate(
            "github.event_name == 'schedule' && steps.passed", "steps.passed"
        )
        self.assertEqual(code, 1, out)
        self.assertIn("a run other than the nightly one can test nothing", out)

    def test_a_night_that_tests_nothing_moves_ci_to_the_build_that_passed_alone(self):
        for old, new in (
            ("    if: needs.already-passed.outputs.tag != ''\n", ""),
            (
                "PASSED: ${{ needs.already-passed.outputs.tag }}",
                "PASSED: ${{ github.sha }}",
            ),
        ):
            with self.subTest(old=old):
                code, out = self.gate(old, new)
                self.assertEqual(code, 1, out)
                self.assertIn(
                    "move-ci-passed moves the ci channel to a build that did not pass",
                    out,
                )

    def test_a_night_that_tests_nothing_never_moves_ci_back(self):
        jobs = runpy.run_path(str(GATES / "release.py"))["jobs"]
        text = jobs(self.WORKFLOW.read_text(encoding="utf-8"))["move-ci-passed"]["text"]
        run = textwrap.dedent(text.split("run: |\n", 1)[1])
        docker = """#!/bin/sh
case "$*" in
  *" inspect "*) echo "{\\"config\\":{\\"Labels\\":{\\"org.opencontainers.image.version\\":\\"$NAMED\\"}}}" ;;
  *" create "*) echo "$*" ;;
esac
"""
        move = "buildx imagetools create --tag master:ci master:v0.0.0-ci.785"
        with tempfile.TemporaryDirectory() as tools:
            write(Path(tools), {"docker": docker})
            Path(tools, "docker").chmod(0o755)
            for named, moves in (
                ("v0.0.0-ci.99", [move]),
                ("v0.0.0-ci.1000", []),
            ):
                r = subprocess.run(
                    ["bash", "-eo", "pipefail", "-c", run],
                    env={
                        "PATH": f"{tools}:{os.environ['PATH']}",
                        "MASTERCONTAINER": "master",
                        "PASSED": "v0.0.0-ci.785",
                        "NAMED": named,
                        "TOKEN": "",
                        "GITHUB_ACTOR": "",
                    },
                    capture_output=True,
                    check=True,
                    text=True,
                )
                self.assertEqual(
                    [l for l in r.stdout.splitlines() if "create" in l], moves, named
                )

    def test_the_nightly_job_moving_ci_whatever_the_checks_did_fails(self):
        code, out = self.gate(
            self.MOVE_CI_NEEDS, self.MOVE_CI_NEEDS.replace("if: ", "if: always() && ")
        )
        self.assertEqual(code, 1, out)
        self.assertIn("move-ci moves the ci channel even when a check failed", out)

    def test_the_nightly_job_moving_ci_outside_the_nightly_run_fails(self):
        for replacement in (
            "if: inputs.version == ''\n",
            "if: github.event_name != 'schedule'\n",
            "if: github.event_name == 'schedule' || inputs.version == ''\n",
            "if: github.event_name == 'schedule' || startsWith(github.head_ref, 'group/')\n",
        ):
            with self.subTest(replacement=replacement):
                code, out = self.gate(
                    self.MOVE_CI_NEEDS,
                    self.MOVE_CI_NEEDS.replace(
                        "if: github.event_name == 'schedule'\n", replacement
                    ),
                )
                self.assertEqual(code, 1, out)
                self.assertIn(
                    "move-ci moves the ci channel outside the nightly run", out
                )

    def test_a_check_of_the_nightly_build_that_passes_when_it_fails_fails(self):
        for check in (
            "certificate",
            "acceptance-strict",
            "acceptance-restore",
            "acceptance-restore-older",
            "acceptance-uninstall",
        ):
            with self.subTest(check=check):
                job = f"\n  {check}:\n"
                code, out = self.gate(job, job + "    continue-on-error: true\n")
                self.assertEqual(code, 1, out)
                self.assertIn(f"{check} passes even when it fails", out)

    def test_a_newer_run_of_main_that_leaves_an_older_one_running_fails(self):
        """The older run could end last and move ci back to its build."""
        for old, new in (
            ("|| github.head_ref || github.ref }}", "|| github.run_id }}"),
            (
                "cancel-in-progress: ${{ inputs.version == '' }}",
                "cancel-in-progress: false",
            ),
        ):
            with self.subTest(new=new):
                code, out = self.gate(old, new)
                self.assertEqual(code, 1, out)
                self.assertIn("a newer run of main does not cancel an older one", out)

    def test_a_workflow_that_never_moves_ci_fails(self):
        moves = [
            l
            for l in self.WORKFLOW.read_text(encoding="utf-8").splitlines()
            if ":ci" in l and "imagetools create" in l
        ]
        for job, move in zip(("move-ci", "move-ci-passed"), moves, strict=True):
            code, out = self.gate(move + "\n", "")
            self.assertEqual(code, 1, out)
            self.assertIn(f"{job} does not move ci\n", out)

    def test_latest_without_moving_stable_fails(self):
        text = self.WORKFLOW.read_text(encoding="utf-8")
        move = next(line for line in text.splitlines() if ":stable" in line)
        code, out = self.gate(move + "\n", "")
        self.assertEqual(code, 1, out)
        self.assertIn("publish makes a release «Latest» without moving stable", out)

    def test_another_workflow_s_job_moving_stable_fails_naming_its_file_and_job(self):
        code, out = self.gate(
            others={
                "aps-acceptance.yml": "jobs:\n  upgrade:\n    runs-on: ubuntu-24.04\n    steps:\n"
                + "      - run: docker push ghcr.io/aps-conecta/gestion-mastercontainer:stable\n"
            }
        )
        self.assertEqual(code, 1, out)
        self.assertIn("aps-acceptance.yml upgrade moves the stable channel", out)

    def test_a_run_only_channel_is_none_of_the_two(self):
        code, out = self.gate(
            "  publish:\n",
            "  rehearsal:\n    runs-on: ubuntu-24.04\n    steps:\n"
            + self.CHANNEL_MOVE.format(channel="upgrade-1")
            + "\n  publish:\n",
        )
        self.assertEqual(code, 0, out)


class RunsOnGitHub(unittest.TestCase):
    """A script that asks GitHub for the runs of the release workflow. GitHub's answers are fakes."""

    RUNS = "actions/workflows/aps-release.yml/runs"
    EVERY = "Every check of a test build passed"

    def setUp(self):
        self.repo = Repo({"a.txt": "one tree\n"})
        self.addCleanup(self.repo.close)
        self.tree = git(self.repo.path, "rev-parse", "HEAD^{tree}")
        self.answers = {
            "git/matching-refs/tags/v0.0.0-ci.": [
                {"ref": f"refs/tags/v0.0.0-ci.{n}"} for n in (7, 8)
            ],
            self.RUNS: {"workflow_runs": [self.run_of(8), self.run_of(7)]},
            "commits/v0.0.0-ci.8": self.commit_of("another tree"),
            "commits/v0.0.0-ci.7": self.commit_of(self.tree),
            "actions/runs/108/jobs": {"jobs": [self.job("success")]},
            "actions/runs/107/jobs": {"jobs": [self.job("success")]},
        }

    def run_of(self, number, days=1, conclusion="success"):
        created = datetime.now(timezone.utc) - timedelta(days=days)
        return {
            "id": 100 + number,
            "run_number": number,
            "conclusion": conclusion,
            "created_at": f"{created:%Y-%m-%dT%H:%M:%SZ}",
            "html_url": f"https://github.com/o/r/actions/runs/{100 + number}",
        }

    def commit_of(self, tree):
        return {"commit": {"tree": {"sha": tree}}}

    def job(self, conclusion, name=EVERY):
        return {"name": name, "conclusion": conclusion}

    def asks(self, *command, **env):
        """What the script of aps/gates gives the workflow, and its result."""
        gh = """#!/usr/bin/env python3
import json, sys
answers = json.loads(ANSWERS)
path = sys.argv[-1].removeprefix("repos/o/r/").split("?")[0]
if path not in answers:
    sys.exit("gh: HTTP 502")
answer = answers[path]
print(answer if isinstance(answer, str) else json.dumps([answer]))
""".replace("ANSWERS", repr(json.dumps(self.answers)))
        with tempfile.TemporaryDirectory() as tools:
            write(Path(tools), {"gh": gh, "output": ""})
            Path(tools, "gh").chmod(0o755)
            r = subprocess.run(
                [sys.executable, "-I", str(GATES / command[0]), *command[1:]],
                cwd=self.repo.path,
                env={
                    "PATH": f"{tools}:{os.environ['PATH']}",
                    "GITHUB_REPOSITORY": "o/r",
                    "GITHUB_OUTPUT": f"{tools}/output",
                    **env,
                },
                capture_output=True,
                check=False,
                text=True,
            )
            return Path(tools, "output").read_text(encoding="utf-8"), r


class EarlierBuild(RunsOnGitHub):
    """aps/gates/earlier.py: the build that a release updates, and the one whose backup a test build restores. Neither
    is a release without the Entrance; until one has it, a test build that passed every check is."""

    ENTRANCE = "aps/images/entrance/Dockerfile"

    def build(self, *tags, entrance=True):
        """A commit with those tags, its tree with or without the Entrance."""
        self.repo.write({"n.txt": tags[0]})
        if entrance:
            self.repo.write({self.ENTRANCE: "FROM scratch\n"})
        self.repo.commit()
        for tag in tags:
            git(self.repo.path, "tag", tag)

    def releases(self, latest, *others):
        """GitHub's releases: a draft and a candidate too, and in an order of its own."""
        self.answers["releases/latest"] = {"tag_name": latest}
        self.answers["releases"] = [
            {"tag_name": tag, "draft": tag == "v9.0.0", "prerelease": tag == "v8.0.0"}
            for tag in ("v9.0.0", *others, "v8.0.0", latest)
        ]

    def earlier(self, whose):
        output, r = self.asks("earlier.py", whose)
        return output or (r.returncode, r.stderr.strip())

    def test_a_release_updates_latest_and_a_test_build_restores_the_one_before(self):
        self.build("v1.9.0", "v1.10.0", "v1.11.0", "v8.0.0", "v9.0.0")
        self.releases("v1.11.0", "v1.9.0", "v1.10.0")
        self.assertEqual(self.earlier("previous"), "previous=v1.11.0\n")
        self.assertEqual(self.earlier("older"), "older=v1.10.0\n")

    def test_the_first_release_with_the_entrance_is_both(self):
        self.build("v1.4.0", "v1.3.0", entrance=False)
        self.build("v1.5.0")
        self.releases("v1.5.0", "v1.3.0", "v1.4.0")
        self.assertEqual(self.earlier("previous"), "previous=v1.5.0\n")
        self.assertEqual(self.earlier("older"), "older=v1.5.0\n")

    def test_with_no_such_release_the_newest_test_build_that_passed_is_both(self):
        self.build("v1.4.0", "v1.3.0", "v0.0.0-ci.6", entrance=False)
        self.build("v0.0.0-ci.7", "v0.0.0-ci.8")
        self.releases("v1.4.0", "v1.3.0")
        self.assertEqual(self.earlier("previous"), "previous=v0.0.0-ci.8\n")
        self.answers["actions/runs/108/jobs"] = {"jobs": [self.job("failure")]}
        # a build that passed long ago counts, or a week of red builds would leave none that can pass
        self.answers[self.RUNS] = {
            "workflow_runs": [self.run_of(8), self.run_of(7, days=30)]
        }
        self.assertEqual(self.earlier("older"), "older=v0.0.0-ci.7\n")

    def test_with_none_the_run_fails(self):
        self.build("v1.4.0", "v0.0.0-ci.7", "v0.0.0-ci.8", entrance=False)
        self.releases("v1.4.0")
        code, said = self.earlier("previous")
        self.assertEqual(code, 1)
        self.assertIn("no release and no test build", said)

    def test_with_no_answer_from_github_the_run_fails(self):
        self.build("v1.5.0")
        self.releases("v1.5.0")
        del self.answers["releases/latest"]
        self.assertNotEqual(self.earlier("previous")[0], 0)


class AlreadyPassed(RunsOnGitHub):
    """aps/gates/passed.py: the nightly run tests nothing on a tree whose build passed every check in the last seven days
    (#698), and tests on any doubt."""

    def passed(self, event="schedule"):
        """What the step gives the workflow, and what it says."""
        output, r = self.asks("passed.py", GITHUB_EVENT_NAME=event)
        self.assertEqual(r.returncode, 0, r.stderr)
        return output, r.stdout

    def test_a_tree_that_passed_is_not_tested_and_the_run_is_named(self):
        output, said = self.passed()
        self.assertIn("tag=v0.0.0-ci.7\n", output)
        self.assertIn("https://github.com/o/r/actions/runs/107", said)

    def test_of_two_builds_that_passed_the_newest_counts(self):
        self.answers["commits/v0.0.0-ci.8"] = self.commit_of(self.tree)
        self.assertIn("tag=v0.0.0-ci.8\n", self.passed()[0])

    def test_it_tests_after_seven_days(self):
        minute = 1 / 24 / 60
        for days, output in ((7 - minute, ["tag=v0.0.0-ci.7\n"]), (7, [])):
            self.answers[self.RUNS] = {"workflow_runs": [self.run_of(7, days)]}
            self.assertEqual(re.findall("tag=.*\n", self.passed()[0]), output, days)

    def test_any_doubt_tests(self):
        jobs, tags = "actions/runs/107/jobs", "git/matching-refs/tags/v0.0.0-ci."
        for doubt, path, answer in (
            ("another tree", "commits/v0.0.0-ci.7", self.commit_of("another tree")),
            ("a check skipped", jobs, {"jobs": [self.job("skipped")]}),
            ("a check failed", jobs, {"jobs": [self.job("success", "Another job")]}),
            ("no job", jobs, {"jobs": []}),
            ("no build", tags, []),
            ("no run", self.RUNS, {"workflow_runs": []}),
            (
                "a run cut short",
                self.RUNS,
                {"workflow_runs": [self.run_of(7, conclusion="cancelled")]},
            ),
            ("not JSON", jobs, "<html>"),
            ("another shape", self.RUNS, {"message": "Not Found"}),
            *((f"no answer at {path}", path, None) for path in self.answers),
        ):
            with self.subTest(doubt=doubt):
                kept = self.answers.pop(path)
                if answer is not None:
                    self.answers[path] = answer
                output, said = self.passed()
                self.answers[path] = kept
                self.assertEqual(output, "entrance=true\n")
                self.assertIn("this run tests", said)

    def test_only_a_change_of_the_entrance_or_of_its_machines_tries_it_in_a_pull_request(
        self,
    ):
        """Against the first parent of the pull request's merge preview, the base it would merge into."""
        self.answers = {}
        for changed, tried in (
            ("aps/images/entrance/entrance.nft", "true"),
            ("aps/acceptance/entrance/points.py", "true"),
            ("aps/acceptance/neighbour.py", "true"),
            ("aps/acceptance/checks/97-entrance.py", "true"),
            ("aps/bootstrap/entrance_trial.py", "true"),
            ("Containers/mastercontainer/entrance-change.sh", "true"),
            ("aps/images/caddy/Dockerfile", "false"),
            ("aps/acceptance/run.sh", "false"),
        ):
            with self.subTest(changed=changed):
                self.repo.write({changed: "a change\n"})
                self.repo.commit()
                output, _ = self.passed("pull_request")
                self.assertEqual(output, f"entrance={tried}\n")

    def test_a_night_tries_the_entrance_when_it_changed_since_the_newest_build_that_passed(
        self,
    ):
        self.answers["commits/v0.0.0-ci.7"] = self.commit_of("another tree")
        git(self.repo.path, "tag", "v0.0.0-ci.7")
        self.repo.write({"aps/images/entrance/entrance.nft": "a change\n"})
        self.repo.commit()
        git(self.repo.path, "tag", "v0.0.0-ci.8")
        self.repo.write({"a.txt": "another change\n"})
        self.repo.commit()
        self.assertEqual(self.passed()[0], "entrance=false\n")
        self.answers["actions/runs/108/jobs"] = {"jobs": [self.job("failure")]}
        self.assertEqual(self.passed()[0], "entrance=true\n")

    def test_a_release_and_a_build_asked_for_by_hand_always_try_the_entrance(self):
        self.answers = {}
        self.assertEqual(self.passed("workflow_dispatch")[0], "entrance=true\n")

    def test_it_looks_for_the_job_that_waits_for_every_check(self):
        jobs = runpy.run_path(str(GATES / "release.py"))["jobs"]
        workflow = REPO / ".github" / "workflows" / "aps-release.yml"
        job = jobs(workflow.read_text(encoding="utf-8"))["every-check"]["text"]
        self.assertIn(f"    name: {self.EVERY}\n", job)


class ImageBuild(unittest.TestCase):
    """The scripts of aps/release that build, sign and pull an image, and the pulls of the release workflow, try a
    request the registry refused or dropped again, and never a build that failed on its own (#487, #532)."""

    DIGEST_URL = "https://ghcr.io/v2/a/b/manifests/" + DIGEST
    REFUSED = (
        f"ERROR: failed to build: failed to solve: ghcr.io/a/b@{DIGEST}: failed to copy: httpReadSeeker: failed open: "
        f"unexpected status from GET request to {DIGEST_URL}: 429 Too Many Requests\n"
        "toomanyrequests: retry-after: 720.202µs, allowed: 44000/minute"
    )
    # docker: each call goes to the log, and the first TIMES that start with FAILS end with ERROR.
    DOCKER = """#!/usr/bin/env bash
echo "$*" >> "$CALLS"
if [[ "$*" = "$FAILS"* ]] && [ "$(grep -c "^$FAILS" "$CALLS")" -le "$TIMES" ]; then echo "$ERROR" >&2; exit 1; fi
while [ "$#" -gt 1 ]; do
  [ "$1" != --metadata-file ] || echo '{"containerimage.digest":"sha256:built"}' > "$2"
  [ "$1" != --format ] || echo "{\\"config\\":{\\"Labels\\":{\\"org.opencontainers.image.revision\\":\\"$REVISION\\"}}}"
  shift
done
"""
    # cosign v3.1.5: `verify` ends with 10 while the image has no signature, and `sign` adds one each time. Its calls go
    # to docker's log and fail as docker's do; with LOST, a `sign` that fails has left its signature.
    COSIGN = """#!/usr/bin/env bash
echo "cosign $*" >> "$CALLS"
fail=
if [[ "cosign $*" = "$FAILS"* ]] && [ "$(grep -c "^$FAILS" "$CALLS")" -le "$TIMES" ]; then fail=1; fi
if [ "$1" = sign ] && [ -z "$fail" -o -n "$LOST" ]; then echo signature >> "$CALLS.signatures"; fi
if [ -n "$fail" ]; then echo "$ERROR" >&2; exit 1; fi
[ -s "$CALLS.signatures" ] || { echo "Error: no signatures found" >&2; exit 10; }
"""

    def run_script(self, script, *args, fails, error, times=1, lost=False):
        """The script's run with the commit of a repo of its own as the last argument, how many docker or cosign calls
        started with `fails`, the first `times` of which failed with `error`, and the seconds waited. Every call stays
        in self.calls, and self.signatures counts what cosign left on the image."""
        repo = Repo(
            {
                str(path.relative_to(REPO)): path.read_text(encoding="utf-8")
                for path in (REPO / "aps" / "release").glob("*.sh")
            }
        )
        self.addCleanup(repo.close)
        for path in (repo.path / "aps" / "release").iterdir():
            path.chmod(0o755)
        env, waits = without_sleep(self)
        tools = waits.parent
        for name, text in (("docker", self.DOCKER), ("cosign", self.COSIGN)):
            (tools / name).write_text(text, encoding="utf-8")
            (tools / name).chmod(0o755)
        r = subprocess.run(
            [f"aps/release/{script}", *args, repo.base],
            cwd=repo.path,
            env={
                **env,
                "CALLS": str(tools / "calls"),
                "FAILS": fails,
                "TIMES": str(times),
                "ERROR": error,
                "LOST": "1" if lost else "",
                "REVISION": repo.base,
            },
            capture_output=True,
            check=False,
            text=True,
        )
        self.calls = (tools / "calls").read_text(encoding="utf-8").splitlines()
        left = tools / "calls.signatures"
        self.signatures = (
            len(left.read_text(encoding="utf-8").split()) if left.exists() else 0
        )
        return (
            r,
            sum(call.startswith(fails) for call in self.calls),
            waits.read_text(encoding="utf-8").split(),
        )

    def build(self, error, times=1, fails="buildx build", lost=False):
        return self.run_script(
            "build-image.sh",
            *("ghcr.io/a/b", "Dockerfile", ".", "v1"),
            fails=fails,
            error=error,
            times=times,
            lost=lost,
        )

    def test_a_request_the_registry_refused_or_dropped_is_tried_again(self):
        head = "ERROR: failed to build: failed to solve: "
        for fails in ("buildx build", "buildx imagetools create"):
            for error in (
                self.REFUSED,
                f"{head}failed to push: unexpected status from POST request to {self.DIGEST_URL}: 500 Internal Server Error",
                f'{head}failed to do request: Head "{self.DIGEST_URL}": dial tcp 140.82.121.33:443: i/o timeout',
                f"{head}failed to copy: read tcp 10.0.0.1:4->140.82.121.33:443: read: connection reset by peer",
                f"{head}failed to copy: httpReadSeeker: failed open: unexpected EOF",
                f"{head}failed to copy: stream error: stream ID 3; INTERNAL_ERROR; received from peer",
                f"{head}failed to copy: http2: server sent GOAWAY and closed the connection",
                f"{head}failed to copy: http2: client connection lost",
            ):
                with self.subTest(fails=fails, error=error):
                    r, calls, waits = self.build(error, fails=fails)
                    self.assertEqual(r.returncode, 0, r.stderr)
                    self.assertEqual(r.stdout, "ghcr.io/a/b@sha256:built\n")
                    self.assertEqual((calls, waits), (2, ["120"]))
                    self.assertIn(
                        f"try 2 of 3 in 120 s: {error.splitlines()[0]}", r.stderr
                    )

    def test_a_registry_that_keeps_refusing_fails_the_build_after_three_tries(self):
        r, calls, waits = self.build(self.REFUSED, times=3)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual((calls, waits), (3, ["120", "300"]))
        self.assertIn("::error::refused or dropped 3 times", r.stderr)

    def test_a_push_whose_blobs_the_registry_lost_is_tried_again(self):
        # buildx's own lines in run 52988381634, attempt 1
        lost = "unknown: blob unknown to registry - sha256:"
        r, calls, waits = self.build(
            "ERROR: failed to build: failed to solve: failed to push ghcr.io/aps-conecta/gestion-reader: errors:\n"
            f"{lost}31c344d46a4788b55609404604d86d6a7252abdae4262454e3d4b7d79dbb7cf8\n"
            f"{lost}244318f2e4e328ef95561b69b2d14fe7530f746d98cd9200b62d2d76c000205e\n"
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "ghcr.io/a/b@sha256:built\n")
        self.assertEqual((calls, waits), (2, ["120"]))
        self.assertIn(f"try 2 of 3 in 120 s: {lost}31c344d4", r.stderr)

    READ = "buildx imagetools inspect"
    READ_COMMIT = f"{READ} ghcr.io/a/b@sha256:built --format"
    # what the read said in run 52988381634, attempt 2
    UNSERVED = "ERROR: ghcr.io/a/b@sha256:built: not found"

    def pushes(self):
        return sum(call.startswith("buildx build") for call in self.calls)

    MINUTE = ["5"] * 12

    def test_a_digest_the_registry_does_not_serve_is_asked_for_again_in_that_minute(
        self,
    ):
        # ghcr.io served the digest, then answered the read of its commit, or the tag, with a 404 (run 52999339205)
        for fails in (self.READ_COMMIT, "buildx imagetools create"):
            with self.subTest(fails):
                r, calls, waits = self.build(self.UNSERVED, 2, fails)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(r.stdout, "ghcr.io/a/b@sha256:built\n")
                self.assertEqual((self.pushes(), calls, waits), (1, 3, ["5", "5"]))

    def test_a_digest_the_registry_does_not_serve_in_a_minute_is_pushed_again(self):
        r, _, waits = self.build(self.UNSERVED, 12, self.READ)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "ghcr.io/a/b@sha256:built\n")
        self.assertEqual((self.pushes(), waits), (2, [*self.MINUTE, "120"]))
        r, _, waits = self.build(self.UNSERVED, 36, self.READ)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.pushes(), 3)
        self.assertEqual(
            waits, [*self.MINUTE, "120", *self.MINUTE, "300", *self.MINUTE]
        )
        self.assertNotIn("cosign", " ".join(self.calls))

    def test_a_tag_whose_digest_is_not_served_in_a_minute_fails_the_build(self):
        r, calls, waits = self.build(self.UNSERVED, 12, "buildx imagetools create")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual((self.pushes(), calls, waits), (1, 12, self.MINUTE))
        self.assertIn(self.UNSERVED, r.stderr)

    def test_a_pushed_image_that_cannot_be_read_for_another_reason_is_pushed_once(self):
        denied = f"ERROR: unexpected status from HEAD request to {self.DIGEST_URL}: 403 Forbidden"
        for error, times, waited in (
            (denied, 1, []),
            (self.REFUSED, 3, ["120", "300"]),  # the read's own three tries
        ):
            with self.subTest(error):
                r, calls, waits = self.build(error, times, self.READ_COMMIT)
                self.assertNotEqual(r.returncode, 0)
                self.assertEqual((self.pushes(), calls, waits), (1, times, waited))
                self.assertIn(error.splitlines()[0], r.stderr)

    def test_an_image_this_job_did_not_push_that_is_not_there_is_read_once(self):
        r, calls, waits = self.run_script(
            "revision.sh",
            f"ghcr.io/a/b@{DIGEST}",
            fails=self.READ,
            error=f"ERROR: ghcr.io/a/b@{DIGEST}: not found",
        )
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual((calls, waits), (1, []))

    def test_a_dockerfile_that_fails_is_built_once(self):
        head = "ERROR: failed to build: failed to solve: "
        for error in (
            f'{head}process "/bin/sh -c echo i/o timeout; false" did not complete successfully: exit code: 1',
            f'{head}failed to calculate checksum of ref a::b: "/nope": not found',
            f"#9 2.1 {self.REFUSED.splitlines()[0]}\n{head}failed to parse stage name",
            f"{head}unexpected status from HEAD request to {self.DIGEST_URL}: 403 Forbidden",
        ):
            with self.subTest(error):
                r, calls, waits = self.build(error)
                self.assertNotEqual(r.returncode, 0)
                self.assertEqual((calls, waits), (1, []))
                self.assertNotIn("try 2 of 3", r.stderr)

    def test_the_commit_of_a_base_image_is_read_again_when_the_registry_refuses(self):
        r, calls, waits = self.run_script(
            "revision.sh",
            f"ghcr.io/a/b@{DIGEST}",
            fails="buildx imagetools inspect",
            error=self.REFUSED.replace("failed to build: failed to solve: ", ""),
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((calls, waits), (2, ["120"]))
        self.assertIn("try 2 of 3", r.stderr)

    # What cosign v3.1.5 says when the registry, or the certificate and log services of a keyless signature, refuse or
    # drop its request.
    SIGNING = f"Error: signing [ghcr.io/a/b@{DIGEST}]: signing digest: "
    UNSIGNED = (
        f"{SIGNING}HEAD {DIGEST_URL}: unexpected status code 429 Too Many Requests (HEAD responses have no body, use GET for details)",
        f"{SIGNING}failed to upload manifest: PUT {DIGEST_URL}: TOOMANYREQUESTS: retry-after: 720us, allowed: 44000/minute",
        f"{SIGNING}failed to upload manifest: PUT {DIGEST_URL}: unexpected status code 502 Bad Gateway: oops",
        f'{SIGNING}failed to upload manifest: Put "{DIGEST_URL}": EOF',
        f"{SIGNING}signing bundle: error signing bundle: http: read on closed response body",
        f'{SIGNING}signing bundle: error signing bundle: Post "https://rekor.sigstore.dev/api/v1/log/entries": giving up after 2 attempt(s): status 503: oops',
    )

    def test_a_signature_the_registry_refused_or_dropped_is_tried_again(self):
        for error in self.UNSIGNED:
            with self.subTest(error):
                r, calls, waits = self.build(error, fails="cosign sign")
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(r.stdout, "ghcr.io/a/b@sha256:built\n")
                self.assertEqual((calls, waits), (2, ["120"]))
                self.assertIn(f"try 2 of 3 in 120 s: {error}", r.stderr)
                self.assertEqual(self.signatures, 1)

    def test_a_try_whose_answer_was_lost_leaves_one_signature(self):
        r, calls, waits = self.build(self.UNSIGNED[3], fails="cosign sign", lost=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((calls, waits), (1, ["120"]))
        self.assertEqual(self.signatures, 1)

    def test_an_image_whose_signatures_the_registry_does_not_tell_is_not_signed_blind(
        self,
    ):
        refused = f"Error: GET {self.DIGEST_URL}.sig: TOOMANYREQUESTS: slow down"
        r, calls, waits = self.build(refused, fails="cosign verify")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((calls, waits), (2, ["120"]))
        self.assertEqual(self.signatures, 1)

    def test_a_signature_that_fails_on_its_own_is_tried_once_and_the_image_not_tagged(
        self,
    ):
        for fails, error in (
            (
                "cosign verify",
                "Error: no matching attestations: failed to verify signature: could not verify envelope",
            ),
            (
                "cosign sign",
                f"{self.SIGNING}failed to upload manifest: PUT {self.DIGEST_URL}: unexpected status code 403 Forbidden: oops",
            ),
            (
                "cosign sign",
                f"{self.SIGNING}signing bundle: error signing bundle: Fulcio returned 400: oops",
            ),
        ):
            with self.subTest(error):
                r, calls, waits = self.build(error, fails=fails)
                self.assertNotEqual(r.returncode, 0)
                self.assertEqual((calls, waits), (1, []))
                self.assertIn(error, r.stderr)
                self.assertEqual(self.signatures, 0)
                self.assertNotIn("imagetools create", " ".join(self.calls))

    # What Docker 29.10.2 says when the registry refuses or drops a request of a pull.
    RESOLVE = f'Error response from daemon: unknown: failed to resolve reference "ghcr.io/a/b@{DIGEST}": '
    UNPULLED = (
        f"{RESOLVE}unexpected status from HEAD request to {DIGEST_URL}: 429 Too Many Requests",
        "error from registry: retry-after: 720us, allowed: 44000/minute",
        f"unknown: failed to copy: httpReadSeeker: failed open: unexpected status from GET request to {DIGEST_URL}: 500 Internal Server Error",
        f'failed to copy: httpReadSeeker: failed open: failed to do request: Get "{DIGEST_URL}": EOF',
    )

    def pull(self, error):
        return self.run_script(
            "retry-refused.sh", "docker", "pull", "--quiet", fails="pull", error=error
        )

    def test_a_pull_the_registry_refused_or_dropped_is_tried_again(self):
        for error in self.UNPULLED:
            with self.subTest(error):
                r, calls, waits = self.pull(error)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual((calls, waits), (2, ["120"]))
                self.assertIn(f"try 2 of 3 in 120 s: {error}", r.stderr)

    def test_a_pull_of_an_image_that_is_not_there_or_not_ours_to_read_is_tried_once(
        self,
    ):
        for error in (
            f"{self.RESOLVE}ghcr.io/a/b@{DIGEST}: not found",
            f"{self.RESOLVE}unexpected status from HEAD request to {self.DIGEST_URL}: 403 Forbidden",
        ):
            with self.subTest(error):
                r, calls, waits = self.pull(error)
                self.assertNotEqual(r.returncode, 0)
                self.assertEqual((calls, waits), (1, []))

    def test_the_jobs_of_a_release_pull_their_images_so(self):
        workflow = ReleaseWorkflowGate.WORKFLOW.read_text(encoding="utf-8")
        for image in ("BORG_IMAGE", "SPEECH_IMAGE", "PLACES_IMAGE", "UBUNTU"):
            self.assertIn(
                f'aps/release/retry-refused.sh docker pull --quiet "${image}"\n',
                workflow,
            )
        # the certificate's script pulls before it claims a name: its repo here has no name service to claim one from
        _, calls, waits = self.run_script(
            "certificate.sh", fails="pull", error=self.UNPULLED[0]
        )
        self.assertEqual((calls, waits), (2, ["120"]))


class AppDownloads(unittest.TestCase):
    """The App releases the Nextcloud image ships, downloaded as the release workflow does: a request the service
    refused or dropped is asked again, and any other failure is final (#532)."""

    def download(self, *answers):
        """The exit code and output of the workflow's command while the first pinned App release's SHA256SUMS gets
        these answers, one per request, and its other files a 404, and the seconds waited."""
        workflow = ReleaseWorkflowGate.WORKFLOW.read_text(encoding="utf-8")
        [command] = re.findall(r"\n +(.*aps/release/apps\.py .*)", workflow)
        pins = json.loads((REPO / "aps" / "pins.json").read_text(encoding="utf-8"))
        self.repo, self.tag = pins[0]["repo"], pins[0]["tag"]
        path = f"/{self.repo}/releases/download/{self.tag}/SHA256SUMS"
        env, waits = without_sleep(self)
        r = subprocess.run(
            ["bash", "-c", command],
            cwd=REPO,
            env={
                **env,
                "APPS_BASE": serve(self, {("GET", path): list(answers)}),
                "RUNNER_TEMP": str(waits.parent),
            },
            capture_output=True,
            check=False,
            text=True,
        )
        return (
            r.returncode,
            r.stdout + r.stderr,
            waits.read_text(encoding="utf-8").split(),
        )

    def test_a_download_refused_or_dropped_is_asked_again_and_one_that_is_not_there_is_not(
        self,
    ):
        for refused, why in (
            ((429, {}, b""), "429"),
            ((503, {}, b""), "503"),
            ((None, {}, b""), "closed connection"),
            ((200, {"Content-Length": "9"}, b"cut"), "IncompleteRead"),
        ):
            with self.subTest(why):
                code, out, waits = self.download(refused, (404, {}, b""))
                self.assertEqual(code, 1, out)
                self.assertRegex(
                    out,
                    f"try 2 of 3 .*{self.repo} {self.tag}: .*did not answer: .*{why}",
                )
                self.assertIn(f"::error::{self.repo} {self.tag}: HTTP Error 404", out)
                self.assertEqual(waits, ["120"])


class TestsSideBySide(unittest.TestCase):
    """aps/gates/part.py and its two callers, aps/gates/run.sh and the «Suite app seam» of aps-gates.yml: a folder's
    tests shared among processes or machines are together the folder's tests, and one that fails is seen."""

    CASE = "class {}(unittest.TestCase):\n"
    TEST = "    def test_{}(self):\n        self.assertTrue({})\n"

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)

    def folder(self, folder, classes, fails=None):
        """A file of tests in `folder`: each class of `classes` with that many tests, the one named `fails` red."""
        write(
            self.dir,
            {
                f"{folder}/test_{'_'.join(classes).lower()}.py": "import unittest\n"
                + "".join(
                    self.CASE.format(name)
                    + "".join(
                        self.TEST.format(n, f"{name}.{n}" != fails)
                        for n in range(count)
                    )
                    for name, count in classes.items()
                )
            },
        )

    def part(self, *args):
        r = subprocess.run(
            [sys.executable, "-I", "-B", str(GATES / "part.py"), *map(str, args)],
            capture_output=True,
            check=False,
            text=True,
        )
        return r.returncode, r.stdout + r.stderr

    def shared(self):
        """The lines of run.sh that share the unit tests among processes, and the folders they name."""
        run = (GATES / "run.sh").read_text(encoding="utf-8")
        [lines] = re.findall(r"(?ms)^printf .*?' part$", run)
        return lines, re.findall(r"aps/[\w/-]+(?=[,}])", lines)

    def ran(self, out):
        """Each test the output says ran, as Class.test."""
        return re.findall(r"(?m)^test_\d+ \(\w+\.(\w+\.test_\d+)\)", out)

    def test_the_parts_run_each_test_once_and_a_class_whole_in_one_part(self):
        sizes = {"A": 7, "B": 3, "C": 2, "D": 2, "E": 1}
        self.folder("t", {"A": 7, "C": 2})
        self.folder("t", {"B": 3, "D": 2, "E": 1})
        ran = []
        for part in range(3):
            code, out = self.part(self.dir / "t", part, 3)
            self.assertEqual(code, 0, out)
            ran.append(self.ran(out))
        self.assertEqual(
            sorted(test for part in ran for test in part),
            sorted(f"{name}.test_{n}" for name, many in sizes.items() for n in range(many)),
        )  # fmt: skip
        self.assertEqual(sorted(map(len, ran)), [4, 4, 7])
        for name in sizes:
            self.assertEqual(sum(f"{name}.test_0" in part for part in ran), 1, name)

    def test_a_test_that_fails_and_a_file_that_cannot_be_read_each_turn_a_part_red(
        self,
    ):
        self.folder("t", {"A": 2, "B": 1}, fails="A.1")
        write(self.dir, {"t/test_broken.py": "import no_such_module\n"})
        code, out = zip(*(self.part(self.dir / "t", part, 3) for part in range(3)))
        self.assertEqual(sorted(code), [0, 1, 1])
        self.assertIn("FAIL: test_1 (test_a_b.A.test_1)", "".join(out))
        self.assertIn("No module named 'no_such_module'", "".join(out))

    def test_a_folder_without_tests_is_red(self):
        (self.dir / "t").mkdir()
        self.assertEqual(self.part(self.dir / "t", 0, 1)[0], 1)

    def test_the_static_gates_run_every_folder_and_name_the_test_that_fails(self):
        """The lines of run.sh that run the unit tests, on folders of the same names with two tests each."""
        lines, folders = self.shared()
        self.assertIn("aps/provisionador", folders)
        write(self.dir, {"aps/gates/part.py": (GATES / "part.py").read_text()})
        for folder in folders:
            self.folder(folder, {"A": 2})
        for fails in (None, "A.1"):
            self.folder(folders[1], {"A": 2}, fails)
            r = subprocess.run(
                ["bash", "-euo", "pipefail", "-c", lines],
                capture_output=True,
                check=False,
                cwd=self.dir,
                text=True,
            )
            self.assertEqual(r.returncode == 0, fails is None, r.stdout)
            self.assertEqual("FAIL: test_1" in r.stdout, fails is not None, r.stdout)
            self.assertEqual(len(self.ran(r.stdout)), 2 * len(folders), r.stdout)

    def test_every_file_of_tests_is_run_by_the_gates_or_a_workflow(self):
        """Its folder is one whose tests are shared, or it is named itself."""
        callers = [GATES / "run.sh", *(REPO / ".github/workflows").glob("aps-*.yml")]
        text = "".join(file.read_text(encoding="utf-8") for file in callers)
        shared = {*self.shared()[1], *re.findall(r"part\.py (aps/\S+)", text)}
        files = git(REPO, "ls-files", "aps/**/test_*.py", "aps/**/*.test.mjs")
        left_out = [
            file
            for file in files.splitlines()
            if str(Path(file).parent) not in shared and file not in text
        ]
        self.assertIn("aps/suite/seam/test_seam.py", files)
        self.assertEqual(left_out, [])

    def test_the_seams_check_is_green_only_when_each_of_its_parts_is(self):
        workflow = (REPO / ".github/workflows/aps-gates.yml").read_text(encoding="utf-8")  # fmt: skip
        jobs = runpy.run_path(str(GATES / "release.py"))["jobs"](workflow)
        parts, seam = jobs["suite-seam-parts"]["text"], jobs["suite-seam"]
        self.assertIn(
            "part.py aps/suite/seam ${{ strategy.job-index }} ${{ strategy.job-total }}",
            parts,
        )
        self.assertEqual(seam["needs"], ["suite-seam-parts"])
        self.assertRegex(seam["if"], r"^always\(\) && ")
        self.assertRegex(seam["text"], r"\n    name: Suite app seam\$\{\{")
        [check] = re.findall(r"(?m)^ +- run: '(.+)'$", seam["text"])
        self.assertIn("${{ needs.suite-seam-parts.result }}", check)
        for result in ("success", "failure", "cancelled", "skipped", ""):
            said = check.replace("${{ needs.suite-seam-parts.result }}", result)
            r = subprocess.run(["bash", "-ec", said], check=False)
            self.assertEqual(r.returncode == 0, result == "success", result)


class CiQueueGate(unittest.TestCase):
    """aps/gates/ci-queue.py: the jobs that deploy the CI name service — the release workflow's certificate
    proof and the acceptance run — take the CI queue's turn before the deploy and give it back, always, once
    the run's name is released, instead of waiting in a GitHub concurrency group, which keeps one pending job
    per group and lets a newer waiter cancel the older one (#181). A test build alone queues; a release's
    claims keep one-at-a-time groups of their own, one for the acceptance and its upgrade, one for each uninstall
    (#658) and one for the strict server (#695)."""

    def gate(self, edits=None, script=True):
        """The gate's exit code and output on the committed workflows, with each file's (old, new) applied."""
        texts = {
            ".github/workflows/aps-release.yml": (
                REPO / ".github" / "workflows" / "aps-release.yml"
            ).read_text(encoding="utf-8"),
            ".github/workflows/aps-acceptance.yml": (
                REPO / ".github" / "workflows" / "aps-acceptance.yml"
            ).read_text(encoding="utf-8"),
        }
        texts[self.NAMES] = (REPO / self.NAMES).read_text(encoding="utf-8")
        if script:
            texts["aps/name-service/queue.sh"] = "#!/usr/bin/env bash\n"
        for rel, pairs in (edits or {}).items():
            for old, new in pairs:
                self.assertEqual(texts[rel].count(old), 1, f"{rel} holds {old!r} once")
                texts[rel] = texts[rel].replace(old, new)
        repo = Repo(texts)
        try:
            return run_gate("ci-queue.py", repo)
        finally:
            repo.close()

    def committed(self):
        """The gate's exit code and output on the committed tree."""
        r = subprocess.run(
            [sys.executable, "-I", str(GATES / "ci-queue.py"), "--repo", str(REPO)],
            capture_output=True,
            check=False,
            text=True,
        )
        return r.returncode, r.stdout + r.stderr

    NAMES = "aps/name-service/names.mjs"

    def test_a_run_with_more_jobs_that_take_a_turn_than_the_turns_fails(self):
        """Some of its jobs would wait for others of the same run (#698)."""
        release = ".github/workflows/aps-release.yml"
        for edits, jobs, turns in (
            ({self.NAMES: [("const TURNS = 12", "const TURNS = 11")]}, 12, 11),
            ({release: [('"empty-server"]', '"empty-server", "crashes"]')]}, 13, 12),
            (
                {
                    release: [
                        (
                            "system: [debian, ubuntu, restore]",
                            "system: [debian, ubuntu, restore, mint]",
                        )
                    ]
                },
                13,
                12,
            ),
        ):
            with self.subTest(edits=edits):
                code, out = self.gate(edits)
                self.assertEqual(code, 1, out)
                self.assertIn(
                    f"a test build has {jobs} jobs that take the CI queue's turn, and the name service gives {turns}",
                    out,
                )

    def test_the_committed_workflows_pass(self):
        code, out = self.committed()
        self.assertEqual(code, 0, out)

    def test_the_group_of_the_dropped_waiters_fails(self):
        code, out = self.gate(
            {
                ".github/workflows/aps-acceptance.yml": (
                    (
                        "format('aps-acceptance-{0}-{1}', github.run_id, inputs.restore && (inputs.previous != '' && 'restore-older' || 'restore') || inputs.uninstall == 'ubuntu' && 'uninstall-ubuntu' || inputs.uninstall == 'restore' && 'uninstall-restore' || inputs.uninstall && 'uninstall' || inputs.share || 'acceptance')",
                        "'aps-name-service-ci'",
                    ),
                )
            }
        )
        self.assertEqual(code, 1, out)
        self.assertIn(
            "a job waits in the aps-name-service-ci concurrency group; GitHub keeps one pending job",
            out,
        )
        self.assertIn(
            "the CI queue cancels no waiter, and jobs that deploy different name services never overlap in it",
            out,
        )

    def test_the_restores_the_uninstalls_and_each_share_of_one_run_wait_and_hold_turns_under_names_of_their_own(
        self,
    ):
        """They run at once (#475): in one concurrency group the second would wait for the first, and under one
        holder the first to end would give back the turn the other still needs. In one run-only channel the restored
        server would install the release that the acceptance makes to fail."""
        workflow = (REPO / ".github" / "workflows" / "aps-acceptance.yml").read_text(
            encoding="utf-8"
        )
        job = "inputs.restore && (inputs.previous != '' && 'restore-older' || 'restore') || inputs.uninstall == 'ubuntu' && 'uninstall-ubuntu' || inputs.uninstall == 'restore' && 'uninstall-restore' || inputs.uninstall && 'uninstall' || inputs.share || 'acceptance'"
        self.assertIn(
            f"format('aps-acceptance-{{0}}-{{1}}', github.run_id, {job})", workflow
        )
        self.assertIn(f"JOB: ${{{{ {job} }}}}", workflow)
        self.assertRegex(
            workflow,
            r"ARTIFACTS: .* inputs\.uninstall == 'ubuntu' && '-uninstall-ubuntu' \|\| inputs\.uninstall == 'restore' && '-uninstall-restore' \|\| inputs\.uninstall && '-uninstall' \|\|",
        )
        self.assertIn(
            "UPGRADE_CHANNEL: upgrade-${{ github.run_id }}-${{ github.run_attempt }}${{ inputs.restore && '-restore' || inputs.uninstall && '-uninstall' || inputs.share && format('-{0}', inputs.share) || '' }}\n",
            workflow,
        )
        self.assertEqual(
            re.findall(r"queue\.sh (?:take|give) .*", workflow),
            [
                'queue.sh take "$JOB" 30 || [ $? -eq 124 ]',
                'queue.sh take "$JOB" 270',
                'queue.sh give "$JOB"',
            ],
        )

    def test_each_name_of_a_run_is_released_also_after_one_that_is_not(self):
        """The machine that installs the suite twice holds two (#650)."""
        jobs = runpy.run_path(str(GATES / "release.py"))["jobs"]
        workflow = REPO / ".github" / "workflows" / "aps-acceptance.yml"
        steps = jobs(workflow.read_text(encoding="utf-8"))["clean-machine"]["text"]
        [step] = [
            s for s in steps.split("\n      - ") if "names.sh" in s and "CODES" in s
        ]
        run = textwrap.dedent(step.split("run: |\n", 1)[1])
        with tempfile.TemporaryDirectory() as tree:
            write(
                Path(tree),
                {
                    "aps/name-service/names.sh": """#!/bin/sh
echo "$*"
case "$3" in 1) false ;; 4) echo '{"error":"4 holds no name"}'; false ;; esac
"""
                },
            )
            Path(tree, "aps/name-service/names.sh").chmod(0o755)
            # 4 is a release's, whose name its own uninstall freed: nobody claims it again (#658)
            for codes, status in (("2", 0), ("2 3", 0), ("1 2", 1), ("4 2", 0)):
                r = subprocess.run(
                    ["bash", "-eo", "pipefail", "-c", run],
                    cwd=tree,
                    env={**os.environ, "CODES": codes, "DEPLOYMENT": "ci"},
                    capture_output=True,
                    check=False,
                    text=True,
                )
                asked = [line for line in r.stdout.splitlines() if "error" not in line]
                self.assertEqual(
                    (r.returncode, asked),
                    (status, [f"ci release {code}" for code in codes.split()]),
                )

    def test_a_job_waits_for_its_turn_in_rounds_outside_its_own_time_limit(self):
        """GitHub cancels a job at its time limit, 360 minutes at most (#435): the wait is a job of its own, whose
        round ends green when its turn has not come, so the next round keeps waiting, and fails on any other error.
        """
        jobs = runpy.run_path(str(GATES / "release.py"))["jobs"]
        night = runpy.run_path(str(REPO / "aps" / "acceptance" / "backup_window.py"))
        window = night["SPAN_MINUTES"] + night["END"] - night["START"]
        for name, waits, job, also in (
            ("aps-acceptance.yml", "turn", "clean-machine", window),
            ("aps-release.yml", "certificate-turn", "certificate", 0),
        ):
            every = jobs(
                (REPO / ".github" / "workflows" / name).read_text(encoding="utf-8")
            )
            self.assertIn(waits, list(every), f"{name} has a job that waits alone")
            self.assertIn(waits, every[job]["needs"])
            [take] = [
                step
                for step in every[job]["text"].split("\n      - ")
                if "queue.sh take" in step
            ]
            self.assertIn(
                "timeout-minutes:", take, f"{job}'s own wait fails before its limit"
            )
            for release in (False, True):
                text = re.sub(
                    r"\$\{\{ env\.TEST_BUILD == 'true' && (\d+) \|\| (\d+) \}\}",
                    r"\2" if release else r"\1",
                    every[job]["text"].replace(take, "" if release else take),
                )
                self.assertEqual(
                    re.findall(r"timeout-minutes:(?! \d).*", text),
                    [],
                    f"{job} has a time limit that is not a number",
                )
                limit, *steps = map(int, re.findall(r"timeout-minutes: (\d+)", text))
                self.assertLessEqual(
                    sum(steps) + also,
                    limit - 30,
                    f"{job}'s longest waits and its run leave half an hour for its other steps",
                )
            rounds = every[waits]["text"]
            if waits == "turn":
                self.assertIn(
                    "if: env.TEST_BUILD == 'true'", rounds, "a release takes no turn"
                )
            self.assertIn("max-parallel: 1", rounds)
            self.assertIn("round: [1, 2, 3, 4]", rounds)
            run = re.search(
                r"run: timeout (\d+)m (aps/name-service/queue\.sh .*)", rounds
            )
            self.assertLess(int(run[1]), 360)
            for body, green in (
                ("exit 0", True),
                ("sleep 30", True),
                ("exit 1", False),
            ):
                with tempfile.TemporaryDirectory() as tree:
                    script = Path(tree) / "aps" / "name-service" / "queue.sh"
                    script.parent.mkdir(parents=True)
                    script.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
                    script.chmod(0o755)
                    r = subprocess.run(
                        ["bash", "-eo", "pipefail", "-c", f"timeout 0.5 {run[2]}"],
                        cwd=tree,
                        check=False,
                    )
                self.assertEqual(r.returncode == 0, green, f"{name}: {body}")

    def test_only_the_jobs_that_wait_may_ask_github_about_a_turns_holder(self):
        """A waiter asks GitHub whether the job that holds the turn has ended (#554): its job reads the runs with
        its own token, and so does each job that calls the workflow it is in, or GitHub refuses the whole run.
        """
        jobs = runpy.run_path(str(GATES / "release.py"))["jobs"]
        for name in ("aps-acceptance.yml", "aps-release.yml"):
            text = (REPO / ".github" / "workflows" / name).read_text(encoding="utf-8")
            for job, parts in jobs(text).items():
                takes = [
                    step
                    for step in parts["text"].split("\n      - ")
                    if "queue.sh take" in step
                ]
                calls = "uses: ./.github/workflows/aps-acceptance.yml" in parts["text"]
                # for the runs that passed
                looks = re.search(r"aps/gates/(passed|earlier)\.py", parts["text"])
                self.assertEqual(
                    re.findall(r"(?m)^      actions: (\w+)", parts["text"]),
                    ["read"] if takes or calls or looks else [],
                    f"{name}: {job}",
                )
                for step in takes:
                    self.assertIn("GH_TOKEN: ${{ github.token }}", step, job)

    def test_a_deploy_without_the_turn_fails(self):
        code, out = self.gate(
            {
                ".github/workflows/aps-release.yml": (
                    ("run: aps/name-service/queue.sh take certificate 60", "run: true"),
                )
            }
        )
        self.assertEqual(code, 1, out)
        self.assertIn(
            "certificate deploys the CI name service without taking the CI queue's turn",
            out,
        )

    def test_the_turn_taken_only_at_the_deploy_fails(self):
        code, out = self.gate(
            {
                ".github/workflows/aps-release.yml": (
                    ("run: aps/name-service/queue.sh take certificate 60", "run: true"),
                    (
                        "run: aps/name-service/deploy.sh ci",
                        "run: |\n          aps/name-service/deploy.sh ci\n          aps/name-service/queue.sh take certificate 60",
                    ),
                )
            }
        )
        self.assertEqual(code, 1, out)
        self.assertIn(
            "certificate takes the CI queue's turn only at or after its deploy of the CI name service",
            out,
        )

    def test_the_turn_given_back_before_the_use_of_the_ci_name_service_ends_fails(self):
        give = (
            "      - name: Give the CI queue's turn back\n"
            "        if: always()\n"
            "        env:\n"
            "          CLOUDFLARE_API_TOKEN: ${{ secrets.CLOUDFLARE_API_TOKEN }}\n"
            "        run: aps/name-service/queue.sh give certificate\n"
        )
        needle = "      # Right before the proof, so another PR's deployment has the least time to replace it.\n"
        code, out = self.gate(
            {
                ".github/workflows/aps-release.yml": (
                    (give, ""),
                    (needle, give + needle),
                )
            }
        )
        self.assertEqual(code, 1, out)
        self.assertIn(
            "certificate gives the CI queue's turn back before its use of the CI name service ends",
            out,
        )

    def test_a_turn_never_given_back_fails(self):
        code, out = self.gate(
            {
                ".github/workflows/aps-release.yml": (
                    ("run: aps/name-service/queue.sh give certificate", "run: true"),
                )
            }
        )
        self.assertEqual(code, 1, out)
        self.assertIn("certificate never gives the CI queue's turn back", out)

    def test_a_turn_given_back_only_on_success_fails(self):
        needle = (
            "if: always()\n        env:\n          CLOUDFLARE_API_TOKEN: ${{ secrets.CLOUDFLARE_API_TOKEN }}\n"
            "        run: aps/name-service/queue.sh give certificate"
        )
        code, out = self.gate(
            {
                ".github/workflows/aps-release.yml": (
                    (needle, needle.replace("if: always()", "if: success()")),
                )
            }
        )
        self.assertEqual(code, 1, out)
        self.assertIn("gives the CI queue's turn back only when it succeeded", out)

    def test_a_release_queuing_on_the_ci_deployment_fails(self):
        needle = (
            "if: env.TEST_BUILD == 'true'\n"
            "        timeout-minutes: 25 # the turn job took it: this waits only when that turn expired or this job alone is re-run\n"
            "        env:\n"
            "          CLOUDFLARE_API_TOKEN: ${{ secrets.CLOUDFLARE_API_TOKEN }}\n"
            "          GH_TOKEN: ${{ github.token }}\n"
            '        run: aps/name-service/queue.sh take "$JOB" 270'
        )
        code, out = self.gate(
            {
                ".github/workflows/aps-acceptance.yml": (
                    (needle, needle.replace("if: env.TEST_BUILD == 'true'\n", "")),
                )
            }
        )
        self.assertEqual(code, 1, out)
        self.assertIn(
            "takes or gives the CI queue's turn whatever the build: a release claims the production name",
            out,
        )

    def test_each_uninstall_of_a_release_and_its_strict_server_wait_in_a_group_of_their_own(
        self,
    ):
        """GitHub keeps one waiting job for each group and cancels the one before it: a release's jobs are six."""
        workflow = REPO / ".github" / "workflows" / "aps-acceptance.yml"
        self.assertIn(
            "|| (inputs.uninstall || inputs.share) && format('aps-acceptance-production-name-{0}', inputs.uninstall || inputs.share) || 'aps-acceptance-production-name' }}\n",
            workflow.read_text(encoding="utf-8"),
        )

    def test_the_production_name_without_its_group_fails(self):
        code, out = self.gate(
            {
                ".github/workflows/aps-acceptance.yml": (
                    ("'aps-acceptance-production-name'", "'aps-acceptance-any-name'"),
                )
            }
        )
        self.assertEqual(code, 1, out)
        self.assertIn(
            "a release no longer waits one claim at a time on the cut establishment's production name",
            out,
        )

    def test_a_missing_queue_script_fails(self):
        code, out = self.gate(script=False)
        self.assertEqual(code, 1, out)
        self.assertIn("aps/name-service/queue.sh is missing", out)


class NameServiceDeploy(unittest.TestCase):
    """aps/name-service/deploy.sh puts the name service up in one change, its secret in the same version (#478): with a
    second change for the secret, another job's deploy in between makes Cloudflare refuse it."""

    # Stand-ins for curl, npm and the wrangler npm installs: each call's arguments go to the log, and wrangler keeps what
    # the file it is given holds.
    CURL = """#!/usr/bin/env bash
cat > /dev/null
echo "curl $*" >> "$CALLS"
echo '{"result":[{"id":"acc"}]}'
"""
    NPM = """#!/usr/bin/env bash
mkdir -p aps/name-service/node_modules/.bin
cp "$(dirname "$0")/wrangler" aps/name-service/node_modules/.bin/wrangler
"""
    WRANGLER = """#!/usr/bin/env bash
echo "wrangler $*" >> "$CALLS"
while [ "$#" -gt 1 ]; do [ "$1" = --secrets-file ] && cat "$2" > "$SECRETS"; shift; done
exit "$WRANGLER_EXIT"
"""

    TOKEN = 'made-up "$token" of the test'

    def deploy(self, target, wrangler_exit=0):
        """deploy.sh's exit code, wrangler's calls and the secrets it read, once the token is seen to reach neither a
        command line, nor the output, nor a file of the tree."""
        repo = Repo(
            {
                "aps/name-service/deploy.sh": (
                    REPO / "aps/name-service/deploy.sh"
                ).read_text(encoding="utf-8"),
                "aps/provisionador/deis.py": "print('{}')\n",
            }
        )
        with tempfile.TemporaryDirectory() as tmp:
            tools = Path(tmp)
            for name in ("curl", "npm", "wrangler"):
                (tools / name).write_text(getattr(self, name.upper()), encoding="utf-8")
                (tools / name).chmod(0o755)
            (tools / "secrets").touch()
            r = subprocess.run(
                ["bash", "aps/name-service/deploy.sh", target],
                cwd=repo.path,
                env={
                    "PATH": f"{tools}:{os.environ['PATH']}",
                    "CALLS": str(tools / "calls"),
                    "SECRETS": str(tools / "secrets"),
                    "WRANGLER_EXIT": str(wrangler_exit),
                    "CLOUDFLARE_API_TOKEN": self.TOKEN,
                },
                capture_output=True,
                check=False,
                text=True,
            )
            calls = (tools / "calls").read_text(encoding="utf-8")
            secrets = (tools / "secrets").read_text(encoding="utf-8")
        self.addCleanup(repo.close)
        self.assertNotIn("made-up", calls + r.stdout + r.stderr)
        files = [p for p in repo.path.rglob("*") if p.is_file()]
        self.assertEqual([p for p in files if b"made-up" in p.read_bytes()], [])
        wrangler = [c for c in calls.splitlines() if c.startswith("wrangler")]
        return r.returncode, wrangler, secrets

    def test_each_deployment_changes_once_with_the_secret_in_the_same_version(self):
        for target, env in (("ci", "ci"), ("production", "")):
            with self.subTest(target):
                code, calls, secrets = self.deploy(target)
                self.assertEqual(code, 0)
                self.assertEqual(len(calls), 1, calls)
                self.assertIn(f"--env {env} deploy", calls[0])
                self.assertEqual(
                    json.loads(secrets), {"CLOUDFLARE_API_TOKEN": self.TOKEN}
                )

    def test_a_refused_deploy_fails_and_is_not_tried_again(self):
        code, calls, _ = self.deploy("ci", wrangler_exit=1)
        self.assertNotEqual(code, 0)
        self.assertEqual(len(calls), 1, calls)


class TestEstablishmentsGate(unittest.TestCase):
    """aps/gates/test-establishments.py: each installation a release's jobs make claims a cut establishment of its own —
    the upgrade path the first of the previous release's register, the others one each of the current one (#218,
    #658) — so no two share one name's Let's Encrypt duplicate-certificate budget, and no sandbox's run shares it
    with them. The register holds those cut rows and a pool of test establishments; the acceptance workflow's claim
    step claims the cut rows alone, holds the register to them at run time, and resolves the previous release's
    register on the upgrade path."""

    WORKFLOW = ".github/workflows/aps-acceptance.yml"
    REGISTER = "aps/deis/establecimientos-prueba.csv"
    CUT_REGISTER = "aps/deis/establecimientos-corte.csv"

    def gate(self, edits=None, tests=None, cuts=None):
        """The gate's exit code and output on the committed workflow and register, with each file's (old, new)
        applied and the register's test or cut establishments replaced by the `tests` or `cuts` text
        when given."""
        texts = {
            self.WORKFLOW: (REPO / self.WORKFLOW).read_text(encoding="utf-8"),
            "aps/provisionador/deis.py": (
                REPO / "aps" / "provisionador" / "deis.py"
            ).read_text(encoding="utf-8"),
            "aps/deis/establecimientos-deis-2026-07-23.csv": (
                REPO / "aps" / "deis" / "establecimientos-deis-2026-07-23.csv"
            ).read_text(encoding="utf-8"),
            self.REGISTER: (REPO / self.REGISTER).read_text(encoding="utf-8"),
            self.CUT_REGISTER: (REPO / self.CUT_REGISTER).read_text(encoding="utf-8"),
        }
        if tests is not None:
            texts[self.REGISTER] = tests
        if cuts is not None:
            texts[self.CUT_REGISTER] = cuts
        for rel, pairs in (edits or {}).items():
            for old, new in pairs:
                self.assertEqual(texts[rel].count(old), 1, f"{rel} holds {old!r} once")
                texts[rel] = texts[rel].replace(old, new)
        repo = Repo(texts)
        try:
            return run_gate("test-establishments.py", repo)
        finally:
            repo.close()

    def committed(self):
        """The gate's exit code and output on the committed tree."""
        r = subprocess.run(
            [
                sys.executable,
                "-I",
                str(GATES / "test-establishments.py"),
                "--repo",
                str(REPO),
            ],
            capture_output=True,
            check=False,
            text=True,
        )
        return r.returncode, r.stdout + r.stderr

    def test_the_committed_tree_passes(self):
        code, out = self.committed()
        self.assertEqual(code, 0, out)

    def test_a_cut_establishment_too_few_fails(self):
        lines = (
            (REPO / self.CUT_REGISTER)
            .read_text(encoding="utf-8")
            .splitlines(keepends=True)
        )
        code, out = self.gate(cuts="".join(lines[:7]))
        self.assertEqual(code, 1, out)
        self.assertIn("the register's cut establishments are 6, fewer than the 7", out)

    def test_two_installations_with_one_cut_establishment_fail(self):
        """They would spend two certificates of one name's budget in each cut."""
        code, out = self.gate({self.WORKFLOW: (("rows=(3 4)", "rows=(3 2)"),)})
        self.assertEqual(code, 1, out)
        self.assertIn("gives two of a release's installations one row", out)

    def claimed(self, uninstall="", previous="", share="", refuses=""):
        """What the committed claim step claims, in order, for one job of a release: its shell run over the committed
        register, with a name service that refuses the code `refuses`. Then its exit code, the codes it names to the
        step that releases them, and each claim's file with its mode."""
        jobs = runpy.run_path(str(GATES / "release.py"))["jobs"]
        steps = jobs((REPO / self.WORKFLOW).read_text(encoding="utf-8"))[
            "clean-machine"
        ]["text"]
        [step] = [
            s for s in steps.split("\n      - ") if "names.sh production claim" in s
        ]
        run = textwrap.dedent(step.split("run: |\n", 1)[1])
        with tempfile.TemporaryDirectory() as tree:
            shutil.copytree(REPO / "aps/deis", Path(tree, "aps/deis"))
            write(
                Path(tree),
                {
                    "aps/provisionador/deis.py": DEIS.read_text(encoding="utf-8"),
                    "aps/name-service/names.sh": '#!/bin/sh\necho "$*" >> calls\n'
                    'printf \'{"username": "%s"}\' "$3"\n[ "$3" != "$REFUSES" ]\n',
                    "bin/git": '#!/bin/sh\n[ "$1" = fetch ] || cat "${2#*:}"\n',
                },
            )
            for tool in ("aps/name-service/names.sh", "bin/git"):
                Path(tree, tool).chmod(0o755)
            r = subprocess.run(
                ["bash", "-eo", "pipefail", "-c", run],
                cwd=tree,
                env={
                    "PATH": f"{tree}/bin:{os.environ['PATH']}",
                    "RUNNER_TEMP": f"{tree}/runner",
                    "GITHUB_OUTPUT": f"{tree}/output",
                    "UNINSTALL": uninstall,
                    "PREVIOUS": previous,
                    "SHARE": share,
                    "REFUSES": refuses,
                },
                capture_output=True,
                check=False,
                text=True,
            )
            calls = Path(tree, "calls").read_text(encoding="utf-8").splitlines()
            files = {
                f.name: (
                    json.loads(f.read_text(encoding="utf-8"))["username"],
                    oct(f.stat().st_mode & 0o777),
                )
                for f in Path(tree, "runner/acceptance").iterdir()
            }
            output = Path(tree, "output").read_text(encoding="utf-8")
        self.assertNotIn("username", r.stdout + r.stderr)
        for call in calls:
            self.assertRegex(call, r"^production claim \d+$")
        return [call.split()[-1] for call in calls], r.returncode, output, files

    def test_each_installation_of_a_release_claims_a_cut_establishment_of_its_own(self):
        every = []
        for job, number in (
            ({}, 1),
            ({"previous": "v1.5.0"}, 1),
            ({"uninstall": "debian"}, 1),
            ({"uninstall": "ubuntu"}, 2),  # it installs the suite again
            ({"uninstall": "restore"}, 1),  # the same centre comes back
            ({"share": "strict-server"}, 1),
        ):
            with self.subTest(job):
                codes, status, output, files = self.claimed(**job)
                self.assertEqual((status, len(codes)), (0, number))
                self.assertEqual(output, f"code={' '.join(codes)}\n")
                names = ("claim.json", "claim-again.json")
                self.assertEqual(files, {n: (c, "0o600") for n, c in zip(names, codes)})
                every += codes
        cuts = (REPO / self.CUT_REGISTER).read_text(encoding="utf-8").splitlines()[1:]
        self.assertEqual(sorted(every), [row.split(",", 1)[0] for row in cuts])

    def test_a_refused_claim_fails_the_job_and_leaves_both_names_to_be_released(self):
        codes, _, _, _ = self.claimed(uninstall="ubuntu")
        for refused in codes:
            _, status, output, _ = self.claimed(uninstall="ubuntu", refuses=refused)
            self.assertNotEqual(status, 0)
            self.assertEqual(output, f"code={' '.join(codes)}\n")

    def test_an_empty_test_pool_fails(self):
        """The pool shape (#212): the register keeps test establishments for the dev sandbox to claim —
        the pool empty is a cut's jobs nothing, but a sandbox nothing to pick."""
        lines = (
            (REPO / self.REGISTER).read_text(encoding="utf-8").splitlines(keepends=True)
        )
        code, out = self.gate(tests="".join(lines[:1]))
        self.assertEqual(code, 1, out)
        self.assertIn("the dev sandbox's pool is empty", out)

    def test_cut_establishments_sharing_a_slug_fail(self):
        lines = (
            (REPO / self.CUT_REGISTER)
            .read_text(encoding="utf-8")
            .splitlines(keepends=True)
        )
        row_code = lines[2].split(",", 1)[0]
        sharing = lines[2].replace(
            "Centro de Salud Familiar Prueba Instalación",
            "Centro de Salud Familiar Prueba Actualización",
        )
        code, out = self.gate(cuts="".join(lines[:2]) + sharing)
        self.assertEqual(code, 1, out)
        self.assertIn("the register's cut table cannot be built", out)
        self.assertIn(row_code, out)

    def test_a_claim_step_ignoring_the_previous_release_fails(self):
        code, out = self.gate(
            {
                self.WORKFLOW: (
                    (
                        "          PREVIOUS: ${{ inputs.previous }}\n          UNINSTALL: ${{ inputs.uninstall }}\n",
                        "          UNINSTALL: ${{ inputs.uninstall }}\n",
                    ),
                    (
                        (
                            '          if [ -n "$PREVIOUS" ]; then\n'
                            '            git fetch --quiet --depth 1 origin "refs/tags/$PREVIOUS:refs/tags/$PREVIOUS"\n'
                            '            mapfile -t codes < <(git show "$PREVIOUS":aps/deis/establecimientos-corte.csv | tail -n +2 | cut -d, -f1)\n'
                            '            [ "${#codes[@]}" -gt 0 ] || { echo "::error::The register of $PREVIOUS has no cut establishment."; exit 1; }\n'
                            "            rows=(0) # an upgrade path claims what the previous release's own register resolves\n"
                            "          fi\n"
                        ),
                        "",
                    ),
                )
            }
        )
        self.assertEqual(code, 1, out)
        self.assertIn("claims an establishment's name whatever the run", out)

    def test_a_claim_step_claiming_the_test_pool_fails(self):
        """The claim step claims the cut rows alone (#218): the sandbox's pool is never a cut's to claim."""
        code, out = self.gate(
            {
                self.WORKFLOW: (
                    (
                        'cuts="$(python3 -I aps/provisionador/deis.py cuts)"',
                        'cuts="$(python3 -I aps/provisionador/deis.py tests)"',
                    ),
                )
            }
        )
        self.assertEqual(code, 1, out)
        self.assertIn(
            "claims no cut establishments: a release's jobs claim the register's cut rows alone",
            out,
        )

    def test_the_upgrade_path_no_longer_resolving_the_previous_register_fails(self):
        """The upgrade path claims what the previous release's own register resolves: its first cut row."""
        code, out = self.gate(
            {
                self.WORKFLOW: (
                    (
                        '            mapfile -t codes < <(git show "$PREVIOUS":aps/deis/establecimientos-corte.csv | tail -n +2 | cut -d, -f1)\n',
                        "",
                    ),
                )
            }
        )
        self.assertEqual(code, 1, out)
        self.assertIn("no longer resolves the previous release's register", out)

    def test_the_claim_step_gone_fails(self):
        code, out = self.gate(
            {
                self.WORKFLOW: (
                    ("names.sh production claim", "names.sh production release"),
                )
            }
        )
        self.assertEqual(code, 1, out)
        self.assertIn("no step claims a cut establishment's production name", out)

    def test_a_further_test_or_cut_establishment_passes(self):
        """The pool shape (#212): the register may hold further test establishments — the dev sandbox's
        among them — and further cut rows, without a release's jobs ever claiming the test ones or the
        sandbox's runs the cut ones, as the claim step's rows stay the first ones of the sorted codes."""
        lines = (
            (REPO / self.REGISTER).read_text(encoding="utf-8").splitlines(keepends=True)
        )
        cut_lines = (
            (REPO / self.CUT_REGISTER)
            .read_text(encoding="utf-8")
            .splitlines(keepends=True)
        )
        taken = max(
            int(lines[-1].split(",", 1)[0]),
            int(cut_lines[-1].split(",", 1)[0]),
        )
        for which, rows in (("tests", lines), ("cuts", cut_lines)):
            _last_code, tipo, _nombre, rest = rows[-1].split(",", 3)
            extra = f"{taken + 1},{tipo},Centro de Salud Familiar Prueba Extra,{rest}"
            code, out = self.gate(**{which: "".join(rows) + extra})
            self.assertEqual(code, 0, out)

    def test_the_claim_steps_runtime_pool_narrowed_fails(self):
        """The claim step holds the register to the cut rows a release's jobs need at run time too: an
        exact assertion would refuse the very rows the gate's pool shape allows."""
        code, out = self.gate(
            {
                self.WORKFLOW: (
                    (
                        '[ "${#codes[@]}" -ge 7 ]',
                        '[ "${#codes[@]}" -eq 6 ]',
                    ),
                )
            }
        )
        self.assertEqual(code, 1, out)
        self.assertIn(
            "no longer holds the register to the 7 cut rows a release's jobs need",
            out,
        )

    def test_the_dev_sandbox_row_is_in_the_register(self):
        """The dev sandbox's establishment (#212): the register's test table holds it, for the sandbox to
        pick under the CI deployment — no cut's job ever claims it, whatever the codes' order."""
        run = subprocess.run(
            [sys.executable, "-I", str(DEIS), "tests", str(REPO / "aps" / "deis")],
            capture_output=True,
            check=False,
            text=True,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        table = json.loads(run.stdout)
        sandbox = [
            code for code, slug in table.items() if slug == "cesfam-prueba-desarrollo"
        ]
        self.assertEqual(
            len(sandbox),
            1,
            f"the dev sandbox's row is missing: {sorted(table.values())}",
        )


class TunnelRecipeGate(unittest.TestCase):
    """aps/gates/tunnel-recipe.py: the console that prints the One-time link prints the SSH tunnel recipe."""

    PAGE = "aps/provisionador/page.py"
    BOOTSTRAP = "aps/bootstrap/install.sh"

    def gate(self, rel=None, old=None, new=None):
        """The gate on the committed files, `old` in `rel` planted as `new`."""
        texts = {
            name: (REPO / name).read_text(encoding="utf-8")
            for name in (self.PAGE, self.BOOTSTRAP)
        }
        if rel is not None:
            self.assertEqual(texts[rel].count(old), 1, f"{rel} holds {old!r} once")
            texts[rel] = texts[rel].replace(old, new)
        repo = Repo(texts)
        try:
            return run_gate("tunnel-recipe.py", repo)
        finally:
            repo.close()

    def test_the_committed_tree_passes(self):
        code, out = self.gate()
        self.assertEqual(code, 0, out)

    def test_a_link_printed_without_the_recipe_fails(self):
        code, out = self.gate(
            self.PAGE,
            'print(tunnel.recipe(server["port"], f"/#{code}"))',
            "pass",
        )
        self.assertEqual(code, 1, out)
        self.assertIn("without the SSH tunnel recipe", out)

    def test_a_bootstrap_that_prints_its_own_link_fails(self):
        code, out = self.gate(self.BOOTSTRAP, 'provisionador.py" link', 'x.py"')
        self.assertEqual(code, 1, out)
        self.assertIn("does not print the One-time link through", out)


class DockerPackages(unittest.TestCase):
    """aps/bootstrap/install.sh: Docker's packages for a system, as its docker_repo names them. A derivative takes the
    Ubuntu or Debian release it is built on, as its own codename has no packages."""

    FUNCTION = re.search(
        r"^docker_repo\(\) \(.*?^\)$",
        (REPO / "aps" / "bootstrap" / "install.sh").read_text(),
        re.DOTALL | re.MULTILINE,
    ).group(0)

    def repo(self, os_release, debian_version=None):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "os-release").write_text(os_release)
            if debian_version:
                Path(tmp, "debian_version").write_text(debian_version)
            env = {
                "OS_RELEASE": f"{tmp}/os-release",
                "DEBIAN_VERSION": f"{tmp}/debian_version",
            }
            return subprocess.run(
                ["bash", "-c", self.FUNCTION + "\ndocker_repo"],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            ).stdout.strip()

    def test_debian_and_ubuntu_take_their_own_codename(self):
        self.assertEqual(
            self.repo("ID=debian\nVERSION_CODENAME=bookworm\n"), "debian bookworm"
        )
        self.assertEqual(
            self.repo("ID=ubuntu\nVERSION_CODENAME=noble\nUBUNTU_CODENAME=noble\n"),
            "ubuntu noble",
        )

    def test_a_derivative_takes_the_release_it_is_built_on(self):
        lmde = 'PRETTY_NAME="LMDE 7 (gigi)"\nID=linuxmint\nID_LIKE=debian\nVERSION_CODENAME=gigi\nDEBIAN_CODENAME=trixie\n'
        mint = 'ID=linuxmint\nID_LIKE="ubuntu debian"\nVERSION_CODENAME=wilma\nUBUNTU_CODENAME=noble\n'
        self.assertEqual(self.repo(lmde), "debian trixie")
        self.assertEqual(self.repo(mint), "ubuntu noble")

    def test_a_debian_derivative_naming_no_release_takes_it_from_debian_version(self):
        self.assertEqual(
            self.repo("ID=mx\nID_LIKE=debian\nVERSION_CODENAME=libretto\n", "12.7\n"),
            "debian bookworm",
        )

    def test_another_system_gets_none(self):
        self.assertEqual(self.repo("ID=fedora\nVERSION_CODENAME=\n"), "")


class SettingsAtTheStart(unittest.TestCase):
    def test_the_start_never_closes_the_settings_folder_to_its_readers(self):
        """AIO takes settings it cannot reach for empty ones: a boot's check then found «IA» off (#659)."""
        start = REPO / "Containers/mastercontainer/start.sh"
        lines = start.read_text(encoding="utf-8")
        lines = lines.partition("# Adjust permissions for all instances\n")[2]
        lines = lines.partition("chown ")[0]
        with tempfile.TemporaryDirectory() as folder:
            settings, seen, shim = (
                Path(folder) / name for name in ("settings", "seen", "chmod")
            )
            (settings / "data").mkdir(parents=True)
            held = settings / "data/configuration.json"
            held.touch(0o600)
            settings.chmod(0o777)
            shim.write_text(
                f'#!/bin/sh\n{shutil.which("chmod")} "$@"\nstat -c %a {settings} >> {seen}\n'
            )
            shim.chmod(0o755)
            subprocess.run(
                ["sh", "-c", lines.replace("/mnt/docker-aio-config", str(settings))],
                check=True,
                env={**os.environ, "PATH": f"{folder}:{os.environ['PATH']}"},
            )
            self.assertEqual(set(seen.read_text().split()), {"777"})
            self.assertEqual(held.stat().st_mode & 0o777, 0o770)


class BootstrapRefusals(unittest.TestCase):
    """aps/bootstrap/install.sh, as a release fills it in, as root on a server with Docker: another installation, or
    the configuration one left, is refused before anything changes; an install that did not reach «Listo» goes on, and
    a server that did starts AIO's own update, or is told its address and release. `docker`, `id`, `curl`, `python3`,
    `systemctl`, `openssl` and `qrencode` are fakes first on PATH, and so is `df` when the case answers it; each answers only the calls the case names and fails loudly
    on any other, and every call is recorded. A `@DIR@` in a call's name stands for the test's own directory."""

    missing = ()  # the commands the server lacks until its apt-get brings them
    brings: ClassVar[dict] = {}  # what apt-get's simulation says of each package
    typed = None  # what somebody types at the server's terminal; None without one
    TAG = "v1.0.1"
    CHANNEL = "stable"  # where a release's mastercontainer runs, whatever the release
    IMAGE = "ghcr.io/aps-conecta/gestion-mastercontainer"
    DIGEST = f"{IMAGE}@sha256:{'a' * 64}"
    ENTRANCE = f"ghcr.io/aps-conecta/gestion-entrance@sha256:{'b' * 64}"
    RELEASE = '{{index .Config.Labels "org.opencontainers.image.version"}}'
    INSPECT = f"docker container inspect -f {{{{.Config.Image}}}} {RELEASE} nextcloud-aio-mastercontainer"
    LOCAL = f"docker image inspect -f {RELEASE} {IMAGE}:{CHANNEL}"
    VOLUME = "docker volume inspect nextcloud_aio_mastercontainer"
    RUN = (
        "docker run --init --sig-proxy=false --name nextcloud-aio-mastercontainer --restart always --detach "
        "--publish 8080:8080 "
        "--volume nextcloud_aio_mastercontainer:/mnt/docker-aio-config "
        "--volume nextcloud_aio_caddy:/mnt/suite-caddy:ro "
        "--volume /var/run/docker.sock:/var/run/docker.sock:ro "
        f"--env NEXTCLOUD_STARTUP_APPS=twofactor_totp calendar contacts {IMAGE}:{CHANNEL}"
    )

    # the bundle a cut install left
    HELD = (("VERSION", f"{TAG}\n"), ("images.lock", f"{DIGEST}\n{ENTRANCE}\n"))

    def bootstrap(
        self,
        answers,
        holds=(),
        dri=False,
        files=None,
        command=("install.sh",),
        served=False,
    ):
        """The exit code, the output and the calls made of the release's install.sh, with `answers` as
        {call: (exit code, output)} (nothing answers a call that fails loudly); `holds` names files the server already
        holds, with their text, under the install folder, where the bundle's mastercontainer start always is; `dri`,
        whether the server has render devices; `files`, the staff's files folder the Provisionador stored; `command`,
        what runs, relative to the test's own directory; `served`, whether the release's bundle can be downloaded; and
        what that folder's parent holds afterwards besides the test's own files. `self.server` is the test's own
        directory, for `run_again`."""
        tmp = self.server = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (tmp / "units").mkdir()
        (tmp / "sbin").mkdir()
        if dri:
            (tmp / "dri").mkdir()
        if files:
            (tmp / "files-folder").write_text(f"{files}\n", encoding="utf-8")
        for source, target, replaced in (
            (
                "install.sh",
                tmp / "install.sh",
                (
                    ('\nRELEASE_TAG=""\n', f'\nRELEASE_TAG="{self.TAG}"\n'),
                    ('\nBUNDLE_SHA256=""\n', f'\nBUNDLE_SHA256="{"0" * 64}"\n'),
                    (
                        "\nINSTALL_DIR=/opt/aps-conecta/gestion\n",
                        f"\nINSTALL_DIR={tmp}/gestion\n",
                    ),
                    (
                        "\nRECORD=/var/lib/aps-conecta/installed ",
                        f"\nRECORD={tmp}/record/installed ",
                    ),
                    ("\nPAGE=/run/aps-uninstall ", f"\nPAGE={tmp}/page "),
                    (
                        "\nSTATE=/var/lib/aps-conecta/provisionador/state.json ",
                        f"\nSTATE={tmp}/state/state.json ",
                    ),
                    (
                        "\nHALF_WAY=/var/lib/aps-uninstall ",
                        f"\nHALF_WAY={tmp}/half-way ",
                    ),
                ),
            ),
            (
                "mastercontainer.sh",
                tmp / "gestion" / "bootstrap" / "mastercontainer.sh",
                (
                    ("\nDRI=/dev/dri ", f"\nDRI={tmp}/dri "),
                    (
                        "\nFILES=/var/lib/aps-conecta/files-folder ",
                        f"\nFILES={tmp}/files-folder ",
                    ),
                ),
            ),
        ):
            text = (REPO / "aps" / "bootstrap" / source).read_text(encoding="utf-8")
            for old, new in replaced:
                self.assertEqual(text.count(old), 1, old)
                text = text.replace(old, new)
            text = text.replace("/etc/systemd/system", f"{tmp}/units")
            text = text.replace("/usr/local/sbin/", f"{tmp}/sbin/")
            text = text.replace("/var/lib/aps-conecta/ports", f"{tmp}/ports")
            text = text.replace("/etc/apt/", f"{tmp}/apt/")
            text = text.replace("https://download.docker.com/", f"file://{tmp}/keys/")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        if served:
            bundled = {
                "VERSION": f"{self.TAG}\n",
                "images.lock": f"{self.DIGEST}\n{self.ENTRANCE}\n",
                "provisionador/provisionador.py": "",
                "command/launcher.sh": "",
                "uninstall/open.sh": 'echo "opened from $0"\n',
            }
            write(tmp / "gestion", bundled)
            (tmp / "release").mkdir()
            bundle = tmp / "release" / f"gestion-aio-{self.TAG}.tar.gz"
            with tarfile.open(bundle, "w:gz") as tar:
                tar.add(tmp / "gestion", arcname=".")
            script = (tmp / "install.sh").read_text(encoding="utf-8")
            checksum = hashlib.sha256(bundle.read_bytes()).hexdigest()
            write(tmp, {"install.sh": script.replace("0" * 64, checksum)})
        write(tmp / "gestion", dict(holds))
        return self.run_again(answers, command)

    def run_again(self, answers, command=("install.sh",)):
        """`command` on the server the last `bootstrap` left, with these `answers`; it returns what `bootstrap` does."""
        tmp = self.server
        answers = {
            call.replace("@DIR@", str(tmp)): value for call, value in answers.items()
        }
        fake = [
            "#!/bin/sh",
            # in the mastercontainer, if there is one, whose suite-back.sh `installed` leaves
            f'if [ "$1 $2 {answers.get(self.INSPECT, (0,))[0]}" = "exec --interactive 0" ] && cd {tmp}/volume; then',
            f'  exec bash -c "$(printf %s "$8" | sed "s,/suite-back.sh,{tmp}&,; s,/mnt/docker-aio-config,{tmp}/volume,")"',
            "fi",
            'printf "%s\\n" "${0##*/} $*" >> "$CALLS"',
            f'[ ! -s {tmp}/suite-back.sh ] || flock -n {tmp}/suite-back.sh echo {shlex.quote(self.FREE)} >> "$CALLS"',
            # @WORK@: the folder of one run, whose name mktemp gives
            """case "$(echo "${0##*/} $*" | sed 's,/[^ ]*/bundle:/bundle,@WORK@/bundle:/bundle,')" in""",
        ]
        fake += [
            f"  {shlex.quote(call)}) printf %s {shlex.quote(out)}; exit {code} ;;"
            for call, (code, out) in {"id -u": (0, "0"), **answers}.items()
        ]
        fake += [
            '  *) echo "fake: unexpected call: ${0##*/} $*" >&2; exit 99 ;;',
            "esac",
            "",
        ]
        (tmp / "bin").mkdir(exist_ok=True)
        served = (tmp / "release").exists()
        faked = (
            ("docker", "id", "python3", "systemctl", "openssl", "qrencode")
            + (() if served else ("curl",))  # the host's own, for a served bundle
            + (("df",) if any(call.startswith("df ") for call in answers) else ())
        )  # the host's own df, unless the case answers it
        for name in faked:
            if name in self.missing and not (tmp / "bin" / name).exists():
                continue
            (tmp / "bin" / name).write_text("\n".join(fake), encoding="utf-8")
            (tmp / "bin" / name).chmod(0o755)
        (tmp / "calls").write_text("", encoding="utf-8")
        r, self.shown = run_at_terminal(
            self.typed,
            [shutil.which("bash"), str(tmp / command[0]), *command[1:]],
            capture_output=True,
            encoding="utf-8",
            env={
                "PATH": f"{tmp / 'bin'}:{tmp / 'host' if self.missing else os.environ['PATH']}",
                "CALLS": str(tmp / "calls"),
                **({"GESTION_DOWNLOAD_URL": f"file://{tmp}/release"} if served else {}),
            },
        )
        made = sorted(
            {p.name for p in tmp.iterdir()}
            - {"install.sh", "bin", "calls", "gestion", "dri", "files-folder"}
            - {
                "units",
                "sbin",
                "release",
                "suite-back.sh",
                "volume",
                "host",
                "keys",
                "apt",
            }
            - {"page", "state", "ports"}
        )
        return (
            r.returncode,
            r.stdout + r.stderr,
            (tmp / "calls").read_text().splitlines(),
            made,
        )

    def test_another_aio_installation_is_refused_naming_its_image(self):
        code, out, calls, made = self.bootstrap(
            {self.INSPECT: (0, "nextcloud/all-in-one:latest")}
        )
        self.assertEqual((code, calls, made), (1, ["id -u", self.INSPECT], []), out)
        self.assertIn(
            "ya tiene otra instalación de Nextcloud All-in-One (imagen nextcloud/all-in-one:latest)",
            out,
        )
        self.assertIn(
            "Elimínala, o usa otro servidor, antes de volver a ejecutar el instalador. No se modificó nada.",
            out,
        )

    LINK = "python3 @DIR@/gestion/provisionador/provisionador.py link"
    ADDRESS = "https://un-centro.gestion.apsconecta.cl"
    AUTOMATIC = "Las actualizaciones son automáticas."

    def test_an_older_release_says_the_address_and_the_release_and_changes_nothing(
        self,
    ):
        """The mastercontainer's image names the release, as a night leaves the bundle behind it."""
        answers = self.installed(release="v1.0.2") | {self.LINK: (0, self.ADDRESS)}
        code, out, calls, made = self.run_again(answers)
        link = self.LINK.replace("@DIR@", str(self.server))
        self.assertEqual((code, made), (0, []), out)
        self.assertEqual(
            [c for c in calls if c != self.FREE], ["id -u", self.INSPECT, link]
        )
        self.assertIn(self.ADDRESS, out)
        self.assertIn(f"Versión instalada: v1.0.2. {self.AUTOMATIC}", out)
        bundle = (self.server / "gestion/VERSION").read_text(encoding="utf-8")
        self.assertEqual(bundle, "v1.0.0\n")

    def test_the_same_release_says_the_address_and_the_release_and_updates_nothing(
        self,
    ):
        units = ("aps-provisionador.service", "aps-model.service")
        answers = self.installed(release=self.TAG) | {
            f"systemctl enable --now {units[0]}": (0, ""),
            f"systemctl enable {units[1]}": (0, ""),
            self.LINK: (0, self.ADDRESS),
        }
        write(self.server, {"bin/install": "#!/bin/sh\n"})  # the repair command's
        (self.server / "bin/install").chmod(0o755)
        code, out, calls, made = self.run_again(answers)
        self.assertEqual((code, made), (0, []), out)
        self.assertIn(self.ADDRESS, out)
        self.assertIn(f"Versión instalada: {self.TAG}. {self.AUTOMATIC}", out)
        self.assertFalse([c for c in calls if c.startswith("docker r")], calls)
        self.assertEqual((self.bundled(), self.night().exists()), ("v1.0.0", False))

    def test_an_older_release_is_refused_where_it_would_start_the_suite_itself(self):
        """A server whose mastercontainer a cut took, or without its bundle."""
        answers = self.installed(release="v1.0.2")
        for gone in (
            {
                self.INSPECT: (1, ""),
                self.VOLUME: (0, "[]"),
                self.LOCAL: (0, "v1.0.2"),
            },
            {},
        ):
            with self.subTest(gone=gone):
                if not gone:
                    shutil.rmtree(self.server / "gestion")
                    write(self.server, {"record/ports": "aio=8080\n"})
                code, out, calls, made = self.run_again(answers | gone)
                self.assertEqual((code, made), (1, [] if gone else ["record"]), out)
                self.assertLessEqual(
                    set(calls), {"id -u", self.FREE, self.INSPECT, *gone}
                )
                self.assertIn(
                    f"tiene APS Conecta Gestión v1.0.2, una versión más nueva que {self.TAG}. Usa el instalador de la "
                    "versión vigente:\n  curl -fsSL https://github.com/APS-Conecta/gestion-aio/releases/latest/download/"
                    "install.sh | sudo bash\nNo se modificó nada.",
                    out,
                )

    def test_liberar_runs_the_installed_release_and_nothing_else(self):
        code, out, calls, made = self.bootstrap({}, command=("install.sh", "liberar"))
        self.assertEqual((code, calls, made), (1, ["id -u", self.INSPECT], []), out)
        self.assertIn(
            "este servidor no tiene los archivos de APS Conecta Gestión, que «liberar» necesita. Si tiene la suite, "
            "ejecuta antes el instalador sin «liberar», que los repone:\n"
            "  curl -fsSL https://github.com/APS-Conecta/gestion-aio/releases/latest/download/install.sh | sudo bash\n"
            "No se modificó nada.",
            out,
        )
        launcher = (REPO / "aps/command/launcher.sh").read_text(encoding="utf-8")
        installed = {
            **dict(self.HELD),
            "VERSION": "v1.0.0\n",  # an older release, which the same command without «liberar» updates
            "command/launcher.sh": launcher.replace(
                "/opt/aps-conecta", str(self.server)
            ),
            "provisionador/provisionador.py": "",
        }
        write(self.server / "gestion", installed)
        release = "python3 @DIR@/gestion/provisionador/provisionador.py release"
        for answer in (0, 1):
            code, out, calls, made = self.run_again(
                {
                    self.INSPECT: (0, f"{self.IMAGE}:{self.CHANNEL} v1.0.0"),
                    release: (answer, ""),
                },
                ("install.sh", "liberar"),
            )
            ran = release.replace("@DIR@", str(self.server))
            self.assertEqual(
                (code, calls, made),
                (answer, ["id -u", self.INSPECT, "id -u", ran], []),
                out,
            )
        # a server that runs the suite and lost its bundle
        subprocess.run(["rm", "-r", self.server / "gestion"], check=True)
        write(self.server, {"record/ports": "page=8081\naio=8080\ncalls=3478\n"})
        code, out, calls, made = self.run_again(
            {self.INSPECT: (0, f"{self.IMAGE}:{self.CHANNEL} v1.0.0")},
            ("install.sh", "liberar"),
        )
        self.assertEqual(
            (code, calls, made), (1, ["id -u", self.INSPECT], ["record"]), out
        )
        self.assertIn("ejecuta antes el instalador sin «liberar»", out)
        self.assertNotIn("no tiene APS Conecta Gestión", out)

    def test_this_release_s_own_server_is_neither_updated_nor_downloaded_again(self):
        _code, out, calls, _made = self.bootstrap(
            {
                self.INSPECT: (0, f"{self.IMAGE}:{self.CHANNEL} {self.TAG}"),
                "systemctl daemon-reload": (0, ""),
                "systemctl enable --now aps-provisionador.service": (0, ""),
                "systemctl enable aps-model.service": (0, ""),
                "python3 @DIR@/gestion/provisionador/provisionador.py link": (0, ""),
            },
            holds=(*self.HELD, ("provisionador/provisionador.py", "")),
        )
        self.assertNotIn("Comenzó", out)
        self.assertNotIn(self.AUTOMATIC, out)  # its wizard did not reach «Listo»
        self.assertFalse(
            any(c.startswith(("curl", "docker run", "docker restart")) for c in calls),
            calls,
        )
        self.assertFalse(
            [c for c in calls if c.startswith("systemctl enable") and ".timer" in c]
        )
        self.assertEqual(calls.count("systemctl enable aps-model.service"), 1, out)
        unit = (self.server / "units/aps-model.service").read_text(encoding="utf-8")
        for line in (
            f"ExecStart=/usr/bin/python3 {self.server}/gestion/provisionador/provisionador.py fit-model",
            "Restart=on-failure",
            "RestartSec=60",
            "WantedBy=multi-user.target",
        ):
            self.assertIn(line, unit.splitlines())

    def test_a_server_whose_release_is_unknown_retakes_the_installation(self):
        _code, out, calls, _made = self.bootstrap(
            {self.INSPECT: (0, f"{self.IMAGE}:{self.CHANNEL}")},
            holds=(("../record/ports", "aio=8080\n"),),
        )
        self.assertIn(
            f"Retomando la instalación de APS Conecta Gestión {self.TAG} donde quedó...",
            out,
        )
        self.assertTrue(
            any(call.startswith("curl -fsSL --retry 3 -o ") for call in calls), calls
        )

    def test_an_install_an_older_release_began_goes_on_in_this_one(self):
        """The bundle and the mastercontainer move to this release before the Provisionador that carries it on starts,
        and nothing is unpacked before the bundle's checksum verified."""
        wizard = {"systemctl daemon-reload": (0, ""), self.LINK: (0, "")}
        start = "systemctl enable --now aps-provisionador.service"
        answers = self.installed(closed=False)
        answers |= {**wizard, start: (0, "")}
        _code, out, calls, _made = self.run_again(answers)
        self.assertIn(
            f"Retomando la instalación de APS Conecta Gestión {self.TAG} donde quedó...",
            out,
        )
        stop = "systemctl stop aps-provisionador.service"
        moved = [c for c in calls if c in (self.RUN, stop, start)]
        self.assertEqual(moved, [self.RUN, stop, start], out)
        self.assertEqual(self.bundled(), self.TAG)
        self.assertFalse(self.night().exists(), "no night while the wizard is open")
        self.assertNotIn(self.AUTOMATIC, out)

        self.installed(closed=False, release="v1.0.0")
        served = self.server / "release" / f"gestion-aio-{self.TAG}.tar.gz"
        served.write_bytes(b"another file")
        code, out, calls, _made = self.run_again(answers)
        self.assertEqual((code, self.bundled()), (1, "v1.0.0"), out)
        self.assertIn("no coincide con su suma de verificación", out)
        self.assertNotIn(self.RUN, calls)

    def start_answers(self, run):
        """What the mastercontainer's start through the `docker run` call `run` answers."""
        return {
            f"docker pull --quiet {self.DIGEST}": (0, ""),
            f"docker tag {self.DIGEST} {self.IMAGE}:{self.CHANNEL}": (0, ""),
            "docker rm -f nextcloud-aio-mastercontainer": (0, ""),
            run: (0, ""),
            "systemctl stop aps-provisionador.service": (0, ""),
        }

    RESTART = "docker restart nextcloud-aio-mastercontainer"

    def installed(
        self,
        held="",
        closed=True,
        release="v1.0.0",
        image=f"{IMAGE}:{CHANNEL}",
        **files,
    ):
        """A server whose mastercontainer runs `image`, of that release of ours, with the bundle of the first one; its
        wizard is closed at «Listo», or still open. Its suite `held`, if given, has: that task's name. `files` are in
        AIO's configuration volume. It returns the answers to the calls of an update that starts well."""
        self.bootstrap(
            {self.INSPECT: (0, "nextcloud/all-in-one:latest")},
            holds=(
                ("VERSION", "v1.0.0\n"),
                ("provisionador/provisionador.py", ""),
                ("../state/state.json", json.dumps({"closed": closed}, indent=1)),
            ),
            served=True,
        )  # refused: it only makes the server
        volume = self.server / "volume"
        write(volume, {"data/daily_backup_time": "04:00\n\n\n", **files})
        suite_back = self.server / "suite-back.sh"
        write_suite_back(suite_back, volume)
        if held:
            self.addCleanup(hold_suite(self, suite_back, held).communicate)
        return {
            self.INSPECT: (0, f"{image} {release}"),
            "docker volume inspect -f {{.Mountpoint}} nextcloud_aio_mastercontainer": (
                0,
                str(volume),
            ),
            self.BACKUPS: (0, ""),
            self.RESTART: (0, ""),
            **self.start_answers(self.RUN),
            "systemctl daemon-reload": (0, ""),
            "systemctl enable aps-model.service": (0, ""),
        }

    def night(self):
        """The file that has the mastercontainer's nightly job start a night as soon as it starts."""
        return self.server / "volume/data/daily_backup_running"

    def bundled(self):
        """The release of the bundle the server holds."""
        return (self.server / "gestion/VERSION").read_text(encoding="utf-8").strip()

    def offering(self, typed):
        """A server with an older release of ours, and this release's command, at a terminal where somebody types this.
        It returns the answers to the calls of an upgrade that ends well."""
        self.typed = typed
        return self.installed()

    def assert_opened(self, out, calls):
        """The uninstall's page was opened from the bundle just downloaded, which then went, and nothing changed."""
        opened = re.search(r"(?m)^opened from (\S+)/uninstall/open\.sh$", out)
        self.assertTrue(opened, out)
        self.assertFalse(Path(opened[1]).exists())
        self.assertNotEqual(Path(opened[1]), self.server / "gestion")
        self.assertEqual([c for c in calls if c != self.FREE], ["id -u", self.INSPECT])
        version = (self.server / "gestion/VERSION").read_text(encoding="utf-8")
        self.assertEqual(version, "v1.0.0\n")

    def test_the_menu_updates_on_enter_and_on_1(self):
        for typed in ("\n", "1\n", "x\n1\n"):
            with self.subTest(typed=typed):
                _code, out, calls, _made = self.run_again(self.offering(typed))
                self.assertIn("APS Conecta Gestión v1.0.0 está instalada", self.shown)
                for option in ("1  Actualizar", "2  Desinstalar", "3  Salir"):
                    self.assertIn(option, self.shown)
                self.assertEqual("Escribe 1, 2 o 3." in self.shown, "x" in typed)
                self.assertIn(self.STARTED, out)
                self.assertIn(self.RESTART, calls)
                self.assertNotIn("opened from", out)

    def test_the_menus_2_opens_the_uninstalls_page_and_updates_nothing(self):
        code, out, calls, made = self.run_again(self.offering("2\n"))
        self.assertEqual((code, made), (0, []), out)
        self.assert_opened(out, calls)

    def test_the_menus_3_and_a_closed_terminal_leave_with_nothing_changed(self):
        for typed in ("3\n", "\x04"):
            with self.subTest(typed=typed):
                code, out, calls, made = self.run_again(self.offering(typed))
                self.assertEqual((code, made), (0, []), out)
                self.assertEqual(
                    [c for c in calls if c != self.FREE], ["id -u", self.INSPECT]
                )
                self.assertIn("No se cambió nada.", out)
                self.assertNotIn("Descargando", out)

    def test_the_word_goes_straight_to_the_uninstalls_page(self):
        code, out, calls, made = self.run_again(self.offering(""), self.WORD)
        self.assertEqual((code, made), (0, []), out)
        self.assertNotIn("Elige una opción", self.shown)
        self.assert_opened(out, calls)

    WORD = ("install.sh", "desinstalar")

    def assert_refused(self, answers, said, command=WORD):
        code, out, calls, made = self.run_again(answers, command)
        self.assertEqual((code, made), (1, []), out)
        self.assertEqual([c for c in calls if c != self.FREE], ["id -u", self.INSPECT])
        self.assertIn(said, out)
        self.assertIn("No se modificó nada.", out)
        self.assertNotIn("Descargando", out)

    def test_a_page_that_is_open_gives_another_link_and_a_removal_goes_on(self):
        """Also with the suite gone already, and whatever is asked while it is being removed."""
        answers = self.offering("")
        opens = 'echo "opened from $0"\n'
        write(self.server / "page", {"uninstall/open.sh": opens})
        said = f"opened from {self.server}/page/uninstall/open.sh\n"
        code, out, calls, _made = self.run_again(answers, self.WORD)
        self.assertEqual((code, out), (0, said))
        self.assertNotIn(self.INSPECT, calls)
        write(self.server / "page", {"removing": ""})
        for word in ((), ("desinstalar",), ("liberar",)):
            code, out, calls, _made = self.run_again(answers, ("install.sh", *word))
            self.assertEqual((code, out), (0, said))
            self.assertNotIn(self.INSPECT, calls)

    def test_an_uninstall_that_was_cut_goes_on_and_no_update_is_offered(self):
        """From its own copy, with neither Docker nor internet: nothing else is asked or fetched."""
        answers = self.offering("")
        opens = {"uninstall/open.sh": 'echo "opened from $0"\n'}
        write(self.server / "half-way", opens)
        said = f"opened from {self.server}/half-way/uninstall/open.sh\n"
        for page in (None, self.server / "page"):  # and with its page open yet unused
            if page:
                page.mkdir()
            for word in ((), ("desinstalar",), ("liberar",)):
                command = ("install.sh", *word)
                code, out, calls, _made = self.run_again(answers, command)
                self.assertEqual((code, out), (0, said))
                self.assertEqual([c for c in calls if c != self.FREE], ["id -u"])
        self.assertEqual(self.shown, "")

    def test_an_uninstall_that_is_done_leaves_the_server_to_a_new_installation(self):
        answers = self.offering(None)
        opens = {"uninstall/open.sh": 'echo "opened from $0"\n', "last": ""}
        write(self.server / "half-way", opens)
        _code, out, _calls, _made = self.run_again(answers)
        self.assertIn("opened from", out)  # which ends it, with nothing to ask
        (self.server / "page").mkdir()  # «Listo», open
        _code, out, _calls, _made = self.run_again(answers)
        self.assertNotIn("opened from", out)

    def test_without_a_terminal_the_word_is_refused_and_the_plain_command_updates(self):
        answers = self.offering(None)
        self.assert_refused(answers, "se pide en un terminal del servidor")
        _code, out, _calls, _made = self.run_again(answers)
        self.assertIn(self.STARTED, out)

    def test_the_word_is_refused_where_there_is_no_suite_of_ours(self):
        answers = self.offering("")
        self.assert_refused(
            {**answers, self.INSPECT: (0, "nextcloud/all-in-one:latest")},
            "otra instalación de Nextcloud All-in-One (imagen nextcloud/all-in-one:latest)",
        )
        (self.server / "gestion/VERSION").unlink()
        (self.server / "state/state.json").unlink()
        self.assert_refused(
            {**answers, self.INSPECT: (1, "")}, "no hay nada que desinstalar"
        )

    BACKUPS = "docker ps -q --filter name=^nextcloud-aio-(borgbackup|watchtower)$"
    FREE = "nobody has the suite"  # a call made while the lock was free
    STARTED = "Comenzó la actualización de APS Conecta Gestión v1.0.0"

    def assert_not_updated(self, answers, said):
        before = self.night().exists()
        code, out, calls, _made = self.run_again(answers)
        self.assertEqual(code, 1, out)
        self.assertIn(said, out)
        self.assertIn("No se modificó nada.", out)
        self.assertIn("vuelve a ejecutar el instalador", out)
        changes = ("docker rm", "docker pull", "docker restart", "python3", "systemctl")
        self.assertFalse([c for c in calls if c.startswith(changes)], calls)
        self.assertEqual((self.bundled(), self.night().exists()), ("v1.0.0", before))

    def test_an_update_is_refused_while_another_has_the_suite_and_says_who(self):
        who = "el comando sudo aps-conecta"
        self.assert_not_updated(
            self.installed(held=who), f"Hay otra tarea en curso: {who}."
        )

    def test_an_update_is_refused_while_a_night_a_backup_or_a_restore_runs(self):
        """The night's lock file alone, too: it is there before the night has the suite."""
        self.assert_not_updated(
            self.installed(**{"data/daily_backup_running": ""}),
            "Hay otra tarea en curso: la copia de seguridad y la actualización nocturnas.",
        )
        self.assert_not_updated(
            self.installed() | {self.BACKUPS: (0, "0123456789ab")}, "en curso"
        )

    def test_an_update_is_refused_while_nextcloud_updates_itself(self):
        looks = "docker exec nextcloud-aio-nextcloud pgrep {}-f /data/update.log|occ (upgrade|app:update)"
        updating = {looks.format(""): (0, ""), looks.format("-O 3600 "): (1, "")}
        self.assert_not_updated(self.installed() | updating, "se está actualizando")

    def test_an_update_is_refused_while_updates_are_paused_or_without_a_daily_backup(
        self,
    ):
        """The night would then bring no update: it reads the same file."""
        paused = "04:00\nautomaticUpdatesAreNotEnabled\n\n"
        for times in (paused, ""):
            with self.subTest(times=times):
                answers = self.installed(**{"data/daily_backup_time": times})
                self.assert_not_updated(answers, "Administración de la suite")

    def test_an_update_is_refused_while_the_server_goes_back_even_after_a_cut(self):
        going = {"release-before/going-back": "step=restoring\nfrom=sha256:failed\n"}
        answers = self.installed(**going)
        for image in (
            answers[self.INSPECT],
            (1, ""),
        ):  # a cut may leave no mastercontainer
            with self.subTest(image=image):
                self.assert_not_updated(
                    answers | {self.INSPECT: image, self.VOLUME: (0, "[]")},
                    "sudo aps-conecta",
                )

    def test_a_server_from_before_the_entrance_is_refused_and_nothing_changes(self):
        """Its bundle pins no Entrance; without a bundle, it has no stored ports. A test build refuses it as a release
        does, whichever way the command is asked, and with its mastercontainer gone in a cut too."""
        lock = f"{self.DIGEST}\n"
        cut = {
            self.INSPECT: (1, ""),
            self.VOLUME: (0, "[]"),
            self.LOCAL: (0, "v1.0.0"),
        }
        for tag, typed, word, gone, bundle in (
            (self.TAG, None, (), {}, True),
            ("v0.0.0-ci.7", None, (), {}, True),
            (self.TAG, "1\n", (), {}, True),
            (self.TAG, None, ("liberar",), {}, True),
            (self.TAG, None, (), cut, True),
            (self.TAG, None, (), {}, False),
            (self.TAG, None, (), cut, False),
        ):
            with self.subTest(tag=tag, typed=typed, word=word, gone=gone, held=bundle):
                self.TAG, self.typed = tag, typed
                answers = self.installed(image=f"{self.IMAGE}:v1.0.0")
                write(self.server, {"gestion/images.lock": lock})
                if not bundle:
                    shutil.rmtree(self.server / "gestion")
                before = self.kept()
                code, out, calls, _made = self.run_again(
                    answers | gone, ("install.sh", *word)
                )
                self.assertEqual((code, self.kept()), (1, before), out)
                self.assertLessEqual(
                    set(calls), {"id -u", self.FREE, self.INSPECT, *gone}
                )
                self.assertIn(
                    "tiene APS Conecta Gestión v1.0.0, que esta versión no puede actualizar. "
                    "Para tener la versión vigente, instálala en otro servidor. No se modificó nada.",
                    out,
                )
                self.assertNotIn("Elige una opción", self.shown)

    def kept(self):
        """Each file of the server, with its text, but for what the test itself writes at a run."""
        return {
            str(p.relative_to(self.server)): p.read_bytes()
            for p in self.server.rglob("*")
            if p.is_file()
            and p.relative_to(self.server).parts[0] not in ("bin", "calls", "release")
        }

    def test_a_server_that_lost_its_bundle_goes_on_by_its_stored_ports(self):
        """Whole, or in part, as a cut leaves it while an update puts the new one in its place."""
        for lost in ("gestion", "gestion/images.lock"):
            with self.subTest(lost=lost):
                answers = self.installed()
                subprocess.run(["rm", "-r", self.server / lost], check=True)
                write(
                    self.server, {"record/ports": "page=8081\naio=8080\ncalls=3478\n"}
                )
                _code, out, calls, _made = self.run_again(answers)
                self.assertIn(self.STARTED, out)
                self.assertIn(self.RESTART, calls)
                self.assertEqual(self.bundled(), self.TAG)

    def test_a_newer_release_starts_aio_s_own_night_at_once(self):
        """The night's lock file is there while the installer still has the suite, so nobody gets in between, and the
        mastercontainer that starts again begins a whole night by it. The server's bundle, for the wizard's address and
        the boot's look at «IA», is this release's."""
        answers = self.installed() | {self.LINK: (0, self.ADDRESS)}
        code, out, calls, _made = self.run_again(answers)
        self.assertIn(self.STARTED, out)
        self.assertIn(
            "Si la versión de este instalador se publicó hace menos de un día, puede llegar recién en una actualización nocturna siguiente.",
            out,
        )
        self.assertEqual(self.night().read_text(encoding="utf-8"), "")
        had = calls[calls.index(self.BACKUPS) + 2 :]  # past that call, made without it
        self.assertNotIn(self.FREE, had[: had.index(self.RESTART) + 1])
        self.assertNotIn(self.RUN, calls)
        self.assertFalse([c for c in calls if c.endswith(" upgrade")], calls)
        self.assertEqual(self.bundled(), self.TAG)
        self.assertEqual(
            (self.server / "volume/data/suite-holder").read_text(), "el instalador\n"
        )
        self.assertEqual(code, 0, out)

    def test_a_test_build_counts_as_newer_than_any_release(self):
        self.TAG = "v0.0.0-ci.7"
        _code, out, calls, _made = self.run_again(self.installed())
        self.assertIn(self.STARTED, out)
        self.assertIn(self.RESTART, calls)
        self.TAG = "v0.0.0-ci.10"
        for release, starts in (("v0.0.0-ci.9", True), ("v0.0.0-ci.11", False)):
            answers = self.installed(release=release)
            _code, _out, calls, _made = self.run_again(answers)
            self.assertEqual(self.RESTART in calls, starts, release)

    def test_an_update_that_does_not_start_leaves_no_night_behind(self):
        gone = {
            self.INSPECT: (1, ""),
            self.VOLUME: (0, "[]"),
            self.LOCAL: (0, "v1.0.0"),
        }
        for lost, failing in (
            ({}, self.RESTART),
            (gone, f"docker pull --quiet {self.DIGEST}"),
        ):
            with self.subTest(failing=failing):
                answers = self.installed() | lost
                code, out, _calls, _made = self.run_again(answers | {failing: (1, "")})
                self.assertEqual((code, self.night().exists()), (1, False), out)
                self.assertIn("vuelve a ejecutar el instalador.", out)
                _code, out, _calls, _made = self.run_again(answers)
                self.assertIn(self.STARTED, out)

    def test_a_mastercontainer_a_cut_took_starts_again_and_the_update_goes_on(self):
        """A power cut while a night, or the installer, replaced it. The night that was half way keeps its own file."""
        gone = {self.INSPECT: (1, ""), self.VOLUME: (0, "[]")}
        paused = "04:00\nautomaticUpdatesAreNotEnabled\n\n"
        for release, files, left in (
            ("v1.0.0", {}, ""),
            (self.TAG, {"data/daily_backup_running": "backed-up\n"}, "backed-up\n"),
            (self.TAG, {"data/daily_backup_time": paused}, None),
        ):
            with self.subTest(release=release, files=files):
                answers = self.installed(**files) | gone | {self.LOCAL: (0, release)}
                _code, out, calls, _made = self.run_again(answers)
                self.assertIn(self.RUN, calls, out)
                self.assertEqual(self.bundled(), self.TAG)
                night = self.night()
                held = night.read_text(encoding="utf-8") if night.exists() else None
                self.assertEqual(held, left)
                self.assertEqual("Comenzó la actualización" in out, left is not None)

    def test_a_server_with_render_devices_mounts_their_folder_in_the_mastercontainer(
        self,
    ):
        """As a folder, which AIO reads to pass the card on: Docker would not start one whose device is gone."""
        run = self.RUN.replace(
            f" {self.IMAGE}:{self.CHANNEL}",
            f" --volume @DIR@/dri:@DIR@/dri:ro {self.IMAGE}:{self.CHANNEL}",
        )
        answers = {
            self.INSPECT: (1, ""),
            self.VOLUME: (0, "[]"),
            **self.start_answers(run),
        }
        _code, _out, calls, _made = self.bootstrap(
            answers,
            holds=self.HELD,
            dri=True,
        )
        runs = [call for call in calls if call.startswith("docker run ")]
        self.assertEqual(len(runs), 1, calls)
        self.assertTrue(
            runs[0].endswith(f"/dri:ro {self.IMAGE}:{self.CHANNEL}")
            and " --device " not in runs[0],
            runs,
        )

    # what an empty Docker answers to the look at what it holds before the install, and to the trial of the Entrance that
    # follows, on a server whose 443 and 80 are free
    HOLDS: ClassVar[dict] = {
        "docker container ls --all --format container {{.Names}}": (0, ""),
        "docker volume ls --format volume {{.Name}}": (0, ""),
        "docker network ls --filter type=custom --format network {{.Name}}": (0, ""),
        "docker image ls --format image {{.Repository}}:{{.Tag}}": (0, ""),
        "docker image ls --digests --format image {{.Repository}}@{{.Digest}}": (0, ""),
        f"docker pull --quiet {ENTRANCE}": (0, ""),
        "docker container rm --force aps-conecta-entrance-trial": (1, ""),
        "docker run --name aps-conecta-entrance-trial --network host --cap-add NET_ADMIN --cap-add NET_RAW "
        f"--volume @WORK@/bundle:/bundle:ro --entrypoint python3 {ENTRANCE} "
        "-u /bundle/bootstrap/entrance_trial.py": (0, ""),
        "docker container rm aps-conecta-entrance-trial": (0, ""),
    }
    PORTS = "python3 @DIR@/gestion/provisionador/ports.py"
    CHOOSING = (
        "systemctl stop aps-uninstall.service",
        "systemctl stop aps-provisionador.service",
    )

    def choosing(self):
        """A clean server, as the one command asks it, whose ports the installer is to choose."""
        self.bootstrap({self.INSPECT: (0, "another/image")}, served=True)  # refused
        shutil.rmtree(self.server / "gestion")
        room = (0, f"Avail\n{10**12}\n")
        return {
            self.INSPECT: (1, ""),
            self.VOLUME: (1, ""),
            "df --output=avail -B 1 /var/lib/docker": room,
            "df --output=avail -B 1 /var/lib": room,
            **dict.fromkeys(self.CHOOSING, (0, "")),
            **self.HOLDS,
            self.PORTS: (0, ""),
        }

    def run_on_chosen_ports(self):
        """The mastercontainer's start with calls=3481 and aio=8083 stored."""
        image = f" {self.IMAGE}:{self.CHANNEL}"
        run = self.RUN.replace(image, f" --env TALK_PORT=3481{image}")
        return run.replace("8080:8080", "8083:8080")

    def test_the_ports_are_chosen_with_nothing_of_the_suite_up_and_the_calls_get_theirs(
        self,
    ):
        run = self.run_on_chosen_ports()
        answers = self.choosing() | self.start_answers(run)
        stored = "page=8081\naio=8083\ncalls=3481\n"  # what ports.py stores
        write(self.server, {"ports": stored})
        _code, out, calls, _made = self.run_again(answers)
        asked = self.PORTS.replace("@DIR@", str(self.server))
        self.assertIn(run, calls, out)
        order = [*self.CHOOSING, asked, run]
        self.assertEqual(order, sorted(order, key=calls.index))

    def test_a_rerun_keeps_the_stored_ports_and_looks_at_none(self):
        """With the suite up its own programs have them; and with only the mastercontainer gone, the rest of it does."""
        run = self.run_on_chosen_ports()
        gone = {self.INSPECT: (1, ""), self.VOLUME: (0, "[]")}
        stored = "page=8082\naio=8083\ncalls=3481\n"
        for lost, starts in (({}, False), (gone, True)):
            with self.subTest(starts=starts):
                answers = self.installed(release=self.TAG) | self.start_answers(run)
                answers |= lost | ({self.LOCAL: (0, self.TAG)} if lost else {})
                write(self.server, {"ports": stored})
                _code, out, calls, _made = self.run_again(answers)
                asked = self.PORTS.replace("@DIR@", str(self.server))
                self.assertEqual((asked in calls, run in calls), (False, starts), out)
                self.assertEqual((self.server / "ports").read_text(), stored)

    def test_no_container_starts_without_its_ports(self):
        answers = self.choosing() | {self.PORTS: (1, "")}
        code, out, calls, _made = self.run_again(answers)
        self.assertEqual(code, 1, out)
        self.assertIn(self.PORTS.replace("@DIR@", str(self.server)), calls)
        self.assertFalse([c for c in calls if c.startswith("docker run --init")], calls)

    def test_an_install_the_bootstrap_cut_short_is_retaken(self):
        # the server holds this release's bundle, its volume and the wizard's state, but no mastercontainer
        answers = {
            self.INSPECT: (1, ""),
            self.VOLUME: (0, "[]"),
            **self.start_answers(self.RUN),
        }
        _code, out, calls, made = self.bootstrap(
            answers,
            holds=self.HELD,
        )
        for call in (
            f"docker pull --quiet {self.DIGEST}",
            f"docker tag {self.DIGEST} {self.IMAGE}:{self.CHANNEL}",
            "docker rm -f nextcloud-aio-mastercontainer",
            self.RUN,
            "systemctl stop aps-provisionador.service",
        ):
            self.assertIn(call, calls)
        self.assertIn("Retomando la instalación", out)
        self.assertEqual(made, [])

    def test_an_update_cut_right_after_its_bundle_is_in_place_starts_on_the_next_run(
        self,
    ):
        answers = self.installed()
        cut = self.server / "bin" / "mv"
        cut.write_text(
            f'#!/bin/sh\n{shutil.which("mv")} "$@"\nkill -9 $PPID\n', encoding="utf-8"
        )
        cut.chmod(0o755)
        code, out, calls, _made = self.run_again(answers)
        self.assertEqual(code, -signal.SIGKILL, out)
        self.assertEqual(
            (self.bundled(), self.RESTART in calls, self.night().exists()),
            (self.TAG, False, False),
        )
        cut.unlink()
        _code, out, calls, _made = self.run_again(answers)
        self.assertIn(self.STARTED, out)
        self.assertIn(self.RESTART, calls)

    def started(self, files=None, command=("install.sh",)):
        """The `docker run` calls of a mastercontainer start, through an install the bootstrap cut short or through
        `command`, on a server whose Provisionador stored the staff's files folder `files`, or none."""
        run = self.RUN.replace(
            f" {self.IMAGE}:{self.CHANNEL}", f"{{files}} {self.IMAGE}:{self.CHANNEL}"
        )
        run = run.replace(
            "{files}", f" --env NEXTCLOUD_DATADIR={files}" if files else ""
        )
        answers = {
            self.INSPECT: (1, ""),
            self.VOLUME: (0, "[]"),
            **self.start_answers(run),
        }
        _code, out, calls, _ = self.bootstrap(
            answers,
            holds=self.HELD,
            files=files,
            command=command,
        )
        return [call for call in calls if call.startswith("docker run ")], run, out

    def test_every_start_passes_the_staff_files_folder_the_provisionador_stored_to_aio(
        self,
    ):
        files = "/mnt/aps-conecta/5b0c/aps-conecta/archivos"
        for command in (
            ("install.sh",),
            ("gestion/bootstrap/mastercontainer.sh", "keep"),
        ):
            runs, run, out = self.started(files, command)
            self.assertEqual(runs, [run], out)
            self.assertIn(f" --env NEXTCLOUD_DATADIR={files} ", run)

    def test_every_start_leaves_deck_notes_and_tasks_out_of_aios_startup_apps(self):
        """AIO's default startup apps less Deck, Notes and Tasks, which the suite never chose (gestion-aio#296)."""
        runs, _run, out = self.started()
        self.assertIn(
            " --env NEXTCLOUD_STARTUP_APPS=twofactor_totp calendar contacts ",
            runs[0],
            out,
        )

    def test_a_test_build_follows_ci_and_a_named_channel_replaces_the_default(self):
        """The mastercontainer runs under the channel its release follows, or the one its caller names."""
        for version, args, channel in (
            ("v0.0.0-ci.7", (), "ci"),
            (self.TAG, (), "stable"),
            (self.TAG, ("upgrade-9",), "upgrade-9"),
        ):
            with self.subTest(version=version, args=args):
                image = f"{self.IMAGE}:{channel}"
                run = self.RUN.replace(f" {self.IMAGE}:{self.CHANNEL}", f" {image}")
                code, out, calls, _made = self.bootstrap(
                    {
                        f"docker pull --quiet {self.DIGEST}": (0, ""),
                        f"docker tag {self.DIGEST} {image}": (0, ""),
                        "docker rm -f nextcloud-aio-mastercontainer": (0, ""),
                        run: (0, ""),
                    },
                    holds=(
                        ("VERSION", f"{version}\n"),
                        ("images.lock", f"{self.DIGEST}\n"),
                    ),
                    command=("gestion/bootstrap/mastercontainer.sh", "keep", *args),
                )
                self.assertEqual(code, 0, out)
                self.assertEqual(
                    [call for call in calls if call.startswith("docker run ")],
                    [run],
                    out,
                )

    def test_with_no_stored_folder_aio_keeps_the_staff_files_in_its_own_volume(self):
        runs, _run, out = self.started()
        self.assertEqual(runs, [self.RUN], out)

    def checked(self, free_gb):
        """What a fresh install printed on a server whose system disk has that many GB free; nothing past the host's
        check answers, so a host the check passes fails loudly at the download."""
        avail = f"Avail\n{free_gb * 10**9}\n"
        answers = {
            self.INSPECT: (1, ""),
            self.VOLUME: (1, ""),
            **{
                f"df --output=avail -B 1 {folder}": (0, avail)
                for folder in ("/var/lib/docker", "/var/lib")
            },
        }
        return self.bootstrap(answers)[1]

    def test_the_one_command_checks_the_system_disk_for_the_program_alone(self):
        script = (REPO / "aps/bootstrap/install.sh").read_text()
        floors = {
            name: int(re.search(rf"^{name}=(\d+)$", script, re.MULTILINE)[1])
            for name in ("MIN_PROGRAM_GB", "MIN_FILES_GB", "MIN_BACKUP_GB")
        }
        floor, everything = (
            floors["MIN_PROGRAM_GB"],
            sum(floors.values()),
        )  # the program's; the files' and backup's too
        self.assertLess(floor, everything)
        for free in (floor, everything - 1):
            self.assertNotIn("GB libres", self.checked(free), free)
        self.assertIn(f"tiene {floor - 1} GB libres en ", self.checked(floor - 1))
        self.assertIn(f"se requieren al menos {floor} GB", self.checked(floor - 1))

    DOCKER = "docker-ce docker-ce-cli containerd.io"  # what Docker is to apt-get
    CUT = """
      kill -9 $PPID
    """

    def server_lacking(self, *missing, apt=None, holds=()):
        """A server without the commands `missing`, where no release was installed, that holds the files `holds`. Its
        apt-get adds each package it is asked for, except where `apt` gives other shell lines for its name."""
        self.missing = ()
        self.bootstrap({self.INSPECT: (0, "another/image")}, served=True)  # refused
        shutil.rmtree(self.server / "gestion")
        keys = {f"keys/linux/{system}/gpg": "" for system in ("ubuntu", "debian")}
        write(self.server, {**keys, "apt/sources.list.d/other.list": "", **dict(holds)})
        self.missing = missing
        for name in missing:
            (self.server / "bin" / name).unlink()
        (self.server / "host").mkdir()
        for folder in os.get_exec_path():
            for tool in Path(folder).glob("*"):
                link = self.server / "host" / tool.name
                if tool.name not in missing and not link.is_symlink():
                    link.symlink_to(tool)
        self.apt_get(apt or {})

    def adds(self, name):
        return f'cp "{self.server}/bin/id" "{self.server}/bin/{name}"\n'

    def apt_get(self, instead):
        """The server's apt-get, with `instead` as `server_lacking`'s `apt`, where `ADD` is what adds the package. Its
        simulation says what `brings` has for the package it is asked for."""
        cases = ""
        for package, lines in self.brings.items():
            cases += f'  *" -s "*" {package}") echo "{lines}" ;;\n'
        cases += '  *" -s "*) ;;\n'
        for package in (self.DOCKER, "python3", "openssl", "qrencode"):
            added = self.adds("docker" if package == self.DOCKER else package)
            lines = instead.get(package, "ADD").replace("ADD", added)
            cases += f'  *" {package}") {lines} ;;\n'
        apt = self.server / "bin" / "apt-get"
        apt.write_text(
            f'#!/bin/sh\ncase "$*" in\n  *" update") ;;\n{cases}  *) exit 99 ;;\nesac\n',
            encoding="utf-8",
        )
        apt.chmod(0o755)

    def install(self, answers=None):
        """The one command on that server, whose mastercontainer is still to start unless `answers` says otherwise: its
        exit code, its output and the record it leaves, or None."""
        room = (0, f"Avail\n{10**12}\n")
        code, out, _calls, _made = self.run_again(
            {
                self.INSPECT: (1, ""),
                self.VOLUME: (1, ""),
                "df --output=avail -B 1 /var/lib/docker": room,
                "df --output=avail -B 1 /var/lib": room,
                self.PORTS: (0, ""),
                **self.HOLDS,
                **self.start_answers(self.RUN),
                "systemctl daemon-reload": (0, ""),
                "systemctl enable --now aps-provisionador.service": (0, ""),
                "systemctl enable aps-model.service": (0, ""),
                self.LINK: (0, ""),
                **(answers or {}),
            }
        )
        record = self.server / "record" / "installed"
        return code, out, record.read_text("utf-8") if record.exists() else None

    def test_the_record_names_what_the_installer_added_and_nothing_that_was_there(self):
        for missing, record in (
            (("docker", "qrencode"), "docker=added\nqrencode=added\n"),
            (("python3", "openssl"), "docker=present\npython3=added\nopenssl=added\n"),
        ):
            with self.subTest(missing=missing):
                self.server_lacking(*missing)
                _code, out, held = self.install()
                self.assertEqual(held, record, out)
                mode = (self.server / "record" / "installed").stat().st_mode
                self.assertEqual(mode & 0o777, 0o600)

    def test_a_cut_install_run_again_keeps_what_the_first_run_recorded(self):
        """The cut comes while apt-get runs, before or after it put the package on the server."""
        ours = {self.INSPECT: (0, f"{self.IMAGE}:{self.CHANNEL}")}
        everything = "docker=added\nopenssl=added\nqrencode=added\n"
        for package, done, first, rerun in (
            (self.DOCKER, "", "docker=added\n", {}),
            (self.DOCKER, "ADD", "docker=added\n", {}),
            ("openssl", "ADD", "docker=added\nopenssl=added\n", ours),
        ):
            with self.subTest(package=package, done=done):
                cut = {package: f"{done} {self.CUT}"}
                self.server_lacking("docker", "openssl", "qrencode", apt=cut)
                code, out, held = self.install()
                self.assertEqual((code, held), (-signal.SIGKILL, first), out)
                self.apt_get({})
                for answers in (rerun, ours):
                    _code, out, held = self.install(answers)
                    self.assertEqual(held, everything, out)

    # Docker's simulation on a server that had containerd.io, a version behind
    SIMULATED = """Inst containerd.io [2.1.5-1] (2.4.3-1 Docker CE:resolute [amd64])
Inst docker-ce-cli (5:29.10.2-1 Docker CE:resolute [amd64])
Inst libnftables1 (1.1.6-1 Ubuntu:26.04/resolute [amd64])
Inst docker-ce (5:29.10.2-1 Docker CE:resolute [amd64])
Conf containerd.io (2.4.3-1 Docker CE:resolute [amd64])
Conf docker-ce (5:29.10.2-1 Docker CE:resolute [amd64])"""

    def test_the_record_names_each_package_that_comes_and_none_that_was_there(self):
        self.brings = {
            self.DOCKER: self.SIMULATED,
            "qrencode": "Inst libqrencode4 (4.1.1-2 Ubuntu:26.04 [amd64])\nInst qrencode (4.1.1-2 Ubuntu:26.04 [amd64])",
        }
        self.server_lacking("docker", "qrencode")
        _code, out, held = self.install()
        brought = ("docker", "docker-ce-cli", "libnftables1", "docker-ce")
        brought += ("libqrencode4", "qrencode")
        self.assertEqual(held, "".join(f"{name}=added\n" for name in brought), out)

    def test_a_failed_install_takes_back_each_package_that_did_not_come(self):
        self.brings = {self.DOCKER: self.SIMULATED}
        self.server_lacking("docker", apt={self.DOCKER: "exit 1"})
        dpkg = self.server / "bin/dpkg-query"
        dpkg.write_text(
            '#!/bin/sh\ncase "$*" in\n  *" libnftables1") printf half-installed ;;\n'
            '  *" docker-ce-cli") printf config-files ;;\n  *) exit 1 ;;\nesac\n'
        )
        dpkg.chmod(0o755)
        code, out, held = self.install()
        self.assertEqual((code, held), (1, "libnftables1=added\n"), out)

    def test_an_uninstalls_page_ends_before_its_tools_are_looked_for(self):
        """It takes those that the one command brought with it (aps/uninstall/open.sh)."""
        self.server_lacking("docker", "qrencode")
        tool = self.server / "bin/qrencode"
        shutil.copy(self.server / "bin/id", tool)
        leaves = {"systemctl stop aps-uninstall.service": (f"$(rm '{tool}')", "")}
        _code, out, held = self.install(leaves)
        self.assertEqual(held, "docker=added\nqrencode=added\n", out)

    def test_an_uninstalls_page_ends_before_docker_is_looked_for(self):
        """A package that the page and Docker share goes with the page, so Docker brings it once more."""
        self.server_lacking("docker")
        netbase = self.server / "netbase"
        netbase.touch()
        self.brings = {
            self.DOCKER: f"$([ -e '{netbase}' ] || echo 'Inst netbase (6.5 x [all])')\n"
            "Inst docker-ce (5 x [amd64])"
        }
        self.apt_get({})
        leaves = {"systemctl stop aps-uninstall.service": (f"$(rm '{netbase}')", "")}
        _code, out, held = self.install(leaves)
        self.assertEqual(held, "docker=added\nnetbase=added\ndocker-ce=added\n", out)

    def test_docker_that_the_operator_adds_after_a_failed_install_is_recorded_as_theirs(
        self,
    ):
        self.server_lacking("docker", apt={self.DOCKER: "exit 1"})
        code, out, held = self.install()
        self.assertEqual((code, held), (1, None), out)
        self.assertIn(f"no se pudo instalar {self.DOCKER} con apt-get", out)
        shutil.copy(self.server / "bin/id", self.server / "bin/docker")
        _code, out, held = self.install()
        self.assertEqual(held, "docker=present\n", out)

    def test_a_volume_another_installation_left_is_refused_on_a_fresh_install(self):
        code, out, calls, made = self.bootstrap(
            {self.INSPECT: (1, ""), self.VOLUME: (0, "[]")}
        )
        self.assertEqual(
            (code, calls, made), (1, ["id -u", self.INSPECT, self.VOLUME], []), out
        )
        self.assertIn("No se modificó nada.", out)
        self.assertIn(
            "  - Docker conserva el volumen nextcloud_aio_mastercontainer de una instalación anterior de"
            " Nextcloud All-in-One, que el instalador no toca; elimínalo, o usa otro servidor, antes de"
            " volver a ejecutar el instalador\n",
            out,
        )


class UninstallsByName(unittest.TestCase):
    """The uninstall runs as root on servers with other programs: its code names each thing it removes."""

    def test_no_code_of_the_uninstall_prunes_docker_or_removes_by_a_pattern(self):
        folder = REPO / "aps/uninstall"
        files = [
            file
            for file in folder.rglob("*")
            if file.suffix in (".py", ".sh", ".js")
            and not file.name.startswith("test_")
            and "mockup" not in file.parts
        ]
        self.assertGreater(len(files), 10)
        for file in files:
            code = file.read_text(encoding="utf-8")
            for wide in ("prune", "glob(", "rm -rf /", "shell=True"):
                self.assertFalse(wide in code, f"{file}: {wide}")
        # one place removes a folder with all it holds, after its checks (machine.remove_folder)
        removing = [f.name for f in files if "rmtree(" in f.read_text("utf-8")]
        self.assertEqual(removing, ["machine.py"])


class FakeRegistry:
    """A registry that serves each image's digest for the tag asked and answers 404 for any other, over HTTP like ghcr.io."""

    def __init__(self, digests):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # the anonymous token
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"token": "t"}')

            def do_HEAD(self):
                image, _, tag = self.path.removeprefix("/v2/").rpartition("/manifests/")
                found = digests.get((image, tag))
                self.send_response(200 if found else 404)
                if found:
                    self.send_header("Docker-Content-Digest", found)
                self.end_headers()

            def log_message(self, *args):
                pass

        self.server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class UpstreamMerge(unittest.TestCase):
    """The nightly merge of upstream AIO's patch tags (aps/release/upstream/merge.py)."""

    DOCKERFILE = "FROM php\nENV NEXTCLOUD_VERSION={}\n"
    OFFICIAL: ClassVar[dict] = {
        "nextcloud-aio-apache": "nextcloud-releases/aio-apache",
        "nextcloud-aio-redis": "nextcloud-releases/aio-redis",
    }
    OURS: ClassVar[str] = "ghcr.io/aps-conecta/gestion-nextcloud"

    def containers(self, tags, ours="%AIO_CHANNEL%", name="Apache"):
        """php/containers.json as AIO lays it out: each service's image_tag before its image."""
        services = [
            {
                "container_name": container,
                "image_tag": tags[container],
                "display_name": name,
                "image": f"ghcr.io/{image}",
            }
            for container, image in self.OFFICIAL.items()
        ] + [
            {
                "container_name": "nextcloud-aio-nextcloud",
                "image_tag": ours,
                "display_name": "Nextcloud",
                "image": self.OURS,
            }
        ]
        return json.dumps({"aio_services_v1": services}, indent=2) + "\n"

    def channel(self):
        return dict.fromkeys(self.OFFICIAL, "%AIO_CHANNEL%")

    def setUp(self):
        self.upstream = Repo(
            {
                "Containers/nextcloud/Dockerfile": self.DOCKERFILE.format("34.0.5"),
                "php/containers.json": self.containers(self.channel()),
            }
        )
        self.addCleanup(self.upstream.close)
        git(self.upstream.path, "tag", "-d", "v0.0.1")
        git(self.upstream.path, "tag", "v14.4.3")
        self.fork = tempfile.TemporaryDirectory()
        self.addCleanup(self.fork.cleanup)
        git(self.fork.name, "clone", "-q", str(self.upstream.path), ".")
        git(self.fork.name, "config", "user.email", "t@example.org")
        git(self.fork.name, "config", "user.name", "t")
        self.pinned = {
            container: f"sha256:{i:064x}" for i, container in enumerate(self.OFFICIAL)
        }
        self.write_fork(
            {
                "aps/keep-list.txt": f"# base: {self.upstream.base} upstream fixture v14.4.3\n"
                "aps/ APS layer\n",
                "php/containers.json": self.containers(self.pinned, ours="v1.0.0"),
            }
        )
        self.served = {
            (image, "latest"): f"sha256:{n:064x}"
            for n, image in enumerate(self.OFFICIAL.values(), 10)
        }
        self.registry = FakeRegistry(self.served)
        self.addCleanup(self.registry.close)

    def write_fork(self, files):
        write(Path(self.fork.name), files)
        git(self.fork.name, "add", "-A")
        git(self.fork.name, "commit", "-q", "-m", "fork")

    def release(self, tag, files):
        self.upstream.write(files)
        sha = self.upstream.commit()
        git(self.upstream.path, "tag", tag)
        return sha

    def merge(self):
        r = subprocess.run(
            [
                sys.executable,
                "-I",
                str(REPO / "aps/release/upstream/merge.py"),
                "--repo",
                self.fork.name,
                "--upstream",
                str(self.upstream.path),
                "--registry",
                self.registry.url,
            ],
            capture_output=True,
            check=False,
            text=True,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.log = r.stderr
        return r.stdout

    def fork_tags(self):
        listed = json.loads((Path(self.fork.name) / "php/containers.json").read_text())
        return {s["container_name"]: s["image_tag"] for s in listed["aio_services_v1"]}

    def test_a_newer_patch_tag_moves_the_official_digests_and_the_base(self):
        dockerfile = "# thin\nFROM {}\n\nFROM caddy:2@sha256:" + "c" * 64 + " AS b\n"
        old = "ghcr.io/nextcloud-releases/aio-redis:2026@sha256:" + "a" * 64
        self.write_fork(
            {
                "php/other.php": "ours\n",
                "aps/images/redis/Dockerfile": dockerfile.format(old),
            }
        )
        self.release("v14.4.4", {"README.md": "4\n"})
        sha = self.release("v14.10.0", {"README.md": "10\n"})
        self.assertEqual(self.merge(), "tag=v14.10.0\n")
        fork = Path(self.fork.name)
        self.assertEqual(
            self.fork_tags(),
            {
                **{
                    container: self.served[(image, "latest")]
                    for container, image in self.OFFICIAL.items()
                },
                "nextcloud-aio-nextcloud": "v1.0.0",
            },
        )
        self.assertEqual((fork / "php/other.php").read_text(), "ours\n")
        served = self.served[("nextcloud-releases/aio-redis", "latest")]
        self.assertEqual(
            (fork / "aps/images/redis/Dockerfile").read_text(),
            dockerfile.format(f"ghcr.io/nextcloud-releases/aio-redis@{served}"),
        )
        self.assertIn(
            f"# base: {sha} upstream fixture v14.10.0\n",
            (fork / "aps/keep-list.txt").read_text(),
        )

    def test_a_conflicting_tag_is_named_and_leaves_the_branch_as_it_was(self):
        self.write_fork(
            {"php/containers.json": self.containers(self.pinned, name="Ours")}
        )
        self.release(
            "v14.4.4",
            {"php/containers.json": self.containers(self.channel(), name="Theirs")},
        )
        head = git(self.fork.name, "rev-parse", "HEAD")
        self.assertEqual(
            self.merge(), "conflicting_tag=v14.4.4\nconflicts=php/containers.json\n"
        )
        self.assertEqual(git(self.fork.name, "rev-parse", "HEAD"), head)
        self.assertEqual(git(self.fork.name, "status", "--porcelain"), "")

    def test_a_merge_git_refuses_to_start_is_named_and_leaves_the_branch_as_it_was(
        self,
    ):
        self.release("v14.4.4", {"README.md": "4\n"})
        (Path(self.fork.name) / "README.md").write_text("untracked\n")
        head = git(self.fork.name, "rev-parse", "HEAD")
        self.assertEqual(
            self.merge(),
            "conflicting_tag=v14.4.4\nconflicts=(not a file conflict)\n",
        )
        self.assertEqual(git(self.fork.name, "rev-parse", "HEAD"), head)

    def test_a_new_aio_major_is_ignored(self):
        self.release("v14.4.4", {"README.md": "4\n"})
        self.release("v15.0.0", {"README.md": "15\n"})
        head = git(self.fork.name, "rev-parse", "HEAD")
        self.assertEqual(self.merge(), "")
        self.assertIn("v15.0.0", self.log)
        self.assertEqual(git(self.fork.name, "rev-parse", "HEAD"), head)
        self.assertEqual(
            self.fork_tags(), {**self.pinned, "nextcloud-aio-nextcloud": "v1.0.0"}
        )

    def test_a_new_nextcloud_major_is_ignored(self):
        self.release(
            "v14.4.4",
            {"Containers/nextcloud/Dockerfile": self.DOCKERFILE.format("35.0.0")},
        )
        head = git(self.fork.name, "rev-parse", "HEAD")
        self.assertEqual(self.merge(), "")
        self.assertEqual(git(self.fork.name, "rev-parse", "HEAD"), head)


class IssueForms(unittest.TestCase):
    """The Site opens each form by its file name, and a repo's own forms hide the org's (APS-Conecta/sitio#1)."""

    def test_each_form_has_its_file_name_and_issue_type(self):
        types = {
            p.name: re.findall(r"^type: (\w+)$", p.read_text(), re.MULTILINE)
            for p in (REPO / ".github/ISSUE_TEMPLATE").glob("*.yml")
        }
        self.assertEqual(
            types,
            {
                "reportar-problema.yml": ["Bug"],
                "proponer-mejora.yml": ["Task"],
                "solicitar-recurso.yml": ["Task"],
                "bug.yml": ["Bug"],
                "task.yml": ["Task"],
            },
        )

    def test_the_voice_check_reads_the_forms(self):
        workflow = (REPO / ".github/workflows/aps-voice-check.yml").read_text()
        paths = workflow.split("paths: >-\n", 1)[1].split()
        self.assertIn(".github/ISSUE_TEMPLATE", paths)


if __name__ == "__main__":
    unittest.main()
