# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What every «IA» acceptance check shares (checks/84-ia and 95-reboot's AI steps): the app's OCS API at the
suite's name, spoken as the person's own client speaks it; the run engine's tick, as the scheduler runs its
TimedJob, and the app's tasks in TaskProcessing; Off hours set through the admin setting, in the server's
timezone; and the files and group shares a Review or a Bulletin needs. Checks import it after
`sys.path[:0] = [<aps/acceptance>, <aps/provisionador>]`."""

import json
import sys
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import teams
from browser import as_person, node_id, occ, suite_name

API = "/apps/ia/api/v1"  # the app's OCS API, under /ocs/v2.php
DAV = "/remote.php/dav/files"
KINDS = ("error", "missing", "unclear")  # a finding's kind, as the report gives it
PROBE = "health"  # the custom id of the Model's health probe, which no Run waits for
STEP = 3 * 60  # seconds the step under way may take to finish once Off hours end
PAUSE = 15  # seconds between two looks at it
TEXT = "core:text2text"  # the Model's task type, as TaskProcessing names it: what the connector asks Ollama
# The short documents a Bulletin's Edition reads, each one chunk: a Reading takes each and the Resumen comes from
# them, as the people workbook rows live in browser.py for the checks that load people.
NOTICES = {
    "protocolo-curaciones.txt": "Protocolo de curación avanzada de heridas\n\n"
    "Dirigido a: Enfermera y TENS.\n\n"
    "Objetivo: estandarizar la curación avanzada de las heridas crónicas de los usuarios inscritos, manteniendo "
    "el ambiente húmedo del lecho.\n\n"
    "Procedimiento: retirar el apósito anterior con guantes de procedimiento, valorar la herida con la escala de "
    "la unidad, irrigar con suero fisiológico, secar la piel alrededor sin secar el lecho, aplicar el apósito "
    "primario y cubrir con el secundario.\n\n"
    "Las heridas con tejido de granulación se curan cada 3 a 5 días y las infectadas cada 48 horas como máximo.\n",
    "protocolo-visitas.txt": "Protocolo de visita domiciliaria integral\n\n"
    "Dirigido a: Enfermera y TENS del programa de visita domiciliaria.\n\n"
    "Objetivo: evaluar en el domicilio el entorno, el cumplimiento del tratamiento y la red de apoyo del usuario "
    "derivado por el equipo de cabecera.\n\n"
    "Procedimiento: preparar la visita leyendo la ficha y el motivo de derivación, confirmar la visita por "
    "teléfono, evaluación del domicilio y de la red de apoyo, acciones de enfermería según el plan, registro en "
    "la ficha de visita y derivación de los hallazgos que requieren decisión clínica.\n",
    "protocolo-vacunatorio.txt": "Protocolo del vacunatorio\n\n"
    "Dirigido a: Enfermera y TENS del vacunatorio.\n\n"
    "Objetivo: administrar las vacunas del programa nacional de inmunizaciones en forma segura, con la técnica "
    "correcta y el registro del evento.\n\n"
    "Procedimiento: confirmar la identidad del usuario, revisar el esquema y las dosis anteriores, verificar la "
    "vacuna y su cadena de frío, preparar con técnica aséptica, administrar con la técnica de la vía, desechar "
    "la jeringa en la caja rígida sin reencapsular, informar los efectos esperados y registrar en el sistema y "
    "en la tarjeta del usuario.\n",
    "protocolo-muestras.txt": "Protocolo de retiro de muestras de laboratorio\n\n"
    "Dirigido a: TENS del sector.\n\n"
    "Objetivo: retirar las muestras del sector hacia el laboratorio cada mañana, en las condiciones que cada "
    "muestra exige.\n\n"
    "Procedimiento: reunir las muestras en caja rígida, verificar la identificación y la solicitud de cada una, "
    "trasladarlas al laboratorio antes de las 10:00 y registrar el retiro en el libro de la unidad.\n",
}
_suite = None  # the suite's name, read once


def ocs(user, password, method, path, body=None):
    """One OCS call of the person's own client at the suite's name, asked as JSON — a client that does not ask
    gets the OCS envelope as XML — and answered as its status and data; it fails the check when Nextcloud answers
    no OCS data at all."""
    global _suite
    _suite = _suite or f"https://{suite_name()}"
    status, text = as_person(
        user,
        password,
        method,
        f"{_suite}/ocs/v2.php{path}?format=json",
        None if body is None else json.dumps(body).encode(),
        None
        if body is None
        else {"Accept": "application/json", "Content-Type": "application/json"},
    )
    try:
        return status, json.loads(text)["ocs"]["data"]
    except (KeyError, ValueError):
        sys.exit(f"{method} {path} answered {status} with no OCS data")


def put(user, password, name, content):
    """The person stores `name` in their own Files, as their client does; the file's id, which a Review names."""
    status, _ = as_person(
        user, password, "PUT", f"{suite()}{DAV}/{user}/{name}", content
    )
    if status not in (201, 204):
        sys.exit(f"{user} could not store {name} in their own files: HTTP {status}")
    return node_id(user, password, f"{suite()}{DAV}/{user}/{name}")


