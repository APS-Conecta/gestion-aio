# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Closes the suite: it takes the suite's turn, so that no backup, update nor repair starts meanwhile, and stops the
suite's services and containers but the database, which is exported yet, the mastercontainer, which has the turn, and the
front, once it tells the staff that the suite was closed."""

import subprocess

import before
import front
import machine
import names
import suite

NAME = ""
DATABASE = "nextcloud-aio-database"
WHO = "la desinstalación"
UPDATING = "Nextcloud se está actualizando. Espera a que termine y vuelve a intentarlo."
# What holds the turn until its input is closed.
HOLD = f"""update_under_way && {{ echo "{UPDATING}"; exit 0; }}
echo held
exec cat"""
SECONDS = 1800  # what the containers may take to stop: AIO gives the slowest that long


def take_turn(work):
    """Whether the suite's turn was taken; a release without one, such as v1.4.0, has none to take."""
    command = (*suite.exec_prefix(suite.MASTERCONTAINER, True), "bash", "-c")
    holder = subprocess.Popen(
        [*command, before.turn(WHO, HOLD)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    work.turn = holder
    work.undo(work.give_turn)
    said = holder.stdout.readline().strip()
    if said and said != "held":
        raise machine.Stop(said)
    if not said:
        work.give_turn()  # none to hold
    return said == "held"


def runs(unit):
    """Whether it runs or is about to: `systemctl is-active` fails for one that is starting or waits to start again."""
    state = suite.host(
        *("systemctl", "show", "--property=ActiveState", "--value", unit),
        failed=f"No se pudo saber si {unit} está en marcha.",
        timeout=before.SECONDS,
    )
    return state.strip() in ("active", "activating", "reloading")


def run(work):
    if busy := before.task(before.known(before.read, before.WIZARD)):
        raise machine.Stop(busy)
    running = machine.only(
        names.CONTAINERS, machine.listed("ps", "--format", "{{.Names}}")
    )
    keeps = {DATABASE}
    if suite.MASTERCONTAINER in running and take_turn(work):
        keeps.add(suite.MASTERCONTAINER)
    if front.CONTAINER in running and front.tell(work):
        keeps.add(front.CONTAINER)
    for unit in names.UNITS:
        if runs(unit):
            # without waiting: a oneshot's start ends only when its work does
            start = ("systemctl", "start", "--no-block", unit)
            work.undo(suite.host, *start, failed=unit)
            suite.host("systemctl", "stop", unit, failed="No se pudo detener " + unit)
    stopped = [name for name in running if name not in keeps]
    if stopped:
        work.undo(machine.docker, "start", *reversed(stopped), timeout=SECONDS)
        machine.docker("stop", "--time", str(SECONDS), *stopped, timeout=2 * SECONDS)
    work.say("La suite se cerró para el personal.")
