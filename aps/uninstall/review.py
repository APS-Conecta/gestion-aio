# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Revisar»: what will happen, before the word that starts it."""

import added
import before
import keep
import machine
import notes
import suite
from stages import last_backup

WORD = "desinstalar"
NOT_THE_WORD = "Para desinstalar la suite, escribe: Desinstalar"
LAST = "Al final se quitan los que nadie más necesita: {}."


def said(word):
    """Whether the person typed the word, whatever its case and the spaces around it."""
    return isinstance(word, str) and word.strip().lower() == WORD


def facts(kept):
    try:
        plan = keep.plan()
    except (machine.Stop, suite.Unreachable) as error:
        return {"refused": str(error), "rows": []}

    def folder(place):
        return next(machine.free_names(place, plan.folder))

    last = f"No se hace. {last_backup.last_good()}".strip()
    if kept.last:
        last = "Se hace primero, antes de quitar nada."
    rows = [before.row("Última copia", last)]
    if plan.address:
        rows.append(before.row("Dirección", f"{plan.address} {notes.FREE}"))
    files = "No hay archivos."
    if plan.files:
        size = kept.size(plan.files.source)
        files = (
            f"Se conservan{f': {size}' if size else ''} en {kept.on(plan.files.source)}, carpeta "
            f"{folder(plan.files.place)}/archivos, junto con una copia de la base de datos."
        )
    backups = "No hay ninguna copia."
    if plan.backups:
        first = plan.backups[0]
        here = f"con su clave en {kept.on(first.source)}, carpeta {folder(first.place)}/copias."
        backups = f"Se conservan {here}"
    if plan.remote:
        backups = f"Siguen en otro computador, {plan.remote}. Su clave queda en {folder(plan.home)}."
        if plan.backups:
            backups += f" Las que hay en este servidor se conservan {here}"
    sources = [thing.source for thing in (plan.files, *plan.backups) if thing]
    rows += [
        before.row("Archivos del personal", files),
        before.row("Copias de seguridad", backups),
        before.row(
            "Suite",
            "Se quitan las aplicaciones, las cuentas, los modelos de «IA» y sus servicios.",
        ),
        *notes.disks(kept.on(source) for source in sources),
    ]
    record = before.known(machine.installed)
    rows.append(notes.docker(added.why_docker_stays(record)))
    if page := sorted(added.PAGE & (record or {}).keys()):
        rows.append(before.row(notes.PACKAGES, LAST.format(", ".join(page))))
    return {"refused": "", "rows": rows}
