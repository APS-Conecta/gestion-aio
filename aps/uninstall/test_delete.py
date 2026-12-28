# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the person asks the uninstall to delete, through the page's HTTP API (seam 4) and over the fake server of
test_removal.py: the staff's files or the backups, each only with its own «Eliminar», the backups on another computer
too."""

import errno
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "provisionador")]
import borg
import keep
import machine
import names
import suite
from test_removal import DOCKER, FOLDER, KEY, REMOTE, Removal, tree

FILES, BACKUPS = "files", "backups"
BOTH = (FILES, BACKUPS)
ON_DISK = "el disco ST4000VN006 (sdb)"
# Borg in its thin image, as the uninstall starts it: a repository opens with KEY unless its config says «de otro», «sin
# cifrar» or «clave en un archivo», each with what Borg 1.4.3 answers. What runs in the image's shell runs in this
# server's for real, with the Borg below, `image/borg`.
BORG = r"""if verb == "run" and "sh" in args:
    os.environ["PATH"] = f"{here}/image:{os.environ['PATH']}"
    os.execvp("sh", ["sh", *args[args.index("sh") + 2:]])
if verb == "run" and "borg" in args:
    [folder] = [a.split(":")[0] for a in args if a.endswith(":/copies:ro")]
    if os.path.exists(f"{here}/no-borg"):
        sys.exit("Cannot connect to the image's registry")
    with open(f"{folder}/borg/config") as config:
        held = config.read()
    if "sin cifrar" in held:
        sys.exit("Warning: Attempting to access a previously unknown unencrypted repository!\n"
            "Do you want to continue? [yN] Aborting.\nCache initialization aborted")
    if "clave en un archivo" in held:
        sys.exit("No key file for repository /copies/borg found in /root/.config/borg/keys.")
    if "de otro" in held or os.environ["BORG_PASSPHRASE"] != "@KEY@":
        sys.exit("passphrase supplied in BORG_PASSPHRASE is incorrect.")
    sys.exit(0)
if verb == "ps":"""
# Borg over SSH. The folder `there` is the other computer: `answers` is what SSH or Borg says in its place, with `keeps`
# in it the repository stays after its deletion, as on an append-only account, and with `hangs` that never ends.
BORG_THERE = r"""#!/usr/bin/env python3
import os, signal, sys
here = "@HERE@"
with open(f"{here}/rsh", "a") as rsh:
    rsh.write(os.environ["BORG_RSH"] + "\n")
if os.path.exists(f"{here}/there/answers"):
    sys.exit(open(f"{here}/there/answers").read())
if not os.path.exists(f"{here}/there/copias/config"):
    sys.exit("Repository ssh://aps@10.0.0.9:22/copias does not exist.")
if os.environ["BORG_PASSPHRASE"] != "@KEY@":
    sys.exit("passphrase supplied in BORG_PASSPHRASE is incorrect.")
if sys.argv[1] == "delete" and os.environ["BORG_DELETE_I_KNOW_WHAT_I_AM_DOING"] == "YES":
    if os.path.exists(f"{here}/there/hangs"):
        signal.pause()
    if not os.path.exists(f"{here}/there/keeps"):
        os.system(f"rm -r '{here}/there/copias'")
"""


class Asked(Removal):
    def setUp(self):
        super().setUp()
        (self.dir / "image").mkdir()
        script = DOCKER.replace('if verb == "ps":', BORG, 1)
        for name, text in (("bin/docker", script), ("image/borg", BORG_THERE)):
            fake = self.dir / name
            text = text.replace("@HERE@", str(self.dir)).replace("@KEY@", KEY)
            fake.write_text(text, encoding="utf-8")
            fake.chmod(0o755)

    def choose(self, *delete, last=False):
        self.browser = self.person()
        answer = {"last": last, "delete": delete}
        self.assertEqual(self.browser.request("POST", "/api/keep", answer)[0], 200)

    def press(self, **typed):
        """The answer to «Desinstalar» with these words in the boxes of what is deleted."""
        body = {"word": "Desinstalar", "delete": typed}
        return self.browser.request("POST", "/api/uninstall", body)

    def delete(self, *delete):
        """The whole uninstall with that deleted: what the page shows at its end."""
        self.choose(*delete)
        self.assertEqual(self.press(**dict.fromkeys(delete, "Eliminar"))[0], 200)
        return self.ended()

    def rows(self):
        shown = self.browser.get("/api/review")[1]
        self.assertEqual(shown["refused"], "")
        return {row["label"]: (row["value"], row["look"]) for row in shown["rows"]}

    def home(self):
        """The one folder in root's home, for the report of a server where nothing is kept."""
        [folder] = (self.dir / "root/aps-conecta").iterdir()
        return folder


