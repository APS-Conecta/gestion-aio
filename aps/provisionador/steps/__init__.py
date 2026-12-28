# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The install steps, one module each; runner.py finds them here and runs each once the steps it needs are green.

A step module, whose name is its id, declares:
  NAME            its Spanish name, as the progress and the red list show it
  NEEDS           the ids of the steps that must be green before it runs
  OWNED           optional, True when the suite's own pages own what the step made once «Listo» is reached: an install
                  over a restored copy keeps such a step green, never running it, its check nor its finish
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
address (`inside`), the folder the Provisionador keeps its files in (`folder`), whether the
wizard restored a copy on this server (`restored`), that copy's `Suite.night` (`night`),
the ids of the steps a Provisionador restart cut short (`interrupted`) and of the optional apps the
operator ticked on «Revisar» (`optional`), whether «IA» is on (`ai`) and the Model its operator picked, by its
tag, or the restored copy's, None before any (`model`), whether that pick moved
on «Revisar» and is still to be written (`repick`),
the files disk chosen on «Almacenamiento», by its id, None when none was (`files`), the backup destination chosen
there, {"folder": True}, {"disk": id} or {"ssh": {host, port, user, folder}}, None when none was (`backups`), and the
teams declared on «Equipos» (`teams`, as teams.py names them), the people its spreadsheet loads (`people`, as
spreadsheet.py reads them) and the usernames retired there (`retired`), as they were when «Instalar» or «Reintentar» was
pressed; `declared()` answers those people and usernames as «Equipos» declares them now, and `log(text)` adds our own
Spanish line, never a secret nor what occ or AIO printed, to the install's log. `adopt(declared, optional)`, which the
suite_steps step calls at the first install over a restored copy, stores the copy's teams and optional apps as this
server's: the steps after it read those in `teams` and `optional`. A new step is a new module: no other file lists the
steps.
A step that configures an app of the pin file needs `suite_steps`, which installs them.
"""

import json
import time

POLL = 1  # seconds between two readings of the suite while a step waits for it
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
    Spanish reason in a list, or none."""
    held = json.loads(suite.occ("config:list"))
    wrong = [
        key
        for key, value in settings.get("system", {}).items()
        if held["system"].get(key) != value
    ]
    wrong += [
        f"{app}.{key}"
        for app, values in settings.get("apps", {}).items()
        for key, value in values.items()
        if held["apps"].get(app, {}).get(key) != value
    ]
    return [DIFFERS.format(", ".join(wrong))] if wrong else []


def configure(suite, settings):
    """Import the settings with occ; what Nextcloud then does not hold, as `differences` answers it."""
    suite.occ("config:import", stdin=json.dumps(settings))
    return differences(suite, settings)
