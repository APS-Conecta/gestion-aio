# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The people spreadsheet the operator downloads on «Equipos» as an Excel workbook built for the centre, fills in and
uploads, as Excel or as CSV with «;»: a first row naming the columns, one grey row per cargo account, which the upload
skips, then one person per row. A person's cargo is blank or one of the cargo names teams.py gives but those cargo
accounts hold, their sector or unidad blank, as it must be for the directorate's cargos, or one «Equipos» declares;
exactly one person is the first administrator, «sí» in «Primer administrador», and not one retired with «Retirar».
Headers, cargos and «sí» are read without accents or capitals. The suite's administrator and the cargo accounts keep
their usernames.
Both formats become the same rows, each numbered by its line; each error names its line, and a spreadsheet with any
error loads nobody.
"""

import csv
import io
import itertools
import re
import unicodedata

import teams
import workbook

from deis import fold

# Each column of «Personal»: its header, whether it is required, what it takes, which its cells' tip shows, and an
# example. «Instrucciones» explains them.
GUIDE = (
    (
        "Usuario",
        "Sí",
        (
            "Con él la persona entra a la suite: hasta 64 letras minúsculas sin tildes, números, puntos y "
            "guiones, comenzando con una letra o un número. No puede repetirse ni ser «admin» o el usuario "
            "de una cuenta de cargo."
        ),
        "ana.rojas",
    ),
    (
        "Nombre",
        "Sí",
        "Su nombre o sus nombres. Con los apellidos, a lo más 64 caracteres.",
        "Ana María",
    ),
    ("Apellidos", "Sí", "Sus apellidos.", "Rojas Núñez"),
    ("Correo", "No", "Su correo electrónico.", "ana.rojas@example.org"),
    (
        "Cargo",
        "No",
        (
            "Uno de la lista de la celda, donde no están los de las filas grises. Si el suyo no está, déjalo "
            "vacío: la persona tendrá igual su cuenta, en «Todo el personal»."
        ),
        "Enfermera/o",
    ),
    (
        "Sector o unidad",
        "No",
        (
            "Uno de la lista de la celda: donde trabaja la persona. Déjalo vacío si es del equipo directivo, porque la "
            "jefatura del sector o unidad podría cambiar su contraseña, o si no trabaja en ninguno."
        ),
        "Farmacia",
    ),
    (
        "Primer administrador",
        "En una persona",
        (
            "«sí» para la persona que administrará la suite, y solo para ella; "
            "«no» o vacío para las demás."
        ),
        "sí",
    ),
)
COLUMNS = tuple(column for column, *_ in GUIDE)
HOW = (
    (
        "Cómo completarla",
        "",
        (
            "Escribe una persona por fila en la hoja «Personal», debajo de las filas grises. Al seleccionar una "
            "celda, verás qué acepta su columna."
        ),
    ),
    (
        "Las filas grises",
        "",
        (
            "Son las cuentas de cargo que crea la instalación, como «director»: no llevan nombre ni correo, y no "
            "se cambian. Cada cargo de esas filas es solo de su cuenta: quien ocupa el puesto va más abajo, en su "
            "propia fila, con el cargo de su profesión. Si cambias los equipos, descarga la planilla de nuevo. La "
            "hoja está protegida sin contraseña."
        ),
    ),
    (
        "Cómo guardarla",
        "",
        (
            "Guárdala como libro de Excel (.xlsx); en Google Sheets, con Archivo > Descargar > "
            "Microsoft Excel (.xlsx). También puedes guardar la hoja «Personal» como CSV delimitado por "
            "«;»."
        ),
    ),
    (
        "Cómo subirla",
        "",
        (
            "En «Equipos», presiona «Subir la planilla completa» y elige el archivo. Si tiene errores, la "
            "página los nombra por línea: corrígelos y súbela de nuevo."
        ),
    ),
)
FILE = "planilla-personal.xlsx"
PERSONAL, LISTS = "Personal", "Listas"
ANSWERS = ("sí", "no")  # «Primer administrador»'s list
ZIP = b"PK\x03\x04"  # how a workbook's bytes begin
ADMINISTRATOR = "admin"  # the suite's administrator, whom AIO creates
USER = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
EMAIL = re.compile(r"\w[\w.+'-]*@[\w-]+(\.[\w-]+)+")
LONGEST = 64  # characters in a display name, as Nextcloud keeps it
FIRST_ADMIN = {
    "si": True,
    "no": False,
    "": False,
}  # «Primer administrador»'s answers, accent- and case-blind

HEADER = (
    "Línea 1: debe nombrar las columnas {}, en un CSV separadas por «;». Descarga la planilla y vuelve a "
    "completarla."
)
WIDTH = "Línea {}: tiene {} columnas y debe tener {}, en un CSV separadas por «;»."
SPANS = "Línea {}: una celda ocupa más de una línea. Quita sus saltos de línea."
BAD_USER = (
    "Línea {}: el usuario «{}» no es válido. Usa hasta 64 caracteres entre letras minúsculas sin tildes, "
    "números, puntos y guiones, y comienza con una letra o un número."
)
REPEATED = "Línea {}: el usuario «{}» ya está en la línea {}."
RESERVED = "Línea {}: el usuario «{}» está reservado para {}."
# whom a cargo account's username is reserved for, RESERVED's last word
CARGO_ACCOUNT = "la cuenta de cargo «{}». Deja su fila gris como viene en la planilla; para una persona, usa otro usuario"
NO_NAME = "Línea {}: faltan el nombre o los apellidos."
NOT_TEXT = "Línea {}: el nombre tiene caracteres que no son texto."
TOO_LONG = "Línea {}: «{}» es demasiado largo: el nombre y los apellidos deben sumar a lo más {} caracteres."
BAD_EMAIL = "Línea {}: el correo «{}» no es válido."
NO_CARGO = "Línea {}: el cargo «{}» no está en la lista de cargos del establecimiento. Corrígelo o déjalo vacío."
NO_TEAM = "Línea {}: «{}» no es un sector ni una unidad declarada en «Equipos». Corrígelo o déjalo vacío."
APART = (
    "Línea {}: «{}» es un cargo del equipo directivo y no va en un sector o unidad, porque su jefatura podría cambiar "
    "la contraseña de esta persona. Deja vacía la columna «Sector o unidad»."
)
HELD_CARGO = (
    "Línea {}: el cargo «{}» es de una cuenta de cargo, en la fila gris {}. Usa el cargo de su profesión o déjalo "
    "vacío."
)
NOT_DECLARED = (
    "Línea {}: el cargo «{}» es solo de una cuenta de cargo. Declara su equipo en «Equipos» o usa el cargo de su "
    "profesión."
)
NOT_GREY = (
    "Línea {}: la fila gris «{}» no es de ninguna cuenta de cargo de «Equipos». Descarga la planilla de nuevo y "
    "agrega en ella a las personas."
)
BAD_FIRST_ADMIN = "Línea {}: «Primer administrador» dice «{}». Escribe «sí» o «no»."
SECOND_ADMIN = (
    "Línea {}: la línea {} ya marca al primer administrador. Marca solo una persona."
)
RETIRED_ADMIN = "Línea {}: «{}» fue retirado/a y no puede ser el primer administrador. Marca a otra persona."
NO_ADMIN = (
    "Ninguna persona está marcada como primer administrador. Escribe «sí» en «Primer administrador» para una "
    "sola."
)
EMPTY = (
    "La planilla no tiene personas. Agrega una por fila, debajo de las filas grises."
)


def places(declared):
    """The sectors and unidades a person may be placed in, by name, with each one's Team group id."""
    return {
        team["name"]: group for team in declared if (group := teams.team_group(team))
    }


