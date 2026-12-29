# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""An uninstall that is cut and goes on, through the page's HTTP API (seam 4), over test_removal.py's fake server: the
power goes before or after one of its changes, and the server starts again with what was on its disk."""

import contextlib
import http.client
import json
import os
import re
import shutil
import sys
import threading
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "provisionador")]
import borg
import keep
import machine
import memory
import names
import run
import suite
from stages import close, last_backup
from test_added import Added
from test_disks import Disks
from test_last_backup import Backed
from test_removal import (
    CANCEL,
    FOLDER,
    GO_ON,
    KEY,
    MASTER,
    RETRY,
    Removal,
    refusal,
    tree,
)
from test_uninstall import NAME

SUITE = "nextcloud-aio-"
# What a command that changes the server starts with; the rest only asks.
CHANGES = (
    *("docker update", "docker stop", "docker start", "docker run", "docker rm"),
    *("docker volume rm", "docker network rm", "docker image rm"),
    *("systemctl disable", "systemctl enable", "systemctl start", "systemctl stop"),
    *("umount", "chattr"),
)


class Cut(BaseException):
    """The power is gone: no code of the uninstall's runs after it."""


class Power:
    """The server's power, which goes at one change of one step: `when` is «before» its first or «after» its last."""

    def __init__(self, test, step, when):
        self.test, self.step, self.when = test, step, when
        self.gone, self.changes = False, 0

    def through(self, real, changes=lambda *_: True):
        def call(*given, **named):
            if threading.current_thread().name != "uninstall":
                return real(*given, **named)
            if self.gone:
                raise Cut
            here = self.test.app.work.at == self.step and changes(*given)
            self.changes += bool(here)
            number = self.changes  # what it does inside counts too
            if here and self.when == "before":
                self.gone = True
                raise Cut
            try:
                made = real(*given, **named)
            except OSError:  # it changed nothing
                self.changes -= bool(here)
                raise
            if here and self.when == number:
                self.gone = True
                raise Cut
            return made

        return call

    def __enter__(self):
        def changes(*command):
            purges = command[0] == "bash" and command[2] == "purge"
            return purges or " ".join(command[:3]).startswith(CHANGES)

        self.patches = [
            mock.patch.object(suite, "host", self.through(suite.host, changes)),
            mock.patch.object(memory, "save", self.through(memory.save, lambda _: 0)),
            mock.patch.object(memory, "leave", self.through(memory.leave)),
            mock.patch.object(suite.Suite, "free", self.through(suite.Suite.free)),
            *(
                mock.patch.object(os, name, self.through(getattr(os, name)))
                for name in ("rename", "unlink", "rmdir")
            ),
            mock.patch.object(shutil, "rmtree", self.through(shutil.rmtree)),
            mock.patch.object(threading, "excepthook", lambda _: None),
        ]
        for patch in self.patches:
            patch.start()
        return self

    def __exit__(self, *_):
        for patch in reversed(self.patches):
            patch.stop()


