#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The staff's files come back after a reboot: a staff member stores a file in their own files, which lands in AIO's data
folder (on the second disk when «Almacenamiento» moved it there), AIO's backup runs as its nightly job would and leaves
an archive in the backup destination, on the disk 94-disk moved the backups to, which the key of the Recovery sheet
17-install downloaded opens, the machine reboots, and once it answers again that folder and the backup destination are
mounted from the same disks as before, the suite answers at its name and the file comes back, the same bytes. The
archive holds that file and AIO's database dump but nothing of the home of «IA»'s Recordings account, where a Piece's
Recording and Transcript were placed before the backup (APS-Conecta/ia ADR 0005), while it holds the same Piece placed
in a home whose name only begins like it. The graphics card run.sh stands in for goes with the reboot: Nextcloud's
container had it, and the suite and AIO's page come back without it; the page «sudo aps-conecta abrir» opened before the
reboot stays closed after it. The mark 92-maintenance left of a release that failed on the server is still there. With
«IA» on (17-install ticks it), an Edition is
written when the machine reboots: the check opens a daily Bulletin's Edition in a test Off hours window, lets its first
Readings finish, then ends the window so the Run stops between two steps with no task in flight (a task running at the
reboot would wait out its stuck time), and the reboot interrupts it there; once the suite answers again the Model
answers a fresh Review and the interrupted Edition finishes and is published once, whole. The connector names a Model
that only a graphics card runs when the machine reboots: by itself the server puts E2B in its place and tells the
administrators once. An upgrade below the minimum
server «IA» needs kept «IA local» as the previous release ran it — the connector, with no «IA» installed — and «IA»'s
part of this check rests, nothing asking for «IA»'s admin settings. Only 96-lost-card, which reads AIO's page as the
reboot leaves it, runs after it: the reboot ends hardware.sh's sampler, whose peaks cover every stage before it."""

import json
import os
import posixpath
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
import ia
import recovery
from browser import (
    NEXTCLOUD,
    NIGHT,
    SHEET,
    aio_config,
    aio_file,
    as_person,
    data_folder,
    failed_mark,
    hardware,
    machine,
    occ,
    person,
    provisionador_state,
    suite_name,
)
from steps.local_ai import APP, E2B, MINIMUM_SERVER_GIB, MODELS, REFITTED
from suite import OLLAMA_API, threaded

from command import answers_at, open_page

USER, FILE = "prueba.reinicio", "reinicio.txt"
BODY = b"Guardado antes de reiniciar el servidor.\n"
BACK = 15 * 60  # seconds the machine, then the suite, may take to answer again
BOOT_ID = "/proc/sys/kernel/random/boot_id"  # new at every boot
RECORDINGS = "ia-grabaciones"  # «IA»'s Recordings account, whose home the backup skips
PIECE = (
    "files/1/1.wav",
    "files/1/1.txt",
)  # a Piece's Recording and Transcript in a home, Meeting 1's first Piece
NEIGHBOUR = f"{RECORDINGS}2"  # a home whose name only begins like the Recordings account's, which the backup keeps
ARCHIVED = "nextcloud_aio_volumes/nextcloud_aio_nextcloud_data"  # AIO's data folder as AIO's archive names it
DUMP = "nextcloud_aio_volumes/nextcloud_aio_database_dump/database-dump.sql"  # the database dump AIO's backup requires
EDITOR, MANAGER = (
    "prueba.edicion",
    "prueba.gestion",
)  # the Bulletin's Editor; an admin, for the Off hours setting
EDITION_EDITORS, EDITION_READERS = (
    "edicion-editores",
    "edicion-lectores",
)  # its Editor and Reader groups
EDITION_FOLDER = (
    "Protocolos"  # its Source: the Editor's folder, shared with both groups
)
ASKED = (
    "revisado-reinicio.txt"  # the Model answers a fresh Review of it after the reboot
)
# Its text carries a contradiction on purpose, so the Model gives findings whose shape and quotes the check reads.
ASKED_TEXT = (
    "Protocolo de retiro de muestras de laboratorio\n\n"
    "Dirigido a: TENS del sector.\n\n"
    "Objetivo: retirar las muestras del sector hacia el laboratorio cada mañana.\n\n"
    "Procedimiento: reunir las muestras en caja rígida, verificar la identificación de cada una, "
    "trasladarlas al laboratorio antes de las 10:00 y registrar el retiro en el libro de la unidad.\n\n"
    "El traslado se realiza después de las 12:00, una vez reunidas todas las muestras del día, para no hacer "
    "dos viajes.\n"
)
OPENED = 4 * 60  # seconds the Edition's first steps may take before the reboot
PAUSED = 3 * 60  # seconds the step under way may take to finish once Off hours end
FINISHED = (
    7 * 60
)  # seconds the Model's answers after the reboot may take: a Review and the Edition's rest
PAUSE = 15  # seconds between polls, each with the run engine's tick, as the scheduler would run it


