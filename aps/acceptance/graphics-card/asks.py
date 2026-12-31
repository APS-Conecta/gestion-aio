#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The suite on a real graphics card (#771): from «Dirección», which 15-wizard reached, the operator walks the wizard to
«Listo» with «IA» on and the Model it preselects, and a jefatura asks «IA» about a document of theirs, twice on the same
install: with the whole card, then with the card held to 8 GB: the rest of its memory is taken, so the engine and whatever
else uses the card have no more, and the suite's own reading is an nvidia-smi that says 8 GB. OLLAMA_GPU_OVERHEAD would
not hold the engine: Ollama 0.40 leaves the placing to llama-server, which does not know it, and only logs it. The hold is
the test's alone: the product has no setting for it. Each time it says which Model answered and whether all of it is on
the card, by the engine's list (/api/ps) and its log, and it fails when any of it isn't. Which Model answers is the release's to
choose: the test says it and asks for none."""

import contextlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
import graphics_card
import ia
import teams
from browser import NEXTCLOUD, machine, occ, person
from playwright.sync_api import expect
from suite import OLLAMA, OLLAMA_API
from wizard import at_almacenamiento, listo

ASKER, ROLE = "prueba.jefatura", "role-jefe-unidad"
QUESTION = "¿Cada cuánto se curan las heridas infectadas?"  # protocolo-curaciones.txt says it: 48 hours at most
READ_WITHIN = (
    10 * 60
)  # seconds for «IA» to read the documents and find the one that answers
ANSWERED_WITHIN = 5 * 60  # seconds for one answer, the Model's load with it
ASKS = 3  # a Model may say once that the documents do not answer
SWITCHED_WITHIN = 12 * 60  # seconds for «IA»'s steps after it is turned off or on
SMI = "/usr/local/bin/nvidia-smi"  # before the driver's own in the PATH of the suite's services
# The suite's own reading of the card, by the code that is installed.
READING = (
    "sudo env PYTHONPATH=/opt/aps-conecta/gestion/provisionador python3 -c "
    "'import json, suite; print(json.dumps(suite.Suite.gpu()))'"
)
# «IA» turned on or off from the page and its session, as «Revisar»'s box does.
SWITCH = """on => fetch('/api/ai', {method: 'POST', headers: {'Content-Type': 'application/json'},
                                   body: JSON.stringify({on})}).then(async r => [r.status, await r.text()])"""
INSTALL = "() => fetch('/api/state').then(r => r.json()).then(state => state.install)"


def say(line):
    """What the release's job repeats (say.py), and the log."""
    print(line, flush=True)
    with Path(os.environ["RUNNER_TEMP"], "graphics-card.txt").open("a") as said:
        said.write(f"{line}\n")


def fail(line):
    say(line)
    sys.exit(1)


def switch(page, on):
    status, text = page.evaluate(SWITCH, on)
    if status != 200:
        fail(f"turning «IA» {'on' if on else 'off'} answered {status}: {text}")
    deadline = time.monotonic() + SWITCHED_WITHIN
    while (install := page.evaluate(INSTALL))["status"] == "installing":
        if time.monotonic() > deadline:
            fail(f"«IA»'s steps did not end within {SWITCHED_WITHIN // 60} minutes")
        page.wait_for_timeout(5000)
    if install["status"] != "done":
        fail(f"«IA»'s steps failed: {install['steps']}")


def reads(at_most, more_than=0):
    """The suite reads an NVIDIA card with that many GiB."""
    found = json.loads(machine(READING))
    say(f"the suite reads {found}")
    if (
        not found
        or found["vendor"] != "nvidia"
        or not more_than < found["memory_gib"] <= at_most
    ):
        fail("the suite does not read the card it should")


def found(password):
    """The question once «IA» finds passages for it, its index run meanwhile as the scheduler would run it."""
    deadline = time.monotonic() + READ_WITHIN
    while True:
        ia.tick("IndexJob")
        status, question = ia.ocs(
            ASKER, password, "POST", f"{ia.API}/search", {"question": QUESTION}
        )
        if status == 200 and question["passages"]:
            return question
        if time.monotonic() > deadline:
            fail(
                f"«IA» found no passage within {READ_WITHIN // 60} minutes: HTTP {status}"
            )
        time.sleep(15)


