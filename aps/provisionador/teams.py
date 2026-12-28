# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The establishment's teams and what the install declares from them, in one place: the groups, the group folders with
each group's permissions, and the cargo accounts.

A team is a sector, a program or a unidad the operator declares on «Equipos», a shared folder. A sector's or a unidad's
has a Team group (team-<slug>): the people the planilla places in it and its jefatura, which alone administers it.
«Norte», «Sector Norte» and «sector norte» are one team, Sector Norte: its id is sector-norte and its folder
Sectores/Sector Norte. «Cardiovascular» and «Programa Cardiovascular» are Programa Cardiovascular,
prog-cardiovascular, in Programas/Cardiovascular. A unidad is one of the establishment's working units: its folder is
Unidades/<name> and its jefatura is the cargo account jefe.<its slug> (jefe.dental, «Jefe/a de Dental»), but SOME's
and Farmacia's own (jefe.some, jefe.farmacia); its name may clash with no sector, unidad or fixed private unidad.
Group ids are old gestion's; their names are Spanish, and a name that names the kind of establishment names the
centre's DEIS type (Director/a de SAPU). Groups do not nest: an account is in the staff-wide group, its role's category,
its role and its Team group, and each folder grants groups.
"""

import json
import re
import unicodedata
from pathlib import Path

from deis import fold, hyphenated

STAFF = "all-staff"
JEFATURAS = "cat-jefaturas"
# Two groups that grant no folder, app or role: the intranet's Directorio reads them, to hide the one and to offer the
# other as «Cargos».
SERVICE_ACCOUNTS = "service-accounts"
CARGO_ACCOUNTS = "cargo-accounts"
INTRANET = "Intranet"  # IntraVox's group folder, by its mount point
CALENDAR_USER = "efemerides-salud"  # the owner of the calendar «Efemérides Salud»
# The accounts no person holds, where the server has them: «IA»'s own and its Recordings account, both made by «IA», and
# the calendar's owner.
SERVICE_USERS = ("ia-lectura", "ia-grabaciones", CALENDAR_USER)
# The groups every establishment has, by id: each one's name, {type} the centre's DEIS type, and a cargo's category,
# whose group its holders also join. The Suite app, whose groups step makes them (0011-groups), carries the file.
CARRIED = (
    Path(__file__).resolve().parents[1] / "suite/lib"
)  # aps/suite, or suite/ in the bundle
FIXED = json.loads((CARRIED / "groups.json").read_text(encoding="utf-8"))
# The group folders but the Intranet, each group's permissions in them as Groupfolders' words: the fixed ones by mount
# point, what each declared team's grants, and that of each optional app that has one. The Suite app, whose folders step
# makes them (0018-team-folders), carries the file.
FOLDERS = json.loads((CARRIED / "folders.json").read_text(encoding="utf-8"))
# The cargos, in category order: each one's name and category.
ROLES = {
    group: (fixed["name"], fixed["category"])
    for group, fixed in FIXED.items()
    if "category" in fixed
}
# By kind: the team id's prefix, the word the team's name starts with, the folder its folders sit in and the longest
# name it takes — a sector's is 53 characters without its word, so «Sector <name>» fits the 60 of a unidad's name in
# Tótem; a unidad's is 40, so «Jefe/a de <Unidad>» stays within Nextcloud's 64-character display names. A unidad's name
# is the whole name, no word before it.
KINDS = {
    "sector": ("sector-", "Sector", "Sectores", 53),
    "program": ("prog-", "Programa", "Programas", 60),
    "unidad": ("unidad-", None, "Unidades", 40),
}
SAVED_SECTOR = 60  # the longest sector up to v1.4.0, which a restored copy keeps
# Groupfolders' permission words: managing a folder reads, writes, deletes and shares in it.
MANAGE = ("read", "write", "delete", "share")
BITS = {
    "read": 1,
    "write": 6,
    "delete": 8,
    "share": 16,
}  # each word's permissions, as Groupfolders lists them
SHARED = FOLDERS["team"]  # a shared folder's grants: every staff member manages it
PROTOCOLS = (
    "Protocolos y normativa"  # the folder of the establishment's protocols and rules
)
UNITS = (
    "SOME",
    "Farmacia",
    "Dental",
    "OIRS",
    "Estadística-REM",
)  # the unidades «Equipos» starts with, until the operator edits them
# The fixed private unidades, whose folders only the directorate's cargos manage and see, in the order of POSITIONS,
# which `zip(PRIVATE, POSITIONS)` needs.
PRIVATE = tuple(
    mount.removeprefix("Unidades/")
    for mount in FOLDERS["fixed"]
    if mount.startswith("Unidades/")
)
RESERVED = (
    *PRIVATE,
    "Recursos Humanos",
)  # the unidades no declaration may take: the fixed ones and the optional app's
DIRECTORATE = FOLDERS["fixed"]["Unidades/Dirección"]  # its cargos, by their group
# The folder of an optional app that keeps the folder's groups itself, by the app's id: the Suite app makes it with
# these grants only when the operator ticked the app, and leaves its groups to the app from then on. «Recursos Humanos»
# gives its restricted folder to HR's cargo group and its Overview groups, and «IA» knows the folder by this exact mount
# point. The app shows the Secretario/a de Dirección their own record only, so the folder is not theirs either.
# Estadística finds «REM» by its mount point too: all staff read it, and SOME, who coordinates the REM, reads, writes
# and deletes in it without sharing it.
APP_FOLDERS = FOLDERS["apps"]
# The positions every establishment has, whatever its unidades: username, name and role.
POSITIONS = (
    ("director", "Director/a de {type}", "role-director-cesfam"),
    (
        "subdirector",
        "Subdirector/a Médico o Jefe Técnico",
        "role-subdirector-jefe-tecnico",
    ),
)
# The declared unidades whose jefatura is its own cargo, by the unidad's folded name: username, display name and role.
# Every other unidad's is jefe.<its slug> with the shared «Jefe/a de Unidad».
UNIT_POSITIONS = {
    "some": ("jefe.some", "Jefe/a de SOME", "role-jefe-some"),
    "farmacia": (
        "jefe.farmacia",
        "Jefe/a de Farmacia (Director/a Técnico/a)",
        "role-jefe-farmacia",
    ),
}
# The cargo of each kind of team's jefatura; a unidad of UNIT_POSITIONS has its own.
JEFATURA_ROLES = {
    "sector": "role-jefe-sector-mais",
    "program": "role-jefe-programa",
    "unidad": "role-jefe-unidad",
}
# The cargos only cargo accounts hold, one holder per post, whether «Equipos» declares their team or not.
HELD = {
    *(role for *_, role in (*POSITIONS, *UNIT_POSITIONS.values())),
    *JEFATURA_ROLES.values(),
}
NOT_NAMES = "Escribe los sectores, los programas y las unidades como listas de nombres."
NOT_TEXT = "«{}» tiene caracteres que no son texto."
TOO_LONG = "«{}» es demasiado largo: usa a lo más {} caracteres."
NOT_UNIT = (
    "«{}» ya está en uso: coinciden mayúsculas, minúsculas y tildes con una unidad fija (Dirección o "
    "Subdirección), Recursos Humanos, un sector u otra unidad. Escribe otro nombre."
)
PROGRAM_CLASH = (
    "No hay un nombre de usuario libre para la jefatura de «{}»: «{}» ya tiene {}. "
    "Escribe otro nombre para uno de los dos."
)


def team(kind, typed, saved=False):
    """The team a typed name becomes, or None when it names none; ValueError, in Spanish, for one that cannot be a
    name. A `saved` name is one a server already has: a sector's may be as long as SAVED_SECTOR."""
    prefix, word, parent, longest = KINDS[kind]
    name = " ".join(unicodedata.normalize("NFC", typed).split())
    if not name.isprintable():
        raise ValueError(NOT_TEXT.format(name))
    bare = name
    if word and re.match(rf"{word.lower()}\b", fold(name)):
        bare = name[len(word) :].strip(" -:")
    if kind == "sector":
        name, longest = bare, SAVED_SECTOR if saved else longest
    if len(name) > longest:
        raise ValueError(TOO_LONG.format(name, longest))
    name = bare.replace("/", "-")  # a «/» would nest the team's folder
    if not hyphenated(name):
        return None
    full = f"{word} {name}" if word else name
    return {
        "id": hyphenated(prefix + name)[:64].rstrip("-"),
        "kind": kind,
        "name": full,
        "folder": f"{parent}/{full if kind == 'sector' else name}",
    }


