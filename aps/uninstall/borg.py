# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Borg, in the thin image that the suite's backups are made with, for the backups that the person asks to delete: it says
whose a repository on this server is, and deletes the suite's on another computer. The backups' key reaches it by the
environment and is in no command line and no log."""

from pathlib import Path

import before
import copies
import machine
import suite

DELETING = 3600  # seconds that deleting a repository on another computer may take

UNOPENED = "No se pudo comprobar si las copias de {} son de este servidor. Vuelve a intentarlo o conserva las copias."

NOT_RUN = "No se pudo usar Borg en este servidor para eliminarlas."
REFUSED = "El otro computador no dejó eliminarlas."
STILL_THERE = (
    "El otro computador las conservó: puede que su cuenta no permita eliminar."
)
BY_HAND = (
    "Siguen en ese computador, y su clave se eliminó con la suite: nadie podrá abrirlas. Pide a quien lo administra que "
    "elimine la carpeta."
)


class Borg(suite.Suite):
    """The suite port, with the image of AIO's last backup, which the server holds without internet, or the one that the
    installed release pins."""

    def borg_image(self):
        if suite.BORGBACKUP in machine.containers():
            shown = ("inspect", "--format", "{{.Image}}", suite.BORGBACKUP)
            return machine.docker(*shown).strip()
        suite.IMAGES = before.INSTALLED.with_name("images.lock")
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


def delete_there(repository, key):
    """Deletes the suite's repository on another computer, by Borg's own delete, and looks that it is gone: an account
    may keep all it takes. Only a computer that identifies itself as before is asked, and only a repository that the key
    opens is deleted. Stays says why one is still there."""
    env = {
        "BORG_REPO": repository,
        "BORG_PASSPHRASE": key,
        "BORG_RSH": suite.BORG_RSH_KNOWN,
        "BORG_DELETE_I_KNOW_WHAT_I_AM_DOING": "YES",
    }

    def ask(*command, timeout=600):
        """What Borg answers, None when it did it."""
        given = {"env": env, "timeout": timeout, "volumes": (suite.BORG_HOME,)}
        return Borg(before.INSTALLED).borg("borg", *command, **given)

    try:
        answer = ask("list", "--short") or ask("delete", timeout=DELETING)
        left = None if answer else ask("list", "--short")
    except (OSError, ValueError, StopIteration, suite.Unreachable) as error:
        raise machine.Stays(f"{NOT_RUN} {BY_HAND}") from error
    if answer:
        why = suite.remote_failure(answer)
        told = str(suite.remote_refusal(why, repository))
        if why == "empty":  # there are none that this server could delete
            raise machine.Stays(told)
        # Borg's other reasons, such as a key that does not open them
        raise machine.Stays(f"{REFUSED if why == 'folder' else told} {BY_HAND}")
    if left is None or suite.remote_failure(left) != "empty":
        raise machine.Stays(f"{STILL_THERE} {BY_HAND}")