class Cuts:
    """What a test of a Removal does with the power."""

    whole = None  # what an uninstall that nobody cut leaves, and what it removed

    def setUp(self):
        self.threads = {*threading.enumerate()}  # an earlier test's may wait yet
        super().setUp()

    def start_it(self):
        self.assertEqual(self.begin()[0], 200)

    def old_data(self):
        """In a folder that goes whole: backups from before the destination changed, and what an earlier uninstall kept."""
        self.repository(names.FOLDERS[0] / "copias", "[repository]")
        earlier = names.FOLDERS[0] / "conservado-2026-01-02-otro/copias"
        self.repository(earlier, "[repository]")

    def cut(self, step, when):
        """Starts it and has the power go there; whether it went."""
        with Power(self, step, when) as power:
            self.start_it()
            self.join()
        self.power_is_back()
        return power

    def join(self):
        for thread in {*threading.enumerate()} - self.threads:
            if thread.name == "uninstall":
                thread.join(60)
                self.assertFalse(thread.is_alive())

    @contextlib.contextmanager
    def cut_as_it_calls(self, holder, name):
        with (
            mock.patch.object(holder, name, side_effect=Cut),
            mock.patch.object(threading, "excepthook", lambda _: None),
        ):
            yield
            self.join()

    def power_is_back(self):
        """The server's disk as it was, its processes gone, and the containers that Docker starts by itself."""
        for holder in (self.app.work.turn, self.app.work.front):
            if holder:
                holder.kill()
                holder.communicate()
        self.server.shutdown()
        shutil.rmtree(self.dir / "state")
        (self.dir / "removing").unlink(missing_ok=True)
        held = self.docker()
        for name, about in held["containers"].items():
            policy = held["policies"].get(name, "unless-stopped")
            if policy == "always" or (policy, about[1]) == (
                "unless-stopped",
                "running",
            ):
                about[1] = "running"
            else:
                about[1] = "exited"
        self.write("docker.json", json.dumps(held))
        self.start()

    def goes_on(self, status="done"):
        self.browser = self.person()
        self.assertEqual(self.browser.get("/api/state")[1]["step"], "progress")
        return self.ended(status)

    def outcome(self):
        """All that is left on the server and what the report says, wherever the test's folder is."""

        def anywhere(told):
            told = json.dumps(told).replace(str(self.dir), "@")
            # a last backup that was cut may be there too, beside the one made in its place
            return json.loads(re.sub(r"Copias de seguridad, [34]\b", "Copias", told))

        report = self.report()
        everything = {
            folder: {
                path: text.decode() if text else None
                for path, text in there.items()
                if not path.endswith(("LEEME.txt", "informe.txt"))  # with the hour
            }
            for folder, there in self.everything().items()
        }
        packages = json.loads((self.dir / "packages.json").read_text())
        docker = self.docker()
        del docker["policies"], docker["borg"], docker["next"]
        return anywhere(
            [
                *(report["sections"], report["clean"], report["kept"]),
                *(everything, docker, packages),
            ]
        )

    def removals(self):
        """Each command that removed something, by its words."""
        goes = (" rm ", "disable --now", "umount", " purge")
        return {
            call.replace(str(self.dir), "@")
            for call in self.calls()
            if any(word in call for word in goes)
            and not any(word in call for word in (last_backup.MAKER, " -s purge"))
        }

    def uncut(self):
        if not self.whole:
            other = type(self)("uncut")
            other.setUp()
            other.start_it()
            other.ended()
            type(self).whole = other.outcome(), other.removals()
            other.doCleanups()
        return self.whole

    def assert_ends_as_if_nobody_cut_it(self, step, when):
        outcome, removals = self.uncut()
        self.assertTrue(self.cut(step, when).gone, "the step makes fewer changes")
        self.assertTrue(memory.there())
        held = self.docker()["containers"]
        up = {name for name in held if held[name][1] == "running"}
        if step != "stages.close":  # a half removed suite does not open by itself
            self.assertFalse({name for name in up if name.startswith(SUITE)})
        asked = len(self.asked)
        self.goes_on()
        self.assertEqual(self.outcome(), outcome)
        self.assertLessEqual(self.removals(), removals)
        if step not in ("stages.close", "stages.last_backup", "stages.release"):
            self.assertEqual(len(self.asked), asked)  # the address is released once
        self.assertTrue((names.HALF_WAY / memory.LAST).exists())


def at_every_step(**moments):
    """The tests of a class, one for each moment of each step where the power goes: «before» its first change or after so
    many of them."""

    def add(case):
        for step, those in moments.items():
            for when in those:

                def test(self, step=f"stages.{step}", when=when):
                    self.assert_ends_as_if_nobody_cut_it(step, when)

                setattr(case, f"test_{step}_{when}", test)
        return case

    return add


class CutUninstall(Cuts, Backed):
    def setUp(self):
        super().setUp()
        # with these its container does not empty the database's folder as it starts
        self.write("docker/volumes/nextcloud_aio_database/_data/PG_VERSION", "17")
        dump = "docker/volumes/nextcloud_aio_database_dump/_data"
        self.write(f"{dump}/initial-cleanup-done", "")
        self.before = self.everything()

    def start_it(self):
        self.start_with()


