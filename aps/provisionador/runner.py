# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The install step runner: «Instalar» runs every step under steps/ whose needs are green, in an order where each comes
after the steps it needs. A step that fails gets its Spanish reason; its dependents wait, and say for what; a step that
does not need it still runs. «Reintentar» runs the failed and waiting steps again, never a green one. Once every step
is green, the end-of-install check gives, step by step, the differences between what the step declared and what holds
now: the running suite, and for people also what «Equipos» declares now. A step whose part differs turns red again.
Once the check is clean, each step's finish does the work no install may run under; a step whose finish fails turns red
too. «Listo» needs every step green, a clean check and every finish done.

Each step's status is kept in the wizard's state as it changes: pending, running, green, failed or waiting. A step still
running when the Provisionador starts was cut short by a restart, and the install resumes by itself.

The install's log, «Registro de la instalación», keeps the latest timestamped Spanish lines, which the Provisionador's
journal gets too: each «Instalar», «Reintentar» and resumed install, each status a step is set to, with its reason (by
the runner, or by the wizard when it reopens the people step), the end-of-install check and what it finds, «Listo», and
what a step adds with `context.log`. Only our
own texts go there, with names and reasons the progress shows anyway: never a secret, nor what occ or AIO printed.
"""

import importlib
import pkgutil
import traceback
from datetime import datetime, timezone

import steps
from suite import Unreachable

UNEXPECTED = (
    "La instalación se detuvo por un error inesperado. Presiona «Reintentar»; si vuelve a ocurrir, "
    "contacta a APS Conecta e indica el registro del servidor: journalctl -u aps-provisionador"
)
WAITING = "Espera a que se complete: {}."
LINES = 200  # the install's log keeps its latest lines
INSTALAR = "«Instalar»: comienza la instalación."
REINTENTAR = "«Reintentar»: se repiten los pasos que no se completaron."
RESUMED = "El Provisionador se reinició y continúa la instalación."
UPGRADE = "Comienza la actualización a {}."
# A step's line in the log for each status it is set to, its reason after it.
STEP_LINE = {
    "running": "Paso «{}»: en curso.",
    "green": "Paso «{}»: completado.",
    "failed": "Paso «{}»: no se completó.",
    "waiting": "Paso «{}»: aún no comienza.",
}
CHECK = "Comienza la comprobación final de la instalación."
LISTO = "La instalación terminó."


def discover():
    """Every step module, by id, each after the steps it needs; steps of one rank by id."""
    found = {
        m.name: importlib.import_module(f"steps.{m.name}")
        for m in pkgutil.iter_modules(steps.__path__)
    }
    ordered = []
    while len(ordered) < len(found):
        ready = sorted(
            name
            for name, step in found.items()
            if name not in ordered and set(step.NEEDS) <= set(ordered)
        )
        if not ready:
            raise RuntimeError(
                f"steps that need unknown or circular steps: {sorted(set(found) - set(ordered))}"
            )
        ordered += ready
    return {name: found[name] for name in ordered}


STEPS = discover()


def add_line(install, text):
    """A line in the install's log, which keeps the latest LINES, and in the Provisionador's journal."""
    print(text, flush=True)
    now = datetime.now(timezone.utc)
    line = {"time": now.isoformat(timespec="seconds"), "text": text}
    install["log"] = [*install.get("log", []), line][-LINES:]


def log(state, text):
    """A line in the install's log, as a step adds it with `context.log`."""
    with state.change() as s:
        add_line(s["install"], text)


def restored(state):
    """Whether the wizard restored a copy on this server."""
    return state.get("restore", {}).get("status") == "done"


def begin(state):
    """«Instalar» or «Reintentar»: every step that is not green is to run, but an owned one on a restored server, which
    has what it made from the copy."""
    with state.change() as s:
        again = "install" in s
        install = s.setdefault("install", {"steps": {}})
        reopen(install)
        if restored(s):
            for name, step in STEPS.items():
                if getattr(step, "OWNED", False):
                    install["steps"][name] = {"status": "green"}
        add_line(install, REINTENTAR if again else INSTALAR)


def reopen(install, *names):
    """The named steps, and every step that is not green, as the steps waiting on them are, are to run."""
    for name in STEPS:
        if name in names or install["steps"].get(name, {}).get("status") != "green":
            install["steps"][name] = {"status": "pending"}


