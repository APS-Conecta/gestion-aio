# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The answers the wizard hands to the Suite app (`aps_suite`) as its app configuration, and the Suite app's pending
steps, which set the suite's Nextcloud settings and keep what an administrator changed later."""

import brand

NAME = "Pasos de la suite"
NEEDS = ("start",)


def run(context):
    suite = context.suite
    suite.occ(
        "config:app:set",
        "aps_suite",
        "timezone",
        f"--value={context.centre['timezone']}",
    )
    suite.occ(
        "config:app:set",
        "aps_suite",
        "menu_color",
        f"--value={brand.tokens()['--aps-violet-dark']}",
    )
    suite.occ("aps_suite:steps")
