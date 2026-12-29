#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""On a machine without Docker, before the one command that installs the suite: the same command cannot download the
Entrance, as the machine takes ghcr.io for itself. It says so, its last line says that the server is as it was,
and the machine is as server.py noted it, with none of Docker's packages, services, networks or folders.
Usage: failed-install.py <the one command>"""

import sys
import time
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]
from server import as_before, machine

import command

HOSTS = "/etc/hosts"
AWAY = "127.0.0.1 ghcr.io"

machine(f"echo '{AWAY}' | sudo tee --append {HOSTS} > /dev/null")
code, out = command.run(sys.argv[1])
command.expect(
    code,
    out,
    1,
    "Instalando Docker Engine",
    "no se pudo descargar la puerta de entrada de la suite",
    "Deshaciendo la instalación...",
)
if out.rstrip().splitlines()[-1] != "El servidor quedó como estaba.":
    sys.exit("the last line does not say that the server is as it was")
machine(f"sudo sed -i '/^{AWAY}$/d' {HOSTS}")
deadline = time.monotonic() + 60
while True:
    try:
        as_before()
        break
    except (
        SystemExit
    ):  # the system's own question to a DNS server has a port for a moment
        if time.monotonic() > deadline:
            raise
        time.sleep(5)