@at_every_step(
    close=("before", 1, 2, 3),
    last_backup=("before", 1),
    release=("before", 1),
    set_aside=("before", 1, 2, 3),
    remove_suite=("before", 1, 5),
    remove_services=("before", 1, 2, 4),
    remove_entrance=("before", 1, 2, 3, 4),
    look_again=("before", 1),
)
class WithKeptData(CutUninstall):
    """A last backup is made, and the files, the database and the backups are kept."""

    def setUp(self):
        super().setUp()
        self.old_data()


@at_every_step(
    release=("before", 1),
    delete=("before", 1, 2),
    remove_suite=(1, 7),
    release_disks=("before", 1, 2),
    remove_services=(1,),
    remove_entrance=(2,),
    remove_added=("before", 1, 2, 3),
)
class WithNothingKept(Cuts, Disks, Added):
    """The files and the backups are deleted, and the suite's disks, Docker and the packages that came with it go."""

    def setUp(self):
        super().setUp()
        self.old_data()

    def start_it(self):
        both = (keep.FILES, keep.BACKUPS)
        self.choose(*both)
        self.assertEqual(self.press(**dict.fromkeys(both, "Eliminar"))[0], 200)

    def test_docker_that_somebody_installed_after_the_cut_stays(self):
        docker = self.dir / "bin/docker"
        works = docker.read_text()
        self.cut("stages.remove_added", 2)
        docker.write_text(works)
        held = json.loads((self.dir / "packages.json").read_text())
        self.assertNotIn("docker-ce", held["packages"])
        self.packages = held
        self.package("docker-ce", asked=True)
        (names.DOCKER_FOLDERS[0]).mkdir(exist_ok=True)
        self.goes_on()
        self.assertIn("docker-ce", self.there())
        self.assertTrue(names.DOCKER_FOLDERS[0].exists())
        self.assertIn("ya no es el que instaló la suite", self.report()["file"])
        self.assertTrue(self.report()["clean"])


