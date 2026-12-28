# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What an uninstall kept, as the next installation's wizard finds it on this server: the port that «Restaurar una copia»
asks, over the folders that the uninstall itself leaves."""

import contextlib
import json
import shutil
import sys
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "provisionador")]
import copies
import keep
import machine
import names
import notes
import suite
from steps.backups import BACKUP_FOLDER
from test_removal import DOCKER, FOLDER, KEY, Removal
from test_uninstall import Noon

FINDMNT = """#!/bin/sh
echo "findmnt $*" >> "@HERE@/calls"
cat "@HERE@/findmnt.json"
"""
# Each list of names.py that holds paths of the server, by its name there: one added later too.
LISTS = {
    name: held
    for name, held in vars(names).items()
    if isinstance(held, tuple) and all(isinstance(path, Path) for path in held)
}


class Found(Removal):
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


class TheNextInstallation(Found):
    def test_the_wizard_finds_what_the_uninstall_kept_with_its_centre_date_and_key(
        self,
    ):
        self.remove()
        folder = self.dir / "srv" / FOLDER
        [kept] = self.found()
        self.assertEqual(kept["folder"], f"{folder}/copias")
        self.assertRegex(kept["of"], r"^CESFAM Los Aromos, \d+ de [a-z]+ de \d{4}, ")
        self.assertEqual(suite.Suite.kept_key(kept["folder"]), KEY)
        (folder / notes.KEY).write_bytes(b"\xff")
        self.assertEqual(suite.Suite.kept_key(kept["folder"]), "", "no text")
        (folder / notes.KEY).unlink()
        self.assertEqual(suite.Suite.kept_key(kept["folder"]), "")
        (folder / notes.NOTE).write_text("Una línea sola")
        self.assertEqual(self.found()[0]["of"], folder.name)
        (folder / notes.NOTE).unlink()
        self.assertEqual(self.found()[0]["of"], folder.name, "its folder has both")

    def test_the_note_beside_the_copies_says_who_reads_them_and_asks_for_the_disk_to_be_mounted(
        self,
    ):
        self.remove()
        note = (self.dir / "srv" / FOLDER / notes.NOTE).read_text()
        for said in (
            "Ninguna instalación de la suite cambia esta carpeta: solo la lee, si restauras una copia. Guárdala",
            "elige «Restaurar una copia»: el asistente muestra las copias que conservaste y toma su clave de la misma",
            "Si llevas el disco a otro servidor, móntalo ahí antes: el asistente solo busca copias en discos montados.",
        ):
            self.assertIn(said, note)
        files = (self.disk / FOLDER / notes.NOTE).read_text()
        self.assertNotIn("Si llevas el disco", files, "it has no copies")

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


class DisksOfTheirOwn(Found):
    """The same server with the suite's folders where they really are, under `root`, for any of them, or one above it, to
    be a filesystem of its own."""

    VOLUME = "/var/lib/docker/volumes/{}/_data"
    FILES, BACKUPS = "nextcloud_aio_nextcloud_data", "nextcloud_aio_backupdir"

    def setUp(self):
        super().setUp()
        self.root = self.dir / "root-of-all"
        for now, there in (
            ("docker", "/var/lib/docker"),
            ("lib/aps-conecta", "/var/lib/aps-conecta"),
            ("opt/aps-conecta", "/opt/aps-conecta"),
            ("srv", "/srv"),
        ):
            self.here(there).parent.mkdir(parents=True, exist_ok=True)
            (self.dir / now).rename(self.here(there))
        docker = DOCKER.replace("{here}/docker/", f"{self.root}/var/lib/docker/")
        self.write("bin/docker", docker.replace("@HERE@", str(self.dir)))
        srv, mounts = self.here("/srv"), str(self.here("/mnt/aps-conecta"))
        lists = {name: tuple(map(self.here, held)) for name, held in LISTS.items()}
        for module, held in (
            (names, {**lists, "STATE": self.here("/var/lib/aps-conecta")}),
            (machine, {"SRV": srv}),
            (keep, {"BACKUP_FOLDER": str(self.here(BACKUP_FOLDER))}),
            (suite, {"SRV": srv, "MOUNTS": mounts}),
        ):
            self.enterContext(mock.patch.multiple(module, **held))

    def here(self, path):
        return self.root / str(path).lstrip("/")

    def filesystem(self, folder):
        """That folder of the server is a disk of its own."""
        self.mount("/", folder)
        self.mounted_now(self.root, folder)

    def assert_kept(self, disk, files, backups, place):
        """With `disk` a filesystem of its own, an uninstall that keeps everything leaves it in `place`, for the person
        and for the next installation."""
        for volume in (self.FILES, self.BACKUPS):
            self.here(self.VOLUME.format(volume)).mkdir(parents=True)
            self.held["volumes"][volume] = None
        files, folder = self.here(files), self.here(backups)
        files.mkdir(parents=True, exist_ok=True)
        (files / ".ncdata").touch()
        (files / "turnos.odt").write_text("turnos")
        self.repository(folder, "[repository]")
        self.held["files"] = str(files)
        self.save()
        volume = backups == self.VOLUME.format(self.BACKUPS)
        self.configure(
            borg_backup_host_location=self.BACKUPS if volume else str(folder)
        )
        self.filesystem(self.here(disk))
        self.remove()
        kept = self.here(place) / Path(FOLDER).name
        there = [str(path) for path in self.root.rglob("turnos.odt")]
        self.assertEqual(there, [f"{kept}/archivos/turnos.odt"])
        for name, held in (
            ("archivos/turnos.odt", "turnos"),
            ("base-de-datos.sql", f"{self.held['dump']}\n"),
            ("copias/borg/config", "[repository]"),
            (notes.KEY, f"{KEY}\n"),
        ):
            self.assertEqual((kept / name).read_text(), held, name)
        report = self.report()
        self.assertTrue(report["clean"], report["file"])
        self.assertIn(f"Carpeta {kept}, en ", report["file"])
        self.assertFalse([gone for gone in names.FOLDERS if gone.exists()])
        [offered] = self.found()
        self.assertEqual(offered["folder"], f"{kept}/copias")
        self.assertRegex(offered["of"], "^CESFAM Los Aromos, ")
        self.assertEqual(suite.Suite.kept_key(offered["folder"]), KEY)

    def test_what_is_kept_on_a_disk_at_var_lib(self):
        self.assert_kept(
            "/var/lib",
            self.VOLUME.format(self.FILES),
            self.VOLUME.format(self.BACKUPS),
            "/var/lib/aps-conecta-conservado",
        )

    def test_what_is_kept_on_a_disk_at_opt(self):
        self.assert_kept(
            "/opt",
            "/opt/aps-conecta/archivos",
            "/opt/aps-conecta/copias",
            "/opt/aps-conecta-conservado",
        )

    def test_what_is_kept_on_a_disk_at_var(self):
        self.assert_kept(
            "/var", self.VOLUME.format(self.FILES), BACKUP_FOLDER, "/var/aps-conecta"
        )

    def test_a_folder_of_the_suites_that_a_link_puts_on_a_disk(self):
        self.here("/opt").rename(self.here("/data"))
        self.here("/opt").symlink_to(self.here("/data"))
        self.assert_kept(
            "/data",
            "/data/aps-conecta/archivos",
            "/data/aps-conecta/copias",
            "/data/aps-conecta-conservado",
        )

    def test_a_system_disk_without_srv_gets_one(self):
        shutil.rmtree(self.here("/srv"))
        self.mount("/")
        source = self.here("/var/lib/docker/volumes")
        self.assertEqual(machine.place_for(source), self.here("/srv/aps-conecta"))

    def test_no_folder_that_goes_takes_what_is_kept_with_it_whatever_the_disks_are(
        self,
    ):
        """Each folder that a step removes, each one above it and one inside it, as a filesystem of its own."""
        folders = [
            folder
            for name in LISTS
            if name not in ("SECRETS", "FILES")
            for folder in getattr(names, name)
        ]
        for folder in folders:
            above = folder.parents[: folder.parents.index(self.root)]
            for disk in (folder / "inside", folder, *above):
                with self.subTest(folder=folder, disk=disk):
                    source = disk / "something/to-keep"
                    for path in (*folders, source):
                        path.mkdir(parents=True, exist_ok=True)
                    self.filesystem(disk)
                    place = machine.place_for(source)
                    self.assertNotIn(place, folders)
                    made = next(machine.free_names(place, "conservado"))
                    machine.new_folder(made)
                    kept = made / "to-keep"
                    source.rename(kept)
                    for path in folders:
                        remove = machine.remove_folder
                        if path in names.EMPTIED:
                            remove = machine.remove_empty
                        with contextlib.suppress(machine.Stays):
                            remove(str(path))
                    self.assertTrue(kept.is_dir(), f"{kept} is gone")
