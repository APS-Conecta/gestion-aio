# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The answers the wizard hands to the Suite app (`aps_suite`) as its app configuration, and the Suite app's pending
steps, which set the suite's Nextcloud settings and keep what an administrator changed later."""

from steps import apps

NAME = "Pasos de la suite"
NEEDS = ("start",)
SEARCH_APPS = ("fulltextsearch", "fulltextsearch_elasticsearch", "files_fulltextsearch")
OFF = (
    "AIO desactivó la búsqueda de texto completo porque su contenedor no respondió a tiempo cuando se inició "
    "Nextcloud. Contacta a APS Conecta."
)


def run(context):
    suite = context.suite
    # The search step of the suite app waits for these apps; the first of them is the manifest's fork, which comes in here.
    if failed := apps.ensure(context, "files_fulltextsearch"):
        return failed
    suite.occ(
        "config:app:set",
        "aps_suite",
        "timezone",
        f"--value={context.centre['timezone']}",
    )
    suite.occ("aps_suite:steps")
    return check(context)


def check(context):
    return [OFF] if set(SEARCH_APPS) - apps.enabled(context.suite) else []
