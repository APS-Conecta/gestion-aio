#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Model stays in the engine's memory (docs/adr/0006): six minutes after its last answer, one more than Ollama keeps
a model by itself, the engine still has the Model in use loaded. The checks between 17-install, whose «IA» step has it
answer, and this one take those minutes; it waits itself only when «IA»'s own check of the Model asked it since."""

import json
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
from browser import NEXTCLOUD, machine, occ, provisionador_state
from steps.local_ai import APP
from suite import OLLAMA, OLLAMA_API

KEPT = 6 * 60  # seconds
ASKS = (
    "/api/generate",
    "/v1/chat/completions",
)  # the suite's requests, the connector's
PAUSE = 15  # seconds between two looks at the engine's log


def answers(since=""):
    """The lines of the engine's log, all or `since` then, of the requests to the Model it answered."""
    log = machine(f"sudo docker logs {since} {OLLAMA} 2>&1").splitlines()
    return [
        line for line in log if "| 200 |" in line and any(ask in line for ask in ASKS)
    ]


if not provisionador_state().get("ai"):
    sys.exit("«IA» is off: 17-install ticks it on «Revisar», and this check needs it")
if not answers():
    sys.exit("the engine's log holds no answer of the Model since the install")
deadline = time.monotonic() + 2 * KEPT
while answers(f"--since {KEPT}s"):
    if time.monotonic() > deadline:
        sys.exit(f"the Model was never left alone for {KEPT // 60} minutes")
    time.sleep(PAUSE)
model = occ(f"config:app:get {APP} default_completion_model_id").strip()
held = json.loads(machine(f"{NEXTCLOUD} curl -fsS {OLLAMA_API}ps"))["models"]
print(f"the engine's last answer: {answers()[-1]}\nwhat it has loaded: {held}")
if model not in [each["name"] for each in held]:
    sys.exit(f"{KEPT // 60} minutes after an answer the engine let go of {model}")
print(f"{KEPT // 60} minutes after an answer the engine still has {model} loaded")
