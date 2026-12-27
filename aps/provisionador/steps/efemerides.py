# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The calendar «Efemérides Salud»: the health days of efemerides.csv, each repeating every year with its source. A
service account owns it, the Jefaturas edit it, and «Inicio» reads the days at its public read-only link (the welcome
step), so the Jefaturas alone have it in their Calendario. The step writes the days once, with the calendar: a later run
keeps what the Jefaturas changed or erased."""

import csv
import secrets
from pathlib import Path

import teams

from deis import hyphenated

NAME = "Efemérides Salud"
NEEDS = ("suite_steps",)  # the Jefaturas' group
OWNER = teams.CALENDAR_USER
# Each day's name, its yearly rule, its first date and the day after its last one, in 2027, and its source.
DAYS = Path(__file__).resolve().parents[1] / "efemerides.csv"
WRONG = (
    "El calendario «Efemérides Salud» no está compartido con las jefaturas o no tiene su enlace público. Presiona "
    "«Reintentar»; si vuelve a ocurrir, contacta a APS Conecta."
)


def held(suite, days=()):
    """The calendar as the port answers it, made with `days` first where it is missing."""
    return suite.calendar(OWNER, NAME, teams.JEFATURAS, days)


def run(context):
    with DAYS.open(encoding="utf-8", newline="") as file:
        days = [{"id": hyphenated(day["name"]), **day} for day in csv.DictReader(file)]
    # Nobody signs in with it: its password is told to no one.
    context.suite.add_user(OWNER, NAME, secrets.token_urlsafe(48))
    held(context.suite, days)
    return check(context)


def check(context):
    calendar = held(context.suite)
    return [] if calendar["shared"] and calendar["link"] else [WRONG]
