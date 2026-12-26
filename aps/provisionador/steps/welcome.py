# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The welcome page: every staff member lands on IntraVox («Inicio», a default fork app), whose home page names the
establishment and says where its shared folders are. Nextcloud's Dashboard, a second home with Nextcloud's own widgets
and voice, is off, so «Inicio» is the only one; without IntraVox, Nextcloud lands on Files. IntraVox keeps its pages in
the group folder Intranet, which grants every staff member what teams.SHARED declares, and no other group but
Nextcloud's administrators, as whom IntraVox's setup and occ reach the folder, and what an upgrade keeps of the grants
administrators added after «Listo» (`steps.kept`), but for IntraVox's own groups; IntraVox follows those grants, so
every staff member edits the pages. A page that is already there stays as staff left it."""

import json

import teams

import steps
from steps import differences
from steps.people import ADMINS

NAME = "Página de bienvenida"
NEEDS = ("suite_steps",)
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
GREETING = "Bienvenida"  # the home page's first heading
HOME = "page-aps-00000001-0000-4000-8000-000000000001"
LINKS = (
    ("Archivos", "Las carpetas del establecimiento", "/apps/files/", "folder"),
    ("Calendario", "La agenda del equipo", "/apps/calendar/", "calendar"),
    ("Contactos", "Teléfonos y correos", "/apps/contacts/", "contacts"),
    ("Talk", "Mensajes y videollamadas", "/apps/spreed/", "chat"),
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


def row(*widgets, **style):
    return {
        "columns": 1,
        **style,
        "widgets": [{"column": 1, "order": n, **w} for n, w in enumerate(widgets, 1)],
    }


def joined(names):
    """«A», «A y B», «A, B y C»: the unidades as the welcome page lists them."""
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " y " + names[-1]


def pages(centre, declared):
    """The home page and the menu, by their path in the Intranet folder; the page names the unidades «Equipos»
    declared."""
    directorate = [
        teams.ROLES[role][0].format(type=centre["type"]) for role in teams.DIRECTORATE
    ]
    units = [team["name"] for team in declared if team["kind"] == "unidad"]
    each = "la carpeta de cada sector, de cada programa" + (
        f" y de cada unidad ({joined(units)})" if units else ""
    )
    folders = (
        "Todo lo compartido es de todo el personal: en «Archivos», lees, escribes, borras y compartes en "
        f"{each}, y en {MOUNT}, donde puedes editar esta página. Las carpetas {' y '.join(teams.PRIVATE)} son del "
        f"equipo directivo: solo las ven {', '.join(directorate[:-1])} y {directorate[-1]}."
    )
    home = {
        "uniqueId": HOME,
        "title": "Inicio",
        "language": "es",
        "layout": {
            "columns": 1,
            "sideColumns": [],
            "rows": [
                row(
                    {"type": "heading", "content": GREETING, "level": 3},
                    {"type": "heading", "content": centre["name"], "level": 1},
                    {
                        "type": "text",
                        "content": f"{centre['comuna']} · {centre['health_service']}",
                    },
                    backgroundColor="var(--color-primary-element)",
                ),
                row({"type": "text", "content": folders}),
                row(
                    {
                        "type": "links",
                        "title": "",
                        "layout": "tiles",
                        "columns": len(LINKS),
                        "items": [
                            {
                                "title": title,
                                "text": text,
                                "url": url,
                                "icon": icon,
                                "target": "_self",
                            }
                            for title, text, url, icon in LINKS
                        ],
                    }
                ),
            ],
        },
    }
    menu = {
        "type": "megamenu",
        "items": [
            {
                "id": "nav_inicio",
                "title": "Inicio",
                "uniqueId": HOME,
                "url": None,
                "target": None,
                "children": [],
            }
        ],
    }
    return {
        path: json.dumps(page, ensure_ascii=False, indent=1) + "\n"
        for path, page in (("es/home.json", home), ("es/navigation.json", menu))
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
    suite.seed(held[MOUNT]["id"], pages(context.centre, context.teams))
    suite.occ("intravox:reindex")
    return steps.record(context, KIND, GRANTS, check(context))


def check(context):
    return differences(context.suite, SETTINGS) + reasons(
        context, KIND, GRANTS, app_groups=INTRAVOX_GROUPS
    )
