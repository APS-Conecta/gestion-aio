#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«sudo aps-conecta» on the installed server: healthy, it says so and changes nothing; without root, or with a night
under way, it explains and changes nothing; with Nextcloud stopped, and then the mastercontainer, it names what is
down, restarts it after a yes and the suite answers again; the same with the server's internet cut."""

import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]
from browser import machine, suite_name, tls

COMMAND = "sudo aps-conecta"
MASTER = "nextcloud-aio-mastercontainer"
LOCK = "/mnt/docker-aio-config/data/daily_backup_running"
ANSWERS_WITHIN = (
    300  # seconds for the suite to answer the runner once the command says it does
)
# The runner is the VM's router and DNS (run.sh): dropping what it forwards and its DNS cuts the server's internet and
# leaves the shared network the checks use.
CUT = (
    ["FORWARD", "-i", "aps0", "-j", "DROP"],
    ["INPUT", "-i", "aps0", "-p", "udp", "--dport", "53", "-j", "DROP"],
)


def run(command, answer=""):
    """The exit code and the output of one command line on the machine."""
    r = subprocess.run(
        [os.environ["MACHINE"], command],
        input=answer,
        capture_output=True,
        text=True,
        check=False,
    )
    return r.returncode, r.stdout + r.stderr


def started():
    return machine(
        "sudo docker ps --all --quiet | xargs sudo docker inspect --format '{{.Name}} {{.State.StartedAt}}' | sort"
    )


def expect(code, out, wanted, *said):
    print(out)
    if code != wanted or any(s not in out for s in said):
        sys.exit(f"exit {code}, not {wanted}, or missing from the output: {said}")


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
machine(f"sudo docker exec --user www-data {MASTER} touch {LOCK}")
try:
    unchanged(COMMAND, 1, "en curso", "No se cambió nada.")
finally:
    machine(f"sudo docker exec --user www-data {MASTER} rm -f {LOCK}")
for cut in (False, True):
    for rule in CUT if cut else ():
        subprocess.run(["sudo", "iptables", "-I", *rule], check=True)
    try:
        if cut and run("curl --max-time 10 -sS https://ghcr.io/v2/")[0] == 0:
            sys.exit("the server still reaches the internet")
        repair("nextcloud-aio-nextcloud", "- nextcloud está detenido.")
        repair(MASTER, "- El contenedor maestro está detenido.")
    finally:
        for rule in CUT if cut else ():
            subprocess.run(["sudo", "iptables", "-D", *rule], check=True)
print(
    "«sudo aps-conecta» says what is wrong and restarts the suite, with the internet cut too"
)
