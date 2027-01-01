#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The suite on a real graphics card (#771): from «Dirección», which 15-wizard reached, the operator walks the wizard to
«Revisar», accepts what the card lacks when take_out.py took it, which the wizard installs (#777), and goes on to
«Listo» with «IA» on and the Model it preselects. Then a jefatura asks «IA» about a document of theirs, twice on the same
install: with the whole card, then with the card held to 8 GB: the rest of its memory is taken, so the engine and whatever
else uses the card have no more, and the suite's own reading is an nvidia-smi that says 8 GB. OLLAMA_GPU_OVERHEAD would
not hold the engine: Ollama 0.40 leaves the placing to llama-server, which does not know it, and only logs it. The hold is
the test's alone: the product has no setting for it. Each time it says which Model is in use and whether all of it is on
the card, by the engine's list (/api/ps) and its log, and it fails when any of it isn't. Which Model answers is the
release's to choose: the test asks for none, but at 8 GB it must be E4B, the one for such a card (ADR 0006). There it
also is whole after a question that was searched by its meaning too, which the vectors' model takes part in, and after a
transcription; and after an administrator changes the Model, the new one and the vectors' are the only ones loaded."""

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
import nvidia
import teams
from browser import NEXTCLOUD, machine, occ, person
from graphics_card import say
from playwright.sync_api import expect
from steps.local_ai import E2B, E4B, EMBEDDING
from suite import OLLAMA, OLLAMA_API
from wizard import at_almacenamiento, listo

ASKER, ROLE = "prueba.jefatura", "role-jefe-unidad"
ADMIN = "prueba.gestora"  # who changes the Model
QUESTION = "¿Cada cuánto se curan las heridas infectadas?"  # protocolo-curaciones.txt says it: 48 hours at most
READ_WITHIN = (
    10 * 60
)  # seconds for «IA» to read the documents and find the one that answers
ANSWERED_WITHIN = 5 * 60  # seconds for one answer, the Model's load with it
ASKS = 3  # a Model may say once that the documents do not answer
SWITCHED_WITHIN = 12 * 60  # seconds for «IA»'s steps after it is turned off or on
CARD_WITHIN = 15 * 60  # seconds for the wizard to install the card's driver and toolkit
CHANGED_WITHIN = 10 * 60  # seconds for another Model's download and first answer
ALONE_WITHIN = (
    8 * 60
)  # seconds for the last request to the replaced Model: a worker keeps its settings for 5 minutes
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
CARD = "() => fetch('/api/state').then(r => r.json()).then(state => state.ai.card)"


def fail(line):
    say(line)
    sys.exit(1)


def accept(page, taken):
    """«Revisar» says that the card lacks what was taken out, and the wizard installs it once the person accepts."""
    names = [nvidia.DRIVER_NAME] * ("driver" in taken) + [nvidia.TOOLKIT_NAME]
    lacks = f"{nvidia.OFFER.partition('{}')[0]}{' y '.join(names)}."
    expect(page.locator("#card p")).to_contain_text(lacks)
    page.get_by_role("button", name="Instalar lo que falta").click()
    begun = time.monotonic()
    while card := page.evaluate(CARD):
        if card["status"] in ("failed", "restart"):
            fail(f"the wizard did not install what the card lacks: {card['text']}")
        if time.monotonic() - begun > CARD_WITHIN:
            fail(f"the wizard did not install what the card lacks within {CARD_WITHIN // 60} minutes: {card['text']}")  # fmt: skip
        page.wait_for_timeout(3000)
    expect(page.locator("#card")).to_have_count(0, timeout=30_000)
    version = machine("nvidia-smi --query-gpu=driver_version --format=csv,noheader")
    say(f"the wizard installed the {' and the '.join(taken)} in {time.monotonic() - begun:.0f} s: the driver is {version.strip()}")  # fmt: skip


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
    """The question once «IA» finds passages for it by its words and its meaning, its index run meanwhile as the
    scheduler would run it."""
    deadline = time.monotonic() + READ_WITHIN
    while True:
        ia.tick("IndexJob")
        status, question = ia.ocs(
            ASKER, password, "POST", f"{ia.API}/search", {"question": QUESTION}
        )
        by_words = status == 200 and question.get("wordsOnly", True)
        if status == 200 and question["passages"] and not by_words:
            return question
        if time.monotonic() > deadline:
            lacked = "only by words" if by_words and question["passages"] else "nothing"
            fail(
                f"«IA» found {lacked} within {READ_WITHIN // 60} minutes: HTTP {status}"
            )
        time.sleep(15)


def answer(password):
    """The shape of what «IA» answers from the documents, and the seconds it took."""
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
            return graphics_card.answered(statements), time.monotonic() - begun
        print(f"the answer is {state} with {len(statements)} statements")
    return fail(f"«IA» did not answer from the documents in {ASKS} questions")


def loaded():
    """The Models the engine has loaded, and the one in use."""
    print(machine("nvidia-smi"))
    listed = json.loads(machine(f"{NEXTCLOUD} curl -fsS {OLLAMA_API}ps"))["models"]
    print(f"the engine has loaded: {json.dumps(listed)}")
    model = occ("config:app:get integration_openai default_completion_model_id").strip()
    return listed, model


def whole(when):
    """The Model in use, once it is told where the engine has it; it fails when any of it is off the card."""
    listed, model = loaded()
    [weights] = re.findall(
        r"(?m)^FROM (/\S+)$",
        machine(f"sudo docker exec {OLLAMA} ollama show --modelfile {model}"),
    )[:1]
    log = machine(f"sudo docker logs {OLLAMA} 2>&1")
    for line in log.splitlines():
        if "starting llama-server" in line or "offloaded" in line:
            print(line)
    said, all_there = graphics_card.placement(listed, model, log, weights)
    say(f"{when}: {said}")
    if not all_there:
        fail(f"{when}: the Model in use is not whole on the card")
    return model


def asked(card, password):
    """One question with that card, and the Model that answered it, whole on the card."""
    shape, seconds = answer(password)
    print(shape)
    return whole(f"{card}, after an answer in {seconds:.0f} s")


def transcribed():
    """83-speech has the Speech model transcribe a question, as the connector asks it."""
    check = REPO / "aps/acceptance/checks/83-speech.py"
    run = subprocess.run(
        [sys.executable, check], capture_output=True, text=True, check=False
    )
    print(run.stdout)
    if run.returncode:
        fail(f"the transcription failed: {run.stderr.strip()}")


def changed(password):
    """An administrator changes the Model to E2B, and the engine ends with that one and the vectors' alone."""
    admin, new = person(ADMIN, "Prueba Gestora", "admin"), E2B["model"]
    begun = time.monotonic()
    status, settings = ia.ocs(ADMIN, admin, "POST", f"{ia.API}/admin/model", {"model": new})  # fmt: skip
    if status != 200:
        fail(f"changing the Model to {new} answered {status}: {settings}")
    ia.tick("ModelSwitchJob")
    while under_way := settings["modelSwitch"]["switch"]:
        if under_way["error"]:
            fail(f"changing the Model to {new} failed: {under_way['error']}")
        if time.monotonic() - begun > CHANGED_WITHIN:
            fail(f"the Model did not change within {CHANGED_WITHIN // 60} minutes: {under_way}")  # fmt: skip
        time.sleep(5)
        status, settings = ia.ocs(ADMIN, admin, "GET", f"{ia.API}/admin/settings")
        if status != 200:
            fail(f"reading the change of Model answered {status}")
    say(f"the Model changed to {new} in {time.monotonic() - begun:.0f} s")
    begun = time.monotonic()
    while True:
        answer(password)
        said, only = graphics_card.alone(loaded()[0], new, EMBEDDING["model"])
        if only:
            break
        if time.monotonic() - begun > ALONE_WITHIN:
            fail(f"{ALONE_WITHIN // 60} minutes after the change {said}")
        time.sleep(30)
    say(f"{time.monotonic() - begun:.0f} s after the change {said}")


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
    if taken := os.environ["TAKEN"].split():
        accept(page, taken)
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
        if not (model := asked("8 GB of the card", password)).startswith(E4B["model"]):
            fail(f"8 GB of the card: the Model is {model}, not {E4B['model']}")
        transcribed()
        whole("8 GB of the card, after a transcription")
        changed(password)
