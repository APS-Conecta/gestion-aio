# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The uninstall under way: it runs the steps of stages/ in a thread that no closed browser, lost session or
ended console stops, and holds what the page shows of it. Its log, which is the journal's too, tells no key and no
password."""

import sys
import threading
import time
from datetime import datetime

import before
import keep
import machine
import notes
import suite
from stages import close, look_again, remove_services, remove_suite, set_aside

# The steps in the one order they run: what is kept is safe before anything goes.
ORDER = (close, set_aside, remove_suite, remove_services, look_again)

RUNNING, STOPPED, DONE = "running", "stopped", "done"
UNEXPECTED = (
    "El servidor no pudo hacerlo. Revisa el registro con: journalctl -u aps-uninstall."
)
BACK = "La suite vuelve a quedar como estaba."
NOT_BACK = "Una parte no pudo volver a como estaba. Ejecuta «sudo aps-conecta» en el servidor y avisa a APS Conecta."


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
        self.steps = {step.NAME: "" for step in ORDER if step.NAME}
        self.log = []
        self.turn = None  # the process that holds the suite's turn
        self.back = []  # what takes each change back, until something is removed
        self.removing = False
        self.plan, self.folders, self.things = None, [], []  # what is kept, and where
        self.foreign = []  # images that are not the suite's to remove
        self.stayed = {}  # what a step could not remove, and why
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
        self.removing = True
        self.stayed.pop(thing, None)
        try:
            action(*given, **named)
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

    def give_turn(self):
        if self.turn:
            self.turn.communicate()
            self.turn = None

    # --- What runs them

    def start(self):
        self.marker.touch()
        threading.Thread(target=self.run).start()  # the page's process waits for it

    def run(self):
        whole = all(self.finish(step) for step in ORDER)
        self.give_turn()
        if whole and self.report is None:  # the last look failed
            self.left = {**self.stayed, "La revisión final": "No se completó."}
            self.report = notes.report(self)
        self.ended = time.time()
        self.status = DONE if whole else STOPPED
        self.marker.unlink(missing_ok=True)

    def finish(self, step):
        """Runs the step; whether the uninstall goes on after it."""
        stayed = set(self.stayed)
        self.look(step, RUNNING)
        failed = None
        try:
            step.run(self)
        except Exception as error:  # noqa: BLE001 whatever fails, what is kept is safe
            print(f"{step.__name__}: {error!r}", file=sys.stderr)
            failed = why(error)
        self.look(step, "failed" if failed or set(self.stayed) - stayed else "green")
        if failed and not self.removing:
            self.take_back(failed)
            return False
        if failed:
            self.say(f"No se completó un paso: {failed}")
        return True

    def look(self, step, state):
        if step.NAME:
            self.steps[step.NAME] = state

    def take_back(self, reason):
        self.say(f"No se desinstaló nada: {reason}")
        whole = True
        for action, given, named in reversed(self.back):
            try:
                action(*given, **named)
            except Exception as error:  # noqa: BLE001 the rest is taken back too
                print(f"taking back {action} {given}: {error!r}", file=sys.stderr)
                whole = False
        self.why = f"{reason} {BACK if whole else NOT_BACK}"
        self.say(BACK if whole else NOT_BACK)

    # --- What the page asks

    def progress(self):
        steps = [{"label": name, "state": state} for name, state in self.steps.items()]
        return {"status": self.status, "why": self.why, "steps": steps, "log": self.log}
