# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The answers the wizard hands to the Suite app (`aps_suite`) as its app configuration, and the Suite app's pending
steps, which set the suite's Nextcloud settings and its brand, make its groups and keep what an administrator changed
later."""

import json
import sys

import teams
from suite import Unreachable

import brand
from steps import apps, components, folders

NAME = "Pasos de la suite"
NEEDS = ("start",)
SEARCH_APPS = ("fulltextsearch", "fulltextsearch_elasticsearch", "files_fulltextsearch")
OFF = (
    "AIO desactivó la búsqueda de texto completo porque su contenedor no respondió a tiempo cuando se inició "
    "Nextcloud. Contacta a APS Conecta."
)
NO_TEAMS = (
    "La copia restaurada no dice qué equipos tiene el establecimiento: la hizo una versión que este asistente no "
    "puede continuar. Contacta a APS Conecta."
)


def answers(context):
    """The wizard's answers and the brand's menu colour and theming, by the Suite app's configuration key (CONTEXT.md,
    «Suite answers»)."""
    centre, tokens = context.centre, brand.tokens()
    return {
        "timezone": centre["timezone"],
        "centre_code": centre["code"],
        "centre_type": centre["type"],
        "centre_comuna_cut": centre["comuna_code"],
        "centre_short_name": centre["short_name"],
        "address": context.name,
        "teams": json.dumps(
            [{**team, "group": teams.team_group(team)} for team in context.teams],
            ensure_ascii=False,
        ),
        "components": json.dumps(list(components.chosen(context.suite.hardware()))),
        "menu_color": tokens["--aps-violet-dark"],
        "theming": json.dumps(
            {
                "name": brand.SUITE,
                "productName": brand.SUITE,
                "url": brand.SITE,
                "slogan": brand.MOTTO,
                "primary_color": tokens["--aps-violet"],
                "background_color": tokens["--aps-violet-dark"],
            },
            ensure_ascii=False,
        ),
        # A server reaches «Listo», which an upgrade starts from and a copy is made after, only with its first index
        # built; the copy holds the index.
        **({"search_index": "built"} if context.upgrade or context.restored else {}),
    }


def run(context):
    suite = context.suite
    if context.restored and not context.upgrade:
        # «Equipos» did not ask for them: the copy brought them, as this step of the old server wrote them, or, from a
        # release without the Suite app, by their folders alone.
        held = json.loads(
            suite.occ("config:app:get", "aps_suite", "teams", "--default-value=null")
        )
        if held is None:
            try:
                held = teams.of_folders(folders.listed(suite)) or None
            except ValueError as refused:
                print(f"teams of the copy: {refused}", file=sys.stderr)
        if held is None:
            return [NO_TEAMS]
        context.adopt(
            [
                {key: value for key, value in team.items() if key != "group"}
                for team in held
            ],
            apps.enabled(suite) & apps.OPTIONAL,
        )
    # The search step of the suite app waits for these apps; the files provider is the manifest's fork, which comes in
    # here.
    if failed := apps.ensure(context, "files_fulltextsearch"):
        return failed
    for key, value in answers(context).items():
        suite.occ("config:app:set", "aps_suite", key, f"--value={value}")
    # The end-of-install check alone names a search AIO switched off: the steps that need the groups do not wait for it.
    try:
        suite.occ("aps_suite:steps")
    except Unreachable as failure:
        # The suite app keeps a sentence for each step that failed: its name and the reason.
        failed = suite.occ(
            "config:app:get", "aps_suite", "failed", "--default-value=[]"
        )
        return [*json.loads(failed), str(failure)]


def check(context):
    return [OFF] if set(SEARCH_APPS) - apps.enabled(context.suite) else []
