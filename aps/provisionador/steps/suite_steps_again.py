# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Suite app's steps once more, now that «IA» and the calendar «Efemérides Salud» are there: its welcome step
(0019-welcome), which waits for the calendar's public link, sets up «Inicio» with both, and the next one has «IA» make
the weekly digest."""

import json

import teams

import steps
from steps import efemerides, suite_steps

NAME = "Página de bienvenida"
NEEDS = ("suite_steps", "local_ai", "efemerides")


def granted(context):
    """The groups the welcome step of an earlier release gave the Intranet, as its record lists them, so the Suite app
    tells them from an administrator's; None at the upgrade of a server whose release kept no record."""
    held = steps.records(context).get("intranet_grants")
    if held:
        return held[teams.INTRANET]
    return None if context.upgrade and not context.restored else []


def run(context):
    return suite_steps.hand_over(
        context,
        efemerides=efemerides.held(context.suite)["link"],
        intranet_grants=json.dumps(granted(context)),
    )