def stored():
    """Whether the suite hands the staff member back the file they stored; False while it does not answer at all."""
    try:
        return as_person(USER, password, "GET", url) == (200, BODY)
    except OSError:
        return False


def rebooted():
    """Whether the machine runs a new boot, not the one before the reboot, and its Docker answers."""
    answer = subprocess.run(
        [os.environ["MACHINE"], f"cat {BOOT_ID} && sudo docker info > /dev/null"],
        capture_output=True,
        text=True,
        check=False,
    )
    return answer.returncode == 0 and answer.stdout.strip() != boot


def until(answers, what):
    deadline = time.monotonic() + BACK
    while not answers():
        if time.monotonic() > deadline:
            sys.exit(
                f"{what} did not come back within {BACK // 60} minutes of the reboot"
            )
        time.sleep(10)


def model_in_use():
    """The Model the connector names."""
    return occ(f"config:app:get {APP} default_completion_model_id").strip()


def card():
    """Whether Nextcloud's container asks Docker for the server's graphics card."""
    return "/dev/dri" in machine(
        "sudo docker inspect --format '{{json .HostConfig.Devices}}' nextcloud-aio-nextcloud"
    )


suite = f"https://{suite_name()}"
url = f"{suite}/remote.php/dav/files/{USER}/{FILE}"
password = person(USER, "Prueba Reinicio")
status, _ = as_person(USER, password, "PUT", url, BODY)
if status not in (201, 204):
    sys.exit(f"{USER} could not store {FILE} in their own files: HTTP {status}")
folder, held = data_folder()
placed = [f"{home}/{path}" for home in (RECORDINGS, NEIGHBOUR) for path in PIECE]
for path in placed:  # as Nextcloud writes a home's files, in its data folder
    machine(
        f"{NEXTCLOUD} sh -c 'mkdir -p /mnt/ncdata/{posixpath.dirname(path)} && cat > /mnt/ncdata/{path}'",
        "Una pieza de una reunión.\n",
    )
print(
    f"placed a Piece's Recording and Transcript in the homes {RECORDINGS} and {NEIGHBOUR}"
)

config = aio_config()
destination = config["borg_backup_host_location"]
print(
    f"running AIO's backup to {destination}, as its nightly job does, then starting the suite again"
)
machine(NIGHT)
# AIO's archive list, written after each borg run: "<date>_<time>-nextcloud-aio,<when>" per suite archive
archives = [
    line
    for line in aio_file("backup_archives.list").splitlines()
    if "-nextcloud-aio," in line
]
machine(f"sudo test -f {destination}/borg/config")
if not archives:
    sys.exit(f"AIO's backup to {destination} left no archive")
