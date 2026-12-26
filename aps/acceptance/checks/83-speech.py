#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«IA»'s Speech model: its community container is up exactly when the operator ticked «IA» (17-install)
and the server has the model's floor of memory or more — the Provisionador's step switches it on above and skips it
below with the reason in the install summary — and, up, it runs the digest the release pins in images.lock. It answers
Spanish through the connector's speech address, as integration_openai reaches it: the Chilean Spanish question the
Speech model image's own checks use, sent the way the connector sends it (named file.mp3 with audio/mpeg), comes back
with words. The image itself names how many threads it serves with, half the machine's cores at most four, and the
device it runs on, the same in its log and in its model list. The suite runs a second TaskProcessing worker beside
AIO's own, and the container mounts no volume, so nothing of it reaches a backup."""

import base64
import json
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
from browser import NEXTCLOUD, hardware, machine, occ, provisionador_state
from steps.local_ai import APP, SPEECH_MEMORY_GIB, SPEECH_MODEL

CONTAINER = "nextcloud-aio-speech"
SAMPLE = REPO / "aps" / "images" / "speech" / "fixtures" / "chilean-question.wav"
ANSWER = "/tmp/chilean-answer.json"
DEVICES = {  # the line the image prints for each device its model list names
    "gpu": "Speech runs on the graphics card:",
    "cpu": "Speech runs on the processor:",
}
THREADED = (
    "Speech model ready on port"  # the line the image prints once its model is loaded
)

server = hardware()
ai = bool(provisionador_state().get("ai"))
wanted = ai and server["memory_gib"] >= SPEECH_MEMORY_GIB
listed = machine("sudo docker ps --all --format '{{.Names}}'").split()
state = (
    machine(f"sudo docker inspect -f '{{{{.State.Status}}}}' {CONTAINER}").strip()
    if CONTAINER in listed
    else "gone"
)
print(
    f"the machine has {server['cpus']} cores and {server['memory_gib']} GiB; «IA»: {'on' if ai else 'off'}; "
    f"the Speech model's container: {state}"
)
if (state == "running") != wanted:
    why = (
        (
            f"the rule turns it on at {SPEECH_MEMORY_GIB} GiB or more, and the server has {server['memory_gib']} GiB "
            "with «IA» on"
        )
        if wanted
        else "below its floor the step skips it, the reason in the install summary"
    )
    sys.exit(f"the Speech model's container is {state}, but {why}")


# docker top picks the container's processes out of ps's output by the pid column, so the format names it beside
# the args (moby's parsePSOutput refuses one without). Both workers leave by their own --timeout every 300 s and
# dinit starts each again within a second, so the count reads until it sees the two of them.
def workers():
    return machine(
        "sudo docker top nextcloud-aio-nextcloud -o pid,args | grep -c 'taskprocessing:worker' "
        "|| true"
    ).strip()


deadline = time.monotonic() + 30
counted = workers()
while counted != "2" and time.monotonic() < deadline:
    time.sleep(1)
    counted = workers()
if counted != "2":
    sys.exit(
        f"the suite runs {counted} TaskProcessing workers, not AIO's own and a second one"
    )
print("the suite runs two TaskProcessing workers, AIO's own and the second")

if not wanted:
    sys.exit(0)

image = machine(f"sudo docker inspect -f '{{{{.Config.Image}}}}' {CONTAINER}").strip()
if image not in machine("cat /opt/aps-conecta/gestion/images.lock").splitlines():
    sys.exit(f"{CONTAINER} runs {image}, which the release does not pin in images.lock")
print(f"{CONTAINER} runs {image}, the digest the release pins")

address, model = (
    occ(f"config:app:get {APP} stt_url").strip(),
    occ(f"config:app:get {APP} default_stt_model_id").strip(),
)
if not address or model != SPEECH_MODEL:
    sys.exit(
        f"the connector ({APP}) holds the speech address «{address}» and the model «{model}», not "
        f"«{SPEECH_MODEL}»"
    )
# machine()'s stdin is text (browser.py): the sample travels base64 and decodes on the machine, byte-exact
machine(
    f"{NEXTCLOUD} sh -c 'base64 -d > /tmp/chilean.wav'",
    stdin=base64.b64encode(SAMPLE.read_bytes()).decode(),
)
machine(
    f"{NEXTCLOUD} curl -fsS --max-time 600 -o {ANSWER} "
    f"-F 'file=@/tmp/chilean.wav;filename=file.mp3;type=audio/mpeg' "
    f"-F model={model} -F language=es -F response_format=verbose_json "
    f"{address}/audio/transcriptions"
)
answer = json.loads(machine(f"{NEXTCLOUD} cat {ANSWER}"))
if not answer.get("text", "").strip():
    sys.exit(
        f"the connector's speech address answered no text for the Spanish sample "
        f"(duration {answer.get('duration')} s)"
    )
print(
    f"the connector's speech address answered Spanish: {len(answer['text'].split())} words in "
    f"{answer['duration']} s of audio"
)

log = machine(f"sudo docker logs {CONTAINER}").splitlines()
listed = json.loads(machine(f"{NEXTCLOUD} curl -fsS --max-time 60 {address}/models"))
device = listed["data"][0].get("device")
where = [line for line in log if line.startswith(tuple(DEVICES.values()))]
if not where or not where[-1].startswith(DEVICES.get(device, "no such device")):
    sys.exit(
        f"{CONTAINER}'s model list names the device {device!r}, and its log says: {where}"
    )
print(f"{CONTAINER}'s model list names the device {device!r}: {where[-1]}")

ready = [line for line in log if THREADED in line]
cap = max(1, min(4, server["cpus"] // 2))
if not ready or f"with {cap} threads" not in ready[-1]:
    sys.exit(
        f"{CONTAINER} does not serve with {cap} threads, half the machine's {server['cpus']} cores at most 4: "
        f"{ready[-1] if ready else 'its log names no ready line'}"
    )
print(
    f"{CONTAINER} serves with {cap} threads, half the cores at most 4, as its log says"
)

mounts = json.loads(
    machine(f"sudo docker inspect -f '{{{{json .Mounts}}}}' {CONTAINER}")
)
if mounts:
    sys.exit(
        f"{CONTAINER} mounts {[m.get('Name') or m.get('Source') for m in mounts]}: nothing of it belongs in a "
        "backup"
    )
print(f"{CONTAINER} mounts no volume, so nothing of it is backed up")
