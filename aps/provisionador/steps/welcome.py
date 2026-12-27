# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The welcome page: every staff member lands on IntraVox («Inicio», a default fork app). IntraVox's site command
writes «Inicio», the other pages and the menu from the facts the step hands it at every run, and keeps what a person
changed in them; the step writes no page itself. Nextcloud's Dashboard, a second home with Nextcloud's own widgets
and voice, is off, so «Inicio» is the only one; without IntraVox, Nextcloud lands on Files. IntraVox keeps its pages in
the group folder Intranet, which grants every staff member what teams.SHARED declares, and no other group but
Nextcloud's administrators, as whom IntraVox's setup and occ reach the folder, and what an upgrade keeps of the grants
administrators added after «Listo» (`steps.kept`), but for IntraVox's own groups. Groupfolders' advanced permissions
narrow those grants, and IntraVox follows both: the menu, «Inicio» and the establishment's avisos are the Jefaturas' and
the administrators' to edit, and every staff member edits the other pages (`rules_wanted`)."""

import json

import apps
import teams

import steps
from steps import differences, efemerides
from steps.people import ADMINS

NAME = "Página de bienvenida"
NEEDS = (
    "suite_steps",
    "local_ai",
    "efemerides",
)  # the teams' folders, «IA» among the apps that are on, and the health days' link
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
LOOSE = (
    "Estas carpetas de la intranet no tienen los permisos avanzados declarados: {}. Presiona «Reintentar»; si vuelve a "
    "ocurrir, contacta a APS Conecta."
)
GRANTS = {MOUNT: {**teams.SHARED, ADMINS: teams.MANAGE}}
SITE_ROOT = "es"  # the Intranet's folder with the pages and the menu, as IntraVox's site command names it
# Its folders whose content only the Jefaturas and the administrators, who adopt a new «Inicio», change.
RESTRICTED = (SITE_ROOT, f"{SITE_ROOT}/inicio", f"{SITE_ROOT}/Avisos/Establecimiento")
READ = teams.bits(("read",))
CHANGE = teams.bits(("write", "delete"))  # to write, create and delete
# The two advanced permissions the step sets, as Groupfolders lists one: the bits it sets and those of them it allows.
ALLOW, DENY = (CHANGE, CHANGE), (CHANGE, 0)
WORDS = {
    ALLOW: ("+write", "+create", "+delete"),
    DENY: ("-write", "-create", "-delete"),
}  # each as occ takes it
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
    """Each group folder by its mount point: its id, each group's permissions and whether it has advanced ones."""
    found = json.loads(suite.occ("groupfolders:list", "--output=json"))
    return {
        f["mountPoint"]: {
            "id": f["id"],
            "groups": f.get("groups_list") or {},
            "acl": f["acl"],
        }
        for f in (found.values() if isinstance(found, dict) else found)
    }


def wanted(context, held):
    """The Intranet's grants once the step is done, by mount point and group: each declared group's permissions, and
    each other group's that an upgrade keeps (`steps.kept`) as `held` (as `listed` answers it) has them, never one of
    IntraVox's own groups."""
    kept = steps.kept(
        context,
        KIND,
        {
            mount: [
                group for group in held[mount]["groups"] if group not in INTRAVOX_GROUPS
            ]
            for mount in GRANTS
            if mount in held
        },
        GRANTS,
    )
    return {
        mount: {
            **{group: held[mount]["groups"][group] for group in kept.get(mount, [])},
            **{group: teams.bits(words) for group, words in grants.items()},
        }
        for mount, grants in GRANTS.items()
    }


def grant(context, held):
    """Give the Intranet's declared groups their permissions where `held` (as `listed` answers it) has others, and no
    group the step does not want any (`wanted`)."""
    target = wanted(context, held)
    for mount, grants in GRANTS.items():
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


