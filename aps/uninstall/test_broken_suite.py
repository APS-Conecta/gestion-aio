# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The uninstall of a suite that is broken, half installed or busy, through the page's HTTP API (seam 4), over
test_removal.py's fake server."""

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "provisionador")]
import test_uninstall
from stages import last_backup
from test_removal import FOLDER, MASTER, Removal, tree
from test_uninstall import LATER

DATABASE = "nextcloud-aio-database"
VOLUMES = "docker/volumes"
EXPORT = f"{VOLUMES}/nextcloud_aio_database_dump/_data"
NAMELESS = "aps-conecta/conservado-2026-12-27"


class Suite(Removal):
    """A server whose suite made an export of its database the night before."""

    def setUp(self):
        super().setUp()
        self.held["volumes"]["nextcloud_aio_database_dump"] = None
        (self.dir / EXPORT).mkdir(parents=True)
        self.write(f"{EXPORT}/initial-cleanup-done", "")
        self.write(f"{EXPORT}/database-dump.sql", "la de anoche")
        self.write(f"{VOLUMES}/nextcloud_aio_database/_data/PG_VERSION", "17")
        night = datetime(2026, 12, 26, 5, 24, tzinfo=timezone.utc).timestamp()
        os.utime(self.dir / EXPORT / "database-dump.sql", (night, night))
        self.save()
        patience = mock.patch.object(last_backup, "ANSWERS", 0)
        patience.start()
        self.addCleanup(patience.stop)

    def assert_nothing_is_left(self):
        left = self.docker()
        self.assertEqual(set(left["containers"]), {"inventario"})
        self.assertEqual(set(left["volumes"]), {"inventario_datos"})
        for gone in ("opt/aps-conecta", "lib/aps-conecta", "claim.json"):
            self.assertFalse((self.dir / gone).exists(), gone)


