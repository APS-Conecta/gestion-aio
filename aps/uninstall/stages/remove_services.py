# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Removes what the suite has outside Docker: its services, its command and its folders, first of all the passwords file
and the stored credential of the address."""

import machine
import suite

NAME = "Quitar los servicios y las carpetas"


def run(work):
    work.remove_all("units", "los servicios")
    work.attempt("Los servicios", suite.host, "systemctl", "daemon-reload", failed="")
    for view in ("copies", "from"):  # what a wizard cut short left mounted (suite.VIEW)
        if str(suite.VIEW / view) in machine.mounts():
            mounted = str(suite.VIEW / view)
            work.attempt(mounted, suite.host, "umount", mounted, failed="")
    for kind, called in (
        ("files", "los archivos"),
        ("folders", "las carpetas"),
        ("emptied", "las carpetas vacías"),
    ):
        work.remove_all(kind, called)
