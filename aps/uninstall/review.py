# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Revisar»: what will happen, before the word that starts it."""

import added
import before
import keep
import machine
import notes
import suite
from stages import close, last_backup

WORD, DELETE = "Desinstalar", "Eliminar"
NOT_THE_WORD = f"Para desinstalar la suite, escribe: {WORD}"
WHAT = {keep.FILES: "los archivos", keep.BACKUPS: "las copias"}
DATABASE = "una copia de la base de datos"
AS_IT_IS = "la base de datos: una copia o, si no se puede hacer, la última que hizo la suite y su carpeta como está"
OTHERS = "Las que hay en {} no se abren con la clave de este servidor: son de otro, y se dejan."
ALSO = "También las de {}."
LAST = "Al final se quitan los que nadie más necesita: {}."


def said(typed, word):
    """Whether the person typed the word, whatever its case and the spaces around it."""
    return isinstance(typed, str) and typed.strip().lower() == word.lower()


def missing(delete, body):
    """What the person did not type yet of what the uninstall needs: the word for each deletion, then its own; empty
    when nothing is missing."""
    typed = body.get("delete")
    typed = typed if isinstance(typed, dict) else {}
    for what in delete:
        if not said(typed.get(what), DELETE):
            return f"Para eliminar {WHAT[what]}, escribe: {DELETE}"
    return "" if said(body.get("word"), WORD) else NOT_THE_WORD


def folder(plan, place):
    return next(machine.free_names(place, plan.folder))


def files(plan, kept):
    """The row of the staff's files."""
    told, look = "No hay archivos.", ""
    if plan.gone_files:
        told, look = f"Se eliminan: {kept.files(plan.gone_files)}.", "failed"
    elif plan.files:
        size = kept.size(plan.files.source)
        up = close.DATABASE in machine.running()
        told = (
            f"Se conservan{f': {size}' if size else ''} en {kept.on(plan.files.source)}, carpeta "
            f"{folder(plan, plan.files.place)}/archivos, junto con {DATABASE if up else AS_IT_IS}."
        )
    return before.row("Archivos del personal", told, look)


def backups(plan, kept):
    """The row of the backups."""
    told, look = [], ""
    if gone := kept.backups(plan.count, plan.gone_remote, plan.gone_backups):
        also = [ALSO.format(repository) for repository in plan.old(plan.gone_backups)]
        told, look = [f"Se eliminan: {gone}.", *also, last_backup.last_good()], "failed"
    if plan.remote:
        told = [
            f"Siguen en otro computador, {plan.remote}.",
            f"Su clave queda en {folder(plan, plan.home)}.",
        ]
    if plan.backups:
        first = plan.backups[0]
        which = "Las que hay en este servidor se" if plan.remote else "Se"
        told.append(
            f"{which} conservan con su clave en {kept.on(first.source)}, carpeta {folder(plan, first.place)}/copias."
        )
        sources = [backup.source for backup in plan.backups]
        told += [ALSO.format(source) for source in plan.old(sources)]
    told += [OTHERS.format(repository) for repository in plan.others]
    told = " ".join(part for part in told if part) or "No hay ninguna copia."
    return before.row("Copias de seguridad", told, look)


def facts(kept):
    kept.connect_disks()
    try:
        plan = keep.plan(kept.delete)
    except (machine.Stop, suite.Unreachable) as error:
        return {"refused": str(error), "rows": [], "delete": kept.delete}

    rows = []
    if keep.BACKUPS not in kept.delete:
        last = f"No se hace. {last_backup.last_good()}".strip()
        if kept.last:
            last = "Se hace primero, antes de quitar nada."
        rows.append(before.row("Última copia", last))
    if plan.address:
        rows.append(before.row("Dirección", f"{plan.address} {notes.FREE}"))
    data = [files(plan, kept), backups(plan, kept), *notes.earlier(plan)]
    # what is deleted is read first
    rows = data + rows if kept.delete else rows + data
    places = [thing.place for thing in (plan.files, *plan.backups) if thing]
    rows += [
        before.row(
            "Suite",
            "Se quitan las aplicaciones, las cuentas, los modelos de «IA» y sus servicios.",
        ),
        *notes.disks(kept.suite_disks(), places, notes.LET_GO),
    ]
    record = before.known(machine.installed)
    rows.append(notes.docker(added.why_docker_stays(record)))
    if page := sorted(added.PAGE & (record or {}).keys()):
        rows.append(before.row(notes.PACKAGES, LAST.format(", ".join(page))))
    return {"refused": "", "rows": rows, "delete": kept.delete}