def grey_rows(centre_type, declared):
    """The grey row of each cargo account: its username, its cargo and the sector or unidad it leads, if any."""
    names = teams.groups(centre_type, declared)
    return [
        (
            account["user"],
            "",
            "",
            "",
            names[account["cargo"]],
            names.get(account["team"], ""),
            "",
        )
        for account in teams.cargo_accounts(declared, centre_type)
    ]


def template(centre_type, declared):
    """The blank workbook for a centre of that type: «Instrucciones» first, explaining each column with an example, then
    «Personal» with the headers and the grey rows, locked. Below them the Cargo, Sector o unidad and Primer
    administrador cells take a value of the hidden «Listas»: the cargo names in category order but those cargo accounts
    hold, the declared sectors and unidades, and «sí» and «no»."""
    cargos = [
        name
        for role, name in teams.groups(centre_type).items()
        if role in teams.ROLES and role not in teams.HELD
    ]
    names, grey = [*places(declared)], grey_rows(centre_type, declared)
    lists = {
        "Cargo": f"{LISTS}!$A$1:$A${len(cargos)}",
        "Primer administrador": f"{LISTS}!$B$1:$B${len(ANSWERS)}",
        "Sector o unidad": f"{LISTS}!$C$1:$C${max(len(names), 1)}",
    }
    return workbook.write(
        [
            {
                "name": "Instrucciones",
                "header": True,
                "widths": (22, 16, 80, 24),
                "rows": [
                    ("Columna", "Obligatoria", "Qué acepta", "Ejemplo"),
                    *GUIDE,
                    (),
                    *HOW,
                ],
            },
            {
                "name": PERSONAL,
                "header": True,
                "widths": (18, 20, 24, 30, 44, 28, 22),
                "locked": len(grey),
                "rows": [COLUMNS, *grey],
                "tips": [(takes, lists.get(column)) for column, _, takes, _ in GUIDE],
            },
            {
                "name": LISTS,
                "hidden": True,
                "rows": list(
                    itertools.zip_longest(cargos, ANSWERS, names, fillvalue="")
                ),
            },
        ]
    )


