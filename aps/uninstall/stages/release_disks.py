# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Lets go of each disk that the suite mounted and that holds nothing kept, an earlier backup disk too: its mount, its
line in /etc/fstab and its mount point go, and the server boots without it. No disk is formatted, what is on one that is
not the suite's stays, and one that the suite did not mount is left alone."""

import machine

from . import delete

NAME = "Revisar los discos de la suite"


def title(name):
    return f"{name[0].upper()}{name[1:]}"


def stuck(work):
    """The folders with something that was to be deleted and is still there."""
    return [gone.folder for gone in delete.asked(work) if gone.folder and gone.there()]


def loose(work):
    """The disks to let go of that are still the suite's, each with its name: those of what is kept, in this uninstall or
    an earlier one, are told by its folder on them."""
    lines = {disk.point for disk in machine.suite_disks()}
    held = stuck(work)
    return [
        (disk, name)
        for disk, name in work.disks
        if disk.point in lines
        and not any(machine.within(folder, disk.folder) for folder in held)
        and not machine.kept_before(disk)
    ]


def left(work):
    """Those that did not go, with why."""
    why = machine.HELD_DISK if work.safe else machine.UNSAFE
    return {title(name): work.stayed.get(title(name), why) for _, name in loose(work)}


def run(work):
    for disk, name in loose(work):
        work.say(f"Desconectando {name}.")
        work.attempt(title(name), machine.release_disk, disk, name)
