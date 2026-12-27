# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Borg, in the thin image that the suite's backups are made with, for the backups that the person asks to delete. Their
key reaches it by the environment and is in no command line and no log."""

from pathlib import Path

import before
import copies
import machine
import suite

UNOPENED = (
    "No se pudo comprobar si las copias de {} son de este servidor. Vuelve a intentarlo o conserva las copias."
)


class Borg(suite.Suite):
    """The suite port, with the image of AIO's last backup, which the server holds without internet."""

    def borg_image(self):
        if suite.BORGBACKUP in machine.containers():
            shown = ("inspect", "--format", "{{.Image}}", suite.BORGBACKUP)
            return machine.docker(*shown).strip()
        return super().borg_image()


def opens(repository, key):
    """Whether the key opens the repository, a folder of this server: another server's backups may be beside the
    suite's (aps/command/destination.py). Nothing is written in it."""
    if not key:
        return False
    env = {"BORG_REPO": f"/copies/{copies.BORG}", "BORG_PASSPHRASE": key}
    try:
        said = Borg(before.INSTALLED).borg(
            *("borg", "--bypass-lock", "list", "--short"),
            env=env,
            volumes=(f"{Path(repository).parent}:/copies:ro",),
        )
    except (OSError, ValueError, StopIteration, suite.Unreachable) as error:
        raise machine.Stop(UNOPENED.format(repository)) from error
    if said is None:
        return True
    if "passphrase" in said.lower() or suite.remote_failure(said) == "empty":
        return False
    raise machine.Stop(UNOPENED.format(repository))