class GoesOn(CutUninstall):
    MOVES, REMOVES = "stages.set_aside", "stages.remove_suite"

    def test_nothing_goes_on_until_somebody_opens_the_link(self):
        self.cut(self.REMOVES, 1)
        held = self.docker()
        self.link()
        self.assertIsNone(self.app.work)
        self.assertEqual(self.docker(), held)
        self.goes_on()

    def test_what_it_remembers_has_no_key_no_password_and_no_typed_word(self):
        self.cut(self.REMOVES, "before")
        held = (names.HALF_WAY / memory.FILE).read_bytes()
        for secret in (KEY, "SECRET", "Clave1234", "Desinstalar"):
            self.assertNotIn(secret.encode(), held)
        self.assertEqual(names.HALF_WAY.stat().st_mode & 0o777, 0o700)
        code = names.HALF_WAY / "uninstall"
        self.assertTrue((code / "open.sh").exists())
        self.assertEqual([f for f in code.rglob("*") if f.name[:5] == "test_"], [])

    def test_it_is_forgotten_once_the_suite_is_as_it_was(self):
        self.next(leaves=[])
        self.start_with()
        self.ended("paused")
        self.assertTrue(memory.there())
        self.answer(CANCEL)
        self.ended("stopped")
        self.held["borg"] = self.docker()["borg"]  # the one that failed
        self.assert_nothing_changed(self.before)

    def test_a_return_that_was_cut_goes_on_returning(self):
        self.configure(secrets={})
        self.before = self.everything()
        with self.cut_as_it_calls(run.Work, "take_back"):
            self.start_with(last=False)
        self.power_is_back()
        why = self.goes_on("stopped")["why"]
        self.assertIn("No se encontró la clave", why)
        self.assertIn(run.BACK, why)
        self.assert_nothing_changed(self.before)

    def test_one_that_is_cut_before_anything_is_for_good_can_be_cancelled(self):
        self.next(leaves=[])
        self.cut("stages.last_backup", 2)
        self.goes_on("paused")
        self.answer(CANCEL)
        self.ended("stopped")
        self.held["borg"] = self.docker()["borg"]
        self.assert_nothing_changed(self.before)

    def test_a_disk_without_room_for_its_memory_leaves_all_as_it_was(self):
        with mock.patch.object(memory, "write", side_effect=OSError(28, "No space")):
            self.choose(False)
            status, told = self.begin()
        self.assertEqual(status, 409)
        self.assertIn("Libera espacio", told["error"])
        self.assert_nothing_changed(self.before)

    def test_another_aio_that_came_meanwhile_is_not_touched(self):
        self.cut(self.REMOVES, 1)
        held = self.docker()
        self.assertNotIn(MASTER, held["containers"])
        held["containers"][MASTER] = ["ghcr.io/nextcloud-releases/all-in-one", "exited"]
        held["ids"][MASTER] = "otra"
        self.write("docker.json", json.dumps(held))
        shown = self.goes_on("paused")
        self.assertIn("otra instalación", shown["question"]["why"])
        self.assertEqual(shown["question"]["answers"], [RETRY])
        self.assertTrue(shown["final"])
        self.assertEqual(self.docker(), held)
        del held["containers"][MASTER]
        self.write("docker.json", json.dumps(held))
        self.answer(RETRY)
        self.ended()
        self.assertTrue(self.report()["clean"])

    def test_what_is_kept_on_a_disk_that_did_not_come_back_waits_for_it(self):
        self.cut(self.REMOVES, 2)
        held, away = self.docker(), self.dir / "away"
        os.rename(self.disk / FOLDER, away)
        shown = self.goes_on("paused")
        self.assertIn("No se encuentra", shown["question"]["why"])
        self.assertEqual(shown["question"]["answers"], [RETRY])
        self.assertEqual(self.docker(), held)
        os.rename(away, self.disk / FOLDER)
        self.answer(RETRY)
        self.ended()
        self.assertTrue(self.report()["clean"])

    def test_going_on_without_a_backup_is_not_asked_again(self):
        self.next()
        self.start_with()
        self.ended("paused")
        with Power(self, "stages.release", "before"):
            self.answer(last_backup.GO_ON)
            self.join()
        self.power_is_back()
        self.goes_on()
        self.assertTrue(self.report()["clean"])

    def test_borg_frees_its_repository_from_the_backup_that_was_cut(self):
        self.cut("stages.last_backup", 2)
        with mock.patch.object(last_backup, "unlock") as unlock:
            self.goes_on()
        unlock.assert_called_once_with(str(self.backups), "", KEY)
        self.assertFalse(
            [call for call in self.calls() if KEY in call], "the key is in a command"
        )


