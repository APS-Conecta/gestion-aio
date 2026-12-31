# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""AIO's start: it pulls, creates and starts every container, Apache last, then each container answers in turn.

The step goes by AIO's own reading of the containers. Once Apache runs, AIO started the suite (and closed its login), so
the step does not press start again. After a Provisionador restart cut the step short, AIO goes on with the start it was
sent; while it does, the step waits for it instead of sending another one. A suite AIO started without a container (the
address container and the place search never keep it closed), or one this release adds, stops first and starts again with it.

Every reading the step makes goes through one reader, which writes to the install's log each container's state as first
read and whenever it changes; a thread reads only while AIO's start runs, and the step reads again once it is joined.
While AIO's start answers, the reader also writes each container whose image AIO begins to download, as the answer says.
Once the reader wrote nothing for HEARTBEAT seconds while a container does not run, it says how the start goes: until
AIO started every container, how many run; from then on, which do not.

Another program of the server may have 443 or 80, which the Entrance then shares with it. What that program answered
before the start is what it has to answer once the Entrance runs; when it does not, the Entrance closes at once, so that
the program has its ports as before, and the step fails.
"""

import contextlib
import threading
import time

from suite import ENTRANCE, NOT_STARTED, Unreachable

from steps import POLL, until
from steps.components import named

NAME = "Inicio de la suite"
NEEDS = ("components", "backups", "storage")
APACHE = "nextcloud-aio-apache"
WAIT = 15 * 60  # seconds: as long as AIO's start may take
HEARTBEAT = 2 * 60  # seconds the log may stay silent while a container does not run
NOT_RUNNING = (
    "Estos contenedores de la suite no quedaron en ejecución: {}. Presiona «Reintentar»; si vuelve a "
    "ocurrir, contacta a APS Conecta."
)
SHARED = 30  # seconds from the Entrance's start in which the other program is asked at each reading
DISTURBED = (
    "Otro programa de este servidor, el que usa el puerto {}, dejó de responder igual que antes cuando partió la "
    "puerta de entrada de la suite. La puerta de entrada se cerró y ese programa tiene su puerto como antes. Presiona "
    "«Reintentar»; si vuelve a ocurrir, contacta a APS Conecta."
)
CONTAINER_LINE = "Contenedor «{}»: {}."
STATES = {
    "stopped": "en espera",
    "starting": "iniciando",
    "running": "en ejecución",
}  # as the progress shows them
DOWNLOADING = "AIO descarga su imagen"
STARTING = NAME + ": AIO descarga e inicia los contenedores; {} de {} en ejecución."
STARTED = NAME + ": AIO inició todos los contenedores."
LATE = NAME + ": aún no están en ejecución: {}."


def states(suite):
    return {c["id"]: c for c in suite.containers()}


def started(listed):
    return listed.get(APACHE, {}).get("state") == "running"


def lacking(listed):
    """Whether AIO started the suite without a container: Apache runs beside one that is stopped."""
    return started(listed) and any(c["state"] == "stopped" for c in listed.values())


def late(listed):
    """The containers that do not run, by the names the operator reads."""
    return [named(c) for c in listed.values() if c["state"] != "running"]


def problems(listed):
    return [NOT_RUNNING.format(", ".join(names))] if (names := late(listed)) else []


class Reader:
    """The step's readings of the containers, with what they tell the install's log."""

    def __init__(self, context):
        self.context, self.seen, self.answered, self.at = (
            context,
            {},
            False,
            time.monotonic(),
        )
        self.before, self.shared, self.disturbed = None, None, []

    def neighbour(self):
        """Before the start: what another program answers on the ports that the Entrance will share."""
        self.before = self.context.suite.neighbour(self.context.inside)

    def compare(self):
        """Closes the Entrance when that program does not answer as before, three times in a row, as one question may
        fail by itself."""
        if not self.before or self.disturbed:
            return
        for _ in range(3):
            now = self.context.suite.neighbour(self.context.inside)
            changed = [p for p, told in self.before.items() if now.get(p) != told]
            if not changed:
                return
        self.context.suite.close_entrance()
        self.disturbed = [DISTURBED.format(" y el ".join(map(str, changed)))]
        self.log(self.disturbed[0])

    def log(self, text):
        self.context.log(text)
        self.at = time.monotonic()

    def __call__(self):
        listed = states(self.context.suite)
        for id_, c in listed.items():
            if self.seen.get(id_, {}).get("state") != c["state"]:
                self.log(CONTAINER_LINE.format(named(c), STATES[c["state"]]))
        self.seen = listed
        # from its first moment, for it may take the ports before AIO says that it runs
        if listed.get(ENTRANCE, {}).get("state") in ("starting", "running"):
            self.shared = self.shared or time.monotonic()
            if time.monotonic() - self.shared < SHARED:
                self.compare()
        if (waiting := late(listed)) and time.monotonic() - self.at >= HEARTBEAT:
            self.log(
                LATE.format(", ".join(waiting))
                if self.answered
                else STARTING.format(len(listed) - len(waiting), len(listed))
            )
        return listed

    def downloading(self, container):
        """AIO begins to download the container's image."""
        self.log(CONTAINER_LINE.format(named(container), DOWNLOADING))

    def started(self):
        """AIO started every container: from now on a silent log names those that do not run yet."""
        self.answered = True
        self.log(STARTED)


@contextlib.contextmanager
def reading(read):
    """`read` every POLL seconds while the block runs, joined before it ends."""
    done = threading.Event()

    def poll():
        while not done.wait(POLL):
            with contextlib.suppress(
                Unreachable
            ):  # the progress says why; the next reading asks again
                read()

    thread = threading.Thread(target=poll, daemon=True)
    thread.start()
    try:
        yield
    finally:
        done.set()
        thread.join()


def run(context):
    read = Reader(context)
    listed = read()
    lacks = lacking(listed)
    if started(listed) and not lacks:
        read.started()
    elif (
        not lacks
        and "start" in context.interrupted
        and any(c["state"] != "stopped" for c in listed.values())
    ):
        if not started(until(read, started, WAIT)):
            return [NOT_STARTED]
        read.started()
    else:
        if lacks:
            context.suite.stop()
        read.neighbour()
        with reading(read):
            context.suite.start(read.downloading)
        read.started()
    listed = until(read, lambda now: read.disturbed or not problems(now), WAIT)
    read.compare()
    with contextlib.suppress(Unreachable):  # the night asks again
        context.suite.note_others()
    return read.disturbed or problems(listed)


def check(context):
    return problems(states(context.suite))
