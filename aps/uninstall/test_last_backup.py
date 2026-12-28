# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The last backup, through the page's HTTP API (seam 4), over test_removal.py's fake server."""

import json
import shutil
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "provisionador")]
import run
import suite
import test_removal
from stages import last_backup
from stages.last_backup import MAKER
from test_removal import CANCEL, FOLDER, KEY, MASTER, RELEASE, REMOTE, RETRY

STAGE = "stages.last_backup"
STEP = "Hacer la última copia"
GO_ON = "Seguir sin la última copia"
DATABASE = "nextcloud-aio-database"
SKIP = "disk/aps-conecta/archivos/skip.update"
RUNNING = "docker/volumes/nextcloud_aio_database_dump/_data/backup-is-running"
ARCHIVES = "volume/data/backup_archives.list"
FULL = "No hay espacio suficiente para la copia. Libera espacio donde se guardan las copias."
ERROR = (
    "La copia terminó con un error. Revisa su registro en el servidor con: sudo docker logs "
    "nextcloud-aio-borgbackup"
)
WITHOUT = (
    "Última copia: hoy a las 02:24. Lo que no está en las copias queda solo en los archivos y en la copia de la base "
    "de datos."
)


class Backed(test_removal.Removal):
    """A server whose AIO makes the last backup."""

    def setUp(self):
        super().setUp()
        self.held["volumes"]["nextcloud_aio_database_dump"] = None
        (self.dir / RUNNING).parent.mkdir(parents=True)
        self.save()
        self.before = self.everything()
        # any file with a group stands for Docker's socket
        socket = mock.patch(f"{STAGE}.SOCKET", self.dir / "calls")
        socket.start()
        self.addCleanup(socket.stop)

    def tearDown(self):
        # one left behind makes the next start of the mastercontainer run a night (cron.sh)
        self.assertFalse((self.dir / "volume/data/daily_backup_running").exists())

    def choose(self, last):
        self.browser = self.person()
        return self.browser.request("POST", "/api/keep", {"last": last})

    def start_with(self, last=True):
        self.assertEqual(self.choose(last), (200, {"ok": True}))
        self.assertEqual(self.begin()[0], 200)

    def next(self, ends="exited 1", log="", leaves=(SKIP,)):
        """How AIO's next backup ends."""
        self.held["next"] = {"ends": ends, "log": log, "leaves": leaves}
        self.save()

    def pause(self, **ends):
        self.next(**ends)
        self.start_with()
        return self.ended("paused")