class Broken(Suite):
    def assert_kept_as_it_was(self):
        """The staff's files, the last export with its date and the database's own folder; nothing else is left."""
        self.assertTrue(self.report()["clean"])
        files, system = self.disk / FOLDER, self.dir / "srv" / FOLDER
        self.assertTrue((files / "archivos/rosa/files/turnos.odt").exists())
        self.assertFalse((files / "base-de-datos.sql").exists())
        export = system / "base-de-datos-2026-12-26.sql"
        self.assertEqual(export.read_text(), "la de anoche")
        self.assertEqual(
            tree(system / "base-de-datos"), {"pg": b"tablas", "PG_VERSION": b"17"}
        )
        self.assertTrue((system / "copias/borg/config").exists())
        for file in ("informe.txt", "LEEME.txt"):
            told = (system / file).read_text()
            self.assertIn("26 de diciembre de 2026, 02:24", told, file)
            self.assertIn("base-de-datos", told, file)
        self.assert_nothing_is_left()

    def test_a_database_that_is_stopped_and_does_not_start(self):
        self.held["containers"][DATABASE][1] = "exited"
        self.held["stuck"] = ["start"]
        self.save()
        shown = self.remove()
        self.assertEqual({step["state"] for step in shown["steps"]}, {"green"})
        self.assert_kept_as_it_was()

    def test_a_database_that_runs_and_gives_no_copy_is_stopped_before_its_folder_moves(
        self,
    ):
        self.held["tables"] = "pg_dump: error"
        self.save()
        folder = self.dir / VOLUMES / "nextcloud_aio_database/_data"
        real, state = os.rename, []

        def rename(source, target):
            if source == folder:
                state.append(self.docker()["containers"][DATABASE][1])
            return real(source, target)

        with mock.patch.object(os, "rename", rename):
            self.remove()
        self.assertEqual(state, ["exited"])
        self.assert_kept_as_it_was()

    def test_a_database_that_fails_once_the_address_is_free(self):
        self.held["dump"] = "pg_dump: error"
        self.save()
        self.remove()
        self.assertEqual(len(self.asked), 1)
        self.assert_kept_as_it_was()

    def test_a_database_that_is_stopped_and_starts_gives_its_copy(self):
        self.held["containers"][DATABASE][1] = "exited"
        self.save()
        with mock.patch.object(last_backup, "ANSWERS", 60):
            self.remove()
        self.assertIn(
            "oc_appconfig", (self.disk / FOLDER / "base-de-datos.sql").read_text()
        )
        self.assert_nothing_is_left()

    def test_a_database_that_aio_would_empty_as_it_starts_is_not_started(self):
        """Without its version or AIO's mark, the container's start deletes the folder (postgresql/start.sh)."""
        self.held["containers"][DATABASE][1] = "exited"
        self.save()
        (self.dir / EXPORT / "initial-cleanup-done").unlink()
        self.remove()
        self.assertNotIn(f"docker start {DATABASE}", self.calls())
        self.assert_kept_as_it_was()

    def test_a_database_without_an_export_keeps_its_folder_alone(self):
        self.held["tables"] = "pg_dump: error"
        self.save()
        (self.dir / EXPORT / "database-dump.sql").unlink()
        self.remove()
        kept = self.dir / "srv" / FOLDER
        self.assertTrue((kept / "base-de-datos/pg").exists())
        self.assertEqual(list(kept.glob("*.sql")), [])
        self.assert_nothing_is_left()

    def test_a_database_that_is_gone_is_told_and_the_files_are_kept(self):
        del self.held["containers"][DATABASE]
        for volume in ("nextcloud_aio_database", "nextcloud_aio_database_dump"):
            del self.held["volumes"][volume]
        self.save()
        self.remove()
        self.assertTrue((self.disk / FOLDER / "archivos/.ncdata").exists())
        self.assertIn(
            "no se encontró nada de ella que conservar", self.report()["file"]
        )
        self.assert_nothing_is_left()

    def test_a_suite_that_is_opened_again_has_its_database_back(self):
        self.held["tables"] = "pg_dump: error"
        self.save()
        (self.dir / "claim.json").unlink()  # nothing is for good before the moves
        before, real = self.everything(), os.rename

        def rename(source, target):
            if source == self.backups / "borg":
                raise OSError(5, "Input/output error")
            return real(source, target)

        with mock.patch.object(os, "rename", rename):
            self.begin()
            self.assertIn("quedar como estaba", self.ended("stopped")["why"])
        self.assert_nothing_changed(before)

    def test_without_its_mastercontainer(self):
        del self.held["containers"][MASTER]
        self.save()
        rows, broken = self.facts()
        self.assertTrue(broken)
        self.assertEqual(
            rows["La suite"],
            (
                "No está completa",
                "failed",
                "Falta el contenedor maestro, así que no se puede hacer una última copia.",
            ),
        )
        self.assertIsNone(self.person().get("/api/keep")[1]["last"])
        self.remove()
        self.assertTrue(self.report()["clean"])
        self.assertTrue((self.disk / FOLDER / "base-de-datos.sql").exists())
        self.assert_nothing_is_left()

    def test_docker_that_does_not_answer_is_named(self):
        self.write("silent", "")
        self.begin()
        self.assertIn("Docker no responde.", self.ended("stopped")["why"])

    def test_the_page_offers_the_repair_and_to_go_on_without_a_last_backup(self):
        text = " ".join(self.person().get("/before.html")[1].decode().split())
        repair, go_on = "Repararla primero.", "Seguir sin última copia."
        self.assertLess(text.index(repair), text.index(go_on))


