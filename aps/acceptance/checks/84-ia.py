#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«IA» on the CPU-only server the acceptance VM is, the Model's minimum server (#162, Limits and timings): with
«IA» on (17-install ticks it), a staff member asks for the Review of a document longer than one chunk — the
fixture carries errors, gaps and unclear parts on purpose — and the Model, reached through TaskProcessing and the
connector alone, answers a report with findings, each well shaped and quoting the document; the Review runs at
once, its passes one per chunk and one over their summaries. A second Review, asked together with the first,
proves the engine's one Model request at a time (#232): while both are in flight, never two of the app's Model
tasks run at once, a tick of AIO's cron among them (#258), so the second waits in TaskProcessing's queue — its 900 s
request timeout not begun — instead of queueing inside Ollama behind the first, and both finish. Then an admin sets a
test Off hours window through the admin setting, and in it the run engine opens an Edition of a daily Bulletin,
takes the Readings of its documents and writes its Resumen, and the Edition is published whole and its Reader reads
it. Last, the connector's model list refreshes (#232): its model-list call, which an admin's refresh or a Model
change makes, reaches the Speech model's container, which answers the one model under the name the connector uses,
and Nextcloud's log holds no error of the refresh — below the Speech model's floor the step installs no speech
service, so the connector holds no speech address and the case rests, as 83-speech's own checks rest there.
Nothing asserts the
Model's wording: the report's shape and the Edition's own facts are all the check reads. The Model's answers take
minutes on the CPU; the check's deadlines fit the 25 minutes the run gives one check. An upgrade from a release
whose wizard left «IA» off (run.sh's KEPT, the upgrade path alone) keeps it off, and the check rests; so does an
upgrade below the minimum server «IA» needs (18-upgrade's memory condition), which kept the engine as the previous
release ran it — the connector, with no «IA» installed: the check asserts the connector the upgrade kept and asks
nothing of «IA»'s admin settings."""

import json
import os
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
import ia
import teams
from browser import (
    NEXTCLOUD,
    as_person,
    hardware,
    machine,
    occ,
    person,
    provisionador_state,
)
from steps.local_ai import APP, MINIMUM_SERVER_GIB, SPEECH_MODEL

MANUAL = "manual-procedimientos.md"  # the fixture, longer than one chunk: the Model reviews it part by part
TOGETHER = "protocolo-curaciones.txt"  # a one-chunk notice: its Review is asked together with the manual's
FIXTURE = REPO / "aps" / "acceptance" / "fixtures" / "procedures-manual.md"
OWNER, READER, ADMIN = (
    "prueba.ia",
    "prueba.lectora",
    "prueba.gestora",
)  # the staff member, a Reader, an admin
EDITORS, READERS = (
    "ia-editores",
    "ia-lectores",
)  # the Bulletin's Editor and Reader groups
FOLDER = "Protocolos"  # its Source: the owner's folder, shared with both groups
NOTICES = ia.NOTICES  # its documents, each one chunk: the Edition takes their Readings and writes its Resumen
REPORTED = (
    11 * 60
)  # seconds the Review of a document longer than one chunk may take on the CPU
PUBLISHED = 9 * 60  # seconds the Edition's Readings and Resumen may take
PAUSE = 15  # seconds between polls, each with the run engine's tick, as the scheduler would run it
# One tick of AIO's cron, the image's /cron.sh: timeout stops its loop after the first cron.php run, which goes on.
CRON = "sudo docker exec --detach --user www-data nextcloud-aio-nextcloud timeout --foreground 10 /cron.sh"


def reviews_of(user, password, reviews, deadline):
    """Each Review until its state is done or failed, ticking the engine on each poll and telling their progress,
    with never two of the app's Model tasks running at once while any is in flight: Model requests reach Ollama one
    at a time (#232), so a task asked together with another waits in TaskProcessing's queue, its 900 s request
    timeout not begun, where queueing inside Ollama behind the first would spend that timeout on the wait. It fails
    the check naming where each Review stood when the deadline passed. AIO's cron ticks every 5 minutes, so only on
    some runs a tick landed while one task ran and another waited, and claimed the waiting one (#258): the check ticks
    it there once, so every run proves the cron leaves the waiting task in the queue."""
    ticked = False
    while True:
        ia.tick()
        running = [task["customId"] for task in ia.running()]
        if len(running) > 1:
            sys.exit(
                f"{len(running)} of «IA»'s Model tasks run at once ({', '.join(running)}), so one queued behind "
                "another spends its 900 s request timeout on the wait"
            )
        if running and len(ia.tasks()) > 1 and not ticked:
            machine(CRON)
            ticked = True
            print(
                "one tick of AIO's cron ran while a Model task ran and another waited"
            )
        states = []
        for name, review in reviews:
            status, data = ia.ocs(
                user, password, "GET", f"{ia.API}/reviews/{review['id']}"
            )
            if status != 200:
                sys.exit(f"reading the Review of {name} answered {status}")
            states.append(data["review"])
            print(
                f"the Review of {name}: {data['review']['state']}, step {data['review']['step']} of "
                f"{data['review']['steps']}"
            )
        if all(state["state"] in ("done", "failed") for state in states):
            if not ticked:
                sys.exit(
                    "no poll saw one of «IA»'s Model tasks run while another waited, so AIO's cron never ticked there"
                )
            return states
        if time.monotonic() > deadline:
            where = ", ".join(
                f"{name} {state['state']}, step {state['step']} of {state['steps']}"
                for (name, _), state in zip(reviews, states)
            )
            sys.exit(
                f"the Reviews asked together were not both done within {REPORTED // 60} minutes: {where}"
            )
        time.sleep(PAUSE)


def edition_of(user, password, bulletin, deadline):
    """The Bulletin's first published Edition, ticking the engine on each poll and telling its progress; it fails
    the check naming where the writing stood when the deadline passed."""
    while True:
        ia.tick()
        status, data = ia.ocs(
            user, password, "GET", f"{ia.API}/bulletins/{bulletin}/editions"
        )
        if status != 200:
            sys.exit(
                f"reading the Editions of the Bulletin {bulletin} answered {status}"
            )
        if data["editions"]:
            return data["editions"]
        status, data = ia.ocs(user, password, "GET", f"{ia.API}/bulletins/{bulletin}")
        writing = data["bulletin"]["writing"]
        where = (
            f"step {writing['step']} of {writing['steps']}"
            if writing
            else "waiting for its turn"
        )
        if time.monotonic() > deadline:
            sys.exit(
                f"the Bulletin's Edition was not published within {PUBLISHED // 60} minutes: {where}"
            )
        print(f"the Bulletin's Edition: {where}")
        time.sleep(PAUSE)


if not provisionador_state().get("ai"):
    if "KEPT" not in os.environ:  # run.sh sets it on the upgrade path alone
        sys.exit(
            "«IA» is off: 17-install ticks it on «Revisar», and the Model's checks need it on"
        )
    print(
        "«IA» is off, as the release this machine upgraded from had none; the Model's checks rest"
    )
    sys.exit(0)
memory, enabled = (
    hardware()["memory_gib"],
    json.loads(occ("app:list --output=json"))["enabled"],
)
if "KEPT" in os.environ and memory < MINIMUM_SERVER_GIB:
    # An upgrade below the minimum server «IA» needs — 18-upgrade's memory condition — kept the engine as the
    # previous release ran it: the connector, with no «IA» app installed. The check asserts what the upgrade
    # kept and rests its Model's part, as it rests where the previous release had «IA» off; nothing asks
    # for «IA»'s admin settings.
    if "integration_openai" not in enabled:
        sys.exit(
            "the connector the upgrade kept is not enabled, though «IA» is on below «IA»'s minimum "
            "server"
        )
    print(
        f"«IA» is on below its minimum server ({memory} GiB): the upgrade kept its connector and "
        "installed no «IA»; the Model's checks rest"
    )
    sys.exit(0)
if "ia" not in enabled:
    sys.exit("«IA» is not enabled: with «IA» on, its step installs the app")

for group in (EDITORS, READERS):
    occ(f"group:add {group}")
password = person(OWNER, "Prueba IA", EDITORS)
reader = person(READER, "Prueba Lectora", READERS)
admin = person(ADMIN, "Prueba Gestora", teams.JEFATURAS)
occ(f"group:adduser admin {ADMIN}")
ia.no_digest(ADMIN, admin)
hours = ia.off_hours(
    ADMIN, admin, [EDITORS], -1, 3
)  # a test window that covers this check, as the seam's does
print(f"Off hours {hours} cover the test run")

# The jefaturas administer «IA» without being Nextcloud admins (ia#208): the installer delegated its administration to
# their group, so theirs is the only account of these three its settings answer.
for user, role, expected in (
    ("prueba.jefatura", "role-jefe-unidad", 200),
    ("prueba.medico", "role-medico", 403),
    ("prueba.secretaria", "role-secretario-direccion", 403),
):
    status, _ = as_person(
        user,
        person(user, "Prueba Administración", role, teams.ROLES[role][1]),
        "GET",
        f"{ia.suite()}/ocs/v2.php{ia.API}/admin/settings?format=json",
    )
    if status != expected:
        sys.exit(
            f"«IA»'s admin settings answered {status} to a person of {role}, not {expected}"
        )
print("a jefatura administers «IA»; a médico and the Secretario/a de Dirección do not")

text = FIXTURE.read_bytes()
status, created = ia.ocs(
    OWNER,
    password,
    "POST",
    f"{ia.API}/reviews",
    {"fileId": ia.put(OWNER, password, MANUAL, text)},
)
if status != 201 or created["start"] != "now":
    sys.exit(f"asking for the Review of {MANUAL} answered {status} with {created}")
review = created["review"]
if review["steps"] < 2:
    sys.exit(
        f"{MANUAL} fits one chunk ({review['steps']} step): the Model reviews it in a single pass"
    )
print(
    f"the Review of {MANUAL} runs at once in {review['steps']} steps, one per chunk and one over their summaries"
)
status, created = ia.ocs(
    OWNER,
    password,
    "POST",
    f"{ia.API}/reviews",
    {"fileId": ia.put(OWNER, password, TOGETHER, NOTICES[TOGETHER].encode())},
)
if status != 201 or created["start"] != "now":
    sys.exit(f"asking for the Review of {TOGETHER} answered {status} with {created}")
print(
    f"the Review of {TOGETHER} was asked together with {MANUAL}'s, so two of «IA»'s tasks were in flight at once"
)
review, together = reviews_of(
    OWNER,
    password,
    [(MANUAL, review), (TOGETHER, created["review"])],
    time.monotonic() + REPORTED,
)
if review["state"] != "done":
    sys.exit(f"the Review of {MANUAL} failed: {review['error']}")
if together["state"] != "done":
    sys.exit(
        f"the Review of {TOGETHER}, asked together with {MANUAL}'s, failed: {together['error']}"
    )
findings = review["findings"] or []
for finding in findings:
    if finding["kind"] not in ia.KINDS or not all(
        finding[field].strip() for field in ("where", "text", "fix")
    ):
        sys.exit(f"a finding is not well shaped: {finding}")
    if finding["quote"] is not None and finding["quote"] not in text.decode("utf-8"):
        sys.exit(f"a finding quotes what {MANUAL} does not say: {finding['quote']!r}")
if not findings:
    sys.exit(
        f"the Review of {MANUAL} gave no findings, and its fixture carries errors, gaps and unclear parts"
    )
print(
    f"the Review of {MANUAL} gave {len(findings)} findings, each well shaped and quoting the document"
)

folder = ia.mkdir(OWNER, password, FOLDER)
for name, notice in NOTICES.items():
    ia.put(OWNER, password, f"{FOLDER}/{name}", notice.encode())
for group in (EDITORS, READERS):
    ia.share(OWNER, password, f"/{FOLDER}", group)
status, created = ia.ocs(
    OWNER,
    password,
    "POST",
    f"{ia.API}/bulletins",
    {
        "name": "Boletín de protocolos",
        "editorGroup": EDITORS,
        "sources": [{"type": "folder", "id": str(folder)}],
        "readers": [READERS],
        "schedule": {"kind": "daily"},
    },
)
if status != 201:
    sys.exit(f"creating the Bulletin answered {status} with {created}")
bulletin = created["bulletin"]["id"]
editions = edition_of(OWNER, password, bulletin, time.monotonic() + PUBLISHED)
if len(editions) != 1:
    sys.exit(
        f"the Bulletin has {len(editions)} Editions, not the one its daily schedule wrote in the window"
    )
status, edition = ia.ocs(
    READER, reader, "GET", f"{ia.API}/editions/{editions[0]['id']}"
)
if status != 200:
    sys.exit(f"the Reader could not read the Edition: HTTP {status}")
edition = edition["edition"]
changed = sorted(document["name"] for document in edition["changed"])
for document in edition["changed"]:
    if document["status"] != "read" or not (document["summary"] or "").strip():
        sys.exit(
            f"{document['name']} was not read with a summary: {document['status']}"
        )
if (
    changed != sorted(NOTICES)
    or not edition["resumen"].strip()
    or edition["unreadable"]
):
    sys.exit(
        f"the Edition does not hold its documents read with a Resumen: {changed}, "
        f"{len(edition['unreadable'])} unreadable, resumen {edition['resumen']!r}"
    )
print(
    f"the Edition was written and published in the window: {changed} read, its Resumen there, and the Reader "
    f"{READER} reads it"
)

# The connector's model list refreshes (#232): its model-list call, the one an admin's refresh or a Model change
# makes, asks the Speech model's container, which answers the one model under the name the connector uses (it
# answered 501 and the refresh failed every time it ran); the refresh succeeds and Nextcloud's log holds no error
# of it. Below the Speech model's floor the step installs no speech service, so the connector holds no speech
# address and the case rests, as 83-speech's own checks rest there.
address = occ(f"config:app:get {APP} stt_url --default-value=").strip()
if not address:
    print(
        "the Speech model does not run on this server, so the connector holds no speech address and its model "
        "list refresh rests; the Speech model image's own checks cover the model list"
    )
else:
    status, body = as_person(
        ADMIN,
        admin,
        "GET",
        f"{ia.suite()}/index.php/apps/{APP}/models?serviceType=stt",
    )
    try:
        listed = json.loads(body)
    except ValueError:
        sys.exit(
            f"the connector's model refresh answered {status} with no JSON: {body[:200]!r}"
        )
    if status != 200 or SPEECH_MODEL not in {
        entry["id"] for entry in listed.get("data", [])
    }:
        sys.exit(
            f"the connector's model refresh answered {status} with {listed}, which does not list {SPEECH_MODEL}"
        )
    print(
        f"the connector's model refresh succeeded, listing the Speech model {SPEECH_MODEL} the connector uses"
    )
    counted = (
        machine(
            f"{NEXTCLOUD} sh -c 'grep -c \"Error retrieving models\" /var/www/html/data/nextcloud.log || echo 0'"
        )
        .strip()
        .splitlines()[-1]
    )
    if counted != "0":
        sys.exit(
            f"Nextcloud's log holds {counted} error(s) of the connector's model refresh, which the Speech model's "
            "model-list call made fail"
        )
    print("Nextcloud's log holds no error of the connector's model refresh")
