# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The uninstall under way: it runs the steps of stages/ in a thread that no closed browser, lost session or
ended console stops, and holds what the page shows of it. Its log, which is the journal's too, tells no key and no
password. What it holds is also on the server's disk (memory.py): one that is cut goes on from the step where it was,
and each step can run a second time over what it had done."""

import os
import queue
import sys
import threading
import time
from datetime import datetime

import before
import front
import keep
import machine
import memory
import notes
import suite
import undo
from stages import (
    close,
    delete,
    last_backup,
    look_again,
    release,
    release_disks,
    remove_added,
    remove_entrance,
    remove_services,
    remove_suite,
    set_aside,
)

# The steps in the one order they run: what is kept is safe before anything goes.
ORDER = (
    close,
    last_backup,
    release,
    set_aside,
    delete,
    remove_suite,
    release_disks,
    remove_services,
    remove_entrance,
    remove_added,
    look_again,
)

RUNNING, STOPPED, DONE = "running", "stopped", "done"
# What the page shows of one that runs: it waits for an answer, or it opens the suite again.
PAUSED, RETURNING = "paused", "returning"
RETRY, CANCEL = "Reintentar", "Cancelar y volver a abrir la suite"
CANCELLED = "Cancelaste la desinstalación."
REOPENED = "Docker se reinició mientras tanto, así que la suite pudo volver a abrirse. Empieza la desinstalación de nuevo."
UNEXPECTED = (
    "El servidor no pudo hacerlo. Revisa el registro con: journalctl -u aps-uninstall."
)
BACK = "La suite vuelve a quedar como estaba."
NOT_BACK = "Una parte no pudo volver a como estaba. Ejecuta «sudo aps-conecta» en el servidor y avisa a APS Conecta."
IN_PLACE = (
    "Los archivos y las copias siguen donde estaban, y no se quitó nada de la suite."
)
CUT = "La desinstalación se cortó y sigue desde donde iba."
NEXT = "Qué hacer"
START_DOCKER = "Inicia Docker en el servidor con «sudo systemctl start docker» y presiona «Reintentar»."
OTHER_AIO = "Este servidor tiene ahora otra instalación de Nextcloud All-in-One, con los mismos nombres que la suite."
MOVE_IT = "La desinstalación no la toca. Avisa a APS Conecta antes de seguir."
LOST = "No se encuentra {}."
CONNECT = "Revisa que su disco esté conectado y presiona «Reintentar»."
OUT_OF_PLACE = "Una parte de los archivos o las copias no volvió a su lugar, y no se quitó nada de la suite. Avisa a APS Conecta."


def why(error):
    """What the person is told: an error that no code here wrote for a person goes to the journal alone."""
    told = isinstance(error, (machine.Stop, machine.Stays, suite.Unreachable))
    return str(error) if told and str(error) else UNEXPECTED


class Work:
    """`kept` is what the page asked of the sizes and the disks already; `marker`, the file that tells the one command
    and `sudo aps-conecta` that a removal is under way; `held`, what one that was cut remembers."""

    # what ends with the process; the rest is remembered
    HERE = (
        *("kept", "marker", "status", "ended", "turn", "front", "copying"),
        *("question", "answers", "resumed", "report"),
    )

    def __init__(self, kept, marker, held=None):
        self.kept, self.marker = kept, marker
        self.status, self.ended = RUNNING, None
        self.turn = None  # the process that holds the suite's turn
        self.front = None  # the one that has the suite's front say that it was closed
        self.copying = False  # the last backup is under way, and the person may stop it
        self.question, self.answers = None, queue.SimpleQueue()  # what a pause asks
        self.resumed = held is not None
        self.report = None
        if held:
            vars(kept).update(held.pop("kept"))
            vars(self).update(held)
            if self.unsure:  # the address may be free: the suite is not opened again
                self.final = True
        else:
            self.look_around(kept)

    def look_around(self, kept):
        """How it all is as the uninstall starts."""
        self.zone = before.zone(before.known(keep.settings) or {})
        self.centre, self.address = before.named(
            before.known(before.read, before.WIZARD)
        )
        self.installed = before.known(machine.installed)
        shown = before.known(machine.ids) or {}
        self.master = shown.get(suite.MASTERCONTAINER, "")
        self.why = ""
        self.delete = kept.delete  # what the person asked to delete as it started
        kept.connect_disks()
        # as it started: a disk's name goes with its mount
        self.disks = kept.suite_disks()
        skipped = {
            last_backup: not kept.last,
            delete: not self.delete,
            release_disks: not self.disks,
        }
        order = [step for step in ORDER if not skipped.get(step)]
        # nothing is set aside when both go: the step only makes the report's folder
        hidden = set_aside if len(self.delete) == 2 else None
        self.steps = {
            step.NAME: "" for step in order if step.NAME and step is not hidden
        }
        self.order = [step.__name__ for step in order]
        self.at = ""  # the step it is in
        self.log = []
        self.back = []  # what takes each change back: a function of undo.py, by its name, and what it is given
        self.changes = 0  # how many of them there were before that step
        self.final = False  # the suite cannot be as it was: its address is released or something is removed
        self.safe = False  # what is kept is where the report says: nothing is removed until then
        # taking the changes back, and whether each went back
        self.returning, self.whole = False, True
        self.marks = None  # what a last backup under way leaves if it fails (stages/last_backup.py)
        self.unsure = False  # the name service was asked to release the address, and its answer is not known
        self.skipped = set()  # the steps that the person went on without
        self.taken = False  # the address is not released: the person went on without it
        self.plan, self.places, self.things = None, {}, []  # what is kept, and where
        # whether the backups on another computer are being deleted, and whether they are
        self.going_there, self.gone_there = False, False
        self.foreign = []  # images that are not the suite's to remove
        # what the installed record names: why Docker stays, empty once it is gone, and whether nobody else used it; the
        # packages that went, those that go with the page and those that something else needs (added.plan)
        self.docker, self.unused = "Se queda en este servidor.", False
        self.going, self.last, self.needed = None, set(), {}
        # those that apt purged: one that is here after that is somebody else's
        self.purged = set()
        self.stayed = {}  # what a step could not remove, and why
        self.spared = {}  # what a step left on purpose (machine.Spared), and why
        self.left = {}  # what is on the server at the end, and why

    def reached(self, step):
        """Whether the uninstall got to that step, run or not."""
        listed = [one.__name__ for one in ORDER]
        return bool(self.at) and listed.index(self.at) >= listed.index(step.__name__)

    def settled(self):
        """Whether one that was cut may have changed more than what runs, so that nobody else can have the suite."""
        return self.resumed and (self.final or self.unsure or self.reached(set_aside))

    @property
    def folders(self):
        """Those of what is kept."""
        return [folder for folder in self.places.values() if folder.exists()]

    def held(self):
        """What is remembered."""
        held = {name: had for name, had in vars(self).items() if name not in self.HERE}
        return {**held, "kept": self.kept.told()}

    def remember(self):
        """On the disk, before each change: while nothing is for good, one that cannot be remembered is not made."""
        try:
            memory.save(self.held())
        except OSError as error:
            if not (self.final or self.safe or self.returning):
                raise
            print(f"memory: {error!r}", file=sys.stderr)

    # --- What a step does with it

    def say(self, text, instead=False):
        """A line of the log, `instead` of the last one when that one counted the same."""
        print(text, flush=True)
        if instead:
            self.log.pop()
        self.log.append({"time": f"{datetime.now(self.zone):%H:%M:%S}", "text": text})

    def undo(self, action, *given):
        """Remembers what takes the next change back, a function of undo.py."""
        self.back.append((action.__name__, given))
        self.remember()

    def keep(self, path, label, size=""):
        self.things.append({"path": path, "label": label, "size": size})

    def attempt(self, thing, action, *given, **named):
        """Removes one thing; one that stays is told and keeps nothing else from going."""
        if not self.safe:
            raise machine.Stop(machine.UNSAFE)
        if not self.final:
            self.final = True
            self.remember()
        self.stayed.pop(thing, None)
        self.spared.pop(thing, None)
        try:
            action(*given, **named)
        except machine.Spared as error:
            self.spared[thing] = str(error)
        except Exception as error:  # noqa: BLE001 the rest goes on
            print(f"{thing}: {error!r}", file=sys.stderr)
            self.stayed[thing] = why(error)

    def remove_all(self, kind, called, entrance=False):
        """Every thing of that kind that the suite has here (machine.KINDS), one by one: the Entrance's, or all others."""
        title, there, remove = machine.KINDS[kind]
        found = [name for name in there() if machine.of_entrance(name) == entrance]
        for number, name in enumerate(found, 1):
            self.attempt(title.format(name), remove, name)
            self.say(f"Quitando {called}: {number} de {len(found)}.", number > 1)

    def pause(self, step, error, title, text, go_on=None):
        """Waits, for as long as it takes, for what the person says of a step that failed: whether it is tried again or
        the uninstall goes on without it, the button `go_on`, if it can. `title` and `text` tell what going on means. To
        cancel stops the uninstall here, while the suite can still be as it was."""
        self.look(step, "failed")
        self.say(f"La desinstalación está en pausa: {why(error)}")
        self.marker.write_text("pausa", encoding="utf-8")  # as open.sh reads it
        self.question = {
            "step": step,
            "why": why(error),
            "title": title,
            "text": text,
            "answers": [
                RETRY,
                *([go_on] if go_on else []),
                *([] if self.final else [CANCEL]),
            ],
        }
        given = self.answers.get()
        if given == CANCEL:
            raise machine.Stop(CANCELLED)
        self.still_closed()
        self.look(step, RUNNING)
        if given == go_on:
            self.skipped.add(step)
            self.remember()
        return given == go_on

    def still_closed(self):
        """After a wait: without the suite's turn, somebody or something may have opened it."""
        if self.turn and self.turn.poll() is not None:
            raise machine.Stop(REOPENED)

    def give_turn(self):
        if self.turn:
            self.turn.communicate()
            self.turn = None

    # --- What runs them

    def start(self):
        """`memory.begin` has it already."""
        self.marker.touch()
        thread = threading.Thread(target=self.run, name="uninstall")
        thread.start()  # the page's process waits for it

    def run(self):
        whole = self.go_through()
        front.let_go(self)
        self.give_turn()
        if whole and self.report is None:  # the last look failed
            self.left = {**self.stayed, "La revisión final": "No se completó."}
            self.report = notes.report(self)
        try:
            self.leave_memory(whole)
        except OSError as error:  # the same command ends it then
            print(f"memory: {error!r}", file=sys.stderr)
        self.ended = time.time()
        self.status = DONE if whole else STOPPED
        self.marker.unlink(missing_ok=True)

    def leave_memory(self, whole):
        """What outlives the page: with the suite removed, what goes after it (packages.sh); otherwise nothing, for the
        uninstall starts anew."""
        if whole and self.safe:
            reports = [str(folder / notes.REPORT) for folder in self.folders]
            memory.leave([*sorted(self.last), *reports])
            return
        if whole:  # what stays of the suite starts with the server, as it did
            for name, given in self.back:
                if name in ("restart", "enable"):
                    before.known(getattr(undo, name), *given)
        memory.end()

    def go_through(self):
        """Runs the steps, those that are left of one that was cut; whether it got to the end."""
        known_as = {step.__name__: step for step in ORDER}
        order = [known_as[name] for name in self.order]
        if self.resumed:
            self.say(CUT)
            if self.returning:
                return self.go_back(self.why)
            try:
                self.pick_up()
            except machine.Stop as error:  # the person cancelled
                return self.go_back(str(error))
            order = order[self.order.index(self.at) if self.at else 0 :]
            if close not in order and not self.reached(release_disks):
                order.insert(0, close)  # what the server started again meanwhile
        return all(self.finish(step) for step in order)

    def pick_up(self):
        """Before one that was cut goes on, the server has what it needs, and the suite's names are the suite's yet."""
        for trouble in (self.other_suite, self.missing):
            while found := trouble():
                left = [
                    step.NAME for step in ORDER if self.steps.get(step.NAME) != "green"
                ]
                step = next(name for name in left if name in self.steps)
                self.pause(step, machine.Stop(found[0]), NEXT, found[1])
        if self.marks:
            last_backup.clear(self)

    def other_suite(self):
        if self.reached(remove_added):  # Docker may be gone already
            return None
        there = before.known(machine.ids)
        if there is None:
            return machine.SILENT, START_DOCKER
        found = there.get(suite.MASTERCONTAINER, self.master)
        return None if found == self.master else (OTHER_AIO, MOVE_IT)

    def missing(self):
        """What is kept, or is about to be, and is not there, as on a disk that did not come back with the server."""
        machine.connect_disks()
        gone = [thing["path"] for thing in self.things if not thing["path"].exists()]
        if not self.safe:
            things = self.plan.things() if self.plan else []
            gone = [
                thing.source
                for thing in things
                if not (thing.source.exists() or set_aside.moved(self, thing))
            ]
        return (LOST.format(gone[0]), CONNECT) if gone else None

    def finish(self, step):
        """Runs the step; whether the uninstall goes on after it."""
        stayed, changes = set(self.stayed), len(self.back)
        # one that was cut runs again as if it had not stopped, and what comes before it does not count as another
        again = self.resumed and self.at and (step is close or step.__name__ == self.at)
        failed = None
        self.look(step.NAME, RUNNING)
        try:
            if not again:
                os.sync()  # what the step before did, before it counts as done
                self.at, self.changes = step.__name__, changes
            self.remember()
            step.run(self)
        except Exception as error:  # noqa: BLE001 whatever fails, what is kept is safe
            print(f"{step.__name__}: {error!r}", file=sys.stderr)
            failed = why(error)
        short = failed or set(self.stayed) - stayed or step.NAME in self.skipped
        self.look(step.NAME, "failed" if short else "green")
        if failed and not self.final:
            return self.go_back(failed)
        if again and self.final and step is close:
            del self.back[changes:]  # the suite does not open again
        if failed and not self.safe and not self.why:
            place = IN_PLACE if self.take_back(self.changes) else OUT_OF_PLACE
            self.why = failed = f"{failed} {place}"
        if failed:
            self.say(f"No se completó un paso: {failed}")
        return True

    def go_back(self, failed):
        """Leaves the suite as it was; the uninstall does not go on."""
        if not self.returning:
            self.returning, self.why = True, failed
            self.say(f"No se desinstaló nada: {failed}")
            self.remember()
        told = BACK if self.take_back(0) else NOT_BACK
        self.why = f"{failed} {told}"
        self.say(told)
        return False

    def look(self, name, state):
        if name in self.steps:
            self.steps[name] = state

    def take_back(self, first):
        """Takes back every change from that one on, the last one first; whether all of them went back."""
        while len(self.back) > first:
            name, given = self.back[-1]
            try:
                getattr(undo, name)(*given)
            except Exception as error:  # noqa: BLE001 the rest is taken back too
                print(f"taking back, {name} {given}: {error!r}", file=sys.stderr)
                self.whole = False
            self.back.pop()
            self.remember()
        self.things = [thing for thing in self.things if thing["path"].exists()]
        return self.whole

    # --- What the page asks

    def progress(self):
        status, question = self.status, self.question
        if status == RUNNING and (question or self.returning):
            status = PAUSED if question else RETURNING
        steps = [{"label": name, "state": state} for name, state in self.steps.items()]
        return {
            "status": status,
            "why": self.why,
            "steps": steps,
            "question": question,
            "copying": self.copying,
            "final": self.final,
            "log": self.log,
        }

    def stop_backup(self):
        """Whether there was a last backup to stop."""
        if not self.copying:
            return False
        last_backup.stop(self)
        return True

    def answer(self, given):
        """Whether the pause takes the answer: one of its buttons, by its text, and only once."""
        if not self.question or given not in self.question["answers"]:
            return False
        self.question = None
        self.marker.write_text("", encoding="utf-8")
        self.answers.put(given)
        return True
