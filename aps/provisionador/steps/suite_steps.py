# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The answers the wizard hands to the Suite app (`aps_suite`) as its app configuration, and the Suite app's pending
steps, which install the suite's apps, set its Nextcloud settings and its brand, make its groups and its team folders and
keep what an administrator changed later. A step that configures an app needs this one, so it runs once the app is
there. The step suite_steps_again runs them once more, for the welcome step and the weekly digest's."""

import json

import apps
import teams
from suite import Unreachable

import brand
from steps import components, local_ai

NAME = "Pasos de la suite"
NEEDS = ("start",)
DISABLED = (
    "Estas aplicaciones no están activadas en Nextcloud: {}. Presiona «Reintentar»; si vuelve a ocurrir, "
    "contacta a APS Conecta."
)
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
    centre, jefaturas = context.centre, teams.jefaturas(context.teams)
    wanted = apps.chosen(context) + ([local_ai.CONNECTOR] if context.ai else [])
    stay_off = components.apps_off(context)
    return {
        "apps": json.dumps(
            {app["id"]: app["name"] for app in wanted if app["id"] not in stay_off},
            ensure_ascii=False,
        ),
        "timezone": centre["timezone"],
        "centre_code": centre["code"],
        "centre_type": centre["type"],
        "centre_comuna_cut": centre["comuna_code"],
        "centre_short_name": centre["short_name"],
        "centre_name": centre["name"],
        "centre_comuna": centre["comuna"],
        "centre_health_service": centre["health_service"],
        "address": context.name,
        "teams": json.dumps(
            [
                {
                    **team,
                    "group": teams.team_group(team),
                    "jefatura": jefaturas[team["id"]][1],
                }
                for team in context.teams
            ],
            ensure_ascii=False,
        ),
        "menu_color": brand.tokens()["--aps-violet-dark"],
        "theming": json.dumps(
            {
                "name": brand.SUITE,
                "productName": brand.SUITE,
                "url": brand.SITE,
                "slogan": brand.MOTTO,
            },
            ensure_ascii=False,
        ),
        # A server reaches «Listo», which an upgrade starts from and a copy is made after, only with its first index
        # built; the copy holds the index.
        **({"search_index": "built"} if context.upgrade or context.restored else {}),
        # Only an upgraded server holds the apps AIO's own start added; a restored one keeps those its copy brought.
        **({"startup_apps": "remove"} if context.upgrade else {}),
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
            # A copy without Groupfolders has none: the suite app's steps, which bring it, run below.
            on = "groupfolders" in apps.enabled(suite)
            found = suite.occ("groupfolders:list", "--output=json") if on else "[]"
            held = teams.of_folders(f["mountPoint"] for f in json.loads(found))
            if not held:
                return [NO_TEAMS]
        context.adopt(
            [
                {key: team[key] for key in ("id", "kind", "name", "folder")}
                for team in held
            ],
            apps.enabled(suite) & apps.OPTIONAL,
        )
    # Empty, for an upgraded or a restored server already holds the calendar's link: the welcome step then waits for
    # suite_steps_again, whose line in the wizard says why «Inicio» failed.
    return hand_over(context, efemerides="")


def hand_over(context, **more):
    """Hand the answers over, and `more` of them, and run the Suite app's pending steps; what failed, as Spanish
    reasons."""
    suite = context.suite
    for key, value in {**answers(context), **more}.items():
        suite.occ("config:app:set", "aps_suite", key, f"--value={value}")
    # The end-of-install check alone names a search AIO switched off: the steps that need the groups do not wait for it.
    try:
        suite.occ("aps_suite:steps")
        suite.browser_texts()  # an app the theme overrides texts of may be new
    except Unreachable as failure:
        # The suite app keeps a sentence for each step that failed: its name and the reason.
        failed = suite.occ(
            "config:app:get", "aps_suite", "failed", "--default-value=[]"
        )
        return [*json.loads(failed), str(failure)]


def check(context):
    on = apps.enabled(context.suite) | components.apps_off(context)
    off = [app["name"] for app in apps.chosen(context) if app["id"] not in on]
    return ([DISABLED.format(", ".join(off))] if off else []) + (
        [OFF] if set(components.APPS["fulltextsearch"]) - on else []
    )
