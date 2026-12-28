# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tótem's starting set: when the operator ticked the app, the step hands it the names of the sectores of «Equipos», and
Tótem makes a unidad with its «Ventanilla 1» for each, «Pantalla 1» and «Tótem 1». Tótem does it once, and only while it
is empty, so nothing a person renamed or deleted comes back."""

NAME = "Configuración inicial de Tótem"
NEEDS = ("suite_steps",)  # the app, and the teams a restored copy brings
APP = "totem"
LONGEST = 60  # characters in a unidad's name: Tótem leaves a longer one out
LEFT_OUT = (
    "Tótem no creó la unidad «{}»: su nombre tiene más de {} caracteres. Créala en Tótem con un nombre "
    "más corto."
)
NOT_SET_UP = "Tótem no tiene su configuración inicial. Presiona «Reintentar»; si vuelve a ocurrir, contacta a APS Conecta."


def run(context):
    if APP not in context.optional or set_up(context.suite):
        return []
    sectors = [team["name"] for team in context.teams if team["kind"] == "sector"]
    context.suite.occ("totem:first-setup", "--", *sectors)
    for name in sectors:
        if len(name) > LONGEST:
            context.log(LEFT_OUT.format(name, LONGEST))
    return check(context)


def check(context):
    if APP not in context.optional or set_up(context.suite):
        return []
    return [NOT_SET_UP]


def set_up(suite):
    """Whether Tótem ran its first set-up, by the mark it keeps."""
    held = suite.occ("config:app:get", APP, "first_setup", "--default-value=0")
    return held.strip() == "1"