class Address(CutUninstall):
    """The name service may have released the address when its answer is lost."""

    OFFLINE = staticmethod(lambda: urllib.error.URLError("no route"))

    def start_it(self):
        self.start_with(last=False)

    def cut_while_it_is_released(self):
        with self.cut_as_it_calls(suite.Suite, "free"):
            self.start_it()
        self.power_is_back()

    def test_an_answer_that_is_lost_does_not_offer_to_open_the_suite(self):
        self.names = lambda: TimeoutError("timed out")
        self.start_it()
        shown = self.ended("paused")
        self.assertIn("no confirmó", shown["question"]["why"])
        self.assertIn("No se sabe si", shown["question"]["text"])
        self.assertEqual(shown["question"]["answers"], [RETRY, GO_ON])
        self.answer(GO_ON)
        self.ended()
        self.assertIn(f"La dirección {NAME}: No se sabe si", self.report()["file"])

    def test_a_server_error_is_no_answer_either(self):
        self.names = lambda: refusal(502)
        self.start_it()
        self.assertNotIn(CANCEL, self.ended("paused")["question"]["answers"])
        self.names = lambda: refusal(401)  # it had released it
        self.answer(RETRY)
        self.ended()
        self.assertIn(f"La dirección {NAME}: Libre", self.report()["file"])

    def test_a_cut_before_the_answer_ends_with_the_address_free(self):
        self.names = lambda: refusal(401)  # as after a release
        self.cut_while_it_is_released()
        self.goes_on()
        self.assertIn(f"La dirección {NAME}: Libre", self.report()["file"])

    def test_an_answer_that_is_cut_does_not_offer_it_either(self):
        self.names = lambda: http.client.IncompleteRead(b"{")
        self.start_it()
        question = self.ended("paused")["question"]
        self.assertIn("no confirmó", question["why"])
        self.assertEqual(question["answers"], [RETRY, GO_ON])
        self.answer(GO_ON)
        self.ended()

    def test_a_cut_before_the_answer_does_not_offer_to_open_the_suite(self):
        self.cut_while_it_is_released()
        self.names = self.OFFLINE
        question = self.goes_on("paused")["question"]
        self.assertEqual(question["answers"], [RETRY, GO_ON])
        self.answer(GO_ON)
        self.ended()

    def test_after_a_cut_before_the_answer_what_fails_does_not_open_the_suite(self):
        self.cut_while_it_is_released()
        self.write("calls", "")
        with mock.patch.object(close, "run", side_effect=machine.Stop("No se pudo.")):
            self.goes_on()
        started = {
            name
            for call in self.calls()
            if call.startswith("docker start")
            for name in call.split()[2:]
        }
        self.assertLessEqual(started, {close.DATABASE})

    def test_a_cut_after_a_request_that_never_left_can_be_cancelled(self):
        self.names = self.OFFLINE
        with Power(self, "stages.release", None) as power:
            self.start_it()
            self.ended("paused")
            power.gone = True
            self.answer(RETRY)  # its thread ends
            self.join()
        self.power_is_back()
        question = self.goes_on("paused")["question"]
        self.assertEqual(question["answers"], [RETRY, GO_ON, CANCEL])
        self.answer(CANCEL)
        self.ended("stopped")
        self.assert_nothing_changed(self.before)


class Remote(unittest.TestCase):
    """The backups on another computer, whose deletion was cut."""

    def deleted(self, answers, again=True):
        """What Borg was asked, which gives these answers in turn."""
        asked = []

        def ask(_, *command, **__):
            asked.append(command[5])
            return answers.pop(0)

        # no release is installed where the tests run
        made = {"__init__": lambda *_: None, "borg": ask}
        with mock.patch.multiple(borg.Borg, **made):
            borg.delete_there("ssh://aps@10.0.0.9:22/copias", KEY, again)
        return asked

    EMPTY = "Repository /copias does not exist."

    def test_one_that_had_ended_counts_as_gone(self):
        self.assertEqual(self.deleted([None, self.EMPTY]), ["break-lock", "list"])

    def test_one_half_way_is_ended(self):
        asked = self.deleted([None, None, None, None, self.EMPTY])
        self.assertEqual(asked, ["break-lock", "list", "list", "delete", "list"])

    def test_one_that_was_not_cut_still_tells_that_there_were_none(self):
        with self.assertRaisesRegex(machine.Stays, "en su carpeta no hay copias"):
            self.deleted([self.EMPTY], again=False)


class Databases(Cuts, Removal):
    def test_one_kept_as_it_is_is_not_lost_by_a_cut_between_its_moves(self):
        """The second look would find an empty folder in its place."""
        export = "docker/volumes/nextcloud_aio_database_dump/_data"
        self.held["volumes"]["nextcloud_aio_database_dump"] = None
        self.held["tables"] = "pg_dump: error"
        (self.dir / export).mkdir(parents=True)
        self.write(f"{export}/database-dump.sql", "la de anoche")
        self.save()
        self.cut("stages.set_aside", 2)
        self.goes_on()
        kept = self.dir / "srv" / FOLDER
        [saved] = kept.glob("base-de-datos-*.sql")
        self.assertEqual(saved.read_text(), "la de anoche")
        self.assertEqual(tree(kept / "base-de-datos"), {"pg": b"tablas"})
        self.assertTrue((self.disk / FOLDER / "archivos/.ncdata").exists())


if __name__ == "__main__":
    unittest.main()
