# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The install steps, one module each; runner.py finds them here and runs each once the steps it needs are green.

A step module, whose name is its id, declares:
  NAME            its Spanish name, as the progress and the red list show it
  NEEDS           the ids of the steps that must be green before it runs
  OWNED           optional, True when the suite's own pages own what the step made once «Listo» is reached: an upgrade
                  of the server, and an install over a restored copy, keep such a step green, never running it, its
                  check nor its finish
  run(context)    its work, idempotent; it returns what went wrong as Spanish reasons, which the red list shows, and
                  None or [] once the work is done: no step reports success without doing its work
  check(context)  optional, its part of the end-of-install check, which runs once every step is green: the Spanish
                  differences between what the step declared and what holds now (the running suite, and for people
                  also what «Equipos» declares now), None or [] when it is clean
  finish(context) optional, its work once the end-of-install check is clean, as «Listo» comes: what no install may run
                  under, such as AIO's nightly backup, which stops the suite; it answers as its check does
All three answer the same way; the suite port, and a step's own helper, raise Unreachable with its Spanish reason, and
the runner turns that into the step's reason too.
The context holds the suite port (`suite`), the centre (`centre`), its claimed name (`name`), the server's inside
address (`inside`), the folder the Provisionador keeps its files in (`folder`), whether the run is an upgrade's
(`upgrade`), whether the wizard restored a copy on this server (`restored`),
the ids of the steps a Provisionador restart cut short (`interrupted`) and of the optional apps the
operator ticked on «Revisar» (`optional`), whether «IA» is on (`ai`) and the Model its operator picked, by its
tag, None while none was picked (`model`), whether that pick moved on «Revisar» and is still to be written (`repick`),
the files disk chosen on «Almacenamiento», by its id, None when none was (`files`), the backup destination chosen
there, {"folder": True}, {"disk": id} or {"ssh": {host, port, user, folder}}, None when none was (`backups`), and the
teams declared on «Equipos» (`teams`, as teams.py names them), the people its spreadsheet loads (`people`, as
spreadsheet.py reads them) and the usernames retired there (`retired`), as they were when «Instalar» or «Reintentar» was
pressed; `declared()` answers those people and usernames as «Equipos» declares them now, and `log(text)` adds our own
Spanish line, never a secret nor what occ or AIO printed, to the install's log. `adopt(declared, optional)`, which the
suite_steps step calls at the first install over a restored copy, stores the copy's teams and optional apps as this
server's: the steps after it read those in `teams` and `optional`. A new step is a new module: no other file lists the
steps.
A step that configures an app gets it through `steps.apps.ensure`, a manifest app by its id and one outside the manifest
(«IA»'s connector and app) by its record: that orders the step after its app, never NEEDS "apps". A step that sets what
administrators may change after «Listo» answers its check through `record`, which keeps what the step set once the
check is clean, and asks `kept` what an upgrade or a restored copy leaves of the rest; a step whose one setting AIO's
page owns after «Listo» reads it from the suite at an upgrade instead.
"""

import json
import time

from suite import HIDDEN, write_root_only

POLL = 1  # seconds between two readings of the suite while a step waits for it
RECORD = "record.json"  # in the Provisionador's folder: what the steps set that administrators may change after «Listo»
DIFFERS = (
    "Nextcloud no conserva estos ajustes: {}. Presiona «Reintentar»; si vuelve a ocurrir, contacta a APS "
    "Conecta."
)


def until(read, done, wait):
    """`read()` again until `done` accepts what it answers or `wait` seconds pass; its last answer."""
    deadline = time.monotonic() + wait
    while not done(answer := read()) and time.monotonic() < deadline:
        time.sleep(POLL)
    return answer


def differences(suite, settings):
    """Of Nextcloud's settings, {"system": {key: value}, "apps": {app: {key: value}}}, those it does not hold, as one
    Spanish reason in a list, or none. An app setting occ config:list hides as sensitive, such as theming's url, is read
    with config:app:get."""
    held = json.loads(suite.occ("config:list"))

    def app_value(app, key):
        value = held["apps"].get(app, {}).get(key)
        return (
            json.loads(suite.occ("config:app:get", app, key, "--output=json"))
            if value == HIDDEN
            else value
        )

    wrong = [
        key
        for key, value in settings.get("system", {}).items()
        if held["system"].get(key) != value
    ]
    wrong += [
        f"{app}.{key}"
        for app, values in settings.get("apps", {}).items()
        for key, value in values.items()
        if app_value(app, key) != value
    ]
    return [DIFFERS.format(", ".join(wrong))] if wrong else []


def configure(suite, settings):
    """Import the settings with occ; what Nextcloud then does not hold, as `differences` answers it."""
    suite.occ("config:import", stdin=json.dumps(settings))
    return differences(suite, settings)


def records(context):
    """The record, by kind: what each step set at its last run whose check was clean; empty before any."""
    path = context.folder / RECORD
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def kept(context, kind, held, declared):
    """Of what the suite holds of `kind`, {key: names}, what a step keeps where it does not declare it: at an upgrade,
    what the record does not list as the steps' own, so what administrators added after «Listo» stays; on a restored
    server too, where what the steps declare stands in for the record, which stayed on the server the copy is of;
    nothing at an install, nor at the upgrade of a server whose release kept no record."""
    last = (
        records(context).get(kind, declared if context.restored else None)
        if context.upgrade or context.restored
        else None
    )
    return (
        {}
        if last is None
        else {
            key: [name for name in names if name not in last.get(key, ())]
            for key, names in held.items()
        }
    )


def record(context, kind, declared, found):
    """`found`, the step's check: once it is clean, the record keeps what the step set of `kind`, {key: names}, in place
    of what it kept, so a run whose check is not clean leaves «Reintentar» the record it started from."""
    if not found:
        kept_now = {
            **records(context),
            kind: {key: sorted(names) for key, names in declared.items()},
        }
        write_root_only(
            context.folder / RECORD, json.dumps(kept_now, ensure_ascii=False, indent=1)
        )
    return found
