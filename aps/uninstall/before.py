# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Antes de empezar», the uninstall's first step: what this server is and how it is, as the page's rows. Each fact is
read from the server's own files or asked with a short time limit, and says «No se sabe» when nobody answers it, so the
page opens with the suite, its database, Docker or the internet down. Nothing here changes the server."""

import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import suite

INSTALLED = Path("/opt/aps-conecta/gestion/services.json")  # the installed release's
WIZARD = Path("/var/lib/aps-conecta/provisionador/state.json")
VOLUME = "nextcloud_aio_mastercontainer"  # AIO's settings and its list of backups
DOCKER_VOLUMES = Path("/var/lib/docker/volumes")  # where it is while Docker is silent
SECONDS = 5  # each question's time limit
UNKNOWN = "No se sabe"
MONTHS = [
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
]
HELPERS = {  # AIO runs them for a while: stopped is how they are
    suite.BORGBACKUP: "Hay una copia de seguridad o una restauración en curso.",
    "nextcloud-aio-watchtower": "Hay una actualización en curso.",
    "nextcloud-aio-domaincheck": "",
    "aps-conecta-command": "El comando «sudo aps-conecta» se está ejecutando en este servidor.",
    "aps-conecta-returning": "Este servidor está volviendo a la versión anterior.",
}
NIGHT = "Están en curso la copia de seguridad y la actualización nocturnas."
# In the mastercontainer: the night's script runs, or its cron, which starts it again after a cut, has not started yet.
NIGHT_RUNS = "pgrep -f '/[d]aily-backup.sh' || ! pgrep -f '/[c]ron.sh'"
LATER = "Vuelve a intentarlo cuando termine."


def said(*command):
    """What a command on this server printed; suite.Unreachable when it fails or takes too long."""
    return suite.host(*command, failed=UNKNOWN, timeout=SECONDS)


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def known(fact, *given):
    """The fact, or None when this server cannot tell; the journal says why."""
    try:
        return fact(*given)
    except Exception as error:  # noqa: BLE001 whatever fails, the page opens
        print(f"{fact.__name__}: {error!r}", file=sys.stderr)
        return None


def works(name):
    """Whether the suite answers on this server under its own name, as the repair command asks it."""
    if not name:
        return False
    try:
        own = said("ip", "-4", "-o", "address", "show", "scope", "global")
        first = re.search(r" inet ([\d.]+)", own)
        place = f"{name}:443:{first[1] if first else '127.0.0.1'}"
        address = ("--resolve", place, f"https://{name}/status.php")
        answer = said("curl", "-ksS", "--max-time", str(SECONDS), *address)
    except suite.Unreachable:
        return False
    return '"maintenance":false' in answer


def why_down():
    """What keeps the suite from answering, as far as its containers show."""
    if (aio_data().parent / "release-before/going-back").exists():  # go-back.sh
        return "La vuelta a la versión anterior quedó a medias"
    shown = "{{.Names}} {{.State}} {{.Status}}"
    named = ("--filter", "name=^nextcloud-aio-", "--format", shown)
    try:
        listed = said("docker", "ps", "--all", *named).splitlines()
    except suite.Unreachable:
        return "Docker no responde"
    states = {line.split(" ", 1)[0]: line.split(" ", 1)[1] for line in listed}
    down = [
        name.removeprefix("nextcloud-aio-")
        for name, state in states.items()
        if name not in HELPERS
        and (not state.startswith("running ") or "(unhealthy)" in state)
    ]
    if states and suite.MASTERCONTAINER not in states:
        return "Falta el contenedor maestro"
    if "database" in down:
        return "La base de datos no está en marcha"
    if down:
        return f"No están en marcha: {', '.join(sorted(down))}"
    return "No se encontró la causa" if states else "Faltan sus contenedores"


def aio_data():
    """AIO's own files on this server, which need neither its containers nor Docker."""
    inspect = ("docker", "volume", "inspect", "-f", "{{.Mountpoint}}", VOLUME)
    place = (known(said, *inspect) or f"{DOCKER_VOLUMES}/{VOLUME}/_data").strip()
    return Path(place, "data")


def turn(who, then):
    """The mastercontainer's script that takes the suite's turn (Containers/mastercontainer/suite-back.sh) as `who`, does
    `then` and, as it ends, gives it back; or prints who has it. The mark of a return to the release before that was cut
    does not keep it: one that runs has its own container (HELPERS)."""
    return f"""source /suite-back.sh
COMMAND_GOES_BACK=yes
take_suite now '{who}' || exit 0
{then}"""


def ask_turn():
    """«free», or who has the suite; empty from a release without /suite-back.sh, such as v1.4.0."""
    ask = ("bash", "-c", turn("la página de desinstalación", "echo free"))
    return suite.Suite.execute(suite.MASTERCONTAINER, ask, timeout=SECONDS).strip()


def night():
    """Whether the night runs. Its mark is there before it takes the suite's turn, and stays when the night breaks."""
    asked = ("docker", "exec", suite.MASTERCONTAINER, "sh", "-c", NIGHT_RUNS)
    mark = aio_data() / "daily_backup_running"
    return mark.exists() and known(said, *asked) is not None


