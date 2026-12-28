# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Borg, in the thin image that the suite's backups are made with, for the backups that the person asks to delete: it says
whose a repository on this server is, and deletes the suite's on another computer. The backups' key reaches it by the
environment and is in no command line and no log."""

import sys
from pathlib import Path
from urllib.parse import urlsplit

import before
import copies
import machine
import suite

LOOKING = 600  # seconds that looking at a repository on another computer may take
DELETING = 3600  # and that deleting it may
# Borg under its time limit, in a shell: the image's `timeout` turns into Borg, and the container's first process, which
# Borg would be without the shell, ignores a KILL. Only that KILL, or a server out of memory, ends it with 137, or with
# 124 where `timeout` is not BusyBox's or GNU's.
UNFINISHED = "aps: over the time limit"
LIMITED = (
    'timeout -s KILL "$0" "$@" || '
    f'{{ case $? in 124|137) echo "{UNFINISHED}";; esac; exit 1; }}'
)

# What Borg says, in lower case, of a repository that the key does not open: it takes another passphrase, none, or a key
# in a file that is not here.
CLOSED = (
    "passphrase",
    "unknown unencrypted repository",
    "no key file for repository",
)
UNOPENED = "No se pudo comprobar si las copias de {} son de este servidor. Vuelve a intentarlo o conserva las copias."

NOT_RUN = "No se pudo usar Borg en este servidor para eliminarlas."
REFUSED = "El otro computador no dejó eliminarlas."
# Why the other computer did not do it, by what suite.remote_failure calls it.
REASONS = {
    "unreachable": "El otro computador, {}, no responde por SSH.",
    "key": "El otro computador, {}, no acepta la clave SSH de este servidor.",
    "changed": "El computador que responde en {} no se identifica como antes, así que no se le pidió nada.",
    "borg": "El otro computador, {}, responde, pero no pudo usar Borg.",
    "folder": REFUSED,  # Borg's other reasons, such as a key that does not open them
    "empty": "El otro computador, {}, responde, pero en su carpeta no hay copias que este servidor pueda abrir.",
}
LATE = "El otro computador no terminó a tiempo: puede que queden copias en él."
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
    env = {"BORG_REPO": f"/copies/{Path(repository).name}", "BORG_PASSPHRASE": key}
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
    if any(sign in said.lower() for sign in CLOSED):
        return False
    if suite.remote_failure(said) == "empty":
        return False
    raise machine.Stop(UNOPENED.format(repository))


def unlock(place, remote, key):
    """Frees the suite's repository from a Borg of the suite that was cut and is no longer there; what keeps it is told by
    whoever needs it next."""
    env = {"BORG_PASSPHRASE": key, "BORG_REPO": remote or f"/copies/{copies.BORG}"}
    if remote:
        env["BORG_RSH"] = suite.BORG_RSH_KNOWN
    volumes = (suite.BORG_HOME,) if remote else (f"{place}:/copies",)
    try:
        said = Borg(before.INSTALLED).borg(
            "borg", "break-lock", env=env, volumes=volumes
        )
        print(f"break-lock: {said}")
    except (OSError, ValueError, StopIteration, suite.Unreachable) as error:
        print(f"break-lock: {error!r}", file=sys.stderr)


def delete_there(repository, key, again=False):
    """Deletes the suite's repository on another computer, by Borg's own delete, and looks that it is gone: an account
    may keep all it takes. Only a computer that identifies itself as before is asked, and only a repository that the key
    opens is deleted. `again` is for one that was cut: what it had begun it may have ended. Stays says why one is still
    there."""
    env = {
        "BORG_REPO": repository,
        "BORG_PASSPHRASE": key,
        "BORG_RSH": suite.BORG_RSH_KNOWN,
        "BORG_DELETE_I_KNOW_WHAT_I_AM_DOING": "YES",
    }

    def ask(seconds, *command):
        """What Borg answers, None when it did it. The limit is the container's, for one that is left running holds the
        volumes with the keys; Docker's command gets a minute more."""
        given = {"env": env, "timeout": seconds + 60, "volumes": (suite.BORG_HOME,)}
        limited = ("sh", "-c", LIMITED, str(seconds), "borg", *command)
        answer = Borg(before.INSTALLED).borg(*limited, **given)
        if answer and UNFINISHED in answer:
            raise machine.Stays(f"{LATE} {BY_HAND}")
        return answer

    try:
        if again:
            ask(LOOKING, "break-lock")
            answer = ask(LOOKING, "list", "--short")
            if answer and suite.remote_failure(answer) == "empty":
                return
        answer = ask(LOOKING, "list", "--short") or ask(DELETING, "delete")
        left = None if answer else ask(LOOKING, "list", "--short")
    except (OSError, ValueError, StopIteration, suite.Unreachable) as error:
        raise machine.Stays(f"{NOT_RUN} {BY_HAND}") from error
    if answer:
        why = suite.remote_failure(answer)
        told = REASONS[why].format(urlsplit(repository).hostname)
        # with "empty" there are none that this server could delete
        raise machine.Stays(told if why == "empty" else f"{told} {BY_HAND}")
    if left is None or suite.remote_failure(left) != "empty":
        raise machine.Stays(f"{STILL_THERE} {BY_HAND}")
