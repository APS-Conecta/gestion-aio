# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the uninstall remembers on the server's disk, for a power cut or whatever ends its process: the person's answers,
its step, what it found on the server and what takes each change back (run.Work), never a key, a password nor a word that
was typed. A copy of the uninstall's own code is beside it, so that the same command goes on with neither Docker nor
internet (open.sh). The folder, names.HALF_WAY, is there while an uninstall is half way and only then: it appears whole
before the first change, and goes with the page."""

import os
import pickle
import shutil

import machine
import names

CODE = ("brand", "provisionador", "uninstall")
NOT_CODE = shutil.ignore_patterns("test_*", "mockup", "__pycache__")
FILE = "memory"
LAST = "last"  # what is left to do once the page ends (packages.sh)


def there():
    return (names.HALF_WAY / FILE).exists()


def begin(code, held):
    """Makes the folder, with the code that is in `code`."""
    new = names.HALF_WAY.with_name(f"{names.HALF_WAY.name}.new")
    try:
        machine.remove_own(new)
        new.mkdir(mode=0o700)
        for part in CODE:
            shutil.copytree(code / part, new / part, ignore=NOT_CODE)
        write(new / FILE, held)
        os.sync()
        os.replace(new, names.HALF_WAY)
        settle(new.parent)
    except OSError:
        machine.remove_own(new)
        raise


def save(held):
    write(names.HALF_WAY / FILE, held)


def read():
    # root's own file, beside code of root's that runs from the same folder
    return pickle.loads((names.HALF_WAY / FILE).read_bytes())


def leave(lines):
    """What packages.sh does once the page ends: with this file, the uninstall is done."""
    new = names.HALF_WAY / f"{LAST}.new"
    new.write_text("\n".join([*lines, ""]), encoding="utf-8")
    replace(new, names.HALF_WAY / LAST)


def end():
    """Forgets it all at once."""
    gone = names.HALF_WAY.with_name(f"{names.HALF_WAY.name}.gone")
    machine.remove_own(gone)
    if names.HALF_WAY.exists():
        os.replace(names.HALF_WAY, gone)
        settle(gone.parent)
        machine.remove_own(gone)


# --- On the disk, whole or not at all


def write(file, held):
    new = file.with_name(f"{file.name}.new")
    new.write_bytes(pickle.dumps(held))
    new.chmod(0o600)
    replace(new, file)


def replace(new, file):
    settle(new)
    os.replace(new, file)
    settle(file.parent)


def settle(path):
    handle = os.open(path, os.O_RDONLY)
    try:
        os.fsync(handle)
    finally:
        os.close(handle)
