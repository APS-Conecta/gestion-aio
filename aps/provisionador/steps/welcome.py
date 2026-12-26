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
from steps.people import ADMINS

NAME = "Página de bienvenida"
NEEDS = (
    "suite_steps",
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
MISSING = "Faltan estas carpetas de equipo: {}. Presiona «Reintentar»; si vuelve a ocurrir, contacta a APS Conecta."
WRONG = (
    "Estas carpetas de equipo no tienen los permisos declarados: {}. Presiona «Reintentar»; si vuelve a ocurrir, "
    "contacta a APS Conecta."
)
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


def listed(suite):
    """Each group folder by its mount point: its id and each group's permissions."""
    found = json.loads(suite.occ("groupfolders:list", "--output=json"))
    return {
        f["mountPoint"]: {"id": f["id"], "groups": f.get("groups_list") or {}}
        for f in (found.values() if isinstance(found, dict) else found)
    }


def wanted(context, kind, held, declared, *, app_groups=()):
    """Each declared folder's grants once the step is done, by mount point and group: each declared group's
    permissions, and each other group's that an upgrade keeps (`steps.kept`, the step's record under `kind`) as `held`
    (as `listed` answers it) has them, never one of `app_groups`, the groups an app grants a folder itself."""
    kept = steps.kept(
        context,
        kind,
        {
            mount: [group for group in held[mount]["groups"] if group not in app_groups]
            for mount in declared
            if mount in held
        },
        declared,
    )
    return {
        mount: {
            **{group: held[mount]["groups"][group] for group in kept.get(mount, [])},
            **{group: teams.bits(words) for group, words in grants.items()},
        }
        for mount, grants in declared.items()
    }


def grant(context, kind, held, declared, *, app_groups=()):
    """Give each declared folder's groups, {mount point: {group: permissions}}, their permissions where `held` (as
    `listed` answers it) has others, and no group the step does not want any (`wanted`)."""
    target = wanted(context, kind, held, declared, app_groups=app_groups)
    for mount, grants in declared.items():
        folder = held[mount]
        for group, words in grants.items():
            if folder["groups"].get(group) != teams.bits(words):
                context.suite.occ(
                    "groupfolders:group", str(folder["id"]), group, *words
                )
        for group in folder["groups"].keys() - target[mount].keys():
            context.suite.occ(
                "groupfolders:group", str(folder["id"]), group, "--delete"
            )


def reasons(context, kind, declared, *, app_groups=()):
    """What differs between the declared folders, by mount point with each group's permissions, and Groupfolders: the
    missing ones and those with other grants than the step wants (`wanted`), as Spanish reasons."""
    held = listed(context.suite)
    target = wanted(context, kind, held, declared, app_groups=app_groups)
    missing = [mount for mount in declared if mount not in held]
    wrong = [
        mount
        for mount in declared
        if mount in held and held[mount]["groups"] != target[mount]
    ]
    return [
        reason.format(", ".join(mounts))
        for reason, mounts in ((MISSING, missing), (WRONG, wrong))
        if mounts
    ]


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