def answer(password):
    """What «IA» answers from the documents, and the seconds it took."""
    for _ in range(ASKS):
        question = found(password)
        begun = time.monotonic()
        while question["answer"]["state"] in ("waiting", "working"):
            if time.monotonic() - begun > ANSWERED_WITHIN:
                fail(f"«IA» gave no answer within {ANSWERED_WITHIN // 60} minutes")
            time.sleep(3)
            status, question = ia.ocs(
                ASKER, password, "GET", f"{ia.API}/questions/{question['id']}"
            )
            if status != 200:
                fail(f"reading the question answered {status}")
        state, statements = (question["answer"][k] for k in ("state", "statements"))
        if state == "done" and statements:
            return " ".join(s["text"] for s in statements), time.monotonic() - begun
        print(f"the answer is {state} with {len(statements)} statements")
    return fail(f"«IA» did not answer from the documents in {ASKS} questions")


def asked(card, password):
    """One question with that card, and where the engine has the Model that answered it."""
    text, seconds = answer(password)
    loaded = json.loads(machine(f"{NEXTCLOUD} curl -fsS {OLLAMA_API}ps"))["models"]
    model = occ("config:app:get integration_openai default_completion_model_id").strip()
    [weights] = re.findall(
        r"(?m)^FROM (/\S+)$",
        machine(f"sudo docker exec {OLLAMA} ollama show --modelfile {model}"),
    )[:1]
    log = machine(f"sudo docker logs {OLLAMA} 2>&1")
    said, whole = graphics_card.placement(loaded, model, log, weights)
    print(f"«IA» answered: {text}")
    print(f"the engine has loaded: {json.dumps(loaded)}")
    for line in log.splitlines():
        if "starting llama-server" in line or "offloaded" in line:
            print(line)
    print(machine("nvidia-smi"))
    say(f"{card}: {said}, in {seconds:.0f} s")
    if not whole:
        fail(f"{card}: the Model that answered is not whole on the card")


@contextlib.contextmanager
def held():
    """Meanwhile the card is one of 8 GB, for the suite's reading and for all that uses it."""
    real = machine("command -v nvidia-smi").strip()
    if real == SMI:
        fail(f"the driver's own nvidia-smi is {SMI}, where the test's goes")
    total = int(
        machine(f"{real} --query-gpu=memory.total --format=csv,noheader,nounits")
    )
    machine(
        f"sudo tee {SMI} > /dev/null && sudo chmod 755 {SMI}",
        stdin=graphics_card.stand_in(real),
    )
    with subprocess.Popen(
        [sys.executable, "-c", graphics_card.HOLD, str(graphics_card.beyond(total))],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as rest:
        if rest.stdout.readline() != "held\n":
            fail("the rest of the card's memory was not taken")
        print(machine(real))
        yield


with at_almacenamiento() as page:
    page.check('#storage-backups input[value="folder"]')
    expect(page.locator('#storage-backups li[data-id="folder"] span')).to_have_text(
        "Se usará"
    )
    page.click("#storage-continue")
    expect(page.get_by_role("heading", name="Revisar")).to_be_visible()
    page.locator("#ai input[type=checkbox]").check()
    offered = page.locator("#ai ul li").all_inner_texts()
    say(f"«Revisar» offers {' | '.join(' '.join(text.split()) for text in offered)}")
    listo(page, Path(os.environ["EVIDENCE"]))
    password = person(ASKER, "Prueba Jefatura", ROLE, teams.ROLES[ROLE][1])
    for name, notice in ia.NOTICES.items():
        ia.put(ASKER, password, name, notice.encode())

    reads(at_most=1024, more_than=8)
    asked("the whole card", password)

    switch(page, False)  # the engine's Models leave the card
    with held():
        reads(at_most=8)
        switch(page, True)
        asked("8 GB of the card", password)
