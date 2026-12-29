#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«sudo aps-conecta» on the installed server: healthy, it says so and changes nothing; without root, or asked to free
the centre's name with no terminal to say yes at, or with a night under way, or Nextcloud updating itself, it explains
and changes nothing; told to, it cuts a night that hangs; with Nextcloud stopped, and then the mastercontainer, it names what is down, restarts it after a yes and the suite answers again; the same with the server's internet cut. With the Entrance alone
stopped, it says so and starts it, and nothing else."""

import contextlib
import sys
import time
import urllib.request
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]
from browser import machine, suite_name, tls

from command import COMMAND, MASTER, expect, internet_cut, nextcloud_updating, run

LOCK = "/mnt/docker-aio-config/data/daily_backup_running"
ENTRANCE = "nextcloud-aio-entrance"
ANSWERS_WITHIN = (
    300  # seconds for the suite to answer the runner once the command says it does
)


def started():
    return machine(
        "sudo docker ps --all --quiet | xargs sudo docker inspect --format '{{.Name}} {{.State.StartedAt}}' | sort"
    )


def answers():
    deadline = time.monotonic() + ANSWERS_WITHIN
    while True:
        try:
            with urllib.request.urlopen(
                f"https://{suite_name()}/status.php", timeout=30, context=tls()
            ) as answer:
                return print(answer.read().decode())
        except OSError as error:
            if time.monotonic() > deadline:
                sys.exit(f"the suite does not answer at its name: {error}")
            time.sleep(10)


def unchanged(command, wanted, *said):
    before = started()
    expect(*run(command), wanted, *said)
    if started() != before:
        sys.exit(f"{command!r} changed the server's containers")


def repair(stopped, named):
    machine(f"sudo docker stop {stopped}")
    expect(*run(COMMAND, "s\n"), 0, named, "La suite volvió a responder.")
    answers()


unchanged(COMMAND, 0, "La suite funciona.", "No se cambió nada.")
unchanged("/usr/local/sbin/aps-conecta", 1, "sudo aps-conecta")
unchanged(f"{COMMAND} liberar", 1, "No se liberó el nombre: hay que confirmarlo")
machine(f"sudo docker exec --user www-data {MASTER} touch {LOCK}")
try:
    unchanged(
        COMMAND, 1, "en curso", "sudo aps-conecta destrabar", "No se cambió nada."
    )
    expect(*run(f"{COMMAND} destrabar", "s\n"), 0, "La copia nocturna se cortó.")
    unchanged(COMMAND, 0, "La suite funciona.")
finally:
    machine(f"sudo docker exec --user www-data {MASTER} rm -f {LOCK}")
machine("sudo docker stop nextcloud-aio-apache")
with nextcloud_updating():
    unchanged(COMMAND, 1, "La suite se está actualizando", "No se cambió nada.")
repair("nextcloud-aio-apache", "- apache está detenido.")
rest = started().splitlines()
repair(ENTRANCE, "La puerta de entrada de la suite no está funcionando.")
if changed := [one for one in set(rest) ^ set(started().splitlines()) if not one.startswith(f"/{ENTRANCE} ")]:  # fmt: skip
    sys.exit(f"the Entrance's restart changed the server's containers: {changed}")
for internet in (contextlib.nullcontext, internet_cut):
    with internet():
        repair("nextcloud-aio-nextcloud", "- nextcloud está detenido.")
        repair(MASTER, "- El contenedor maestro está detenido.")
print(
    "«sudo aps-conecta» says what is wrong and restarts the suite, with the internet cut too"
)
