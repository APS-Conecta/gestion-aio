# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Takes the Entrance away, the last of the suite: nobody is left to ask for the suite, and new visitors go straight to
whatever other program has 443 and 80. What that program has open through the Entrance is waited for (machine.WAITS)."""

import machine
import suite

NAME = "Quitar la puerta de entrada"
KINDS = (
    ("containers", "los contenedores de la puerta de entrada"),
    ("volumes", "el volumen de la puerta de entrada"),
    # as in remove_suite.py
    ("images", "las imágenes de la puerta de entrada"),
    ("images", "las imágenes de la puerta de entrada"),
)


def let_go(work):
    if any(map(machine.of_entrance, machine.running())):
        work.say(
            "Cerrando la puerta de entrada. Si alguien descarga algo de otro programa de este servidor, se espera a que "
            "termine, una hora como máximo."
        )
    machine.end_entrance()


def run(work):
    title, _, _ = machine.KINDS["containers"]
    entrance = title.format(suite.ENTRANCE)
    work.attempt(entrance, let_go, work)
    if entrance in work.stayed:  # killed, it would leave its rules in the kernel
        return
    for kind, called in KINDS:
        work.remove_all(kind, called, entrance=True)