class LastBackup(Backed):
    def went(self, start):
        """Where the first call that starts so is, among all."""
        return next(i for i, call in enumerate(self.calls()) if call.startswith(start))

    def last_row(self):
        rows = self.browser.get("/api/review")[1]["rows"]
        self.assertEqual(rows[0]["label"], "Última copia")
        return rows[0]["value"]

    def assert_waits_with_nothing_changed(self, shown):
        """The address, the files, the backups and AIO's list of them are as they were, and the database runs."""
        self.assertEqual(shown["steps"][0], {"label": STEP, "state": "failed"})
        self.assertEqual(self.asked, [])
        self.assertEqual(self.everything(), self.before)
        self.assertIn("2026-12-27", (self.dir / ARCHIVES).read_text())
        self.assertEqual(self.docker()["containers"][DATABASE][1], "running")
        self.assertEqual(
            self.docker()["containers"]["nextcloud-aio-caddy"][1], "exited"
        )
        self.assert_nothing_removed()

    # --- What the page offers

    def test_it_is_offered_ticked_and_the_answer_is_remembered(self):
        browser = self.person()
        self.assertIs(browser.get("/api/keep")[1]["last"], True)
        self.choose(False)
        self.assertIs(self.browser.get("/api/keep")[1]["last"], False)
        self.assertEqual(self.last_row(), "No se hace. Última copia: hoy a las 02:24.")
        self.write(ARCHIVES, "roto")
        self.assertEqual(self.last_row(), "No se hace.")
        self.choose(True)
        self.assertEqual(self.last_row(), "Se hace primero, antes de quitar nada.")

    def test_it_is_not_offered_without_a_destination_or_with_a_suite_that_is_down(self):
        self.configure(borg_backup_host_location="")
        self.assertIsNone(self.person().get("/api/keep")[1]["last"])
        self.choose(True)
        self.assertIn("No se hace.", self.last_row())
        self.configure(borg_backup_host_location="", borg_remote_repo=REMOTE)
        self.assertIs(self.person().get("/api/keep")[1]["last"], True)
        self.write("status", "")
        self.assertIsNone(self.person().get("/api/keep")[1]["last"])

    def test_the_page_says_that_the_recordings_are_in_no_backup(self):
        text = " ".join(self.person().get("/keep.html")[1].decode().split())
        self.assertIn(
            "Las grabaciones de «IA» no están en las copias: solo en los archivos.",
            text,
        )

    # --- The step

    def test_it_is_the_first_step_once_the_suite_is_closed(self):
        self.start_with()
        shown = self.ended()
        self.assertEqual(
            [step["label"] for step in shown["steps"]][:2], [STEP, RELEASE]
        )
        self.assertEqual({step["state"] for step in shown["steps"]}, {"green"})
        order = [
            self.went(call)
            for call in (
                "docker stop",
                "docker run",
                "docker wait noche+",
                f"docker start {DATABASE}",
                f"docker exec {DATABASE} pg_isready",
                f"docker exec {DATABASE} bash",
            )
        ]
        self.assertEqual(order, sorted(order))
        self.assertIn("nextcloud-aio-nextcloud", self.calls()[order[0]])
        self.assertEqual(
            [line["text"] for line in shown["log"]][:3],
            [
                "La suite se cerró para el personal.",
                "Haciendo la última copia de seguridad.",
                "La última copia terminó sin errores.",
            ],
        )
        self.assertIn("- Copias de seguridad, 3: copias", self.report()["file"])

    def test_unticked_there_is_none(self):
        self.start_with(last=False)
        shown = self.ended()
        self.assertEqual(shown["steps"][0]["label"], RELEASE)
        self.assertNotIn(STEP, [step["label"] for step in shown["steps"]])
        self.assertFalse([c for c in self.calls() if c.startswith("docker run")])

    def test_a_release_without_the_turn_makes_it_with_its_mastercontainer_stopped(self):
        (self.dir / "suite-back.sh").unlink()  # v1.4.0's image has none
        self.start_with()
        self.ended()
        calls = self.calls()
        self.assertIn(MASTER, calls[self.went("docker stop")])
        self.assertIn(f"--volumes-from {MASTER}", calls[self.went("docker run")])
        self.assertLess(self.went("docker stop"), self.went("docker run"))

    def test_a_database_that_is_slow_to_answer_is_waited_for(self):
        self.write("slow", "")
        with mock.patch(f"{STAGE}.LOOK", 0.01):
            self.start_with()
            self.ended()
        self.assertFalse((self.dir / "slow").exists())

    def test_a_suite_that_nothing_kept_closed_during_the_backup_is_not_uninstalled(
        self,
    ):
        real = sys.modules[STAGE].back_up

        def back_up(work):
            real(work)
            work.turn.kill()  # as when the mastercontainer starts again
            work.turn.wait(30)

        with mock.patch(f"{STAGE}.back_up", back_up):
            self.start_with()
            why = self.ended("stopped")["why"]
        self.assertEqual(why, f"{run.REOPENED} {run.BACK}")
        self.assertEqual(self.everything(), self.before)

    # --- One that fails

    def test_one_that_fails_pauses_the_uninstall_and_says_why(self):
        unwritable = (
            f"No se pudo escribir en {self.backups}, donde se guardan las copias. Revisa su disco y sus "
            "permisos."
        )
        for log, why in (
            (
                "PermissionError: [Errno 1] Operation not permitted: '/mnt/borgbackup/borg/data/0/10'",
                unwritable,
            ),
            (
                "([Errno 30] Read-only file system: '/mnt/borgbackup/borg/lock.exclusive.t02fh1i1.tmp').",
                unwritable,
            ),
            (
                "Insufficient free space to complete transaction (required: 9.00 TB, available: 287.25 GB).",
                FULL,
            ),
            ("OSError: [Errno 28] No space left on device", FULL),
            ("The storage quota (1.00 TB) has been exceeded (1.02 TB).", FULL),
            (
                "PermissionError: [Errno 13] Permission denied: '/nextcloud_aio_volumes/x' SECRETO",
                ERROR,
            ),
        ):
            with self.subTest(log=log):
                shown = self.pause(log=log)
                self.assertEqual(
                    shown["question"],
                    {
                        "step": STEP,
                        "why": why,
                        "title": "Si sigues sin la última copia",
                        "text": WITHOUT,
                        "answers": [RETRY, GO_ON, CANCEL],
                    },
                )
                self.assertNotIn("SECRETO", json.dumps(shown))
                self.assert_waits_with_nothing_changed(shown)
                self.answer(CANCEL)
                self.ended("stopped")

    def test_another_computer_that_does_not_answer(self):
        self.configure(borg_backup_host_location="", borg_remote_repo=REMOTE)
        for log, why in (
            (
                "ssh: connect to host 10.0.0.9: Connection refused",
                (
                    "El otro computador no responde por SSH en 10.0.0.9, puerto 22. Revisa su nombre o dirección, su puerto "
                    "y que esté encendido y conectado, y vuelve a probar."
                ),
            ),
            (
                "Host key verification failed.",
                (
                    "El computador que responde en 10.0.0.9 no se identifica como antes, y la conexión se detuvo: podría ser "
                    "otro en su lugar. Pregunta a quien lo administra si lo cambió o lo reinstaló, y contacta a APS Conecta."
                ),
            ),
            (
                "borg: command not found",
                (
                    "El otro computador responde, pero no tiene Borg instalado para el usuario aps. Instala Borg en él y "
                    "vuelve a probar."
                ),
            ),
            ("Data integrity error", ERROR),
        ):
            with self.subTest(log=log):
                told = self.pause(log=log)["question"]["why"]
                self.answer(CANCEL)
                self.ended("stopped")
                self.assertEqual(told, why)

    def test_a_destination_that_is_gone_is_told_before_anything_is_run(self):
        self.archives()  # with a backup in the list the page would refuse before
        shutil.rmtree(self.backups)
        self.start_with()
        shown = self.ended("paused")
        self.assertIn("Revisa que su disco esté conectado", shown["question"]["why"])
        self.assertIn("Todavía no hay ninguna copia.", shown["question"]["text"])
        self.assertFalse([c for c in self.calls() if c.startswith("docker run")])
        self.assertFalse(self.backups.exists())

    def test_a_destination_that_goes_during_the_backup_is_told(self):
        def docker(real, verb, *_):
            if verb == "wait":
                self.backups.rename(self.dir / "desconectado")
            return real()

        with self.docker_through(docker):
            why = self.pause()["question"]["why"]
        self.assertIn(f"No se encuentra {self.backups}", why)

    def assert_a_disk_that_goes_is_told_and_nothing_is_lost(
        self, during, leaves, **ends
    ):
        """The disk with the backups goes at that call, and its mount point stays as a folder, with `leaves` in it."""
        gone = f"No se encuentra {self.backups}, donde están las copias de seguridad. Revisa que su disco esté conectado."

        def docker(real, verb, *_):
            if verb == during:
                self.backups.rename(self.dir / "desconectado")
                (self.backups / leaves).mkdir(parents=True)
            return real()

        with self.docker_through(docker):
            why = self.pause(**ends)["question"]["why"]
        self.answer(GO_ON)
        self.assertIn(gone, self.ended("stopped")["why"])
        self.assertEqual(why, gone)
        self.assertEqual(self.asked, [])
        self.assert_nothing_removed()

    def test_a_disk_that_goes_while_the_suite_closes_leaves_its_folder(self):
        self.assert_a_disk_that_goes_is_told_and_nothing_is_lost("stop", "")
        self.assertFalse([c for c in self.calls() if c.startswith("docker run")])

    def test_a_disk_that_goes_during_the_backup_leaves_its_folder(self):
        self.assert_a_disk_that_goes_is_told_and_nothing_is_lost(
            "wait",
            "borg",  # backupscript.sh makes it
            log="/mnt/borgbackup/borg is not a valid repository. Check repo config.",
        )

    def test_a_first_backup_goes_to_an_empty_folder(self):
        self.archives()
        shutil.rmtree(self.backups / "borg")

        def docker(real, verb, *_):
            if verb == "wait":
                self.repository(self.backups, "[repository]")
            return real()

        with self.docker_through(docker):
            self.start_with()
            shown = self.ended()
        self.assertEqual(shown["steps"][0], {"label": STEP, "state": "green"})
        self.assertIn("- Copias de seguridad, 1: copias", self.report()["file"])

    def test_one_that_never_ran_is_not_taken_for_an_old_one_that_ended_well(self):
        self.assertEqual(self.docker()["borg"], ["noche", "exited 0"])
        created = {"ends": "created 0", "log": "", "leaves": []}
        for step, stuck in ((None, []), (GOOD, ["run"]), (created, [])):
            with self.subTest(next=step, stuck=stuck):
                self.held |= {"next": step, "stuck": stuck}
                self.save()
                self.start_with()
                shown = self.ended("paused")
                self.assertEqual(
                    shown["question"]["why"],
                    "La copia no llegó a empezar. Revisa el registro con: journalctl -u aps-uninstall",
                )
                self.assert_waits_with_nothing_changed(shown)
                self.answer(CANCEL)
                self.ended("stopped")

    def test_one_whose_container_aio_removed_and_did_not_make_again_never_ran(self):
        def docker(real, verb, *_):
            made = real()
            if verb == "run":
                held = self.docker()
                del held["containers"]["nextcloud-aio-borgbackup"]
                self.write("docker.json", json.dumps(held))
            return made

        self.held["next"] = None
        self.save()
        with self.docker_through(docker):
            self.start_with()
            why = self.ended("paused")["question"]["why"]
        self.assertIn("La copia no llegó a empezar.", why)
        self.assertFalse([c for c in self.calls() if c.startswith("docker wait")])

    def test_what_a_backup_that_was_cut_leaves_does_not_keep_the_suite_closed(self):
        """The database waits for `backup-is-running` to go (Containers/postgresql/start.sh)."""
        shown = self.pause(ends="exited 137", leaves=(SKIP, RUNNING))
        self.assert_waits_with_nothing_changed(shown)
        self.assertFalse((self.dir / RUNNING).exists())

    def test_a_mark_that_was_there_before_stays(self):
        self.write(SKIP, "")
        self.pause()
        self.assertTrue((self.dir / SKIP).exists())

    # --- What the person answers

    def test_retrying_makes_another_one(self):
        self.pause()
        self.answer(RETRY)
        self.assertEqual(self.ended("paused")["steps"][0]["state"], "failed")
        self.write("docker.json", json.dumps({**self.docker(), "next": GOOD}))
        self.answer(RETRY)
        self.assertEqual(self.ended()["steps"][0], {"label": STEP, "state": "green"})
        self.assertIn("docker wait noche+++", self.calls())

    def test_going_on_without_it_uninstalls_and_keeps_the_earlier_backups(self):
        self.pause()
        self.answer(GO_ON)
        self.assertEqual(self.ended()["steps"][0], {"label": STEP, "state": "failed"})
        kept = self.dir / "srv" / FOLDER
        self.assertTrue((kept / "copias/borg/config").exists())
        self.assertIn("- Copias de seguridad, 2: copias", self.report()["file"])
        self.assertFalse((self.disk / FOLDER / "archivos/skip.update").exists())

    def test_going_on_with_the_backups_disk_gone_does_not_lose_their_key(self):
        """AIO empties its list of backups when it cannot read them, and they would pass for none."""
        self.pause()
        self.backups.rename(self.dir / "desconectado")
        self.answer(GO_ON)
        why = self.ended("stopped")["why"]
        self.assertIn("Revisa que su disco esté conectado", why)
        self.assertEqual(self.asked, [])
        self.assert_nothing_removed()

    def test_cancelling_opens_the_suite_again_with_all_that_the_backup_stopped(self):
        self.pause()
        self.answer(CANCEL)
        why = self.ended("stopped")["why"]
        self.assertEqual(why, f"Cancelaste la desinstalación. {run.BACK}")
        self.assertEqual(self.docker()["containers"], self.held["containers"])
        self.assertEqual(self.everything(), self.before)
        starts = [c for c in self.calls() if c.startswith("docker start")]
        self.assertEqual(starts[0], f"docker start {DATABASE}")
        self.assertIn("nextcloud-aio-nextcloud", starts[-1])
        self.assert_the_turn_is_free()

    def test_cancelling_starts_a_database_that_did_not_start_after_the_backup(self):
        refusals = [suite.Unreachable("no arranca")]

        def docker(real, *command):
            if command == ("start", DATABASE) and refusals:
                raise refusals.pop()
            return real()

        with self.docker_through(docker):
            self.start_with()
            self.assertEqual(self.ended("paused")["question"]["why"], "no arranca")
            self.assertEqual(self.docker()["containers"][DATABASE][1], "exited")
            self.answer(CANCEL)
            self.ended("stopped")
        self.assertEqual(self.docker()["containers"], self.held["containers"])

    # --- One that hangs

    def stop_one_that_hangs(self, hangs):
        """What the page shows once the person stopped it."""
        ours = (MAKER, suite.BORGBACKUP)
        self.write("calls", "")
        waits, goes_on = threading.Event(), threading.Event()

        def docker(call, *command):
            if command[0] == "run" and hangs == "run":
                waits.set()
                goes_on.wait(30)
                raise suite.Unreachable()
            if command[0] == "wait":
                waits.set()
                goes_on.wait(30)
            try:
                return call()
            finally:  # what hangs ends once its container did
                # that of the run is not there once Borg runs
                ends = {"run": "rm", "wait": "stop"}[hangs]
                if command[0] == ends and command[-1] in ours:
                    goes_on.set()

        self.next(ends="exited 143")
        with self.docker_through(docker):
            self.start_with()
            self.assertTrue(waits.wait(30))
            self.assertTrue(self.browser.get("/api/progress")[1]["copying"])
            self.assertEqual(self.stop_backup(), 200)
            return self.ended("paused")

    def test_the_person_stops_a_backup_that_hangs(self):
        for hangs in ("run", "wait"):
            with (
                self.subTest(hangs=hangs),
                mock.patch.object(last_backup, "unlock") as unlock,
            ):
                shown = self.stop_one_that_hangs(hangs)
                self.assertEqual(shown["question"]["why"], "Detuviste la copia.")
                self.assertFalse(shown["copying"])
                self.assertEqual(self.stop_backup(), 409)
                stop = "docker stop --time 60 nextcloud-aio-borgbackup"
                self.assertIn(stop, self.calls())
                # Borg was killed with its container, and its lock stayed
                unlock.assert_called_once_with(str(self.backups), "", KEY)
                self.assertEqual(self.everything(), self.before)
                self.answer(CANCEL)
                self.ended("stopped")

    @mock.patch.object(last_backup, "unlock")
    def test_retrying_after_a_stop_makes_the_backup(self, _):
        self.stop_one_that_hangs("wait")
        self.write("docker.json", json.dumps({**self.docker(), "next": GOOD}))
        self.answer(RETRY)
        self.assertEqual(self.ended()["steps"][0], {"label": STEP, "state": "green"})
        self.assertTrue(self.report()["clean"])

    @mock.patch.object(last_backup, "unlock")
    def test_a_backup_that_docker_does_not_stop_keeps_its_lock(self, unlock):
        started, goes_on = threading.Event(), threading.Event()

        def docker(call, *command):
            if command[0] == "stop" and command[-1] == suite.BORGBACKUP:
                raise suite.Unreachable()
            try:
                return call()
            finally:
                if command[0] == "run":  # AIO's script, once it started Borg
                    started.set()
                    goes_on.wait(30)
                if command[0] == "rm" and command[-1] == MAKER:
                    goes_on.set()

        with self.docker_through(docker):
            self.start_with()
            self.assertTrue(started.wait(30))
            self.assertEqual(self.stop_backup(), 200)
            self.ended("paused")
            borg = self.docker()["containers"][suite.BORGBACKUP]
            self.assertEqual(borg[1], "running")
            unlock.assert_not_called()
            self.answer(CANCEL)
            self.ended("stopped")

    def stop_backup(self):
        return self.browser.request("POST", "/api/stop-backup", {})[0]

    def test_aios_script_has_a_limit_that_its_container_obeys(self):
        self.start_with()
        self.ended()
        [ran] = [call for call in self.calls() if call.startswith("docker run")]
        self.assertIn("--entrypoint sh", ran)
        self.assertIn("timeout -s KILL", ran)

    def test_a_database_that_does_not_come_back_is_kept_as_it_is(self):
        self.held["tables"] = "pg_dump: error"
        self.save()
        with mock.patch(f"{STAGE}.ANSWERS", 0):
            self.start_with()
            self.ended()
        kept = self.dir / "srv" / FOLDER / "base-de-datos/pg"
        self.assertEqual(kept.read_text(), "tablas")

    def test_neither_the_pause_nor_the_journal_tells_the_key(self):
        with mock.patch("sys.stdout") as out, mock.patch("sys.stderr") as err:
            shown = self.pause(log=f"BORG_PASSPHRASE={KEY}")
        self.assertNotIn(KEY, f"{shown} {out.mock_calls} {err.mock_calls}")


GOOD = {"ends": "exited 0", "log": "", "leaves": []}


if __name__ == "__main__":
    unittest.main()
