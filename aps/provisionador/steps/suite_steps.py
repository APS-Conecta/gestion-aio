# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The answers the wizard hands to the Suite app (`aps_suite`) as its app configuration, and the Suite app's pending
steps, which set the suite's Nextcloud settings and keep what an administrator changed later."""

import json

import brand
from steps import components

NAME = "Pasos de la suite"
NEEDS = ("start",)


def answers(context):
    """The wizard's answers and the brand's menu colour, by the Suite app's configuration key (CONTEXT.md, «Suite
    answers»)."""
    centre = context.centre
    return {
        "timezone": centre["timezone"],
        "centre_code": centre["code"],
        "centre_type": centre["type"],
        "centre_comuna_cut": centre["comuna_code"],
        "centre_short_name": centre["short_name"],
        "address": context.name,
        "teams": json.dumps(context.teams, ensure_ascii=False),
        "components": json.dumps(list(components.chosen(context.suite.hardware()))),
        "menu_color": brand.tokens()["--aps-violet-dark"],
    }


def run(context):
    suite = context.suite
    for key, value in answers(context).items():
        suite.occ("config:app:set", "aps_suite", key, f"--value={value}")
    suite.occ("aps_suite:steps")
