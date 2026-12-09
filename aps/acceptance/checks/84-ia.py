#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«IA» on the CPU-only server the acceptance VM is, the Model's minimum server (#162, Limits and timings): with
«IA local» on (17-install ticks it), a staff member asks for the Review of a document longer than one chunk — the
fixture carries errors, gaps and unclear parts on purpose — and the Model, reached through TaskProcessing and the
connector alone, answers a report with findings, each well shaped and quoting the document; the Review runs at
once, its passes one per chunk and one over their summaries. Then an admin sets a test Off hours window through
the admin setting, and in it the run engine opens an Edition of a daily Bulletin, takes the Readings of its
documents and writes its Resumen, and the Edition is published whole and its Reader reads it. Nothing asserts the
Model's wording: the report's shape and the Edition's own facts are all the check reads. The Model's answers take
minutes on the CPU; the check's deadlines fit the 25 minutes the run gives one check. An upgrade from a release
whose wizard left «IA local» off (run.sh's KEPT, the upgrade path alone) keeps it off, and the check rests; so does an
upgrade below the minimum server «IA» needs (18-upgrade's memory condition), which kept «IA local» as the previous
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
from browser import hardware, occ, person, provisionador_state
from steps.local_ai import MINIMUM_SERVER_GIB

MANUAL = "manual-procedimientos.md"  # the fixture, longer than one chunk: the Model reviews it part by part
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


def review_of(user, password, review_id, deadline):
    """The Review until its state is done or failed, ticking the engine on each poll; it fails the check naming
    where the Review stood when the deadline passed."""
    while True:
        ia.tick()
        status, data = ia.ocs(user, password, "GET", f"{ia.API}/reviews/{review_id}")
        if status != 200:
            sys.exit(f"reading the Review {review_id} answered {status}")
        review = data["review"]
        if review["state"] in ("done", "failed"):
            return review
        if time.monotonic() > deadline:
            sys.exit(
                f"the Review of {MANUAL} was {review['state']}, step {review['step']} of {review['steps']}, "
                f"after {REPORTED // 60} minutes"
            )
        print(
            f"the Review of {MANUAL}: {review['state']}, step {review['step']} of {review['steps']}"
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
            "«IA local» is off: 17-install ticks it on «Revisar», and the Model's checks need it on"
        )
    print(
        "«IA local» is off, as the release this machine upgraded from had none; the Model's checks rest"
    )
    sys.exit(0)
memory, enabled = (
    hardware()["memory_gib"],
    json.loads(occ("app:list --output=json"))["enabled"],
)
if "KEPT" in os.environ and memory < MINIMUM_SERVER_GIB:
    # An upgrade below the minimum server «IA» needs — 18-upgrade's memory condition — kept «IA local» as the
    # previous release ran it: the connector, with no «IA» app installed. The check asserts what the upgrade
    # kept and rests its Model's part, as it rests where the previous release had «IA local» off; nothing asks
    # for «IA»'s admin settings.
    if "integration_openai" not in enabled:
        sys.exit(
            "the connector the upgrade kept is not enabled, though «IA local» is on below «IA»'s minimum "
            "server"
        )
    print(
        f"«IA local» is on below «IA»'s minimum server ({memory} GiB): the upgrade kept its connector and "
        "installed no «IA»; the Model's checks rest"
    )
    sys.exit(0)
if "ia" not in enabled:
    sys.exit(
        "«IA» is not enabled: with «IA local» on, its step installs the app, the Suite manifest's own "
        "optional app"
    )

for group in (EDITORS, READERS):
    occ(f"group:add {group}")
password = person(OWNER, "Prueba IA", EDITORS)
reader = person(READER, "Prueba Lectora", READERS)
admin = person(ADMIN, "Prueba Gestora")
occ(f"group:adduser admin {ADMIN}")
hours = ia.off_hours(
    ADMIN, admin, [EDITORS], -1, 3
)  # a test window that covers this check, as the seam's does
print(f"Off hours {hours} cover the test run")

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
review = review_of(OWNER, password, review["id"], time.monotonic() + REPORTED)
if review["state"] != "done":
    sys.exit(f"the Review of {MANUAL} failed: {review['error']}")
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