def rows(data):
    """The rows of an uploaded spreadsheet, each with its line number and its cells: the «Personal» sheet of a workbook,
    which a ZIP container is, or the lines of a CSV, as UTF-8 or else Windows-1252, as Excel saves a plain CSV.
    ValueError for bytes that are neither."""
    if data.startswith(ZIP):
        return [
            [line, cells + [""] * (len(COLUMNS) - len(cells))]
            for line, cells in workbook.read(data, PERSONAL)
        ]
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode("cp1252")
    lines, found, end = (
        csv.reader(io.StringIO(text.removeprefix("\ufeff"), newline=""), delimiter=";"),
        [],
        0,
    )
    try:
        for cells in lines:
            found.append([end + 1, cells])
            end = lines.line_num
    except (
        csv.Error
    ) as error:  # a cell past the csv module's limit, as a quote left open makes
        raise ValueError(f"line {end + 1}: {error}") from error
    return found


def read(
    rows, declared, centre_type, retired=(), one_holder=True, directorate_apart=True
):
    """The people the spreadsheet's rows load, each with its username, display name, email, the group id of its cargo
    (None when blank), its Team group id (None when blank) and whether it is the first administrator, and its errors in
    Spanish: nobody while it has one. A grey row as the download gives it is skipped, wherever it is. No spreadsheet
    (None) loads nobody. `retired` holds the usernames retired with «Retirar»; `one_holder` is False for a spreadsheet
    of a release whose uploads let a person take a cargo account's cargo, who keeps it, and `directorate_apart` for one
    of a release whose uploads let the directorate's cargos be in a sector or unidad, who stay in it."""
    if rows is None:
        return [], []
    if (
        not rows
        or rows[0][0] != 1
        or [fold(cell) for cell in trimmed(rows[0][1])] != [fold(c) for c in COLUMNS]
    ):
        return [], [HEADER.format(", ".join(f"«{column}»" for column in COLUMNS))]
    cargos = {
        fold(name): role
        for role, name in teams.groups(centre_type).items()
        if role in teams.ROLES
    }
    accounts = teams.cargo_accounts(declared, centre_type)
    reserved = {
        ADMINISTRATOR: "el administrador de la suite",
        **{
            account["user"]: CARGO_ACCOUNT.format(account["name"])
            for account in accounts
        },
    }
    grey = [[fold(cell) for cell in row] for row in grey_rows(centre_type, declared)]
    held = {
        role: [account for account in accounts if account["cargo"] == role]
        for role in (teams.HELD if one_holder else ())
    }
    # a cargo only a cargo account holds has its own error
    apart = teams.DIRECTORATE.keys() - held.keys() if directorate_apart else ()
    units = {fold(name): group for name, group in places(declared).items()}
    people, errors, seen, admins, lines = [], [], {}, [], 0
    for line, row in rows[1:]:
        cells = trimmed(row)
        if not any(cells) or [fold(cell) for cell in cells] in grey:
            continue  # a line with no data, or a grey row
        lines += 1
        if any("\n" in cell or "\r" in cell for cell in cells):
            errors.append(SPANS.format(line))
        elif len(cells) != len(COLUMNS):
            errors.append(WIDTH.format(line, len(cells), len(COLUMNS)))
        else:
            found, wrong = person(
                line, cells, cargos, units, reserved, held, apart, retired, seen, admins
            )
            people += [found] if found else []
            errors += wrong
    if not lines:
        errors.append(EMPTY)
    elif not admins:
        errors.append(NO_ADMIN)
    return ([] if errors else people), errors


