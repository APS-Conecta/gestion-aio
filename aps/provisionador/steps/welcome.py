# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The welcome page: every staff member lands on IntraVox («Inicio», a default fork app). IntraVox's site command
writes «Inicio», the other pages and the menu from the facts the step hands it at every run, and keeps what a person
changed in them; the step writes no page itself. Nextcloud's Dashboard, a second home with Nextcloud's own widgets
and voice, is off, so «Inicio» is the only one; without IntraVox, Nextcloud lands on Files. IntraVox keeps its pages in
the group folder Intranet, which grants every staff member what teams.SHARED declares, and no other group but
Nextcloud's administrators, as whom IntraVox's setup and occ reach the folder, and what an upgrade keeps of the grants
administrators added after «Listo» (`steps.kept`), but for IntraVox's own groups; IntraVox follows those grants, so
every staff member edits the pages."""

import json

import apps
import teams

import steps
from steps import differences
from steps.folders import grant, listed, reasons
from steps.people import ADMINS

NAME = "Página de bienvenida"
NEEDS = (
    "folders",
    "local_ai",
)  # the teams' folders, and «IA» among the apps that are on
APP = "intravox"
MOUNT = "Intranet"  # the group folder's name, as staff see it in Files
DASHBOARD = "dashboard"  # Nextcloud's Dashboard app, which the step turns off
IMPORTED = {
    "system": {"defaultapp": APP},
    "apps": {APP: {"groupfolder_name": MOUNT}},
}  # what occ config:import sets
SETTINGS = {
    **IMPORTED,
    "apps": {**IMPORTED["apps"], DASHBOARD: {"enabled": "no"}},
}  # what Nextcloud holds once done
GRANTS = {MOUNT: {**teams.SHARED, ADMINS: teams.MANAGE}}
KIND = "intranet_grants"  # in the record: the groups the step granted permissions in the Intranet
# IntraVox's own groups, which the suite never uses. IntraVox's first setup grants them the Intranet; the step takes
# back their grants whoever gave them, so an upgrade never keeps them as an administrator's.
INTRAVOX_GROUPS = ("IntraVox Admins", "IntraVox Editors", "IntraVox Users")
SETUP = (
    "intravox:setup",
    "--skip-demo",
)  # IntraVox's setup as its update hook runs it: folder and groups, no pages
SITE = (
    "intravox:site",
    "/dev/stdin",
)  # IntraVox's site command, with the facts on its input
CATEGORIES = [
    "cat-clinicos",
    "cat-tecnicos",
    "cat-administrativos",
    teams.JEFATURAS,
    teams.CARGO_ACCOUNTS,
]  # the groups the Directorio's «Categoría» filter offers


def facts(context, held):
    """What IntraVox's site command takes (its lib/Command/SiteCommand.php): the establishment, the declared teams, each
    by its group folder's id, which outlives a new name, the apps that are on and the Directorio's groups. `held` is
    the group folders, as `listed` answers them."""
    centre, jefaturas = context.centre, teams.jefaturas(context.teams)
    return {
        "establishment": {
            "name": centre["name"],
            "comuna": centre["comuna"],
            "servicio": centre["health_service"],
        },
        "teams": [
            {
                "id": str(held[team["folder"]]["id"]),
                "kind": teams.contract_kind(team),
                "name": team["name"],
                "jefatura": jefaturas[team["id"]][1],
                "folder": team["folder"],
            }
            for team in context.teams
        ],
        "apps": sorted(apps.enabled(context.suite)),
        "directory": {
            "categories": CATEGORIES,
            "serviceAccounts": teams.SERVICE_ACCOUNTS,
        },
    }


def run(context):
    suite = context.suite
    suite.occ(
        "config:import", stdin=json.dumps(IMPORTED)
    )  # IntraVox names its folder before it makes it
    suite.occ("app:disable", DASHBOARD)
    suite.occ(*SETUP)
    held = listed(suite)
    if MOUNT not in held:
        return reasons(context, KIND, GRANTS, app_groups=INTRAVOX_GROUPS)
    grant(context, KIND, held, GRANTS, app_groups=INTRAVOX_GROUPS)
    suite.occ(*SITE, stdin=json.dumps(facts(context, held)))
    return steps.record(context, KIND, GRANTS, check(context))


def check(context):
    return differences(context.suite, SETTINGS) + reasons(
        context, KIND, GRANTS, app_groups=INTRAVOX_GROUPS
    )