def match_steps(install):
    """The install's record holds this release's steps: one an earlier release ran and this one no longer has leaves it,
    and one this release adds is to run, also in an install the earlier release began, which is at «Listo» no more."""
    for name in install["steps"].keys() - STEPS.keys():
        del install["steps"][name]
    for name in STEPS:
        if name not in install["steps"]:
            install["steps"][name] = {"status": "pending"}
            install["listo"] = False


def set_upgrade(install, version):
    """The one command's upgrade of an installed server (provisionador.py upgrade): every step that is not owned runs
    again, as at the install; an owned one keeps its green, for its state is the suite's own pages' now."""
    install["upgrade"] = version
    install["listo"] = False
    for name, step in STEPS.items():
        if not getattr(step, "OWNED", False):
            install["steps"][name] = {"status": "pending"}
    add_line(install, UPGRADE.format(version))


def unfinished(install):
    """The steps a run has not settled yet: pending, or running."""
    return {
        name
        for name, step in install["steps"].items()
        if step["status"] in ("pending", "running")
    }


def problems(call, context):
    """What a step's run or check found wrong, in Spanish."""
    try:
        return call(context) or []
    except Unreachable as failure:
        return [str(failure)]
    except Exception:  # noqa: BLE001 a defect: the journal gets the traceback, the operator a reason
        traceback.print_exc()
        return [UNEXPECTED]


def set_status(install, name, status, reasons=(), logged=True):
    """A step's status, with its reasons, and, if `logged`, its line in the install's log, without what a command of the
    suite app's steps said (aps/suite/lib/Migration/Steps.php, SAID)."""
    install["steps"][name] = {
        "status": status,
        **({"reason": " ".join(reasons)} if reasons else {}),
    }
    if logged:
        told = [reason.split(" El comando dijo: ")[0] for reason in reasons]
        add_line(install, " ".join([STEP_LINE[status].format(STEPS[name].NAME), *told]))


def record(state, name, status, reasons=(), logged=True):
    """`set_status` in the wizard's state. What a step's run or check found lands only while it runs: a step the wizard
    reopened meanwhile keeps the wizard's reason."""
    with state.change() as s:
        if (
            status in ("green", "failed")
            and s["install"]["steps"][name]["status"] != "running"
        ):
            return
        set_status(s["install"], name, status, reasons, logged)


def green(install):
    return all(step["status"] == "green" for step in install["steps"].values())


def settle(state, context, part):
    """Each step's `part`, "check" or "finish", where it has one, but an owned step's at an upgrade or on a restored
    server: the step turns red with what it found, green otherwise."""
    for name, step in STEPS.items():
        if hasattr(step, part) and not (
            (context.upgrade or context.restored) and getattr(step, "OWNED", False)
        ):
            record(state, name, "running", logged=False)
            found = problems(getattr(step, part), context)
            record(
                state, name, "failed" if found else "green", found, logged=bool(found)
            )


def run(state, context):
    """Run every pending step in order, then, once all are green, the end-of-install check, and once it is clean the
    steps' finishes."""
    for name, step in STEPS.items():
        install = state.read()["install"]
        if name not in unfinished(install):
            continue
        status = {n: r["status"] for n, r in install["steps"].items()}
        blocked = [
            f"«{STEPS[need].NAME}»" for need in step.NEEDS if status[need] != "green"
        ]
        if blocked:
            record(state, name, "waiting", [WAITING.format(", ".join(blocked))])
            continue
        record(state, name, "running")
        found = problems(step.run, context)
        record(state, name, "failed" if found else "green", found)
        if name == "local_ai" and context.ai and not found:
            # The new pick is written: a later rerun keeps the admin's Model. With «IA» off nothing wrote it.
            with state.change() as s:
                s["install"].pop("repick", None)
    if not green(state.read()["install"]):
        return
    log(state, CHECK)
    settle(state, context, "check")
    if green(state.read()["install"]):
        settle(state, context, "finish")
    with state.change() as s:  # a step the wizard reopened meanwhile keeps «Listo» away
        install = s["install"]
        install["listo"] = green(install)
        if install["listo"]:
            # A first install's first «Listo» alone: an earlier release logged it and left no record.
            if not context.upgrade and all(
                line["text"] != LISTO for line in install.get("log", [])
            ):
                s.setdefault("sheet_pending", True)
            add_line(install, LISTO)


def progress(install):
    """Each step by its Spanish name, with its status and, when it is failed or waiting, its reason."""
    return [
        {"name": STEPS[name].NAME, **step} for name, step in install["steps"].items()
    ]
