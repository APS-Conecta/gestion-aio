# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What an uninstall kept, as the next installation's wizard finds it on this server: the port that «Restaurar una copia»
asks, over the folders that the uninstall itself leaves."""

import json
import shutil
import sys
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "provisionador")]
import copies
import machine
import notes
import suite
from test_removal import FOLDER, KEY, Removal
from test_uninstall import Noon

FINDMNT = """#!/bin/sh
echo "findmnt $*" >> "@HERE@/calls"
cat "@HERE@/findmnt.json"
"""


class TheNextInstallation(Removal):
    def setUp(self):
        super().setUp()
        command = self.dir / "bin/findmnt"
        command.write_text(FINDMNT.replace("@HERE@", str(self.dir)))
        command.chmod(0o755)
        self.enterContext(mock.patch.object(suite, "SRV", self.dir / "srv"))
        self.enterContext(mock.patch.object(notes, "datetime", Noon))
        self.mounted_now(
            self.dir, self.disk
        )  # not "/", whose folders are the real ones

    def mounted_now(self, *points):
        listed = [{"target": str(point)} for point in points]
        self.write("findmnt.json", json.dumps({"filesystems": listed}))

    def found(self):
        return suite.Suite.kept_copies()

    def test_the_wizard_finds_what_the_uninstall_kept_with_its_centre_date_and_key(
        self,
    ):
        self.remove()
        folder = self.dir / "srv" / FOLDER
        [kept] = self.found()
        self.assertEqual(kept["folder"], f"{folder}/copias")
        self.assertRegex(kept["of"], r"^CESFAM Los Aromos, 27 de diciembre de 2026, ")
        self.assertEqual(suite.Suite.kept_key(kept["folder"]), KEY)
        (folder / notes.KEY).write_bytes(b"\xff")
        self.assertEqual(suite.Suite.kept_key(kept["folder"]), "", "no text")
        (folder / notes.KEY).unlink()
        self.assertEqual(suite.Suite.kept_key(kept["folder"]), "")
        (folder / notes.NOTE).write_text("Una línea sola")
        self.assertEqual(self.found()[0]["of"], folder.name)
        (folder / notes.NOTE).unlink()
        self.assertEqual(self.found()[0]["of"], folder.name, "its folder has both")

    def test_only_disks_that_are_mounted_are_looked_at_and_the_last_uninstall_is_first(
        self,
    ):
        self.remove()
        first = self.dir / "srv" / FOLDER
        later = self.disk / machine.KEPT / "conservado-2027-02-01-cesfam-los-aromos"
        shutil.copytree(first, later)
        shutil.copytree(first / "copias", later / "copias-2")
        self.assertEqual(
            [Path(kept["folder"]) for kept in self.found()],
            [later / "copias-2", later / "copias", first / "copias"],
        )
        self.mounted_now(self.dir)
        self.assertEqual(len(self.found()), 1)

    def test_a_disk_that_cannot_be_read_does_not_hide_the_others(self):
        self.remove()
        first = self.dir / "srv" / FOLDER
        later = self.disk / machine.KEPT / "conservado-2027-02-01-cesfam-los-aromos"
        shutil.copytree(first, later)
        # a name too long for the system: looking there is an OSError
        self.mounted_now(self.dir / ("x" * 300), self.disk)
        self.assertEqual(
            [Path(kept["folder"]) for kept in self.found()],
            [later / "copias", first / "copias"],
        )

    def test_a_folder_without_copies_is_not_offered_and_looking_changes_nothing(self):
        self.remove()
        before = self.everything()
        self.assertEqual(len(self.found()), 1, "the staff's files alone are no copies")
        self.assertEqual(self.everything(), before)
        shutil.rmtree(self.dir / "srv" / FOLDER / "copias" / copies.BORG)
        self.assertEqual(self.found(), [])