def task(wizard):
    """The task that has the suite now, in a sentence; empty without one, None when nothing tells."""
    held = wizard or {}
    steps = held.get("install", {}).get("steps", {}).values()
    restores = held.get("restore", {}).get("status") == "running"
    if (restores or any(step["status"] == "running" for step in steps)) and known(
        said, "systemctl", "is-active", "aps-provisionador.service"
    ):
        if restores:
            return "La restauración de una copia está en curso."
        return "La instalación está en curso."
    running = said("docker", "ps", "--format", "{{.Names}}").split()
    nothing = ""
    if suite.MASTERCONTAINER in running:  # without it nobody can have the suite
        turn = known(ask_turn) or ""
        if turn and turn != "free":
            return turn
        if night():
            return NIGHT
        nothing = "" if turn else None
    return next((HELPERS[name] for name in running if HELPERS.get(name)), nothing)


def moment(at, now):
    """«Hoy a las 02:24», «Ayer…» or the date, with its year when it is another one."""
    days = {now.date(): "Hoy", now.date() - timedelta(days=1): "Ayer"}
    year = f" de {at.year}" if at.year != now.year else ""
    day = days.get(at.date(), f"{at.day} de {MONTHS[at.month - 1]}{year}")
    return f"{day} a las {at:%H:%M}"


def last_backup():
    """When the last good backup was made, in words, empty without one, and whether the last try failed, None when
    nothing tells."""
    data = aio_data()
    settings = read(data / "configuration.json")
    listed = data / "backup_archives.list"
    lines = listed.read_text(encoding="utf-8").split() if listed.exists() else []
    if not lines:
        return "", None
    day, hour = lines[-2].split(",")[1], lines[-1]  # «<archive>,<day> <hour>», in UTC
    at = datetime.strptime(f"{day} {hour}", "%Y-%m-%d %H:%M:%S").replace(
        tzinfo=timezone.utc
    )
    here = zone(settings)
    failed = None
    if settings.get("backup-mode") == "backup":
        code = ("docker", "inspect", "-f", "{{.State.ExitCode}}", suite.BORGBACKUP)
        failed = {"0": False, "": None}.get((known(said, *code) or "").strip(), True)
    return moment(at.astimezone(here), datetime.now(here)), failed


def name_service():
    """Whether APS Conecta's name service answers this server, to a request that it refuses with an error of its own."""
    url = read(INSTALLED)["url"]
    try:
        return "error" in json.loads(
            said("curl", "-sS", "--max-time", str(SECONDS), url)
        )
    except (suite.Unreachable, ValueError):
        return False


def row(label, value, look="", *notes):
    """`look` colours it: green, warn, failed or none (www/app.css, www/uninstall.css)."""
    notes = " ".join(note for note in notes if note)
    return {"label": label, "value": value, "look": look, "note": notes}


def named(wizard):
    """The centre's name and its address, None while the wizard has none."""
    held = wizard or {}
    claim = known(read, suite.CREDENTIAL) or held.get("address") or {}
    return (held.get("centre") or {}).get("name"), claim.get("name")


def zone(settings):
    """The centre's own time zone, as AIO holds it."""
    return known(ZoneInfo, settings.get("timezone") or "America/Santiago")


def facts():
    """The page's rows and whether the suite is broken: it does not answer, and no task explains it, or it has no
    mastercontainer, which makes the backups."""
    wizard = known(read, WIZARD)
    centre, name = named(wizard)
    with ThreadPoolExecutor() as pool:
        asked = [
            pool.submit(known, *question)
            for question in (
                (works, name),
                (task, wizard),
                (last_backup,),
                (name_service,),
            )
        ]
    up, busy, backup, service = (answer.result() for answer in asked)
    there = known(said, "docker", "ps", "--all", "--format", "{{.Names}}")
    whole = there is None or suite.MASTERCONTAINER in there.split()
    broken = not busy and not (up and whole)
    if up and not broken:
        suite_row = ("Funciona", "green")
    elif busy:
        suite_row = ("No responde", "warn", "La tarea en curso puede tenerla detenida.")
    else:
        why = known(why_down) or "No se encontró la causa"
        suite_row = (
            "No está completa" if up else "No responde",
            "failed",
            f"{why}, así que no se puede hacer una última copia.",
        )
    if backup is None:
        backup_row = (UNKNOWN,)
    elif not backup[0]:
        backup_row = ("Todavía no hay ninguna", "warn")
    else:
        when, failed = backup
        backup_row = (
            when + (", sin errores" if failed is False else ""),
            "warn" if failed or broken else "green",
            "La copia siguiente terminó con un error." if failed else "",
            "Lo que el personal guardó después solo está en los archivos."
            if broken
            else "",
        )
    tasks = {None: (UNKNOWN,), "": ("Ninguna", "green")}
    services = {
        None: (UNKNOWN,),
        True: ("Responde", "green"),
        False: ("No responde", "warn"),
    }
    unread = UNKNOWN if wizard is None else ""
    return {
        "broken": broken,
        "rows": [
            row("Centro", centre or unread or "Todavía no se elige"),
            row("Dirección", name or unread or "Todavía no tiene"),
            row("La suite", *suite_row),
            row("Última copia de seguridad", *backup_row),
            row("Tareas en curso", *tasks.get(busy, ("Hay una", "warn", busy, LATER))),
            row("Servicio de nombres", *services[service]),
        ],
    }
