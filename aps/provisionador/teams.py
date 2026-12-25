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

import re
import unicodedata

from deis import fold, hyphenated

STAFF = "all-staff"
JEFATURAS = "cat-jefaturas"
CATEGORIES = {
    JEFATURAS: "Jefaturas",
    "cat-clinicos": "Clínicos",
    "cat-tecnicos": "Técnicos",
    "cat-administrativos": "Administrativos",
}
# Two groups that grant no folder, app or role: the intranet's Directorio reads them, to hide the one and to offer the
# other as «Cargos».
SERVICE_ACCOUNTS = "service-accounts"
CARGO_ACCOUNTS = "cargo-accounts"
# The accounts no person holds, where the server has them: «IA»'s own and its Recordings account, both made by «IA».
SERVICE_USERS = ("ia-lectura", "ia-grabaciones")
# The cargos every establishment shares, in category order, each with the category its holders also join; {type} is the
# centre's DEIS type.
ROLES = {
    "role-director-cesfam": ("Director/a de {type}", JEFATURAS),
    "role-subdirector-jefe-tecnico": ("Subdirector/a Médico o Jefe Técnico", JEFATURAS),
    "role-jefe-sector-mais": ("Jefe/a de Sector (Gestión MAIS)", JEFATURAS),
    "role-jefe-some": ("Jefe/a de SOME", JEFATURAS),
    "role-jefe-farmacia": ("Jefe/a de Farmacia (Director/a Técnico/a)", JEFATURAS),
    "role-jefe-unidad": ("Jefe/a de Unidad", JEFATURAS),
    "role-jefe-programa": ("Jefe/a de Programa", JEFATURAS),
    "role-medico-gestor": ("Médico/a Gestor/a", JEFATURAS),
    "role-jefe-apoyo-clinico": ("Jefe/a de Apoyo Clínico", JEFATURAS),
    "role-jefe-servicios-generales": ("Jefe/a de Servicios Generales", JEFATURAS),
    "role-medico": ("Médico General / de Familia", "cat-clinicos"),
    "role-dentista": ("Cirujano Dentista", "cat-clinicos"),
    "role-quimico-farmaceutico": ("Químico/a Farmacéutico/a", "cat-clinicos"),
    "role-enfermeria": ("Enfermera/o", "cat-clinicos"),
    "role-matroneria": ("Matrona/Matrón", "cat-clinicos"),
    "role-kinesiologo": ("Kinesiólogo/a", "cat-clinicos"),
    "role-psicologo": ("Psicólogo/a", "cat-clinicos"),
    "role-trabajador-social": ("Trabajador/a Social", "cat-clinicos"),
    "role-nutricionista": ("Nutricionista", "cat-clinicos"),
    "role-terapeuta-ocupacional": ("Terapeuta Ocupacional", "cat-clinicos"),
    "role-fonoaudiologo": ("Fonoaudiólogo/a", "cat-clinicos"),
    "role-tecnologo-medico": ("Tecnólogo/a Médico/a", "cat-clinicos"),
    "role-educador-parvulos": ("Educador/a de Párvulos", "cat-clinicos"),
    "role-profesor-educacion-fisica": (
        "Profesor/a de Educación Física",
        "cat-clinicos",
    ),
    "role-gestor-comunitario": ("Gestor/a Comunitario/a", "cat-clinicos"),
    "role-medico-oftalmologo": ("Médico/a Oftalmólogo/a", "cat-clinicos"),
    "role-tens-procedimientos": ("TENS – Procedimientos / Vacunatorio", "cat-tecnicos"),
    "role-tens-farmacia": ("TENS – Farmacia / PNAC", "cat-tecnicos"),
    "role-tons": ("TONS (Técnico en Odontología)", "cat-tecnicos"),
    "role-podologo": ("Podólogo/a", "cat-tecnicos"),
    "role-tecnico-rehabilitacion": ("Técnico/a en Rehabilitación", "cat-tecnicos"),
    "role-facilitador-intercultural": ("Facilitador/a Intercultural", "cat-tecnicos"),
    "role-tecnico-salud": ("Técnico/a de Salud", "cat-tecnicos"),
    "role-administrativo-some": ("Administrativo SOME", "cat-administrativos"),
    "role-oirs": ("Encargado/a OIRS", "cat-administrativos"),
    "role-estadistica-rem": ("Encargado/a de Estadística (REM)", "cat-administrativos"),
    "role-conductor": ("Conductor (Ambulancia / Traslado)", "cat-administrativos"),
    "role-auxiliar-servicio": ("Auxiliar de Servicio", "cat-administrativos"),
    "role-informatico": ("Informático/a (Soporte TI)", "cat-administrativos"),
    "role-recursos-humanos": ("Recursos Humanos", "cat-administrativos"),
    "role-abastecimiento-finanzas": (
        "Abastecimiento y Finanzas",
        "cat-administrativos",
    ),
    "role-secretario-direccion": ("Secretario/a de Dirección", "cat-administrativos"),
    "role-guardia-seguridad": ("Guardia de Seguridad", "cat-administrativos"),
}
# By kind: the team id's prefix, the word the team's name starts with, the folder its folders sit in and the longest
# name it takes — a unidad's is 40 characters, so «Jefe/a de <Unidad>» stays within Nextcloud's 64-character display
# names. A unidad's name is the whole name, no word before it.
KINDS = {
    "sector": ("sector-", "Sector", "Sectores", 60),
    "program": ("prog-", "Programa", "Programas", 60),
    "unidad": ("unidad-", None, "Unidades", 40),
}
# Groupfolders' permission words: managing a folder reads, writes, deletes and shares in it.
MANAGE = ("read", "write", "delete", "share")
BITS = {
    "read": 1,
    "write": 6,
    "delete": 8,
    "share": 16,
}  # each word's permissions, as Groupfolders lists them
SHARED = {STAFF: MANAGE}  # a shared folder's grants: every staff member manages it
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
PRIVATE = (
    "Dirección",
    "Subdirección",
)  # the fixed private unidades, whose folders only the directorate's cargos manage and see
RESERVED = (
    *PRIVATE,
    "Recursos Humanos",
)  # the unidades no declaration may take: the fixed ones and the optional app's
DIRECTORATE = dict.fromkeys(
    (
        "role-director-cesfam",
        "role-subdirector-jefe-tecnico",
        "role-secretario-direccion",
    ),
    MANAGE,
)
# The folder of an optional app that keeps the folder's groups itself, by the app's id: the install creates it with
# these grants only when the operator ticked the app, and leaves its groups to the app from then on. «Recursos Humanos»
# gives its restricted folder to HR's cargo group and its Overview groups, and «IA» knows the folder by this exact mount
# point. Estadística finds «REM» by its mount point too: all staff read it, and SOME, who coordinates the REM, reads,
# writes and deletes in it without sharing it.
APP_FOLDERS = {
    "recursos_humanos": (
        "Unidades/Recursos Humanos",
        {**DIRECTORATE, "role-recursos-humanos": MANAGE},
    ),
    "estadistica": (
        "REM",
        {STAFF: ("read",), "role-jefe-some": ("read", "write", "delete")},
    ),
}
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


