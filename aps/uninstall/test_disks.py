# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The disks the suite mounted, through the page's HTTP API (seam 4) and over the fake server of test_removal.py: one with
the staff's files, one that an earlier `sudo aps-conecta disco` left with old copies, and one that is the server's own."""

import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "provisionador")]
import keep
import machine
import suite
from test_delete import BACKUPS, BOTH, Asked
from test_removal import FOLDER, tree

FILES_DISK, OLD_DISK = "el disco ST4000VN006 (sdb)", "el disco WD Elements (sdc)"
# What unmounts a disk: its files go to `unplugged`, and its mount point is the empty folder that was there.
UMOUNT = r"""#!/bin/bash
echo "umount $*" >> "@HERE@/calls"
[ ! -e "@HERE@/busy" ] || { echo "umount: $1: target is busy." >&2; exit 32; }
mkdir -p "@HERE@/unplugged/$(basename "$1")"
find "$1" -mindepth 1 -maxdepth 1 -exec mv -t "@HERE@/unplugged/$(basename "$1")" {} +
grep -v " $1 " "@HERE@/mountinfo" > "@HERE@/mountinfo.new"; mv "@HERE@/mountinfo.new" "@HERE@/mountinfo"
"""
# What mounts one: its files come from `unplugged`, and without them there the disk is not connected.
MOUNT = r"""#!/bin/bash
echo "mount $*" >> "@HERE@/calls"
from="@HERE@/unplugged/$(basename "$1")"
[ -d "$from" ] || { echo "mount: $1: can't find UUID." >&2; exit 32; }
find "$from" -mindepth 1 -maxdepth 1 -exec mv -t "$1" {} +
echo "1 1 8:1 / $1 rw - x x" >> "@HERE@/mountinfo"
"""
CHATTR = '#!/bin/bash\necho "chattr $*" >> "@HERE@/calls"\n'
OPTIONS = (
    "defaults,nofail,x-systemd.device-timeout=10s,x-systemd.before=docker.service 0 2"
)


class Disks(Asked):
    def setUp(self):
        super().setUp()
        fakes = {"mount": MOUNT, "umount": UMOUNT, "chattr": CHATTR}
        for name, text in fakes.items():
            fake = self.dir / "bin" / name
            fake.write_text(text.replace("@HERE@", str(self.dir)), encoding="utf-8")
            fake.chmod(0o755)
        self.first, self.old = (self.dir / "mnt" / name for name in ("uno", "dos"))
        self.fotos = self.dir / "fotos"
        shutil.move(self.disk, self.first)
        self.files = self.first / "aps-conecta/archivos"
        self.held["files"] = str(self.files)
        self.save()
        self.copies = self.old / "aps-conecta/copias"
        self.repository(self.copies, "[repository]")
        for folder in (self.first, self.old, self.fotos):
            folder.mkdir(exist_ok=True)
            (folder / "ajeno").write_text("de otro")
        self.mount("/", self.first, self.old, self.fotos)
        self.others = [
            "# the server's own\r\n",
            "UUID=system / ext4 defaults 0 1\n",
            f"#{self.line(self.old)}",
            f"UUID=tres {self.fotos} ext4 defaults 0 2\n",
        ]
        self.boot(self.line(self.first), self.line(self.old))
        for patch in (
            mock.patch.object(keep, "disk", self.disk_of),
            mock.patch("suite.os.path.ismount", lambda p: str(p) in machine.mounts()),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def disk_of(self, folder):
        if machine.within(folder, self.first):
            return FILES_DISK
        return OLD_DISK if machine.within(folder, self.old) else "el disco (vda)"

    def line(self, point):
        return f"UUID={point.name} {point} ext4 {OPTIONS}\n"

    def boot(self, *lines):
        """The server's own lines in /etc/fstab, with these after the first two."""
        text = "".join((*self.others[:2], *lines, *self.others[2:]))
        (self.dir / "fstab").write_bytes(text.encode())

    def assert_boots(self, *lines):
        text = "".join((*self.others[:2], *lines, *self.others[2:]))
        self.assertEqual((self.dir / "fstab").read_bytes(), text.encode())

    def disks(self):
        """What «Revisar» says of the disks."""
        shown = self.browser.get("/api/review")[1]
        self.assertEqual(shown["refused"], "")
        return [row["value"] for row in shown["rows"] if row["label"] == "Disco"]

    def assert_told(self, *said):
        report = self.report()["file"]
        told = [
            line.removeprefix("- Disco: ")
            for line in report.splitlines()
            if line.startswith("- Disco: ")
        ]
        self.assertEqual(told, [*said])

    def assert_released(self, point):
        self.assertFalse(point.exists())
        self.assertIn(f"umount {point}", self.calls())
        self.assertIn(f"chattr -i {point}", self.calls())


