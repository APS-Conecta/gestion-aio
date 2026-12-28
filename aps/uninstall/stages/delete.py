# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Deletes the staff's files or the backups, those that the person asked for with «Eliminar», once what is kept is safe:
first the backups on another computer, while the keys that reach them are here. It is an ordinary deletion, not a secure
wipe. Each thing is one that the plan found, and is looked at again just before it goes (machine.remove_data,
borg.delete_there)."""

import os
from dataclasses import dataclass
from functools import partial
from typing import Callable

import borg
import keep
import machine
import suite

NAME = "Eliminar lo que pediste"
STAYED = "No se pudo eliminar."
CONFIG = ("config",)  # the mark of a repository, which Borg writes


@dataclass
class Gone:
    """One thing to delete."""

    kind: str  # keep.FILES or keep.BACKUPS
    title: str  # as the report calls it
    remove: Callable
    there: Callable  # whether it is still there
    folder: object = None  # where it is, on this server


def holds(folder):
    return os.path.lexists(folder) and (
        os.path.islink(folder) or any(os.scandir(folder))
    )


def asked(work):
    """What the plan deletes, in the order it goes."""
    plan = work.plan
    if plan is None:
        return []

    def there():
        if work.gone_there:
            return
        again, work.going_there = work.going_there, True
        work.remember()
        borg.delete_there(plan.gone_remote, keep.key(keep.settings()), again)
        work.gone_there = True

    remote = [
        Gone(
            keep.BACKUPS,
            f"Las copias de seguridad en {plan.gone_remote}",
            there,
            lambda: not work.gone_there,
        )
    ]
    backups = [
        Gone(
            keep.BACKUPS,
            f"Las copias de seguridad en {folder}",
            partial(machine.remove_data, folder, CONFIG),
            partial(holds, folder),
            folder,
        )
        for folder in plan.gone_backups
    ]
    files = [
        Gone(
            keep.FILES,
            f"Los archivos del personal en {folder}",
            partial(machine.remove_data, folder, suite.DATA_MARKS),
            partial(holds, folder),
            folder,
        )
        for folder in (plan.gone_files,)
        if folder
    ]
    return (remote if plan.gone_remote else []) + backups + files


def left(work):
    """What was asked to be deleted and is still there, with why."""
    return {
        gone.title: work.stayed.get(gone.title, STAYED if work.safe else machine.UNSAFE)
        for gone in asked(work)
        if gone.there()
    }


def run(work):
    for gone in asked(work):
        if (
            gone.there()
        ):  # not when one that was cut deleted it, but for the folders over it
            work.say(f"Eliminando: {gone.title[0].lower()}{gone.title[1:]}.")
        work.attempt(gone.title, gone.remove)