class Words(Asked):
    def test_each_word_is_asked_for_its_own_deletion_and_on_the_server_too(self):
        before = self.everything()
        for chosen, typed, missing in (
            ((FILES,), {}, "los archivos"),
            ((FILES,), {BACKUPS: "Eliminar"}, "los archivos"),
            ((BACKUPS,), {FILES: "Eliminar"}, "las copias"),
            (BOTH, {FILES: "Eliminar"}, "las copias"),
            (BOTH, {BACKUPS: "Eliminar", FILES: "Desinstalar"}, "los archivos"),
        ):
            with self.subTest(chosen=chosen, typed=typed):
                self.choose(*chosen)
                shown = self.browser.get("/api/review")[1]
                self.assertEqual(shown["delete"], list(chosen))
                status, answer = self.press(**typed)
                self.assertEqual(
                    (status, answer["error"]),
                    (409, f"Para eliminar {missing}, escribe: Eliminar"),
                )
        body = {"word": "Desinstalar", "delete": ["files", "backups"]}
        self.assertEqual(self.browser.request("POST", "/api/uninstall", body)[0], 409)
        self.assertEqual(self.browser.get("/api/progress")[0], 409)
        self.assert_nothing_changed(before)
        self.assertEqual(self.press(files=" ELIMINAR ", backups="eliminar")[0], 200)
        self.ended()

    def test_the_word_that_uninstalls_is_asked_too(self):
        self.choose(FILES)
        body = {"word": "Eliminar", "delete": {FILES: "Eliminar"}}
        status, answer = self.browser.request("POST", "/api/uninstall", body)
        self.assertEqual((status, answer["error"][-11:]), (409, "Desinstalar"))

    def test_an_answer_the_page_does_not_give_deletes_nothing(self):
        for delete in ("files", {"files": True}, [["files"]], ["todo"], None):
            with self.subTest(delete=delete):
                self.choose(FILES)
                answer = {"last": False, "delete": delete}
                self.browser.request("POST", "/api/keep", answer)
                self.assertEqual(self.browser.get("/api/review")[1]["delete"], [])
        self.remove()
        self.assertTrue((self.disk / FOLDER / "archivos/.ncdata").exists())

    def test_an_answer_that_changes_once_it_started_deletes_nothing_more(self):
        self.held["next"] = {"ends": "exited 2", "log": "", "leaves": []}
        self.save()
        self.choose(last=True)
        self.press()
        self.ended("paused")
        change = {"last": False, "delete": BOTH}
        self.browser.request("POST", "/api/keep", change)
        self.answer("Seguir sin la última copia")
        self.ended()
        self.assertTrue((self.disk / FOLDER / "archivos/.ncdata").exists())
        self.assertTrue((self.dir / "srv" / FOLDER / "copias/borg/config").exists())


class Shown(Asked):
    def test_what_is_deleted_is_in_red_with_its_size_and_number(self):
        with mock.patch.object(keep, "size", lambda folder: "184 GB"):
            self.choose(*BOTH)
            self.assertEqual(self.browser.get("/api/keep")[1]["delete"], list(BOTH))
            rows = self.rows()
        self.assertEqual(
            rows["Archivos del personal"],
            (f"Se eliminan: 184 GB en {ON_DISK}.", "failed"),
        )
        self.assertEqual(
            rows["Copias de seguridad"],
            (
                f"Se eliminan: 2 copias en {ON_DISK}. Última copia: hoy a las 02:24.",
                "failed",
            ),
        )
        self.assertNotIn("Última copia", rows)

    def test_the_last_backup_is_neither_offered_nor_made_when_the_backups_go(self):
        self.choose(BACKUPS, last=True)
        self.assertNotIn("Última copia", self.rows())
        self.press(backups="Eliminar")
        labels = [step["label"] for step in self.ended()["steps"]]
        self.assertNotIn("Hacer la última copia", labels)
        self.assertFalse([c for c in self.calls() if "CreateBackup.php" in c])

    def test_backups_without_their_key_can_still_be_deleted(self):
        self.configure(secrets={})
        self.choose()
        refused = self.browser.get("/api/review")[1]["refused"]
        self.assertIn("No se encontró la clave", refused)
        self.assertNotIn("refused", self.browser.get("/api/keep")[1])
        self.delete(BACKUPS)
        self.assertFalse(self.backups.exists())