archive = archives[-1].split(",")[0]
print(
    f"AIO's backup left the archive {archive} in the Borg repository at {destination}/borg"
)
# The archive's paths under AIO's data folder and its database dump, listed by Borg from the image AIO's backup ran,
# with AIO's backup encryption password on stdin only
image = machine(
    "sudo docker inspect --format '{{.Config.Image}}' nextcloud-aio-borgbackup"
).strip()
sheet = recovery.fields(machine(f"sudo cat {SHEET}"))  # holds the key: never printed
listed = machine(
    f"sudo sh -c 'IFS= read -r BORG_PASSPHRASE && export BORG_PASSPHRASE && exec docker run --rm "
    f"--env BORG_PASSPHRASE --volume {destination}:/mnt/borgbackup --entrypoint borg {image} "
    f"list --short /mnt/borgbackup/borg::{archive} {ARCHIVED} {DUMP}'",
    sheet["Clave de las copias"] + "\n",
)
held_back = {line.removeprefix(f"{ARCHIVED}/") for line in listed.splitlines()}
recorded = sorted(path for path in held_back if path.startswith(f"{RECORDINGS}/"))
kept = [
    f"{USER}/files/{FILE}",
    *(path for path in placed if path.startswith(f"{NEIGHBOUR}/")),
    DUMP,
]
if recorded or not set(kept) <= held_back:
    sys.exit(
        f"the archive {archive} ({image}) holds {len(recorded)} paths in {RECORDINGS}'s home, {recorded}, and "
        f"lacks {sorted(set(kept) - held_back)}: it must hold none of the first and all of {kept}"
    )
print(
    f"the archive {archive} ({image}) holds nothing in {RECORDINGS}'s home and holds {kept}"
)

# «IA», with «IA» on: an Edition is being written when the machine reboots. A test Off hours window opens its
# Run, its first Readings finish, and ending the window stops it between two steps with no task in flight: a task
# running at the reboot would stay running in TaskProcessing until its stuck time passed, and the Run would sit on
# it; one already stored leaves nothing in flight, so the reboot interrupts the Run where resuming is at once.
# An upgrade below the minimum server «IA» needs — 18-upgrade's memory condition — kept the engine as the previous
# release ran it: the connector, with no «IA» app installed to demand its admin settings of. «IA»'s part of this
# check rests there, as it rests where the previous release had the AI off; what the upgrade kept is asserted
# instead.
bulletin, editor, manager = None, None, None
if (
    (ai_on := provisionador_state().get("ai"))
    and "KEPT" in os.environ
    and (hardware()["memory_gib"] < MINIMUM_SERVER_GIB)
):
    if "integration_openai" not in json.loads(occ("app:list --output=json"))["enabled"]:
        sys.exit(
            "the connector the upgrade kept is not enabled, though «IA» is on below its minimum server"
        )
    print(
        "«IA» is on below its minimum server: the upgrade kept its connector and installed no «IA»; the "
        "Edition the reboot interrupts rests"
    )
elif ai_on:
    for group in (EDITION_EDITORS, EDITION_READERS):
        occ(f"group:add {group}")
    editor = person(EDITOR, "Prueba Edición", EDITION_EDITORS)
    manager = person(MANAGER, "Prueba Gestora")
    occ(f"group:adduser admin {MANAGER}")
    print(
        f"Off hours {ia.off_hours(MANAGER, manager, [EDITION_EDITORS], -1, 3)} cover the test run"
    )
    source = ia.mkdir(EDITOR, editor, EDITION_FOLDER)
    for name, notice in ia.NOTICES.items():
        ia.put(EDITOR, editor, f"{EDITION_FOLDER}/{name}", notice.encode())
    for group in (EDITION_EDITORS, EDITION_READERS):
        ia.share(EDITOR, editor, f"/{EDITION_FOLDER}", group)
    status, created = ia.ocs(
        EDITOR,
        editor,
        "POST",
        f"{ia.API}/bulletins",
        {
            "name": "Boletín de protocolos del sector",
            "editorGroup": EDITION_EDITORS,
            "sources": [{"type": "folder", "id": str(source)}],
            "readers": [EDITION_READERS],
            "schedule": {"kind": "daily"},
        },
    )
    if status != 201:
        sys.exit(f"creating the Bulletin answered {status} with {created}")
    bulletin = created["bulletin"]["id"]
    deadline = time.monotonic() + OPENED
    while True:
        ia.tick()
        status, data = ia.ocs(EDITOR, editor, "GET", f"{ia.API}/bulletins/{bulletin}")
        writing = data["bulletin"]["writing"]
        if writing and writing["step"] >= 2:
            break
        if time.monotonic() > deadline:
            where = (
                f"step {writing['step']} of {writing['steps']}"
                if writing
                else "no Edition open"
            )
            sys.exit(
                f"the Edition's Run did not get past its first step within {OPENED // 60} minutes: {where}"
            )
        print(
            f"the Edition's Run, before the reboot: step {writing['step']} of {writing['steps']}"
            if writing
            else "the Edition's Run, before the reboot: waiting for its turn"
        )
        time.sleep(PAUSE)
    print(
        f"Off hours {ia.off_hours(MANAGER, manager, [EDITION_EDITORS], 2, 3)} leave the test out; "
        "the Run stops after the step under way"
    )
    deadline = time.monotonic() + PAUSED
    while ia.tasks():
        if time.monotonic() > deadline:
            sys.exit(
                f"the Edition's step under way did not finish within {PAUSED // 60} minutes of the window "
                f"ending, leaving {len(ia.tasks())} task in flight"
            )
        time.sleep(PAUSE)
    print(
        "the Edition's Run stopped between two steps, its Readings and Resumen unfinished: the reboot interrupts it"
    )