def team(kind, typed):
    """The team a typed name becomes, or None when it names none; ValueError, in Spanish, for one that cannot be a
    name."""
    prefix, word, parent, longest = KINDS[kind]
    name = " ".join(unicodedata.normalize("NFC", typed).split())
    if not name.isprintable():
        raise ValueError(NOT_TEXT.format(name))
    if len(name) > longest:
        raise ValueError(TOO_LONG.format(name, longest))
    if word and re.match(rf"{word.lower()}\b", fold(name)):
        name = name[len(word) :].strip(" -:")
    name = name.replace("/", "-")  # a «/» would nest the team's folder
    if not hyphenated(name):
        return None
    full = f"{word} {name}" if word else name
    return {
        "id": hyphenated(prefix + name)[:64].rstrip("-"),
        "kind": kind,
        "name": full,
        "folder": f"{parent}/{full if kind == 'sector' else name}",
    }


def declare(sectors, programs, unidades=None):
    """The teams the typed sectors, programs and unidades become, sectors first, each once. The unidades are the
    standard five while the operator has not changed them (None); a unidad name that folds onto a reserved name, a
    sector or another unidad is refused, for two teams would share a folder, a group or an account; so is a program whose
    jefe.programa-<the program> a sector or unidad also holds."""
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
            if declared := team(kind, typed):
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


def team_group(team):
    """The id of a sector's or a unidad's Team group, never a cargo's «role-»; None for a program, which has none."""
    if team["kind"] == "program":
        return None
    return "team-" + team["id"].removeprefix(KINDS[team["kind"]][0])


def groups(centre_type, declared=()):
    """Every group the install creates, by id, with its name: the staff-wide group, the service accounts' and the cargo
    accounts' groups, the declared sectors' and unidades' Team groups, the categories and the roles."""
    return {
        STAFF: "Todo el personal",
        SERVICE_ACCOUNTS: "Cuentas de servicio",
        CARGO_ACCOUNTS: "Cargos",
        **{team_group(team): team["name"] for team in declared if team_group(team)},
        **CATEGORIES,
        **{role: name.format(type=centre_type) for role, (name, _) in ROLES.items()},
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
        PROTOCOLS: SHARED,
        **{unidad_folder(unit): DIRECTORATE for unit in PRIVATE},
        **{team["folder"]: SHARED for team in teams},
    }


def app_folders(optional):
    """The folders of the ticked optional apps, by mount point, with the grants the install gives each as it creates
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


def escriba_teams(teams):
    """The teams «IA» offers as shared destinations, as its app config holds them: id, kind (sector, programa, unidad,
    or equipo for the fixed Dirección and Subdirección), bare name, group folder mount point and jefatura username.
    The ids are the teams' own, unidad-direccion and unidad-subdireccion for the fixed ones."""
    jefe = jefaturas(teams)
    declared = [
        {
            "id": team["id"],
            "kind": "programa" if team["kind"] == "program" else team["kind"],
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