class Deletes(Asked):
    def test_only_the_files_go_and_the_backups_stay_with_their_key(self):
        shown = self.delete(FILES)
        self.assertEqual({step["state"] for step in shown["steps"]}, {"green"})
        self.assertFalse((self.disk / "aps-conecta").exists())
        kept = self.dir / "srv" / FOLDER
        self.assertEqual(
            {path.name for path in kept.iterdir()},
            {"copias", "clave-de-las-copias.txt", "LEEME.txt", "informe.txt"},
        )
        self.assertEqual((kept / "copias/borg/config").read_text(), "[repository]")
        self.assertEqual((kept / "clave-de-las-copias.txt").read_text(), f"{KEY}\n")
        self.assertFalse((self.dir / "root").exists())
        report = self.report()
        self.assertTrue(report["clean"])
        self.assertIn(
            "- Los archivos del personal y las grabaciones de «IA»: Eliminados",
            report["file"],
        )
        self.assertNotIn("Las copias de seguridad: Eliminadas", report["file"])
        self.assertIn("Restaurar una copia", report["file"])

    def test_only_the_backups_go_and_the_files_stay_with_the_database(self):
        self.delete(BACKUPS)
        kept = self.disk / FOLDER
        self.assertEqual(
            {path.name for path in kept.iterdir()},
            {"archivos", "base-de-datos.sql", "LEEME.txt", "informe.txt"},
        )
        self.assertEqual(
            (kept / "archivos/rosa/files/turnos.odt").read_text(), "turnos"
        )
        self.assertFalse(self.backups.exists())
        self.assertFalse((self.dir / "srv/aps-conecta").exists())
        report = self.report()
        self.assertTrue(report["clean"])
        self.assertIn("- Las copias de seguridad: Eliminadas", report["file"])
        self.assertNotIn("Estaban en", report["file"])
        self.assertIn("empieza de cero", report["file"])

    def test_with_both_deleted_only_the_report_is_left_in_roots_home(self):
        labels = [step["label"] for step in self.delete(*BOTH)["steps"]]
        self.assertNotIn("Apartar lo que conservas", labels)
        self.assertFalse((self.disk / "aps-conecta").exists())
        self.assertFalse(self.backups.exists())
        self.assertFalse((self.dir / "srv/aps-conecta").exists())
        home = self.home()
        self.assertEqual(home.name, "desinstalacion-2026-12-27-cesfam-los-aromos")
        self.assertEqual([path.name for path in home.iterdir()], ["informe.txt"])
        self.assertEqual((home / "informe.txt").read_text(), self.report()["file"])
        self.assertEqual(self.report()["saved"], str(home / "informe.txt"))
        self.assertFalse(self.report()["kept"])
        self.assertNotIn("Lo que conservaste", self.report()["file"])
        everywhere = [
            path.read_bytes()
            for place in ("disk", "backups", "docker", "srv", "lib", "root")
            for path in (self.dir / place).rglob("*")
            if path.is_file()
        ]
        for secret in (KEY, "turnos", "oc_appconfig", "Clave1234"):
            self.assertFalse([held for held in everywhere if secret.encode() in held])

    def test_a_database_that_does_not_answer_keeps_no_deletion_of_the_files_from_going(
        self,
    ):
        self.held["tables"] = "pg_dump: error"
        self.save()
        self.delete(FILES)
        self.assertFalse(self.files.exists())

    def test_what_is_kept_is_safe_before_the_first_deletion(self):
        seen, real = [], machine.remove_data

        def remove(folder, marks):
            kept = self.dir / "srv" / FOLDER
            seen.append((kept / "copias/borg/config", kept / "clave-de-las-copias.txt"))
            self.assertTrue(all(file.exists() for file in seen[-1]))
            return real(folder, marks)

        with mock.patch.object(machine, "remove_data", remove):
            self.delete(FILES)
        self.assertEqual(len(seen), 1)

    def test_a_deletion_does_not_start_when_what_is_kept_is_not_safe(self):
        real = os.rename

        def rename(source, target):
            if str(source) == str(self.backups / "borg"):
                raise OSError(errno.ENOSPC, "No space left on device")
            return real(source, target)

        before = tree(self.dir / "disk")
        with mock.patch.object(os, "rename", rename):
            self.delete(FILES)
        self.assertEqual(tree(self.dir / "disk"), before)
        self.assertIn(
            f"Los archivos del personal en {self.files}: No se quitó\n  {machine.UNSAFE}",
            self.report()["file"],
        )
        self.assertNotIn("Eliminados", self.report()["file"])

    def test_files_in_a_volume_go_with_the_volume(self):
        volume = "nextcloud_aio_nextcloud_data"
        data = self.dir / "docker/volumes" / volume / "_data"
        shutil.copytree(self.files, data)
        self.held["volumes"][volume] = None
        self.held["files"] = str(data)
        self.save()
        self.delete(FILES)
        self.assertNotIn(volume, self.docker()["volumes"])
        self.assertTrue(self.report()["clean"])

    def test_what_is_beside_the_files_and_the_backups_stays(self):
        for path in (self.disk / "aps-conecta/ajeno", self.backups / "ajeno"):
            path.write_text("de otro")
        self.delete(*BOTH)
        for folder in (self.disk / "aps-conecta", self.backups):
            self.assertEqual([file.name for file in folder.iterdir()], ["ajeno"])
        self.assertIn(
            f"La carpeta {self.backups}: No se quitó\n  No está vacía",
            self.report()["file"],
        )

    def test_a_link_among_the_files_goes_and_what_it_points_to_stays(self):
        (self.files / "rosa/enlace").symlink_to(self.dir / "srv")
        (self.files / "enlace").symlink_to(self.dir / "srv")
        self.delete(FILES)
        self.assertFalse(self.files.exists())
        self.assertTrue((self.dir / "srv/otra-cosa").exists())

    def assert_changed_since_the_review_stays(self, change, why):
        real = machine.remove_data

        def remove(folder, marks):
            change()
            return real(folder, marks)

        with mock.patch.object(machine, "remove_data", remove):
            self.delete(FILES)
        self.assertTrue([*self.dir.rglob("turnos.odt")])
        self.assertFalse(self.report()["clean"])
        self.assertIn(
            f"Los archivos del personal en {self.files}: No se quitó\n  {why}",
            self.report()["file"],
        )

    def test_a_folder_that_turned_into_a_link_is_not_deleted(self):
        def link():
            self.files.rename(self.dir / "fuera")
            self.files.symlink_to(self.dir / "fuera")

        self.assert_changed_since_the_review_stays(link, machine.LINKED)

    def test_a_folder_that_got_a_disk_inside_is_not_deleted(self):
        self.assert_changed_since_the_review_stays(
            lambda: self.mount("/", self.disk, self.files / "rosa"), machine.MOUNTED
        )

    def test_a_folder_without_the_mark_of_the_files_is_not_deleted(self):
        self.assert_changed_since_the_review_stays(
            (self.files / ".ncdata").unlink, machine.UNKNOWN_DATA
        )

    def test_a_disk_mounted_inside_the_files_is_told_before_anything_starts(self):
        self.mount("/", self.disk, self.files / "rosa")
        self.choose(FILES)
        refused = self.browser.get("/api/review")[1]["refused"]
        self.assertIn("tiene otro disco montado dentro", refused)

    def test_files_that_are_the_whole_disk_where_the_backups_would_be_kept(self):
        """Their deletion empties the disk, and no other place takes the backups with a move."""
        self.repository(self.files / "respaldos", "[repository]")
        self.configure(borg_backup_host_location=str(self.files / "respaldos"))
        self.mount("/", self.files)
        self.choose()
        refused = self.browser.get("/api/review")[1]["refused"]
        self.assertIn("es un disco montado ahí mismo, y así no se puede mover", refused)
        self.choose(FILES, BACKUPS)
        self.assertEqual(self.browser.get("/api/review")[1]["refused"], "")
        self.choose(FILES)
        refused = self.browser.get("/api/review")[1]["refused"]
        self.assertIn(f"{self.files} ocupa un disco entero", refused)
        self.assertIn(
            "Para desinstalar la suite hay que eliminar los archivos y las copias de seguridad.",
            refused,
        )
        self.press(files="Eliminar")
        self.ended("stopped")
        self.assertTrue((self.files / "respaldos/borg/config").exists())

    def test_files_that_are_a_disk_of_their_own_are_deleted_and_the_disk_stays(self):
        self.mount("/", self.files)
        self.delete(FILES)
        self.assertEqual(list(self.files.iterdir()), [])
        self.assertTrue(self.report()["clean"])

    def test_a_part_that_cannot_be_deleted_is_told_and_the_rest_goes(self):
        real = shutil.rmtree
        (self.files / "ana").mkdir()

        def rmtree(path, *given, **named):
            if str(path).endswith("/ana"):
                raise PermissionError(1, "Operation not permitted", str(path))
            return real(path, *given, **named)

        with (
            mock.patch.object(shutil, "rmtree", rmtree),
            mock.patch("sys.stderr", io.StringIO()) as journal,
        ):
            self.delete(FILES)
        # an entry's name is that of an account
        self.assertIn(f"{self.files}: PermissionError", journal.getvalue())
        self.assertNotIn("/ana", journal.getvalue())
        self.assertEqual(
            {path.name for path in self.files.iterdir()}, {"ana", ".ncdata"}
        )
        self.assertIn(
            f"Los archivos del personal en {self.files}: No se quitó\n  {machine.PART}",
            self.report()["file"],
        )
        machine.remove_data(self.files, (".ncdata",))  # and the next time it goes
        self.assertFalse(self.files.exists())
        machine.remove_data(self.files, (".ncdata",))

    def test_backups_that_the_key_does_not_open_are_another_servers_and_stay(self):
        copies = self.dir / "destino"
        self.repository(copies, "[repository]")
        self.configure(borg_backup_host_location=str(copies))
        (self.backups / "borg/config").write_text("de otro")
        self.choose(BACKUPS)
        self.assertIn(
            f"Las que hay en {self.backups}/borg no se abren con la clave de este servidor: son de otro, y se dejan.",
            self.rows()["Copias de seguridad"][0],
        )
        self.press(backups="Eliminar")
        self.ended()
        self.assertEqual((self.backups / "borg/config").read_text(), "de otro")
        self.assertFalse((copies / "borg").exists())
        self.assertTrue(
            copies.exists()
        )  # nor does a folder that the suite did not make
        self.assertIn(
            f"- Copias de otro servidor: Se quedan en {self.backups}/borg",
            self.report()["file"],
        )

    def assert_what_needs_no_key_or_a_file_stays(self, *delete):
        """One repository that is not encrypted, and one whose key is in a file that this server does not have."""
        repositories = []
        for name, held in (
            ("copias-2", "sin cifrar"),
            ("copias-3", "clave en un archivo"),
        ):
            folder = names.FOLDERS[0] / name
            self.repository(folder, f"[repository]\nid = {held}")
            repositories.append(folder / "borg")
        before = [tree(repository) for repository in repositories]
        self.choose(*delete)
        told = self.rows()["Copias de seguridad"][0]
        self.press(**dict.fromkeys(delete, "Eliminar"))
        self.ended()
        self.assertEqual([tree(repository) for repository in repositories], before)
        for repository in repositories:
            self.assertIn(
                f"Las que hay en {repository} no se abren con la clave de este servidor",
                told,
            )
        report = self.report()
        self.assertTrue(report["clean"], report["file"])
        there = " y en ".join(map(str, repositories))
        self.assertIn(
            f"- Copias de otro servidor: Se quedan en {there}:", report["file"]
        )

    def test_backups_that_need_no_key_or_a_file_stay_when_the_backups_go(self):
        self.assert_what_needs_no_key_or_a_file_stays(BACKUPS)

    def test_backups_that_need_no_key_or_a_file_stay_when_the_backups_are_kept(self):
        self.assert_what_needs_no_key_or_a_file_stays()
        kept = self.dir / "srv" / FOLDER
        self.assertEqual([path.name for path in kept.glob("copias*")], ["copias"])

    def test_backups_that_nobody_can_open_now_stop_it_before_anything(self):
        self.configure(borg_backup_host_location="")
        (self.dir / "no-borg").touch()
        self.choose(BACKUPS)
        refused = self.browser.get("/api/review")[1]["refused"]
        self.assertEqual(refused, borg.UNOPENED.format(f"{self.backups}/borg"))

    def test_neither_the_log_nor_the_report_tells_the_key(self):
        with mock.patch("sys.stdout") as out, mock.patch("sys.stderr") as err:
            self.configure(borg_backup_host_location="")
            shown = json.dumps(self.delete(*BOTH))
        told = f"{shown} {self.report()} {out.mock_calls} {err.mock_calls}"
        self.assertNotIn(KEY, told + "".join(self.calls()))


