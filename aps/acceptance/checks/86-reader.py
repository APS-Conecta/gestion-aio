#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«IA»'s reader: its two containers are up exactly when the operator ticked «IA» (17-install), each on the digest the
release pins in images.lock. The supervisor answers from Nextcloud's container, at the address «IA» holds, with the
passages of a file its parser opened; the parser has no network but its own loopback, and neither has a writable root
or a capability. An upgrade below «IA»'s minimum server keeps the engine alone, with no reader."""

import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
from browser import NEXTCLOUD, hardware, machine, occ, provisionador_state
from steps.local_ai import MINIMUM_SERVER_GIB
from suite import IA_READER, IA_READER_PARSER

PARTS = (IA_READER, IA_READER_PARSER)

kept = "KEPT" in os.environ and hardware()["memory_gib"] < MINIMUM_SERVER_GIB
wanted = bool(provisionador_state().get("ai")) and not kept
running = machine("sudo docker ps --format '{{.Names}}'").split()
up = [part for part in PARTS if part in running]
print(f"the reader should run: {wanted}; its containers that run: {up}")
if len(up) != (2 if wanted else 0):
    sys.exit("the reader runs as two containers with «IA» on, and as none with it off")
if not wanted:
    sys.exit(0)

pinned = machine("cat /opt/aps-conecta/gestion/images.lock").splitlines()
for part in PARTS:
    found = json.loads(machine(f"sudo docker inspect {part}"))[0]
    if found["Config"]["Image"] not in pinned:
        sys.exit(
            f"{part} runs {found['Config']['Image']}, which images.lock does not pin"
        )
    if not found["HostConfig"]["ReadonlyRootfs"] or not found["HostConfig"]["Memory"]:
        sys.exit(f"{part} runs with a writable root or without a memory cap")
    status = machine(f"sudo docker exec {part} cat /proc/1/status").split()
    held = {status[status.index(f"{kind}:") + 1] for kind in ("CapPrm", "CapEff")}
    if held != {"0" * 16}:
        sys.exit(f"{part} runs with capabilities: {held}")
print(
    "both run the digest the release pins, with a read-only root, a memory cap and no capability"
)

address = occ("config:app:get ia reader_url").strip()
answer = json.loads(
    machine(
        f"{NEXTCLOUD} curl -fsS --max-time 120 --data-binary @- '{address}v1/passages?name=aviso.txt'",
        stdin="La sala de vacunas abre el lunes.",
    )
)
if answer.get("passages") != [
    {"text": "La sala de vacunas abre el lunes.", "place": "Párrafo 1"}
]:
    sys.exit(f"the reader at «{address}» answered {answer}")
print(f"the reader answered Nextcloud's container at {address}")

networks = json.loads(
    machine(
        f"sudo docker inspect -f '{{{{json .NetworkSettings.Networks}}}}' {IA_READER_PARSER}"
    )
)
devices = machine(f"sudo docker exec {IA_READER_PARSER} cat /proc/net/dev")
if list(networks) != ["none"] or devices.count(":") != 1:
    sys.exit(f"the parser is on {list(networks)}, with these devices:\n{devices}")
print("the parser has no network")