def declare(sectors, programs, unidades=None, saved=False):
    """The teams the typed sectors, programs and unidades become, sectors first, each once. The unidades are the
    standard five while the operator has not changed them (None); a unidad name that folds onto a reserved name, a
    sector or another unidad is refused, for two teams would share a folder, a group or an account; so is a program whose
    jefe.programa-<the program> a sector or unidad also holds. `saved` is `team`'s."""
    if unidades is None:
        unidades = list(UNITS)
    found, taken = {}, {hyphenated(name) for name in RESERVED}
    for kind, names in (
        ("sector", sectors),
        ("program", programs),
        ("unidad", unidades),
    ):
        if not (
            isinstance(names, list) and all(isinstance(name, str) for name in names)
        ):
            raise ValueError(NOT_NAMES)
        for typed in names:
            if declared := team(kind, typed, saved):
                if kind == "unidad":
                    slug = declared["id"].removeprefix(KINDS["unidad"][0])
                    if slug in taken:
                        raise ValueError(NOT_UNIT.format(declared["name"]))
                    taken.add(slug)
                elif kind == "sector":
                    taken.add(declared["id"])  # «Sector Norte» is its name too
                    taken.add(declared["id"].removeprefix(KINDS["sector"][0]))
                found.setdefault(declared["id"], declared)
    # refuses a program whose jefatura has no free username
    cargo_accounts(found.values(), "")
    return list(found.values())