class WithKeptData(Disks):
    KEEPS = "{} sigue conectado, porque guarda lo que conservas."
    EARLIER = f"E{OLD_DISK[1:]} sigue conectado, porque guarda lo que se conservó en una desinstalación anterior."

    def test_each_disk_keeps_what_was_on_it_and_its_mount(self):
        self.choose()
        said = [self.KEEPS.format(f"E{d[1:]}") for d in (FILES_DISK, OLD_DISK)]
        self.assertEqual(self.disks(), said)
        self.press()
        self.ended()
        self.assertTrue((self.first / FOLDER / "archivos/.ncdata").exists())
        old = self.old / FOLDER
        self.assertEqual((old / "copias/borg/config").read_text(), "[repository]")
        self.assertTrue((old / "clave-de-las-copias.txt").exists())
        self.assert_boots(self.line(self.first), self.line(self.old))
        self.assertFalse([c for c in self.calls() if c.startswith("umount")])
        self.assert_told(*said)
        self.assertTrue(self.report()["clean"])

    def test_a_connected_disk_that_was_not_mounted_is_mounted_and_keeps_its_copies(
        self,
    ):
        (self.dir / "unplugged").mkdir()
        self.old.rename(self.dir / "unplugged/dos")
        self.old.mkdir()
        self.mount("/", self.first)
        self.choose()
        said = self.KEEPS.format(f"E{OLD_DISK[1:]}")
        self.assertEqual(self.disks()[1], said)
        self.press()
        self.ended()
        kept = self.old / FOLDER / "copias/borg/config"
        self.assertEqual(kept.read_text(), "[repository]")
        self.assert_boots(self.line(self.first), self.line(self.old))
        self.assertIn(said, self.report()["file"])
        self.assertEqual(
            [c for c in self.calls() if c.startswith("mount ")], [f"mount {self.old}"]
        )

    def test_disks_mounted_behind_a_link_keep_what_is_on_them(self):
        """The kernel tells a mount by its path without links, and /etc/fstab as it was written."""
        real = self.dir / "media"
        (self.dir / "mnt").rename(real)
        (self.dir / "mnt").symlink_to(real)
        self.mount("/", *(real / point.name for point in (self.first, self.old)))
        self.choose()
        self.press()
        self.ended()
        self.assertTrue((self.old / FOLDER / "copias/borg/config").exists())
        self.assert_boots(self.line(self.first), self.line(self.old))
        self.assertFalse([c for c in self.calls() if c.startswith("umount")])

    def test_a_disk_without_kept_data_loses_its_mount_and_the_other_keeps_it(self):
        self.choose(BACKUPS)
        gone = f"E{OLD_DISK[1:]} se desconecta. No se formatea."
        keeps = self.KEEPS.format(f"E{FILES_DISK[1:]}")
        self.assertEqual(self.disks(), [keeps, gone])
        self.press(backups="Eliminar")
        shown = self.ended()
        self.assertEqual({step["state"] for step in shown["steps"]}, {"green"})
        self.assert_boots(self.line(self.first))
        self.assert_released(self.old)
        self.assertEqual(tree(self.dir / "unplugged/dos"), {"ajeno": b"de otro"})
        self.assertTrue((self.first / FOLDER / "archivos/.ncdata").exists())
        self.assert_told(
            keeps,
            f"E{OLD_DISK[1:]} se desconectó. No se formateó: lo demás sigue en él.",
        )
        self.assertTrue(self.report()["clean"])

    def test_an_earlier_backup_disk_with_nothing_of_the_suites_is_let_go(self):
        shutil.rmtree(self.copies / "borg")
        self.choose()
        self.press()
        self.ended()
        self.assert_released(self.old)
        self.assertEqual(tree(self.dir / "unplugged/dos"), {"ajeno": b"de otro"})

    def test_what_an_earlier_uninstall_kept_keeps_its_disk(self):
        earlier = self.old / "aps-conecta/conservado-2026-01-02-otro/archivos"
        earlier.mkdir(parents=True)
        self.choose(*BOTH)
        self.assertIn(self.EARLIER, self.disks())
        self.press(**dict.fromkeys(BOTH, "Eliminar"))
        self.ended()
        self.assertTrue(earlier.exists())
        self.assertFalse((self.copies / "borg").exists())
        self.assert_boots(self.line(self.old))
        self.assertIn(self.EARLIER, self.report()["file"])

    def test_what_was_kept_while_the_disk_was_at_opt_keeps_it_too(self):
        kept = self.old / "aps-conecta-conservado/conservado-2026-01-02-otro"
        kept.mkdir(parents=True)
        self.choose(*BOTH)
        self.assertIn(self.EARLIER, self.disks())

    def test_the_copies_beside_another_servers_get_the_same_answer(self):
        """`sudo aps-conecta disco` and the suite number a folder beside one with other copies."""
        second = Path(f"{self.copies}-2")
        self.repository(second, "[repository]")
        self.repository(Path(f"{self.backups}-3"), "[repository]")
        self.choose()
        self.press()
        self.ended()
        self.assertTrue((self.old / FOLDER / "copias-2/borg/config").exists())
        self.assertFalse(second.exists())
        self.assertTrue((self.dir / "srv" / FOLDER / "copias-2/borg/config").exists())
        self.assertFalse(Path(f"{self.backups}-3").exists())


