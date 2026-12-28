# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Suite app's steps once more, now that «IA» and the calendar «Efemérides Salud» are there: its welcome step
(0019-welcome), which waits for the calendar's public link, sets up «Inicio» with both, and the next one has «IA» make
the weekly digest."""

from steps import efemerides, suite_steps

NAME = "Página de bienvenida"
NEEDS = ("suite_steps", "local_ai", "efemerides")


def run(context):
    return suite_steps.hand_over(
        context, efemerides=efemerides.held(context.suite)["link"]
    )