if not card():
    sys.exit("AIO did not give Nextcloud's container the graphics card of run.sh")
if bulletin is not None:
    lost = next(threaded(model["model"]) for model in MODELS if model["gpu_only"])
    # Ollama holds it, as it still does on such a server: Nextcloud's worker may ask it minutes after the change. Its
    # weights are E2B's, for this machine downloads no other.
    stand_in = {"model": lost, "from": E2B["model"], "stream": False}
    machine(
        f"{NEXTCLOUD} curl -fsS --data-binary @- {OLLAMA_API}create",
        json.dumps(stand_in),
    )
    named = {"apps": {APP: {"default_completion_model_id": lost}}}
    occ("config:import", json.dumps(named))
    if model_in_use() != lost:
        sys.exit(f"the connector names {model_in_use()}, not {lost}")
mounted = f"sudo findmnt --noheadings --output UUID,TARGET --target {destination}"
backup_disk = machine(mounted)
opened = open_page()["localhost"].port
if not answers_at(opened):
    sys.exit("«sudo aps-conecta abrir» left nothing that answers before the reboot")
if not (mark := failed_mark()):
    sys.exit("92-maintenance left no mark of a release that failed on the server")
boot = machine(f"cat {BOOT_ID}").strip()
machine(f"sudo test -f {folder}/{USER}/files/{FILE}")
print(
    f"{FILE} lies in AIO's data folder {folder}, on {held[0]} mounted at {held[1]}; rebooting"
)

subprocess.run(
    [os.environ["MACHINE"], "sudo systemctl reboot"], capture_output=True, check=False
)
until(rebooted, "The machine, rebooted, with Docker,")
now = data_folder()
if now != (folder, held):
    sys.exit(
        f"after the reboot AIO's data folder is {now[0]} on {now[1]}, not {folder} on {held}"
    )
if (backups := machine(mounted)) != backup_disk:
    sys.exit(f"after the reboot the backups' disk is {backups}, not {backup_disk}")
until(stored, f"{FILE}, from the suite at {suite},")
if card():
    sys.exit("Nextcloud's container still asks for a graphics card the server lost")
machine(
    "curl --silent --insecure --max-time 30 --output /dev/null https://127.0.0.1:8080/"
)
if (now := failed_mark()) != mark:
    sys.exit(f"after the reboot the failed release's mark is {now!r}, not {mark!r}")
print("without its graphics card the server starts the suite and AIO's page")
if answers_at(opened):
    sys.exit("the page «sudo aps-conecta abrir» opened still answers after the reboot")
print(
    f"after the reboot {held[0]} is mounted at {held[1]} again, the backups' disk at {backup_disk.split()[1]}, the "
    f"suite answers at {suite} and {FILE} is there"
)

