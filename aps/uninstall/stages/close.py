# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Closes the suite: it takes the suite's turn, so that no backup, update nor repair starts meanwhile, and stops the
suite's services and containers but the database, which is exported yet, the mastercontainer, which has the turn, and the
front, once it tells the staff that the suite was closed, and the Entrance, which leaves last. None of them starts with the server from then on: after a power
cut the suite stays closed, and does not open half removed."""

import subprocess

import before
import front
import machine
import names
import suite
import undo
from undo import SECONDS

NAME = ""
DATABASE = "nextcloud-aio-database"
WHO = "la desinstalación"
UPDATING = "Nextcloud se está actualizando."
# What holds the turn until its input is closed.
HOLD = f"""update_under_way && {{ echo "{UPDATING}"; exit 0; }}
echo held
exec cat"""
POLICY = "{{.HostConfig.RestartPolicy.Name}}"


def take_turn(work):
    """Whether the suite's turn was taken; a release without one, such as v1.4.0, has none to take."""
    command = (*suite.exec_prefix(suite.MASTERCONTAINER, True), "bash", "-c")
    holder = subprocess.Popen(
        [*command, before.turn(WHO, HOLD)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    work.turn = holder  # which goes back once the suite is as it was
    said = holder.stdout.readline().strip()
    if said and said != "held":
        raise machine.Stop(f"{said} {before.LATER}")
    if not said:
        work.give_turn()  # none to hold
    return said == "held"


def shown(unit, wanted, failed):
    """What systemd says of that property of the unit."""
    return suite.host(
        *("systemctl", "show", f"--property={wanted}", "--value", unit),
        failed=failed,
        timeout=before.SECONDS,
    ).strip()


def runs(unit):
    """Whether it runs or is about to: `systemctl is-active` fails for one that is starting or waits to start again."""
    failed = f"No se pudo saber si {unit} está en marcha."
    return shown(unit, "ActiveState", failed) in ("active", "activating", "reloading")


def starts_with_the_server(unit):
    failed = f"No se pudo saber si {unit} parte con el servidor."
    return shown(unit, "UnitFileState", failed) == "enabled"


def stay_closed(work):
    """Keeps the server from starting any of it by itself."""
    policies = {}
    for name in machine.containers():
        policy = machine.docker("inspect", "--format", POLICY, name).strip()
        if policy not in ("", "no"):
            policies.setdefault(policy, []).append(name)
    for policy, those in policies.items():
        work.undo(undo.restart, policy, *those)
        machine.docker("update", "--restart", "no", *those)
    for unit in names.UNITS:
        if starts_with_the_server(unit):
            work.undo(undo.enable, unit)
            failed = f"No se pudo dejar {unit} sin partir con el servidor."
            suite.host("systemctl", "disable", unit, failed=failed)


def run(work):
    running = machine.running()
    # who asks for the suite never lands on another program, whose visitors go through the Entrance: it leaves last
    keeps = {DATABASE, *names.ENTRANCE}
    # one that was cut once it had set things aside asks nobody: whoever has the suite now has it half removed
    if not work.settled():
        if busy := before.task(before.known(before.read, before.WIZARD)):
            raise machine.Stop(f"{busy} {before.LATER}")
        if suite.MASTERCONTAINER in running and take_turn(work):
            keeps.add(suite.MASTERCONTAINER)
    # what the server starts again, once it is as it was: also what still runs, for a power cut stops it
    units = [unit for unit in names.UNITS if runs(unit)]
    for unit in units:
        work.undo(undo.start_unit, unit)
    # but what ran for a while, as AIO's page does: it is gone once it stops
    if back := [name for name in reversed(running) if name not in names.HELPERS]:
        work.undo(undo.start, *back)
    stay_closed(work)
    if front.CONTAINER in running and front.tell(work):
        keeps.add(front.CONTAINER)
    for unit in units:
        suite.host("systemctl", "stop", unit, failed="No se pudo detener " + unit)
    stopped = [name for name in running if name not in keeps]
    if stopped:
        machine.docker("stop", "--time", str(SECONDS), *stopped, timeout=2 * SECONDS)
    work.say("La suite se cerró para el personal.")
