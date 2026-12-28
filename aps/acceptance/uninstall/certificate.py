# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The suite's certificate, from the installation that is removed to the one that restores the same centre: it waits on
the machine meanwhile. Let's Encrypt gives one exact name five certificates a week, and a release's cut spends one for
each name (aps/gates/test-establishments.py). Run as a command, it keeps it."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from browser import machine

TAR = (
    "sudo tar --numeric-owner --file /root/certificado-de-prueba.tar --directory "
    "\"$(sudo docker volume inspect --format '{{.Mountpoint}}' nextcloud_aio_caddy)\""
)


def keep():
    """With the folders above it, which are the front's own user's; the volume's other things stay out."""
    machine(
        f"{TAR} --create --no-recursion . caddy --recursion caddy/certificates && "
        f"{TAR} --list --wildcards '*.crt'"
    )


def put_back():
    """Before the front of the new installation starts for the first time."""
    machine(f"{TAR} --extract")


def is_the_kept_one():
    """Fails the check if the front asked for another."""
    machine(f"{TAR} --compare --wildcards '*.crt'")
    print("the suite has the certificate it had before the uninstall")


if __name__ == "__main__":
    keep()
