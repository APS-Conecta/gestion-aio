# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The uninstall under way: it runs the steps of stages/ in a thread that no closed browser, lost session or
ended console stops, and holds what the page shows of it. Its log, which is the journal's too, tells no key and no
password."""

import queue
import sys
import threading
import time
from datetime import datetime

import before
import front
import keep
import machine
import notes
import suite
from stages import (
    close,
    delete,
    last_backup,
    look_again,
    release,
    release_disks,
    remove_added,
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
OUT_OF_PLACE = "Una parte de los archivos o las copias no volvió a su lugar, y no se quitó nada de la suite. Avisa a APS Conecta."


def why(error):
    """What the person is told: an error that no code here wrote for a person goes to the journal alone."""
    told = isinstance(error, (machine.Stop, machine.Stays, suite.Unreachable))
    return str(error) if told and str(error) else UNEXPECTED


class Work:
    """`kept` is what the page asked of the sizes and the disks already; `marker`, the file that tells the one command
    and `sudo aps-conecta` that a removal is under way."""

    def __init__(self, kept, marker):
        self.kept, self.marker = kept, marker
        self.zone = before.zone(before.known(keep.settings) or {})
        self.centre, self.address = before.named(
            before.known(before.read, before.WIZARD)
        )
        self.installed = before.known(machine.installed)
        self.status, self.why, self.ended = RUNNING, "", None
        self.delete = kept.delete  # what the person asked to delete as it started
        kept.connect_disks()
        # as it started: a disk's name goes with its mount
        self.disks = kept.suite_disks()
        skipped = {
            last_backup: not kept.last,
            delete: not self.delete,
            release_disks: not self.disks,
        }
        self.order = [step for step in ORDER if not skipped.get(step)]
        # nothing is set aside when both go: the step only makes the report's folder
        hidden = set_aside if len(self.delete) == 2 else None
        self.steps = {
            step.NAME: "" for step in self.order if step.NAME and step is not hidden
        }
        self.log = []
        self.turn = None  # the process that holds the suite's turn
        self.front = None  # the one that has the suite's front say that it was closed
        self.back = []  # what takes each change back
        self.final = False  # the suite cannot be as it was: its address is released or something is removed
        self.safe = False  # what is kept is where the report says: nothing is removed until then
        self.returning = False
        self.question, self.answers = None, queue.SimpleQueue()  # what a pause asks
        self.copying = False  # the last backup is under way, and the person may stop it
        self.skipped = set()  # the steps that the person went on without
        self.taken = False  # the address is not released: the person went on without it
        self.plan, self.folders, self.things = None, [], []  # what is kept, and where
        self.gone_there = False  # whether the backups on another computer are deleted
        self.foreign = []  # images that are not the suite's to remove
        # what the installed record names: why Docker stays, empty once it is gone, and whether nobody else used it; the
        # packages that went, those that go with the page and those that something else needs (added.plan)
        self.docker, self.unused = "Se queda en este servidor.", False
        self.going, self.last, self.needed = None, set(), {}
        self.stayed = {}  # what a step could not remove, and why
        self.spared = {}  # what a step left on purpose, as somebody else needs it, and why
        self.left = {}  # what is on the server at the end, and why
        self.report = None

    # --- What a step does with it

    def say(self, text, instead=False):
        """A line of the log, `instead` of the last one when that one counted the same."""
        print(text, flush=True)
        if instead:
            self.log.pop()
        self.log.append({"time": f"{datetime.now(self.zone):%H:%M:%S}", "text": text})

    def undo(self, action, *given, **named):
        self.back.append((action, given, named))

    def keep(self, path, label, size=""):
        self.things.append({"path": path, "label": label, "size": size})

    def attempt(self, thing, action, *given, **named):
        """Removes one thing; one that stays is told and keeps nothing else from going."""
        if not self.safe:
            raise machine.Stop(machine.UNSAFE)
        self.final = True
        self.stayed.pop(thing, None)
        self.spared.pop(thing, None)
        try:
            action(*given, **named)
        except machine.Spared as error:
            self.spared[thing] = str(error)
        except Exception as error:  # noqa: BLE001 the rest goes on
            print(f"{thing}: {error!r}", file=sys.stderr)
            self.stayed[thing] = why(error)

    def remove_all(self, kind, called):
        """Every thing of that kind that the suite has here (machine.KINDS), one by one."""
        title, there, remove = machine.KINDS[kind]
        found = there()
        for number, name in enumerate(found, 1):
            self.attempt(title.format(name), remove, name)
            self.say(f"Quitando {called}: {number} de {len(found)}.", number > 1)

    def pause(self, step, error, title, text, go_on):
        """Waits, for as long as it takes, for what the person says of a step that failed while the suite can still be as
        it was: whether the uninstall goes on without it, the button `go_on`, or it is tried again. `title` and `text`
        tell what going on means. To cancel stops the uninstall here."""
        self.look(step, "failed")
        self.say(f"La desinstalación está en pausa: {why(error)}")
        self.marker.write_text("pausa", encoding="utf-8")  # as open.sh reads it
        self.question = {
            "step": step,
            "why": why(error),
            "title": title,
            "text": text,
            "answers": [RETRY, go_on, CANCEL],
        }
        given = self.answers.get()
        if given == CANCEL:
            raise machine.Stop(CANCELLED)
        self.still_closed()
        self.look(step, RUNNING)
        if given == go_on:
            self.skipped.add(step)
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
        self.marker.touch()
        threading.Thread(target=self.run).start()  # the page's process waits for it

    def run(self):
        whole = all(self.finish(step) for step in self.order)
        front.let_go(self)
        self.give_turn()
        if whole and self.report is None:  # the last look failed
            self.left = {**self.stayed, "La revisión final": "No se completó."}
            self.report = notes.report(self)
        if whole and self.last:  # for packages.sh, once this process ends
            reports = [str(folder / notes.REPORT) for folder in self.folders]
            lines = "\n".join([*sorted(self.last), *reports, ""])
            self.marker.with_name("last").write_text(lines, encoding="utf-8")
        self.ended = time.time()
        self.status = DONE if whole else STOPPED
        self.marker.unlink(missing_ok=True)

    def finish(self, step):
        """Runs the step; whether the uninstall goes on after it."""
        stayed, changes = set(self.stayed), len(self.back)
        self.look(step.NAME, RUNNING)
        failed = None
        try:
            step.run(self)
        except Exception as error:  # noqa: BLE001 whatever fails, what is kept is safe
            print(f"{step.__name__}: {error!r}", file=sys.stderr)
            failed = why(error)
        short = failed or set(self.stayed) - stayed or step.NAME in self.skipped
        self.look(step.NAME, "failed" if short else "green")
        if failed and not self.final:
            self.returning = True
            self.say(f"No se desinstaló nada: {failed}")
            told = BACK if self.take_back(0) else NOT_BACK
            self.why = f"{failed} {told}"
            self.say(told)
            return False
        if failed and not self.safe and not self.why:
            place = IN_PLACE if self.take_back(changes) else OUT_OF_PLACE
            self.why = failed = f"{failed} {place}"
        if failed:
            self.say(f"No se completó un paso: {failed}")
        return True

    def look(self, name, state):
        if name in self.steps:
            self.steps[name] = state

    def take_back(self, first):
        """Takes back every change from that one on, the last one first; whether all of them went back."""
        whole = True
        while len(self.back) > first:
            action, given, named = self.back.pop()
            try:
                action(*given, **named)
            except Exception as error:  # noqa: BLE001 the rest is taken back too
                print(f"taking back {action} {given}: {error!r}", file=sys.stderr)
                whole = False
        self.folders = [folder for folder in self.folders if folder.exists()]
        self.things = [thing for thing in self.things if thing["path"].exists()]
        return whole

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