def rules_held(suite, folder):
    """Each group's advanced permissions in the Intranet, `folder` as `listed` answers it, by path; none while they are
    off."""
    if not folder["acl"]:
        return {}
    found = json.loads(
        suite.occ("groupfolders:permissions", str(folder["id"]), "--output=json")
    )
    return {
        path: {
            rule["mapping"]["id"]: (rule["mask"], rule["permissions"])
            for rule in rules
            if rule["mapping"]["type"] == "group"
        }
        for path, rules in (found.items() if isinstance(found, dict) else ())
    }


def rules_wanted(suite, folder, held):
    """The advanced permissions the step wants in the Intranet, by path and group: every staff member changes each page
    folder right below SITE_ROOT, and only the Jefaturas and the administrators the RESTRICTED ones. IntraVox's own
    folders there, which hold no page, stay as SITE_ROOT; so does a page of `held` (as `rules_held` answers it) that an
    administrator closed to the staff, who would read it again."""
    pages = [
        f"{SITE_ROOT}/{name}"
        for name in suite.subfolders(folder["id"], SITE_ROOT)
        if name not in ("images", "files") and not name.startswith("_")
    ]
    closed = {
        path
        for path, rules in held.items()
        for sets, allows in [rules.get(teams.STAFF, ALLOW)]
        if sets & ~allows & READ
    }
    return {
        **{path: {teams.STAFF: ALLOW} for path in pages if path not in closed},
        **{
            path: {teams.STAFF: DENY, teams.JEFATURAS: ALLOW, ADMINS: ALLOW}
            for path in RESTRICTED
        },
    }


def rules_missing(suite, folder):
    """Each advanced permission the step wants (`rules_wanted`) and the Intranet does not have, as (path, group, rule).
    The pages' come first, so no staff member loses one while SITE_ROOT closes."""
    held = rules_held(suite, folder)
    return [
        (path, group, rule)
        for path, rules in rules_wanted(suite, folder, held).items()
        for group, rule in rules.items()
        if held.get(path, {}).get(group) != rule
    ]


def restrict(suite, folder):
    """Give the Intranet the advanced permissions it misses; those an administrator gave any other group stay."""
    if not folder["acl"]:
        suite.occ("groupfolders:permissions", str(folder["id"]), "--enable")
        folder = {**folder, "acl": True}
    for path, group, rule in rules_missing(suite, folder):
        suite.occ(
            "groupfolders:permissions",
            str(folder["id"]),
            f"--group={group}",
            "--",
            path,
            *WORDS[rule],
        )


def reasons(context):
    """What differs between the Intranet the step wants and Groupfolders, as Spanish reasons: the folder is missing, or
    has other grants (`wanted`) or advanced permissions (`rules_missing`)."""
    held = listed(context.suite)
    target = wanted(context, held)
    missing = [mount for mount in GRANTS if mount not in held]
    wrong = [
        mount
        for mount in GRANTS
        if mount in held and held[mount]["groups"] != target[mount]
    ]
    loose = sorted(
        {path for path, *_ in rules_missing(context.suite, held[MOUNT])}
        if MOUNT in held
        else ()
    )
    return [
        reason.format(", ".join(folders))
        for reason, folders in ((MISSING, missing), (WRONG, wrong), (LOOSE, loose))
        if folders
    ]


def facts(context, held):
    """What IntraVox's site command takes (its lib/Command/SiteCommand.php): the establishment, the declared teams, each
    by its group folder's id, which outlives a new name, the apps that are on, the Directorio's groups and the public
    link of the calendar «Efemérides Salud». `held` is the group folders, as `listed` answers them."""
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
        "efemerides": efemerides.held(context.suite)["link"],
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
        return reasons(context)
    grant(context, held)
    suite.occ(*SITE, stdin=json.dumps(facts(context, held)))
    restrict(suite, held[MOUNT])
    return steps.record(context, KIND, GRANTS, check(context))


def check(context):
    return differences(context.suite, SETTINGS) + reasons(context)
