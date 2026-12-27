# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Releases the centre's name, with the credential on the server, while nothing is moved yet. It is the first step that
cannot be taken back, so what the next one needs is looked at before it. When the name service does not release it, the
uninstall waits for the person."""

import before
import machine
import notes
import suite

from . import set_aside

NAME = "Liberar la dirección"
SILENT = "El servicio de nombres de APS Conecta no responde. Revisa la conexión a internet del servidor."
GO_ON = "Seguir sin liberarla"


def release(work):
    """A name that is free already, or that the server never had, counts as released."""
    if not suite.CREDENTIAL.exists():
        work.say("Este servidor no tiene una dirección que liberar.")
        return
    try:
        suite.Suite(before.INSTALLED, suite.CREDENTIAL).free()
    except suite.Stale:
        work.say("La dirección ya no era de este servidor.")
    else:
        work.say(f"Se liberó el nombre de {work.centre or work.address}.")
    work.final = True


def run(work):
    goes_on = False
    while True:
        set_aside.check(work)  # after a pause too: it may have been long
        if goes_on:
            work.taken = True
            return
        try:
            return release(work)
        except Exception as error:  # noqa: BLE001 whatever fails, the person decides
            silent = str(error) == suite.UNREACHABLE
            goes_on = work.pause(
                NAME,
                machine.Stop(SILENT) if silent else error,
                "Si sigues sin liberarla",
                f"{work.address or 'La dirección'} {notes.TAKEN}",
                GO_ON,
            )
