# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Looks at the server again, asks nothing of what the steps before it say, and writes the report beside what is kept."""

import added
import machine
import notes
import suite

from . import delete, release_disks

NAME = "Revisar que no quede nada"
UNLOOKED = "Docker no respondió, así que no se pudo revisar."


def run(work):
    left = {}
    held = machine.HELD if work.safe else machine.UNSAFE
    kinds = machine.KINDS
    if not work.docker:  # it went, with all it had
        kinds = {kind: kinds[kind] for kind in kinds if kind not in machine.IN_DOCKER}
    for title, there, _ in kinds.values():
        try:
            left.update({title.format(name): held for name in there()})
        except suite.Unreachable:
            left["Lo que la suite tenía en Docker"] = UNLOOKED
    if work.docker and UNLOOKED not in left.values():
        left.update(machine.unlisted(work.foreign))
    try:
        left.update(added.left(work))
    except suite.Unreachable:
        left[added.PACKAGES] = added.SILENT
    # a folder that stays for what it holds is no failure
    left = {thing: why for thing, why in left.items() if thing not in work.spared}
    work.left = delete.left(work) | release_disks.left(work)
    work.left |= {thing: work.stayed.get(thing, why) for thing, why in left.items()}
    work.report = notes.report(work)
    for folder in work.folders:
        file = folder / notes.REPORT
        file.write_text(notes.text(work.report), encoding="utf-8")
    work.say(
        f"No se pudo quitar todo: {', '.join(work.left)}."
        if work.left
        else "No quedó nada de la suite."
    )