class OldAlone(Asked):
    """The only backups on this server are old ones: AIO's own are on another computer, or it has none."""

    def setUp(self):
        super().setUp()
        self.old = names.FOLDERS[0] / "copias/borg"
        self.repository(self.old.parent, "[repository]")
        shutil.rmtree(self.backups)

    def assert_named(self, *delete, remote=""):
        """«Revisar» names them, whatever the person chose."""
        self.configure(borg_backup_host_location="", borg_remote_repo=remote)
        self.choose(*delete)
        told = self.rows()["Copias de seguridad"][0]
        self.assertIn(f"También las de {self.old}.", told)

    def test_deleted_with_no_others_they_are_named(self):
        self.assert_named(BACKUPS)
        self.press(backups="Eliminar")
        self.ended()
        self.assertFalse(self.old.exists())
        self.assertIn(f"Estaban en {self.old}.", self.report()["file"])

    def test_kept_while_aios_are_on_another_computer_they_are_named(self):
        self.assert_named(remote=REMOTE)

    def test_deleted_with_those_on_another_computer_each_place_is_named(self):
        self.repository(self.dir / "there", "[repository]")
        (self.dir / "there/borg").rename(self.dir / "there/copias")
        self.assert_named(BACKUPS, remote=REMOTE)
        self.press(backups="Eliminar")
        self.ended()
        self.assertIn(f"Estaban en {REMOTE} y en {self.old}.", self.report()["file"])


