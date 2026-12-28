# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What takes each change of the uninstall back. Work.undo remembers one by its name, on the server's disk and before its
change: after a cut it also takes back a change that was never made, and one that went back already."""

import contextlib
import os

import machine
import suite

SECONDS = 1800  # what the containers may take: AIO gives the slowest that long to stop


def start(*containers):
    machine.docker("start", *containers, timeout=SECONDS)


def stop(container):
    machine.docker("stop", "--time", str(SECONDS), container, timeout=2 * SECONDS)


def restart(policy, *containers):
    """When Docker starts them by itself."""
    machine.docker("update", "--restart", policy, *containers)


def start_unit(unit):
    # without waiting: a oneshot's start ends only when its work does
    suite.host("systemctl", "start", "--no-block", unit, failed=unit)


def enable(unit):
    suite.host("systemctl", "enable", unit, failed=unit)


def unlink(file):
    file.unlink(missing_ok=True)


def rmdir(folder):
    with contextlib.suppress(FileNotFoundError):
        folder.rmdir()


def move(target, source, mode):
    """Back from where it was set aside, over the empty folder that took its place."""
    if not os.path.lexists(target):
        return
    if source.name == "_data":
        rmdir(source)
    os.rename(target, source)
    os.chmod(source, mode)
