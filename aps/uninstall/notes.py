# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the uninstall writes for people to read without the suite: the note beside what is kept, and the report, which
the page shows too. Neither tells the backups' key nor any password."""

from datetime import datetime

import added
import before
import names

DATABASE = "base-de-datos.sql"
KEY = "clave-de-las-copias.txt"
NOTE = "LEEME.txt"
REPORT = "informe.txt"

FREE = "queda libre: otra instalación podrá usarla."
TAKEN = (
    "quedará ocupada y ninguna instalación podrá usarla, tampoco una nueva de este centro, hasta que APS Conecta la "
    "libere."
)
PACKAGES = "Otros programas que agregó la instalación"
RESTART = "Al reiniciar el servidor se va también lo que Docker dejó en la red."
RETURN = "Ejecuta el comando de instalación, elige «Restaurar una copia» e indica la carpeta de las copias y su clave."
FROM_NOTHING = "Ejecuta el comando de instalación: empieza de cero."
RUN_AGAIN = "Esta página se cierra sola en 30 minutos. Después, vuelve a ejecutar el comando de desinstalación para terminar."
FREE_FIRST = "Antes, pide a APS Conecta que libere la dirección."
PRIVATE = (
    "Son datos del centro y pueden incluir datos de pacientes. Para leerlos hace falta entrar a este servidor como "
    "administrador."
)
WHAT = {
    "archivos": (
        "los archivos del personal, en carpetas normales: una por cuenta, los de los equipos en «__groupfolders» y las "
        "grabaciones de «IA» en «ia-grabaciones»."
    ),
    DATABASE: "una copia de la base de datos de la suite: cuentas, calendarios, contactos y registros.",
    "copias": "las copias de seguridad. Con ellas puedes volver a instalar la suite con todos sus datos.",
    KEY: "la clave que abre las copias. Quien la tenga junto con las copias puede leerlo todo.",
}


def day(at):
    return f"{at.day} de {before.MONTHS[at.month - 1]} de {at.year}, {at:%H:%M}"


def how(work):
    """How to have the suite here once more."""
    copies = work.plan and (work.plan.backups or work.plan.remote)
    return " ".join(
        [*([FREE_FIRST] if work.taken else []), RETURN if copies else FROM_NOTHING]
    )


def note(work, folder):
    """LEEME.txt: what each thing in the folder is."""
    held = [
        thing["path"].name for thing in work.things if thing["path"].parent == folder
    ]
    lines = [f"- {name}: {WHAT.get(name, WHAT['copias'])}" for name in held]
    if work.plan.remote:
        lines.append(
            f"Las copias de seguridad siguen en otro computador: {work.plan.remote}"
        )
    if len(work.folders) > 1:
        lines.append("El resto quedó en otro disco:")
        lines += [f"- {other}" for other in work.folders if other != folder]
    return "\n".join(
        [
            "APS Conecta Gestión: lo que se conservó al desinstalar",
            f"{work.centre or 'Centro sin nombre'}, {day(datetime.now(work.zone))}",
            "",
            *lines,
            "",
            PRIVATE,
            "Ninguna instalación de la suite usa ni cambia esta carpeta. Guárdala el tiempo que la ley pida al centro.",
            "",
            "Para volver a usar la suite:",
            how(work),
            "",
        ]
    )


def section(title, *rows, text=""):
    return {"title": title, "text": text, "rows": list(rows)}


def disks(told):
    """A row for each disk that holds what is kept."""
    return [
        before.row(
            "Disco",
            f"{disk[0].upper()}{disk[1:]} sigue conectado, porque guarda lo que conservas.",
        )
        for disk in dict.fromkeys(told)
    ]


def docker(why):
    """Docker's row: why it stays or, without a reason, that it goes."""
    return before.row("Docker", why or added.GOES)


def went(work):
    """What was removed of what the one command added besides the suite."""
    rows = []
    if not work.docker:
        rows.append(before.row("Docker", added.GONE, "green", RESTART))
    others = sorted((work.going or set()) - {*names.DOCKER_PACKAGES})
    if others and added.PACKAGES not in work.left:
        rows.append(before.row(PACKAGES, f"Quitados: {', '.join(others)}", "green"))
    return rows


def staying(work):
    """What the uninstall leaves on the server on purpose."""
    rows = [docker(work.docker)] if work.docker else []
    rows += [before.row(thing, why) for thing, why in work.spared.items()]
    if work.needed:
        told = []
        for name, who in sorted(work.needed.items()):
            why = f"lo necesita {', '.join(who)}" if who else "alguien lo pidió"
            told.append(f"{name} ({why})")
        rows.append(before.row(PACKAGES, f"Se quedan: {'; '.join(told)}."))
    if work.last:
        last = f"Se quita al cerrarse la página: {', '.join(sorted(work.last))}."
        rows.append(before.row("Lo que usa la página de desinstalación", last))
    rows += disks(work.kept.on(folder) for folder in work.folders)
    if work.taken:
        rows.append(
            before.row(f"La dirección {work.address}", f"No se liberó: {TAKEN}")
        )
    return rows


def report(work):
    """The report in sections, as the page shows it."""
    kept = [
        section(
            "Lo que conservaste",
            *(
                before.row(
                    ", ".join(part for part in (thing["label"], thing["size"]) if part),
                    thing["path"].name,
                )
                for thing in work.things
                if thing["path"].parent == folder
            ),
            text=f"Carpeta {folder}, en {work.kept.on(folder)}",
        )
        for folder in work.folders
    ]
    if work.plan and work.plan.remote:
        kept.append(
            section("Copias en otro computador", text=f"Siguen en {work.plan.remote}")
        )
    if not work.safe:
        kept.insert(0, section("Lo que falta", text=f"{work.why} {RUN_AGAIN}"))
    left = [
        before.row(thing, "No se quitó", "failed", why)
        for thing, why in work.left.items()
    ]
    partly = "Quitados en parte" if work.safe else "No se quitaron"
    free = work.address and not work.taken
    return {
        "centre": work.centre,
        "when": day(datetime.now(work.zone)),
        "clean": not left,
        "saved": bool(work.folders),
        "sections": [
            *kept,
            section(
                "Lo que se quitó",
                before.row(
                    "La suite, sus aplicaciones y sus servicios",
                    partly if left else "Quitados",
                    "warn" if left else "green",
                ),
                *(
                    [before.row(f"La dirección {work.address}", "Libre", "green")]
                    if free
                    else []
                ),
                *went(work),
                *(left or [before.row("Lo que no se pudo quitar", "Nada", "green")]),
            ),
            section("Lo que sigue en este servidor", *staying(work)),
            *(
                [section("Si quieres volver a usar la suite", text=how(work))]
                if work.safe
                else []
            ),
        ],
    }


def text(made):
    """The report as informe.txt and the page's download."""
    lines = ["APS Conecta Gestión: informe de la desinstalación"]
    lines += [f"{made['centre'] or 'Centro sin nombre'}, {made['when']}"]
    for part in made["sections"]:
        lines += ["", part["title"]]
        lines += [part["text"]] if part["text"] else []
        for row in part["rows"]:
            lines.append(f"- {row['label']}: {row['value']}")
            lines += [f"  {row['note']}"] if row["note"] else []
    return "\n".join([*lines, ""])