if bulletin is not None:
    until(
        lambda: model_in_use() == threaded(E2B["model"]),
        f"«IA» on {E2B['model']}, in place of {lost},",
    )
    status, notices = ia.ocs(
        MANAGER, manager, "GET", "/apps/notifications/api/v2/notifications"
    )
    told = [notice for notice in notices if REFITTED in notice["subject"]]
    if status != 200 or len(told) != 1:
        sys.exit(
            f"{MANAGER} was told {len(told)} times of the Model's change: HTTP {status}"
        )
    print(
        f"«IA» went from {lost} to {E2B['model']} by itself, and the administrators know"
    )

# With «IA» on: the Model answers a fresh Review — a contradiction the check planted, so the findings come —
# and the Edition the reboot interrupted finishes from its last finished step and is published once, whole, its
# documents read and its Resumen there: nothing half done, nothing twice. The window covers the test run again.
if bulletin is not None:
    print(
        f"Off hours {ia.off_hours(MANAGER, manager, [EDITION_EDITORS], -1, 3)} cover the test run again"
    )
    status, created = ia.ocs(
        EDITOR,
        editor,
        "POST",
        f"{ia.API}/reviews",
        {"fileId": ia.put(EDITOR, editor, ASKED, ASKED_TEXT.encode())},
    )
    if status != 201:
        sys.exit(f"asking for the Review of {ASKED} answered {status} with {created}")
    asked = created["review"]["id"]
    deadline = time.monotonic() + FINISHED
    while True:
        ia.tick()
        status, data = ia.ocs(EDITOR, editor, "GET", f"{ia.API}/reviews/{asked}")
        if status != 200:
            sys.exit(f"reading the Review {asked} after the reboot answered {status}")
        review = data["review"]
        status, data = ia.ocs(
            EDITOR, editor, "GET", f"{ia.API}/bulletins/{bulletin}/editions"
        )
        if status != 200:
            sys.exit(
                f"reading the Editions of the Bulletin {bulletin} after the reboot answered {status}"
            )
        editions = data["editions"]
        if review["state"] in ("done", "failed") and editions:
            break
        if time.monotonic() > deadline:
            sys.exit(
                f"after the reboot the Review of {ASKED} was {review['state']}, step {review['step']} of "
                f"{review['steps']}, and the interrupted Edition had {len(editions)} published"
            )
        print(
            f"after the reboot: the Review {review['state']}, step {review['step']} of {review['steps']}; "
            f"the Edition with {len(editions)} published"
        )
        time.sleep(PAUSE)
    if review["state"] != "done":
        sys.exit(f"the Review of {ASKED} failed after the reboot: {review['error']}")
    findings = review["findings"] or []
    for finding in findings:
        if finding["kind"] not in ia.KINDS or not all(
            finding[field].strip() for field in ("where", "text", "fix")
        ):
            sys.exit(
                f"a finding of the Review after the reboot is not well shaped: {finding}"
            )
        if finding["quote"] is not None and finding["quote"] not in ASKED_TEXT:
            sys.exit(
                f"a finding quotes what {ASKED} does not say: {finding['quote']!r}"
            )
    if not findings:
        sys.exit(
            f"the Review of {ASKED} gave no findings after the reboot, and its text carries a contradiction"
        )
    print(
        f"the Model answers after the reboot: the Review of {ASKED} gave {len(findings)} findings, each well shaped"
    )
    if len(editions) != 1:
        sys.exit(
            f"the Edition the reboot interrupted was published {len(editions)} times, not once"
        )
    status, data = ia.ocs(
        EDITOR, editor, "GET", f"{ia.API}/editions/{editions[0]['id']}"
    )
    if status != 200:
        sys.exit(f"reading the interrupted Edition after the reboot answered {status}")
    edition = data["edition"]
    changed = sorted(document["name"] for document in edition["changed"])
    if (
        changed != sorted(ia.NOTICES)
        or not edition["resumen"].strip()
        or edition["unreadable"]
    ):
        sys.exit(
            f"the interrupted Edition did not finish whole: {changed}, {len(edition['unreadable'])} unreadable, "
            f"resumen {edition['resumen']!r}"
        )
    print(
        f"the Edition the reboot interrupted finished and was published once: {changed} read, its Resumen there"
    )