def trimmed(row):
    """A row's cells without surrounding spaces nor the empty columns a sheet may carry past the last."""
    cells = [cell.strip() for cell in row]
    while len(cells) > len(COLUMNS) and not cells[-1]:
        cells.pop()
    return cells


def person(line, cells, cargos, units, reserved, held, apart, retired, seen, admins):
    """The person a line with every column loads, or None, and its errors. `cargos` holds each cargo's group id by its
    folded name, `units` each sector's and unidad's Team group id, `held` the accounts of each cargo only cargo accounts
    hold, `apart` the cargos that go in no sector or unidad; `seen` and `admins` gather the usernames and the first
    administrators' lines so far."""
    user, first, last, email, cargo, unit, admin = cells
    user, email = user.lower(), email.lower()
    name = " ".join(unicodedata.normalize("NFC", f"{first} {last}").split())
    role, team, errors = cargos.get(fold(cargo)), units.get(fold(unit)), []
    if user and not (first or last or email) and (user in reserved or role in held):
        # a grey row, but not as this «Equipos» gives it
        if user in reserved:
            return None, [RESERVED.format(line, user, reserved[user])]
        return None, [NOT_GREY.format(line, user)]
    if not USER.fullmatch(user):
        errors.append(BAD_USER.format(line, user))
    elif user in seen:
        errors.append(REPEATED.format(line, user, seen[user]))
    elif user in reserved:
        errors.append(RESERVED.format(line, user, reserved[user]))
    else:
        seen[user] = line
    if not (first and last):
        errors.append(NO_NAME.format(line))
    elif not name.isprintable():
        errors.append(NOT_TEXT.format(line))
    elif len(name) > LONGEST:
        errors.append(TOO_LONG.format(line, name, LONGEST))
    if email and not EMAIL.fullmatch(email):
        errors.append(BAD_EMAIL.format(line, email))
    if cargo and not role:
        errors.append(NO_CARGO.format(line, cargo))
    elif holders := held.get(role):
        own = [account for account in holders if account["team"] == team] or holders
        named = ", ".join(f"«{account['user']}»" for account in own)
        errors.append(HELD_CARGO.format(line, cargo, named))
    elif role in held:
        errors.append(NOT_DECLARED.format(line, cargo))
    if unit and role in apart:
        errors.append(APART.format(line, cargo))
    elif unit and not team:
        errors.append(NO_TEAM.format(line, unit))
    if fold(admin) not in FIRST_ADMIN:
        errors.append(BAD_FIRST_ADMIN.format(line, admin))
    elif FIRST_ADMIN[fold(admin)]:
        errors += [SECOND_ADMIN.format(line, admins[0])] if admins else []
        errors += [RETIRED_ADMIN.format(line, user)] if user in retired else []
        admins.append(line)
    return None if errors else {
        "user": user,
        "name": name,
        "email": email,
        "cargo": role,
        "team": team,
        "admin": FIRST_ADMIN[fold(admin)],
    }, errors