def of_folders(mounts):
    """The teams among the group folders' mount points, in the order the folders were made, as `declare` gives them. A
    folder that is no team's is left out: `team` refuses its name or would give the team another folder, or `declare`
    refuses it beside the ones before it."""
    kinds = {parent: kind for kind, (_, _, parent, _) in KINDS.items()}
    typed, found = {kind: [] for kind in KINDS}, []
    for mount in mounts:
        parent, _, name = mount.partition("/")
        if not (kind := kinds.get(parent)):
            continue
        if kind == "sector":
            # `team` adds the word its folder has, and takes one away from a name that repeats it
            name = re.sub(r"^Sector (?!(?i:sector)\b)", "", name)
        try:
            its = team(kind, name, saved=True)
            if its and its["folder"] == mount:
                beside = {**typed, kind: [*typed[kind], name]}
                found, typed = declare(*beside.values(), saved=True), beside
        except ValueError:
            continue
    return found


def team_group(team):
    """The id of a sector's or a unidad's Team group, never a cargo's «role-»; None for a program, which has none."""
    if team["kind"] == "program":
        return None
    return "team-" + team["id"].removeprefix(KINDS[team["kind"]][0])


def groups(centre_type, declared=()):
    """Every group the install creates, by id, with its name: the staff-wide group, the service accounts' and the cargo
    accounts' groups, the categories, the roles and the declared sectors' and unidades' Team groups."""
    return {
        **{
            group: fixed["name"].format(type=centre_type)
            for group, fixed in FIXED.items()
        },
        **{team_group(team): team["name"] for team in declared if team_group(team)},
    }


def bits(words):
    return sum(BITS[word] for word in words)


def unidad_folder(name):
    """The mount point of a fixed private unidad's group folder."""
    return f"Unidades/{name}"


def folders(teams):
    """Every group folder but the Intranet, by its mount point, with each group's permissions in it: every staff
    member manages the protocols folder and each declared team's folder — sector, program or unidad — and the fixed
    private unidades' only the directorate's cargos, which nobody else sees."""
    return {
        **FOLDERS["fixed"],
        **{team["folder"]: SHARED for team in teams},
    }


def app_folders(optional):
    """The folders of the ticked optional apps, by mount point, with the grants the Suite app gives each as it makes
    it."""
    return dict(folder for app, folder in APP_FOLDERS.items() if app in optional)