class AnotherComputer(Asked):
    """The backups are on another computer alone."""

    TITLE = f"Las copias de seguridad en {REMOTE}"
    REMINDER = (
        "La clave SSH de este servidor sigue autorizada en 10.0.0.9. En ese computador, quita su línea del archivo "
        "authorized_keys del usuario aps."
    )

    def setUp(self):
        super().setUp()
        self.configure(borg_backup_host_location="", borg_remote_repo=REMOTE)
        shutil.rmtree(self.backups)
        self.there = self.dir / "there"
        (self.there / "copias").mkdir(parents=True)
        (self.there / "copias/config").write_text("[repository]")
        (self.there / "de-otro.txt").write_text("de otro")

    def test_the_page_says_which_computer_has_them(self):
        self.choose()
        shown = self.browser.get("/api/keep")[1]
        self.assertEqual(shown["backups"], f"2 copias en otro computador, {REMOTE}")
        self.assertTrue(shown["remote"])
        self.repository(self.backups, "[repository]")
        self.configure()
        self.assertFalse(self.browser.get("/api/keep")[1]["remote"])

    def test_kept_there_nothing_is_asked_of_it_and_the_key_stays_here(self):
        """Also when nothing else is kept on this server."""
        before, home = tree(self.there), f"{self.dir}/root/{FOLDER}"
        self.choose(FILES)
        self.assertEqual(
            self.rows()["Copias de seguridad"],
            (f"Siguen en otro computador, {REMOTE}. Su clave queda en {home}.", ""),
        )
        self.press(files="Eliminar")
        self.ended()
        self.assertEqual(tree(self.there), before)
        self.assertFalse((self.dir / "rsh").exists())
        home = self.home()
        self.assertEqual(
            {path.name for path in home.iterdir()},
            {"clave-de-las-copias.txt", "LEEME.txt", "informe.txt"},
        )
        key = home / "clave-de-las-copias.txt"
        self.assertEqual(key.read_text(), f"{KEY}\n")
        self.assertEqual(key.stat().st_mode & 0o777, 0o600)
        report = self.report()["file"]
        self.assertIn(f"Siguen en {REMOTE}", report)
        self.assertIn(self.REMINDER, report)

    def test_deleted_only_the_suites_repository_there_goes(self):
        self.choose(BACKUPS)
        self.assertEqual(
            self.rows()["Copias de seguridad"],
            (
                f"Se eliminan: 2 copias en otro computador, {REMOTE}. Última copia: hoy a las 02:24.",
                "failed",
            ),
        )
        self.press(backups="Eliminar")
        self.ended()
        self.assertEqual(tree(self.there), {"de-otro.txt": b"de otro"})
        self.assertFalse([*self.dir.rglob("clave-de-las-copias.txt")])
        self.assertNotIn("Estaban en", self.report()["file"])
        report = self.report()
        self.assertTrue(report["clean"])
        self.assertIn("- Las copias de seguridad: Eliminadas", report["file"])
        self.assertIn(self.REMINDER, report["file"])
        self.assertNotIn("Restaurar una copia", report["file"])

    def test_they_go_before_the_keys_that_reach_them(self):
        self.delete(*BOTH)
        calls = self.calls()
        deleted = next(i for i, c in enumerate(calls) if c.endswith(" delete"))
        volume = calls.index("docker volume rm nextcloud_aio_mastercontainer")
        self.assertLess(deleted, volume)
        self.assertNotIn(KEY, "".join(calls))

    def test_only_a_computer_that_identifies_itself_as_before_is_asked(self):
        self.delete(BACKUPS)
        for rsh in (self.dir / "rsh").read_text().splitlines():
            words = shlex.split(rsh)
            given = [words[i + 1] for i, word in enumerate(words) if word == "-o"]
            # SSH takes the first value of each option
            first = dict(reversed([option.split("=", 1) for option in given]))
            self.assertEqual(first["StrictHostKeyChecking"], "yes")
            self.assertEqual(
                first["UserKnownHostsFile"].split(),
                [suite.BORG_HOSTS, suite.BORG_HOME_HOSTS],
            )
        for call in self.asked_there():
            self.assertIn(f"--volume {suite.BORG_HOME}", call)

    def asked_there(self):
        """Each run of Borg over SSH."""
        ran = [call for call in self.calls() if "--env BORG_RSH" in call]
        self.assertEqual(len(ran), 3, ran)  # it looks, deletes and looks again
        return ran

    def test_the_container_itself_has_the_time_limit(self):
        self.delete(BACKUPS)
        said = [
            re.search(r"timeout -s KILL .* ([0-9]+) borg (\w+)", call).groups()
            for call in self.asked_there()
        ]
        self.assertEqual(said, [("600", "list"), ("3600", "delete"), ("600", "list")])

    def test_both_ends_that_a_timeout_gives_a_kill_are_told(self):
        """137 in BusyBox and GNU, 124 in Ubuntu 26.04's; 2 is Borg's own failure."""
        for code, told in ((137, True), (124, True), (2, False)):
            with self.subTest(code=code):
                ended = ("sh", "-c", f"exit {code}")
                run = subprocess.run(
                    ["sh", "-c", borg.LIMITED, "9", *ended],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run.returncode, 1)
                self.assertEqual(borg.UNFINISHED in run.stdout, told)

    def test_a_deletion_that_does_not_end_in_time_is_told_and_the_rest_goes(self):
        (self.there / "hangs").touch()
        with mock.patch.object(borg, "DELETING", 1):
            self.assert_they_stay(
                "El otro computador no terminó a tiempo: puede que queden copias en él."
            )

    def assert_they_stay(self, why):
        shown = self.delete(*BOTH)
        states = {step["label"]: step["state"] for step in shown["steps"]}
        self.assertEqual(states["Eliminar lo que pediste"], "failed")
        self.assertEqual(states["Quitar la suite"], "green")
        self.assertTrue((self.there / "copias/config").exists())
        self.assertFalse(self.files.exists())
        self.assertEqual(set(self.docker()["containers"]), {"inventario"})
        report = self.report()
        self.assertFalse(report["clean"])
        self.assertIn(f"- {self.TITLE}: No se quitó\n  {why}", report["file"])
        self.assertIn(borg.BY_HAND, report["file"])
        self.assertIn(self.REMINDER, report["file"])
        self.assertNotIn("Eliminadas", report["file"])
        self.assertNotIn("vuelve a probar", report["file"])

    def test_a_computer_that_does_not_answer_stops_nothing(self):
        (self.there / "answers").write_text(
            "ssh: connect to host 10.0.0.9 port 22: Connection refused"
        )
        self.assert_they_stay("El otro computador, 10.0.0.9, no responde por SSH.")

    def test_a_computer_that_does_not_take_this_servers_key_stops_nothing(self):
        (self.there / "answers").write_text(
            "aps@10.0.0.9: Permission denied (publickey)."
        )
        self.assert_they_stay(
            "El otro computador, 10.0.0.9, no acepta la clave SSH de este servidor."
        )

    def test_a_computer_without_borg_stops_nothing(self):
        (self.there / "answers").write_text("bash: borg: command not found")
        self.assert_they_stay(
            "El otro computador, 10.0.0.9, responde, pero no pudo usar Borg."
        )

    def test_an_address_without_a_user_nor_a_port_gets_its_reason_too(self):
        self.configure(
            borg_backup_host_location="", borg_remote_repo="ssh://otro/copias"
        )
        (self.there / "answers").write_text(
            "ssh: connect to host otro port 22: Connection refused"
        )
        self.delete(BACKUPS)
        report = self.report()["file"]
        self.assertIn(
            f"No se quitó\n  El otro computador, otro, no responde por SSH. {borg.BY_HAND}",
            report,
        )
        self.assertNotIn("vuelve a probar", report)

    def test_a_computer_with_another_identity_stops_nothing(self):
        (self.there / "answers").write_text("Host key verification failed.")
        self.assert_they_stay(
            "El computador que responde en 10.0.0.9 no se identifica como antes, así que no se le pidió nada."
        )

    def test_a_repository_that_is_still_there_after_its_deletion_is_told(self):
        (self.there / "keeps").touch()
        self.assert_they_stay(borg.STILL_THERE)

    def test_a_borg_that_cannot_run_is_told(self):
        down = suite.Unreachable(suite.SUITE_DOWN)
        with mock.patch.object(borg.Borg, "borg", side_effect=down):
            self.assert_they_stay(borg.NOT_RUN)

    def test_a_repository_that_the_key_does_not_open_stays(self):
        self.configure(
            borg_backup_host_location="", borg_remote_repo=REMOTE, secrets={}
        )
        self.assert_they_stay(f"{borg.REFUSED} {borg.BY_HAND}")

    def test_a_folder_there_without_backups_is_told_as_it_is(self):
        shutil.rmtree(self.there / "copias")
        self.delete(BACKUPS)
        report = self.report()["file"]
        self.assertIn(
            f"{self.TITLE}: No se quitó\n  El otro computador, 10.0.0.9, responde, pero en su carpeta no hay copias que este servidor "
            "pueda abrir.\n",
            report,
        )
        self.assertNotIn(borg.BY_HAND, report)

    def test_a_repository_without_a_user_in_its_address_gets_its_report(self):
        self.configure(
            borg_backup_host_location="", borg_remote_repo="ssh://otro/copias"
        )
        self.delete(FILES)
        self.assertIn("sigue autorizada en otro.", self.report()["file"])

    def test_a_server_that_never_made_a_backup_uses_the_image_of_its_release(self):
        del self.held["containers"][suite.BORGBACKUP]
        self.save()
        image = "ghcr.io/aps-conecta/gestion-borgbackup@sha256:05"
        self.write("images.lock", f"otra@sha256:01\n{image}\n")
        self.delete(BACKUPS)
        self.assertFalse((self.there / "copias").exists())
        self.assertTrue(
            [c for c in self.calls() if image in c and c.endswith(" borg delete")]
        )

    def test_backups_of_before_on_this_server_go_with_them(self):
        self.repository(self.backups, "[repository]")
        self.choose(BACKUPS)
        self.assertIn(
            f"2 copias en otro computador, {REMOTE}; también hay copias en {ON_DISK}.",
            self.rows()["Copias de seguridad"][0],
        )
        self.press(backups="Eliminar")
        self.ended()
        self.assertFalse(self.backups.exists())
        self.assertFalse((self.there / "copias").exists())


if __name__ == "__main__":
    unittest.main()
