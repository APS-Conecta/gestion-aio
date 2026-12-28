# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the uninstall writes for people to read without the suite: the note beside what is kept, and the report, which
the page shows too. Neither tells the backups' key nor any password."""

from datetime import datetime
from urllib.parse import urlsplit

import added
import before
import keep
import machine
import names
from stages import delete, release_disks

DATABASE = "base-de-datos.sql"
NO_DATABASE = "No se pudo copiar, y no se encontró nada de ella que conservar."
KEY = "clave-de-las-copias.txt"
NOTE = "LEEME.txt"
REPORT = "informe.txt"

FREE = "queda libre: otra instalación podrá usarla."
TAKEN = (
    "quedará ocupada y ninguna instalación podrá usarla, tampoco una nueva de este centro, hasta que APS Conecta la "
    "libere."
)
NOT_FREE = f"No se liberó: {TAKEN}"
PAGE = "Lo que usa la página de desinstalación"
DELETED = {
    keep.FILES: (
        "Los archivos del personal y las grabaciones de «IA»",
        "Eliminados",
    ),
    keep.BACKUPS: ("Las copias de seguridad", "Eliminadas"),
}
AUTHORIZED = (
    "La clave SSH de este servidor sigue autorizada en {host}. En ese computador, quita su línea del archivo "
    "authorized_keys del usuario {user}."
)
OTHERS = "Se quedan en {}: la clave de este servidor no las abre."
EARLIER = "Lo de una desinstalación anterior"
WERE = "Estaban en {}."  # the backups that were deleted
# What happens to a disk that the suite mounted.
HOLDS = "sigue conectado, porque guarda lo que conservas."
HOLDS_EARLIER = (
    "sigue conectado, porque guarda lo que se conservó en una desinstalación anterior."
)
LET_GO = "se desconecta. No se formatea."
WENT = "se desconectó. No se formateó: lo demás sigue en él."
STUCK = "sigue conectado, porque no se pudo eliminar todo lo que tenía."
STILL = "sigue conectado."
AWAY = (
    "no está conectado o no se pudo montar: lo que tenga, también copias de la suite, sigue en él. Este servidor deja "
    "de buscarlo."
)
PACKAGES = "Otros programas que agregó la instalación"
RESTART = "Al reiniciar el servidor se va también lo que Docker dejó en la red."
RETURN = (
    "Ejecuta el comando de instalación y elige «Restaurar una copia»: el asistente muestra las copias que conservaste y "
    "toma su clave de la misma carpeta."
)
RETURN_REMOTE = "Ejecuta el comando de instalación, elige «Restaurar una copia» e indica la carpeta de las copias y su clave."
FROM_NOTHING = "Ejecuta el comando de instalación: empieza de cero."
RUN_AGAIN = "Esta página se cierra sola en 30 minutos. Después, vuelve a ejecutar el comando de desinstalación para terminar."
FREE_FIRST = "Antes, pide a APS Conecta que libere la dirección."
MOUNT_FIRST = "Si llevas el disco a otro servidor, móntalo ahí antes: el asistente solo busca copias en discos montados."
PRIVATE = (
    "Son datos del centro y pueden incluir datos de pacientes. Para leerlos hace falta entrar a este servidor como "
    "administrador."
)
READ_ONLY = (
    "Ninguna instalación de la suite cambia esta carpeta: solo la lee, si restauras una copia. Guárdala el tiempo que la "
    "ley pida al centro."
)
WHAT = {
    "archivos": (
        "los archivos del personal, en carpetas normales: una por cuenta, los de los equipos en «__groupfolders» y las "
        "grabaciones de «IA» en «ia-grabaciones»."
    ),
    DATABASE: "una copia de la base de datos de la suite: cuentas, calendarios, contactos y registros.",
    keep.DATABASE_FOLDER: (
        "la base de datos como estaba, porque no se pudo copiar. Un técnico puede leerla con la versión de PostgreSQL que "
        "dice su archivo PG_VERSION."
    ),
    "copias": "las copias de seguridad. Con ellas puedes volver a instalar la suite con todos sus datos.",
    KEY: "la clave que abre las copias. Quien la tenga junto con las copias puede leerlo todo.",
}


def day(at):
    return f"{at.day} de {before.MONTHS[at.month - 1]} de {at.year}, {at:%H:%M}"


def database(path, zone):
    """What each thing kept of a database that gave no copy is: the last export by its date, or the folder."""
    if path.name == keep.DATABASE_FOLDER:
        return "La base de datos como estaba, porque no se pudo copiar"
    made = datetime.fromtimestamp(path.stat().st_mtime, zone)
    return f"La última copia de la base de datos que hizo la suite, del {day(made)}"


def what(path, zone):
    """What LEEME.txt says of a thing that is kept."""
    if path.name.startswith(f"{keep.DATABASE_FOLDER}-"):
        told = database(path, zone)
        return f"{told[0].lower()}{told[1:]}. Lo que vino después está solo en «{keep.DATABASE_FOLDER}»."
    return WHAT.get(path.name, WHAT["copias"])


def how(work):
    """How to have the suite here once more."""
    told = FROM_NOTHING
    if work.plan and work.plan.remote:
        told = RETURN_REMOTE
    elif work.plan and work.plan.backups:
        told = RETURN
    return " ".join([*([FREE_FIRST] if work.taken else []), told])


