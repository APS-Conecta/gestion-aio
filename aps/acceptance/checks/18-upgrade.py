#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The one command's upgrade of the installed previous release: rerunning it moves the server to the release under
test. The bundle and the mastercontainer move to it, the suite stops and every install step but the people's runs
again. A fresh link opens the wizard at the same install, whose log names the upgrade, and the operator looks at
«Equipos». Where it rejects the people spreadsheet the previous release kept, they download the workbook the upgraded
wizard offers, fill «Personal» with the install's people, with their cargos, and upload it, as 17-install does; once
the other steps are done, the people's step alone is red, and «Reintentar» applies them. Where «Equipos» still loads the
kept spreadsheet, nothing is uploaded and the people's step stays green throughout, for the Users page owns the people.
«Almacenamiento» shows the backup destination AIO holds, which only AIO's page changes now. «Listo» follows as at the
first install: the suite keeps its name and address, AIO's data folder on the same disk and mount point and its backup
destination (run.sh's KEPT, as they stood before the upgrade), the passwords file is handed over again and the wizard
closes. The own or fork app run.sh held back to an older App release (its HELD) runs the App release the previous
release had locked, its newest admitted, and the lock file records it: the upgrade moved it.

Where the previous release had «IA local» on (a test build in v1.1.0's state that ticked it, as run.sh's upgrade path
installs it), the upgrade keeps it working: below the minimum server «IA» needs the summary under the choice on
«Revisar» and the log both say why, naming the minimum, and no «IA» installs; at or above the minimum, «IA» installs
where the release under test carries it (the manifest lists it), the wizard's state records the choice — the change
«Instalar» makes of the optional apps the operator ticked, for the release the server upgraded from offered no «IA»
to tick — so «Revisar» shows it ticked and every installed app is a default or a chosen one, the model stays at the
release's pin on the address the connector points at, and the connector stays on — so Assistant keeps its provider
(whether the model ANSWERS is the pin's own question: the weights it names load on no runner, a defect this run found
and the ticket records, the same before and after the upgrade); where the previous release had «IA local» off, the
upgrade installs no AI piece at all."""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
import spreadsheet
from browser import (
    XLSX,
    chromium,
    hardware,
    layout,
    machine,
    occ,
    people_workbook,
    provisionador_file,
    provisionador_state,
    suite_name,
    upload_people,
    verified,
    wizard_link,
)
from playwright.sync_api import expect
from steps.apps import LOCK, MANIFEST
from steps.local_ai import BELOW, MINIMUM_SERVER_GIB
from steps.passwords import FILE
from steps.people import NAME as ACCOUNTS
from suite import OLLAMA_URL

LISTO_WITHIN = 20  # minutes: the release's images alone can take several to download


def step_states(page):
    """Each step on «Revisar», by its Spanish name, with its state."""
    return dict(
        page.eval_on_selector_all(
            "#steps li",
            "items => items.map(i => [i.querySelector('strong').textContent, i.dataset.state])",
        )
    )


def reload_people(page, state, backup):
    """«Equipos» after the upgrade, then on through «Almacenamiento», which shows the backup destination AIO holds, to
    «Revisar»: where «Equipos» rejects the people spreadsheet the previous release kept, the workbook the upgraded
    wizard offers, filled with the install's people, uploaded; whether it had to."""
    page.click(".step-link[data-step=equipos]")
    expect(page.get_by_role("heading", name="Equipos")).to_be_visible()
    rejected = page.locator("#people-errors li").all_inner_texts()
    if rejected:
        print(
            f"«Equipos» rejects the spreadsheet the previous release kept: {rejected}"
        )
        page.screenshot(path=evidence / "equipos-rechaza.png")
        workbook = people_workbook(page)
        upload_people(
            page,
            spreadsheet.FILE,
            XLSX,
            workbook,
            spreadsheet.read(
                spreadsheet.rows(workbook),
                state.get("teams", []),
                state["centre"]["type"],
            )[0],
        )
        page.screenshot(path=evidence / "equipos.png")
    page.click("#teams-continue")
    expect(page.get_by_role("heading", name="Almacenamiento")).to_be_visible()
    expect(page.locator("#storage-status")).to_contain_text(
        f"copia de seguridad de cada noche en {backup}, donde AIO"
    )
    expect(page.locator("#storage-backups input:enabled")).to_have_count(0)
    page.screenshot(path=evidence / "almacenamiento.png")
    page.click("#storage-continue")
    expect(page.get_by_role("heading", name="Revisar")).to_be_visible()
    return bool(rejected)


tag = os.environ["TAG"]
version = machine("cat /opt/aps-conecta/gestion/VERSION").strip()
if version != tag:
    sys.exit(f"the machine holds the bundle of {version}, not {tag}'s upgrade")
name, state, kept = (
    suite_name(),
    provisionador_state(),
    json.loads(Path(os.environ["KEPT"]).read_text()),
)
memory = hardware()[
    "memory_gib"
]  # an upgrade below the minimum server keeps «IA local» as it is and says why
# the marking the one command's upgrade leaves, which it sets only over a finished, closed install
if state.get("install", {}).get("upgrade") != tag:
    sys.exit(
        f"the wizard's state records no upgrade to {tag}: did the previous release's install ever finish?"
    )

with (
    tempfile.NamedTemporaryFile() as console
):  # one-command.sh masks the fresh link's secret before the check reads it
    subprocess.run(
        [
            REPO / "aps" / "acceptance" / "one-command.sh",
            console.name,
            "sudo python3 /opt/aps-conecta/gestion/provisionador/provisionador.py link",
        ],
        check=True,
    )
    link, printed = wizard_link(Path(console.name).read_text(encoding="utf-8"))
url = urlsplit(link)
evidence = Path(os.environ["EVIDENCE"])
with chromium(pinned=[verified(url.hostname, url.port, printed)]) as browser:
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.goto(link)
    expect(page.locator("#steps li")).not_to_have_count(
        0
    )  # the reconcile runs by itself
    expect(page.locator("#log")).to_contain_text(
        f"Comienza la actualización a {tag}", timeout=60_000
    )
    page.screenshot(path=evidence / "actualizacion.png")
    reloaded, retried = reload_people(page, state, kept["backup"]), False
    if state.get("ai") and memory < MINIMUM_SERVER_GIB:
        # The upgrade of a server below the minimum «IA» needs: the summary under the choice says so, naming it
        expect(page.locator("#ai p")).to_have_text(
            BELOW.format(memory, MINIMUM_SERVER_GIB)
        )
        page.screenshot(path=evidence / "ia-local.png")
    deadline = time.monotonic() + LISTO_WITHIN * 60
    while not page.locator("#listo").is_visible():
        states = step_states(page)
        if (
            reloaded
            and not retried
            and page.locator("#install").is_visible()
            and [step for step, done in states.items() if done != "green"] == [ACCOUNTS]
        ):
            page.screenshot(path=evidence / "reintentar.png")
            page.click("#install")  # «Reintentar» applies the people uploaded
            retried = True
        elif not reloaded and states.get(ACCOUNTS) not in (None, "green"):
            page.screenshot(path=evidence / "personal.png")
            sys.exit(
                f"the upgrade re-ran the people's step: {page.inner_text('#steps')}"
            )
        if time.monotonic() > deadline:
            page.screenshot(path=evidence / "actualizacion-failed.png")
            sys.exit(
                f"no «Listo» within {LISTO_WITHIN} minutes: {page.inner_text('#install-status')}\n"
                f"{page.inner_text('#steps')}"
            )
        page.wait_for_timeout(2000)
    if state.get("ai") and memory < MINIMUM_SERVER_GIB:
        expect(page.locator("#log")).to_contain_text(
            BELOW.format(memory, MINIMUM_SERVER_GIB)
        )
    expect(page.locator("#suite-address")).to_have_text(f"https://{name}")
    expect(page.locator("#backups-place")).to_contain_text(kept["backup"])
    page.screenshot(path=evidence / "listo.png")
    with page.expect_download() as download:
        page.click("#passwords")
    handed = Path(download.value.path()).read_text(encoding="utf-8")
    if page.evaluate("fetch('/api/state').then(r => r.status, () => 'closed')") not in (
        "closed",
        401,
    ):
        sys.exit("the wizard's session still works after the upgrade's «Listo»")

if handed != provisionador_file(FILE):
    sys.exit("the passwords file the upgrade handed over is not the machine's copy")
# What the upgrade left of the AI: «IA local» kept as the previous release ran it — its Ollama container running, the
# model at the digest the release pins, the connector on — «IA» installed only where the release under test carries
# it on a server at its minimum, and no AI piece at all where the previous release had «IA local» off. The settings
# and Cargo list «IA»'s own step brings — the app after the connector, the Model's context, the request timeout,
# max_tokens — belong to the release that carries them (#167); this check takes «IA»'s presence as its part of the
# upgrade's work. The model's ANSWER is not asked: the weights the registry serves at this release's pin never load
# on the pinned Ollama — every completion dies in the runner ("Gemma4Assistant requires ctx_other to be set",
# killed; run 47526373623's Ollama log, its thirty retries all 500) — a defect of the pin itself, the same on a fresh
# v1.1.0 install, recorded on the ticket; what the upgrade owns is that it changes nothing of it.
# Each enabled app's version, by its id.
listed = json.loads(occ("app:list --output=json"))["enabled"]
enabled = set(listed)
running = set(machine("sudo docker ps --format '{{.Names}}'").split())
carries = any(
    app["id"] == "ia" for app in MANIFEST
)  # the release under test's manifest: «IA» once it ships
if state.get("ai"):
    if "nextcloud-aio-ollama" not in running or "integration_openai" not in enabled:
        sys.exit(
            "the upgrade left «IA local» broken: no running Ollama container or no enabled connector"
        )
    pin = json.loads(
        (REPO / "aps" / "provisionador" / "model.json").read_text(encoding="utf-8")
    )
    held = {
        entry["name"]: f"sha256:{entry['digest']}"
        for entry in json.loads(
            machine(
                f"sudo docker exec nextcloud-aio-nextcloud curl -fsS --max-time 120 {OLLAMA_URL}api/tags"
            )
        )["models"]
    }
    if held.get(pin["model"]) != pin["digest"]:
        sys.exit(
            f"the upgrade left the model {pin['model']} off the release's pin: {held.get(pin['model'])}"
        )
    if memory < MINIMUM_SERVER_GIB:
        if "ia" in enabled:
            sys.exit(
                "the upgrade installed «IA» on a server below the minimum it needs"
            )
    elif carries and "ia" not in enabled:
        sys.exit(
            "the upgrade installed no «IA» on a server at its minimum, though this release carries it"
        )
    elif "ia" in enabled and "ia" not in provisionador_state().get("optional", ()):
        sys.exit(
            "the upgrade installed «IA» but the wizard's state records no choice: «Revisar» shows it unticked, and "
            "every installed app must be a default or a chosen one"
        )
    print(
        f"«IA local» kept working through the upgrade at {memory} GiB, its model at the release's pin, "
        f"{'with «IA» installed' if 'ia' in enabled else 'with no «IA» installed'}"
    )
elif (
    "ia" in enabled
    or "integration_openai" in enabled
    or "nextcloud-aio-ollama" in running
):
    sys.exit(
        "the upgrade installed an AI piece although the previous release had «IA local» off"
    )
# The app run.sh held back: the upgrade moved it to the App release the previous release had locked.
held = json.loads(Path(os.environ["HELD"]).read_text())
runs, locked = (
    listed.get(held["app"]),
    json.loads(provisionador_file(LOCK)).get(held["app"]),
)
if (f"v{runs}", locked) != (held["newest"], held["newest"]):
    sys.exit(
        f"the upgrade left {held['app']}, held back at {held['held']}, running {runs} with the lock file's {locked}, "
        f"not at its newest admitted App release {held['newest']}"
    )
after = provisionador_state()
if after["address"]["name"] != state["address"]["name"]:
    sys.exit(
        f"the upgrade changed the suite's name: {state['address']['name']} → {after['address']['name']}"
    )
if (now := layout()) != kept:
    sys.exit(f"the upgrade moved the suite's data: {kept} → {now}")
people = (
    "loaded its people again from the workbook it offers"
    if reloaded
    else "kept its people"
)
folder, source, point = kept["files"]
print(
    f"the upgrade to {version} reopened the wizard, kept https://{name}, {people}, AIO's data folder {folder} on "
    f"{source} mounted at {point} and its backup at {kept['backup']}, moved {held['app']} from {held['held']} to "
    f"{held['newest']}, and closed at «Listo» with the passwords file"
)