def mkdir(user, password, name):
    """The person makes the folder `name` in their own Files; the folder's id, which a Bulletin's Source names."""
    status, _ = as_person(user, password, "MKCOL", f"{suite()}{DAV}/{user}/{name}")
    if status != 201:
        sys.exit(
            f"{user} could not make the folder {name} in their own files: HTTP {status}"
        )
    return node_id(user, password, f"{suite()}{DAV}/{user}/{name}")


def share(user, password, path, group):
    """The person shares `path` with `group`, read-only, as an Editor shares a Bulletin's Source with its Readers."""
    status, _ = ocs(
        user,
        password,
        "POST",
        "/apps/files_sharing/api/v1/shares",
        {"path": path, "shareType": 1, "shareWith": group, "permissions": 1},
    )
    if status not in (200, 201):
        sys.exit(f"sharing {path} with {group} answered {status}")


def off_hours(admin, password, groups, begin, end):
    """Off hours, set through the admin setting, from `begin` to `end` hours from now in the server's timezone,
    with `groups` as the Editor groups; the settings carry the timezone the window is read in."""
    status, settings = ocs(admin, password, "GET", f"{API}/admin/settings")
    if status != 200:
        sys.exit(f"reading «IA»'s admin settings answered {status}")
    now = datetime.now(ZoneInfo(settings["timezone"]))
    hours = {
        "start": (now + timedelta(hours=begin)).strftime("%H:%M"),
        "end": (now + timedelta(hours=end)).strftime("%H:%M"),
    }
    status, _ = ocs(
        admin,
        password,
        "PUT",
        f"{API}/admin/settings",
        {"editorGroups": groups, "offHours": hours},
    )
    if status != 200:
        sys.exit(f"setting Off hours to {hours} answered {status}")
    return hours


def no_digest(admin, password):
    """Deletes the weekly digest before a check times the Model: its first Edition is due in the Off hours that end on
    the first Monday after the install, and would take the Model's time from the check (#713). `admin` is an admin of
    the Jefaturas, who edit it. Off hours leave the test out, so no Run asks another step meanwhile."""
    off_hours(admin, password, [teams.JEFATURAS], 2, 3)
    _, data = ocs(admin, password, "GET", f"{API}/bulletins")
    for bulletin in data["bulletins"]:
        status, _ = ocs(admin, password, "DELETE", f"{API}/bulletins/{bulletin['id']}")
        if status != 200:
            sys.exit(f"deleting «{bulletin['name']}» answered {status}")
        print(f"deleted «{bulletin['name']}», which takes no Model time from the check")
    settled()


def settled():
    """Waits, once Off hours end, for the step under way: then no task of the app's is in flight."""
    deadline = time.monotonic() + STEP
    while flying := tasks():
        if time.monotonic() > deadline:
            sys.exit(
                f"«IA»'s step under way did not finish within {STEP // 60} minutes of Off hours ending, leaving "
                f"{len(flying)} task in flight"
            )
        time.sleep(PAUSE)


def tick(job="RunJob"):
    """One of «IA»'s jobs, as the scheduler runs its TimedJob. The run engine's opens the Editions due, asks the next
    Run in line and recovers one whose task is gone; IndexJob reads the documents that questions are answered from."""
    jobs = json.loads(
        occ(
            f"background-job:list --class='OCA\\Ia\\BackgroundJob\\{job}' --output=json"
        )
    )
    if len(jobs) != 1:
        sys.exit(f"«IA»'s {job} is registered {len(jobs)} times, not once")
    occ(f"background-job:execute --force-execute {jobs[0]['id']}")


def listed():
    """Every task the app has in TaskProcessing, as occ lists it, the finished ones among them."""
    return json.loads(occ("taskprocessing:task:list --appId=ia --output=json"))


def tasks():
    """The app's tasks in TaskProcessing now, not the Model's health probe: the Run steps in flight, asked or
    running — the occ list keeps every task the app ever asked, the finished ones too, so only a status a task
    still in flight carries counts (Task::statusToString)."""
    return [
        task
        for task in listed()
        if task["customId"] != PROBE
        and task["status"] in ("STATUS_UNKNOWN", "STATUS_SCHEDULED", "STATUS_RUNNING")
    ]


def running():
    """The app's Model tasks running now, the health probe among them: the requests the connector has in flight to
    Ollama, which reach it one at a time (gestion-aio#232) — two at once would queue one behind the other inside
    Ollama, its 900 s request timeout covering the wait."""
    return [
        task
        for task in listed()
        if task["type"] == TEXT and task["status"] == "STATUS_RUNNING"
    ]


def suite():
    """The suite's name, read once and kept."""
    global _suite
    _suite = _suite or f"https://{suite_name()}"
    return _suite