def note(work, folder):
    """LEEME.txt: what each thing in the folder is."""
    held = [thing["path"] for thing in work.things if thing["path"].parent == folder]
    lines = [f"- {path.name}: {what(path, work.zone)}" for path in held]
    if work.plan.as_it_is == []:
        lines.append(f"La base de datos: {NO_DATABASE}")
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
            READ_ONLY,
            "",
            "Para volver a usar la suite:",
            how(work),
            *([MOUNT_FIRST] if folder / "copias" in held else []),
            "",
        ]
    )


def section(title, *rows, text=""):
    return {"title": title, "text": text, "rows": list(rows)}


def disks(told, places, otherwise):
    """A row for each disk that the suite mounted, `told` with its name: it stays connected if one of the `places` of
    what is kept is on it, or what an earlier uninstall kept; `otherwise` says what happens to one that does not."""
    rows = []
    for disk, name in told:
        if not disk.mounted:
            what = AWAY
        elif any(machine.within(place, disk.folder) for place in places):
            what = HOLDS
        elif machine.kept_before(disk):
            what = HOLDS_EARLIER
        else:
            what = otherwise
        rows.append(before.row("Disco", f"{release_disks.title(name)} {what}"))
    return rows


def disks_after(work):
    """Those rows once the uninstall ended: one that did not go is among what could not be removed."""
    stuck = release_disks.stuck(work)
    still = {disk.point for disk in machine.suite_disks()}
    rows = []
    for disk, name in work.disks:
        otherwise = STILL if disk.point in still else WENT
        if any(machine.within(folder, disk.folder) for folder in stuck):
            otherwise = STUCK
        rows += disks([(disk, name)], work.folders, otherwise)
    return rows


def there(plan):
    """The section of the backups on another computer: whether they stay, and this server's key, which stays there."""
    there = urlsplit(plan.remote or plan.gone_remote)
    stay = f"Siguen en {plan.remote}. " if plan.remote else ""
    key = AUTHORIZED.format(
        host=there.hostname, user=there.username or "con que entra la suite"
    )
    return section("Copias en otro computador", text=stay + key)


def deleted(work):
    """A row for each kind of data that was deleted whole, with each place of the backups when old ones went."""
    left = delete.left(work)
    gone = {thing.kind: [] for thing in delete.asked(work)}
    for thing in delete.asked(work):
        gone[thing.kind].append(thing)
    rows = []
    for kind, things in gone.items():
        if not any(thing.title in left for thing in things):
            were = [
                place(work, thing.folder) if thing.folder else work.plan.gone_remote
                for thing in things
            ]
            old = kind == keep.BACKUPS and work.plan.old(work.plan.gone_backups)
            told = WERE.format(" y en ".join(were)) if old else ""
            rows.append(before.row(*DELETED[kind], "green", told))
    return rows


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


def place(work, repository):
    """Where a folder of the data is or was: its path or, on a disk that was disconnected, its folder on that disk."""
    still = {disk.point for disk in machine.suite_disks()}
    for disk, name in work.disks:
        if disk.point not in still and machine.within(repository, disk.folder):
            return f"{name}, carpeta {repository.relative_to(disk.folder)}"
    return str(repository)


def earlier(plan):
    """The row of what earlier uninstalls kept in a folder that this one removes, but for that."""
    where = " y en ".join(plan.earlier) if plan else ""
    return [before.row(EARLIER, f"Se queda en {where}.")] if where else []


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
    if work.safe:  # what a cut would go on with, too (packages.sh)
        last = ", ".join(
            ["el comando «aps-conecta»", "la copia de esta página", *sorted(work.last)]
        )
        rows.append(before.row(PAGE, f"Se quita al cerrarse la página: {last}."))
    rows += disks_after(work)
    others = work.plan.others if work.plan else []
    if others:
        where = " y en ".join(place(work, repository) for repository in others)
        rows.append(before.row("Copias de otro servidor", OTHERS.format(where)))
    rows += earlier(work.plan)
    if work.taken:
        told = f"No se sabe si se liberó. Si no, {TAKEN}" if work.unsure else NOT_FREE
        rows.append(before.row(f"La dirección {work.address}", told))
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
        if any(thing["path"].parent == folder for thing in work.things)
    ]
    if work.plan and (work.plan.remote or work.plan.gone_remote):
        kept.append(there(work.plan))
    if work.plan and work.plan.as_it_is == []:
        kept.append(section("La base de datos", text=NO_DATABASE))
    if not work.safe:
        kept.insert(0, section("Lo que falta", text=f"{work.why} {RUN_AGAIN}"))
    left = [
        before.row(thing, "No se quitó", "failed", why)
        for thing, why in work.left.items()
    ]
    data = delete.left(work)
    partly = any(thing not in data for thing in work.left)
    told = "Quitados en parte" if work.safe else "No se quitaron"
    free = work.address and not work.taken
    return {
        "centre": work.centre,
        "when": day(datetime.now(work.zone)),
        "clean": not left,
        "saved": str(work.folders[0] / REPORT) if work.folders else "",
        "kept": bool(work.safe and work.things),
        "sections": [
            *kept,
            section(
                "Lo que se quitó",
                before.row(
                    "La suite, sus aplicaciones y sus servicios",
                    told if partly else "Quitados",
                    "warn" if partly else "green",
                ),
                *deleted(work),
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