class HalfInstalled(Suite):
    """An installation that stopped before a centre was chosen."""

    def setUp(self):
        super().setUp()
        (self.dir / "claim.json").unlink()
        self.write("wizard.json", "{}")

    def test_with_only_the_mastercontainer(self):
        self.held["containers"] = {
            name: self.held["containers"][name] for name in (MASTER, "inventario")
        }
        self.held["volumes"] = {
            name: None for name in ("nextcloud_aio_mastercontainer", "inventario_datos")
        }
        self.save()
        subprocess.run(["rm", "-r", self.backups, self.files], check=True)
        self.archives()
        (self.dir / "volume/data/configuration.json").unlink()
        self.remove()
        report = self.report()
        self.assertTrue(report["clean"])
        self.assertIn("Centro sin nombre", report["file"])
        self.assertNotIn("La dirección", report["file"])
        [folder] = (self.dir / "root/aps-conecta").iterdir()
        self.assertEqual(folder.name, "desinstalacion-2026-12-27")
        self.assert_nothing_is_left()

    def test_what_it_had_is_kept_in_a_folder_without_a_name(self):
        self.remove()
        self.assertTrue((self.disk / NAMELESS / "archivos/.ncdata").exists())
        self.assertTrue((self.dir / "srv" / NAMELESS / "copias/borg/config").exists())
        self.assert_nothing_is_left()


class Busy(Suite):
    """Who has the suite makes the uninstall refuse, by name; what one that ended left behind does not."""

    def assert_refuses(self, who):
        before, held = self.everything(), self.docker()
        self.begin()
        why = self.ended("stopped")["why"]
        self.assertIn(who, why)
        self.assertIn(LATER, why)
        self.assertEqual((self.everything(), self.docker()), (before, held))
        self.assert_nothing_removed()

    def assert_does_not_refuse(self):
        self.remove()
        self.assertTrue(self.report()["clean"])
        self.assert_nothing_is_left()

    def running(self, name):
        self.held["containers"][name] = ["imagen", "running"]
        self.save()

    def test_the_night(self):
        self.write("volume/data/daily_backup_running", "")
        self.write("night", "")
        self.assert_refuses("la copia de seguridad y la actualización nocturnas")
        (self.dir / "suite-back.sh").unlink()  # v1.4.0's image has none
        self.assert_refuses("la copia de seguridad y la actualización nocturnas")

    def test_a_backup_or_a_restore_by_hand(self):
        self.running("nextcloud-aio-borgbackup")
        self.assert_refuses("una copia de seguridad o una restauración")

    def test_an_update(self):
        self.running("nextcloud-aio-watchtower")
        self.assert_refuses("una actualización")

    def test_nextcloud_updating_itself(self):
        self.write("night", "")  # its `pgrep` answers for Nextcloud's container too
        self.assert_refuses("Nextcloud se está actualizando")

    def test_the_repair_command_and_a_return_to_the_release_before(self):
        self.running("aps-conecta-command")
        self.assert_refuses("sudo aps-conecta")
        del self.held["containers"]["aps-conecta-command"]
        self.running("aps-conecta-returning")
        self.assert_refuses("volviendo a la versión anterior")

    def test_the_wizards_restore_and_its_install(self):
        self.write("active", "")
        self.write("state-aps-provisionador.service", "active")
        for state, who in (
            ({"restore": {"status": "running"}}, "La restauración de una copia"),
            (
                {"install": {"steps": {"suite": {"status": "running"}}}},
                "La instalación",
            ),
        ):
            self.write("wizard.json", json.dumps(state))
            self.assert_refuses(who)

    def test_what_a_night_that_broke_left(self):
        self.write("volume/data/daily_backup_running", "")
        self.write("volume/data/suite-holder", "la reparación")
        self.assert_does_not_refuse()

    def test_what_a_return_that_was_cut_left(self):
        (self.dir / "volume/release-before").mkdir()
        self.write("volume/release-before/going-back", "step=restoring\n")
        self.write("status", "")
        self.assertIn(
            "La vuelta a la versión anterior quedó a medias",
            self.facts()[0]["La suite"][2],
        )
        self.assert_does_not_refuse()

    def test_an_install_step_that_stopped(self):
        steps = {"suite": {"status": "running"}, "ai": {"status": "failed"}}
        self.write("wizard.json", json.dumps({"install": {"steps": steps}}))
        self.assert_does_not_refuse()


if __name__ == "__main__":
    test_uninstall.unittest.main()
