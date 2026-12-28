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
LOST = "El servicio de nombres de APS Conecta no confirmó si la dirección quedó libre."
UNSURE = "No se sabe si la dirección quedó libre, así que la suite ya no se puede volver a abrir. Si no quedó libre, "


def release(work):
    """A name that is free already, or that the server never had, counts as released. Its request is remembered before it
    goes: once the name service may have it, the suite cannot be opened again."""
    earlier = work.unsure
    if not suite.CREDENTIAL.exists() and not earlier:
        work.say("Este servidor no tiene una dirección que liberar.")
        return
    work.unsure = True
    work.remember()
    try:
        suite.Suite(before.INSTALLED, suite.CREDENTIAL).free()
    except suite.Stale:
        released = earlier
    except suite.Unanswered as error:
        work.final = True
        raise machine.Stop(LOST) from error
    except suite.Unreachable:
        work.unsure = earlier
        work.remember()
        raise
    else:
        released = True
    if released:
        work.say(f"Se liberó el nombre de {work.centre or work.address}.")
    else:
        work.say("La dirección ya no era de este servidor.")
    work.unsure, work.final = False, True


def run(work):
    goes_on = NAME in work.skipped
    while True:
        set_aside.check(work)  # after a pause too: it may have been long
        if goes_on:
            work.taken = True
            return
        try:
            return release(work)
        except Exception as error:  # noqa: BLE001 whatever fails, the person decides
            silent = str(error) == suite.UNREACHABLE
            told = f"{work.address or 'La dirección'} {notes.TAKEN}"
            goes_on = work.pause(
                NAME,
                machine.Stop(SILENT) if silent else error,
                "Si sigues sin liberarla",
                f"{UNSURE}{told}" if work.unsure else told,
                GO_ON,
            )