class Released(Disks):
    def test_with_everything_deleted_the_suites_lines_and_mount_points_go(self):
        self.repository(Path(f"{self.copies}-2"), "[repository]")
        self.delete(*BOTH)
        self.assert_boots()
        for point in (self.first, self.old):
            self.assert_released(point)
            self.assertEqual(
                tree(self.dir / "unplugged" / point.name), {"ajeno": b"de otro"}
            )
        self.assertTrue((self.fotos / "ajeno").exists())
        self.assertTrue(self.report()["clean"])
        calls = self.calls()
        released = calls.index(f"umount {self.first}")
        suites = [
            c for c in calls if "entrance" not in c
        ]  # which has no disk, and is last
        containers = max(calls.index(c) for c in suites if c.startswith("docker rm"))
        self.assertLess(containers, released)
        self.assertFalse([c for c in calls if "mkfs" in c or "wipefs" in c])

    def test_a_line_whose_options_somebody_changed_is_still_the_suites(self):
        self.boot(f"UUID=dos   {self.old}\text4 noatime 0 0\n")
        self.delete(BACKUPS)
        self.assert_boots()
        self.assert_released(self.old)

    def test_a_disk_that_is_not_connected_is_told_and_the_server_forgets_it(self):
        self.mount("/", self.first)
        shutil.rmtree(self.old)
        self.old.mkdir()
        self.choose(BACKUPS)
        said = (
            "El disco con identificador dos no está conectado o no se pudo montar: lo que tenga, también copias de la suite, sigue en él. "
            "Este servidor deja de buscarlo."
        )
        self.assertEqual(self.disks()[1], said)
        self.press(backups="Eliminar")
        self.ended()
        self.assert_boots(self.line(self.first))
        self.assertFalse(self.old.exists())
        self.assertNotIn(f"umount {self.old}", self.calls())
        self.assertEqual(self.calls().count(f"mount {self.old}"), 1)
        self.assertIn(said, self.report()["file"])

    def test_a_disk_and_a_mount_point_that_are_both_gone_leave_no_line(self):
        self.mount("/", self.first)
        shutil.rmtree(self.old)
        self.delete(BACKUPS)
        self.assert_boots(self.line(self.first))
        self.assertTrue(self.report()["clean"])

    def test_a_disk_in_use_stays_with_its_line_and_is_told(self):
        (self.dir / "busy").touch()
        self.delete(BACKUPS)
        self.assert_boots(self.line(self.first), self.line(self.old))
        self.assertTrue(self.old.exists())
        report = self.report()
        self.assertFalse(report["clean"])
        self.assertIn(f"- Disco: E{OLD_DISK[1:]} sigue conectado.\n", report["file"])
        self.assertIn(
            f"E{OLD_DISK[1:]}: No se quitó\n  "
            + suite.UNMOUNT_FAILED.format("WD Elements (sdc)", self.old),
            report["file"],
        )

    def test_a_disk_with_what_could_not_be_deleted_stays(self):
        real = shutil.rmtree

        def rmtree(path, *given, **named):
            if str(path) == str(self.files / "rosa"):
                raise PermissionError(1, "Operation not permitted")
            return real(path, *given, **named)

        with mock.patch.object(shutil, "rmtree", rmtree):
            self.delete(*BOTH)
        self.assertTrue((self.files / "rosa").exists())
        self.assert_boots(self.line(self.first))
        self.assertIn(
            f"E{FILES_DISK[1:]} sigue conectado, porque no se pudo eliminar todo lo que tenía.",
            self.report()["file"],
        )

    def test_another_servers_copies_stay_on_the_disk_that_is_let_go(self):
        (self.copies / "borg/config").write_text("de otro")
        self.delete(*BOTH)
        self.assert_released(self.old)
        held = self.dir / "unplugged/dos/aps-conecta/copias/borg/config"
        self.assertEqual(held.read_text(), "de otro")
        [told] = [
            line
            for line in self.report()["file"].splitlines()
            if line.startswith("- Copias de otro servidor: ")
        ]
        self.assertIn("WD Elements (sdc), carpeta aps-conecta/copias/borg:", told)
        self.assertNotIn(str(self.old), told)

    def test_another_servers_copies_on_a_disk_that_stays_keep_their_path(self):
        (self.copies / "borg/config").write_text("de otro")
        (self.dir / "busy").touch()
        self.delete(*BOTH)
        self.assertIn(f"Se quedan en {self.copies}/borg:", self.report()["file"])

    def test_a_folder_behind_a_link_on_a_disk_is_not_touched(self):
        outside = self.dir / "fuera"
        (outside / "copias").mkdir(parents=True)
        shutil.rmtree(self.old / "aps-conecta")
        (self.old / "aps-conecta").symlink_to(outside)
        self.delete(*BOTH)
        self.assertTrue((outside / "copias").exists())
        self.assert_released(self.old)

    def test_a_disk_stays_when_what_is_kept_is_not_safe(self):
        with mock.patch.object(suite, "write_root_only", side_effect=OSError(28, "")):
            self.choose()
            self.press()
            self.ended()
        self.assert_boots(self.line(self.first), self.line(self.old))
        self.assertTrue((self.copies / "borg/config").exists())
        self.assertFalse([c for c in self.calls() if c.startswith("umount")])
        self.assertIn(
            f"E{OLD_DISK[1:]}: No se quitó\n  {machine.UNSAFE}", self.report()["file"]
        )


class NotOurs(Disks):
    def test_a_disk_the_suite_did_not_mount_is_neither_named_nor_touched(self):
        """Nor the system's own, which holds the backups here."""
        shutil.rmtree(self.old)
        shutil.move(self.files, self.fotos / "archivos")
        self.held["files"] = str(self.fotos / "archivos")
        self.save()
        self.mount("/", self.fotos)
        self.boot()
        self.choose()
        self.assertEqual(self.disks(), [])
        self.press()
        labels = [step["label"] for step in self.ended()["steps"]]
        self.assertNotIn("Revisar los discos de la suite", labels)
        self.assert_boots()
        self.assert_told()
        self.assertFalse([c for c in self.calls() if c.startswith("umount")])

    def test_a_server_without_its_list_of_mounts_goes_on(self):
        (self.dir / "fstab").unlink()
        self.choose()
        self.assertEqual(self.disks(), [])


if __name__ == "__main__":
    unittest.main()