def unit_position(team):
    """A declared unidad's jefatura: username, display name and role. SOME's and Farmacia's are their own; every
    other unidad's is jefe.<its slug> with the shared «Jefe/a de Unidad», displayed «Jefe/a de <Unidad>»."""
    fixed = UNIT_POSITIONS.get(fold(team["name"]))
    return fixed or (
        "jefe." + team["id"].removeprefix(KINDS["unidad"][0]),
        f"Jefe/a de {team['name']}",
        JEFATURA_ROLES["unidad"],
    )


def jefaturas(teams):
    """Each declared team's jefatura, by the team's id: username, display name and role. A unidad's is its own (see
    unit_position), a sector's jefe.<the sector> (jefe.norte) and a program's jefe.<the program> (jefe.cardiovascular),
    or jefe.programa-<the program> when a sector or unidad holds that username (a program whose jefe.programa-<the
    program> a sector or unidad also holds is refused)."""
    found, holder = {}, {}  # the jefatura and the team behind each username one took
    for team in teams:
        if team["kind"] == "unidad":
            found[team["id"]] = unit_position(team)
        elif team["kind"] == "sector":
            user = "jefe." + team["id"].removeprefix(KINDS["sector"][0])
            found[team["id"]] = (
                user,
                f"Jefe/a de {team['name']}",
                JEFATURA_ROLES["sector"],
            )
        else:
            continue
        holder[found[team["id"]][0]] = team["name"]
    for team in teams:  # after the others, so a program yields a username they hold
        if team["kind"] == "program":
            user = "jefe." + team["id"].removeprefix(KINDS["program"][0])
            if user in holder:
                user = "jefe.programa-" + user.removeprefix("jefe.")
                if user in holder:
                    raise ValueError(
                        PROGRAM_CLASH.format(team["name"], holder[user], user)
                    )
            holder[user] = team["name"]
            found[team["id"]] = (
                user,
                f"Jefe/a de {team['name']}",
                JEFATURA_ROLES["program"],
            )
    return found


def cargo_accounts(teams, centre_type):
    """The cargo accounts, each with its username, name, cargo, Team group (None without one), groups and the groups it
    administers: one per position every establishment has and the jefatura of each declared team (see jefaturas). The
    directorate's administer «Todo el personal», so they set a temporary password for every staff member; a sector's or
    unidad's is a member and admin of its Team group; a program's administers none."""
    accounts = {
        user: account(user, name.format(type=centre_type), role)
        for user, name, role in POSITIONS
    }
    team_groups = {team["id"]: team_group(team) for team in teams}
    for team_id, (user, name, role) in jefaturas(teams).items():
        accounts[user] = account(user, name, role, team_groups[team_id])
    return list(accounts.values())


def contract_kind(team):
    """The team's kind as our apps take it: sector, programa or unidad."""
    return "programa" if team["kind"] == "program" else team["kind"]


def escriba_teams(teams):
    """The teams «IA» offers as shared destinations, as its app config holds them: id, kind (sector, programa, unidad,
    or equipo for the fixed Dirección and Subdirección), bare name, group folder mount point and jefatura username.
    The ids are the teams' own, unidad-direccion and unidad-subdireccion for the fixed ones."""
    jefe = jefaturas(teams)
    declared = [
        {
            "id": team["id"],
            "kind": contract_kind(team),
            "name": team["name"].removeprefix((KINDS[team["kind"]][1] or "") + " "),
            "folder": team["folder"],
            "jefatura": jefe[team["id"]][0],
        }
        for team in teams
    ]
    fixed = [
        {
            "id": KINDS["unidad"][0] + hyphenated(name),
            "kind": "equipo",
            "name": name,
            "folder": unidad_folder(name),
            "jefatura": user,
        }
        for name, (user, _, _) in zip(PRIVATE, POSITIONS)
    ]
    return [*declared, *fixed]


def account(user, name, role, group=None):
    """A jefatura cargo account with that role, a member of its Team group, `group`, if it has one."""
    own = [group] if group else []
    return {
        "user": user,
        "name": name,
        "cargo": role,
        "team": group,
        "groups": [role, JEFATURAS, STAFF, *own],
        "administers": [STAFF] if role in DIRECTORATE else own,
    }
