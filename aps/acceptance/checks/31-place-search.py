#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The place search (docs/adr/0011-*) runs on every server, on the digest the release pins, with a read-only root, its
memory cap and no capability, and has no port on the server. Once its first data came, it finds a street for Nextcloud's
container, at the address Territorio's setting holds."""

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "aps" / "acceptance"))
import place_search
from browser import NEXTCLOUD, machine, occ

PLACES = "nextcloud-aio-places"
ADDRESS = f"http://{PLACES}:2322/"

found = json.loads(machine(f"sudo docker inspect {PLACES}"))[0]
image, host = found["Config"]["Image"], found["HostConfig"]
if image not in machine("cat /opt/aps-conecta/gestion/images.lock").splitlines():
    sys.exit(f"{PLACES} runs {image}, which images.lock does not pin")
if not host["ReadonlyRootfs"] or host["Memory"] != 640 * 2**20:
    sys.exit(f"{PLACES} runs with a writable root or without its memory cap")
status = machine(f"sudo docker exec {PLACES} cat /proc/1/status").split()
held = {status[status.index(f"{kind}:") + 1] for kind in ("CapPrm", "CapEff")}
if held != {"0" * 16}:
    sys.exit(f"{PLACES} runs with capabilities: {held}")
networks = list(found["NetworkSettings"]["Networks"])
if networks != ["nextcloud-aio"] or (
    ports := machine(f"sudo docker port {PLACES}").strip()
):
    sys.exit(f"{PLACES} is on {networks}, with these ports of the server: {ports}")
print(f"{PLACES} runs {image}, closed in, with no port on the server")

if (address := occ("config:app:get territorio place_search_url").strip()) != ADDRESS:
    sys.exit(f"Territorio has the place search at «{address}», not at {ADDRESS}")


def ready():
    asked = f"{NEXTCLOUD} curl -s -o /dev/null -w '%{{http_code}}' {address}status"
    return machine(f"{asked} || true").strip() == "200"


def log():
    began = f"$(sudo docker inspect -f '{{{{.State.StartedAt}}}}' {PLACES})"
    return machine(f"sudo docker logs --since {began} {PLACES} 2>&1")


place_search.wait(ready, log, lambda: machine(f"sudo docker restart {PLACES}"))
print(machine(f"{NEXTCLOUD} curl -fsS {address}status"))
answer = json.loads(
    machine(
        f"{NEXTCLOUD} curl -fsS '{address}api?q=general+lagos&countrycode=CL&lang=es'"
    )
)
names = [place["properties"].get("name", "") for place in answer["features"]]
if not any("general lagos" in name.lower() for name in names):
    sys.exit(f"the place search finds no «general lagos», but {names}")
print(f"it found {names} for Nextcloud's container at {address}")
