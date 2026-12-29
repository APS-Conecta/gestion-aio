#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Equipos», «Almacenamiento», «Revisar» and «Instalar», from a fresh link as an operator who comes back to the wizard:
«Dirección» goes on to «Equipos», where the operator types the sectors, the programs and the unidades — the list
starts with the standard five, and the operator removes one the centre lacks (Dental) and adds one it has
(Vacunatorio) — and sees the team each becomes, with the fixed private Dirección and Subdirección among them,
downloads the people workbook, which waits for them, uploads the people as Excel saves a CSV, then in the downloaded workbook, its grey rows kept,
and each time sees the people the install will create with their cargos, comes back to «Equipos» on the page loaded
again and finds the teams and the people as saved, on a page in the brand fonts with no console
error and no content-security-policy violation, then to «Almacenamiento», which lists the system disk and the machine's
second disk, ext4 and not mounted: the staff's files go to the second disk, which has the most free space, and the
backup, which may go to either disk, waits for the operator's choice, «Continuar» with it: the runner, another computer
over SSH, refuses AIO's key, which the page shows, until it is authorized there and then answers with Borg, and the
operator goes back to the backup folder, then to «Revisar», which summarises the centre's address, the teams — the
unidades among them —, the
people, the cargo accounts, the components, where the staff's files go and that the backup goes to the backup folder,
and offers every optional app off, each of which the operator ticks (55-apps opens each one), and «IA» off, which
the operator ticks too (84-ia checks the Model's work); «Instalar» shows each step and,
once AIO runs our components, each container's progress live, and below them «Registro de la instalación», which logs
the suite's start as it runs. On the machine `acceptance` the Entrance cannot start at first: «Inicio de la suite» stops
and names it, the machine's web server goes on answering, and «Reintentar» goes on to «Listo» once the Entrance can
start, with all that was typed. Meanwhile the operator goes back to «Equipos», whose lists stay as saved and locked,
ticks a person who left and presses «Retirar», then confirms: the install applies the people as they were at «Instalar», so that person can still store a
file in their own files, and stops with the people step red until «Reintentar» applies «Retirar» (48-retire checks the
person). Then «Listo» shows the suite's address and is not finished, the wizard still open, until the operator downloads
the Recovery sheet, which names the address, the backup folder, AIO's backup key and the calls' port and nothing else secret; 95-reboot
opens its backup with it. Then the wizard hands over the passwords file, the same as the
root-only copy on the machine, with the administrator's first password, AIO's passphrase and the backup's encryption
password AIO made (its own copy of it unchanged), and closes; the page then still tells, behind a resolver that drops
the name's answer, the router change, and otherwise that this computer opens the suite (no check goes back to
«Dirección» after «Instalar»). The second disk is mounted for good by its UUID, its empty mount point immutable
underneath, and AIO keeps the staff's files on it, as «Listo» says, with where the backup goes. AIO reports our
components on, every other optional one off (Talk recording follows the hardware: 70-talk checks it) and nightly backups
to the backup folder. AIO's passphrase reaches the browser only in the passwords file, and on the machine only root
reads the file AIO keeps it in; no answer carries a private key, and the backup's encryption password is in no URL the
browser requested nor in the Provisionador's journal."""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
import neighbour
import recovery
import refusals
import spreadsheet
import teams
from apps import OPTIONAL
from browser import (
    SHEET,
    STORED,
    XLSX,
    aio_config,
    aio_file,
    as_person_when_up,
    chromium,
    faults,
    files_folder,
    first_password,
    fonts,
    hardware,
    machine,
    people_workbook,
    provisionador_file,
    provisionador_state,
    stored_ports,
    suite_name,
    upload_people,
    verified,
)
from playwright.sync_api import expect
from steps.backups import BACKUP_FOLDER, BACKUP_TIME
from steps.components import chosen
from steps.passwords import FILE
from steps.people import CHANGED
from steps.people import NAME as ACCOUNTS
from steps.start import NAME as START
from steps.start import WAIT
from steps.storage import FOLDER as FILES_FOLDER
from suite import MOUNTS
from wizard import (
    CSV,
    DECLARED,
    FIXED,
    LISTO_WITHIN,
    SECTORS,
    declare_teams,
    fresh_link,
    other_computer,
    recovery_sheet,
)

RETIRED = "luis.vera"  # retired with «Retirar» while the install runs
STANDARD = ["SOME", "Farmacia", "Dental", "OIRS", "Estadística-REM"]
FIELDS = {"sector": "sectors", "program": "programs", "unidad": "unidades"}
CHOSEN = list(
    chosen(hardware()).values()
)  # «Revisar» lists them, and the progress names their containers so
# As «Revisar» leaves them: every component on, every other optional container off, the community containers of
# «IA»'s engine and reader beside Caddy's (AIO joins them with spaces), and nightly backups to the backup folder.
SWITCHES = {
    "isTalkEnabled": True,
    "officeSuite": "eurooffice",
    "isImaginaryEnabled": True,
    "isClamavEnabled": True,
    "isFulltextsearchEnabled": True,
    "isHarpEnabled": False,
    "isDockerSocketProxyEnabled": False,
    "isWhiteboardEnabled": False,
    "aio_community_containers": "caddy ollama reader",
    "borg_backup_host_location": BACKUP_FOLDER,
    "borg_remote_repo": "",
}


# Without this module of the kernel the Entrance ends as it starts: it cannot turn packets back in through a network card.
HINDRANCE = "/etc/modprobe.d/acceptance-entrance.conf"
HINDERED = os.environ.get("SHARE") == "acceptance"


def whole(page, path):
    """A screenshot of the whole step: the window grown, for the shot alone, to the height of the wizard's content,
    which scrolls inside its own pane, so the page never scrolls."""
    window = page.viewport_size
    grown = page.evaluate(
        "() => { const c = document.querySelector('.app-content');"
        " return innerHeight + c.scrollHeight - c.clientHeight; }"
    )
    page.set_viewport_size({**window, "height": max(window["height"], grown)})
    page.screenshot(path=path)
    page.set_viewport_size(window)


def lists(page, declared):
    """Each field of «Equipos» holds the declared teams of its kind, one per line."""
    for kind, field in FIELDS.items():
        names = [team["name"] for team in declared if team["kind"] == kind]
        expect(page.locator(f"#{field}")).to_have_value("\n".join(names))


def planilla_waits(page):
    """«Descargar la planilla» waits until «Equipos» is saved: «Guardar los equipos» with nothing typed enables it, and
    while a newer change is not saved the answer to an older save neither enables it nor says the teams are saved. One
    sector typed and nothing else keeps the standard unidades."""
    download, status = page.locator("#people-template"), page.locator("#teams-status")
    expect(download).to_be_disabled()
    page.click("#teams-save")
    expect(download).to_be_enabled()
    expect(status).to_have_text("Los equipos quedaron guardados.")
    held = []
    page.route("**/api/teams", lambda route: held.append(route))
    for typed in (SECTORS[0], "\n".join(SECTORS)):
        with page.expect_request("**/api/teams"):
            page.fill("#sectors", typed)
    held[0].continue_()
    expect(page.locator("#teams li strong")).to_have_text(
        [DECLARED[0]["name"], *STANDARD, *FIXED]
    )  # the page took the older answer
    expect(download).to_be_disabled()
    expect(status).not_to_contain_text("guardados")
    held[1].continue_()
    expect(download).to_be_enabled()
    expect(status).to_contain_text("guardados")
    page.unroute("**/api/teams")


def red(page):
    """Each failed or waiting step on «Revisar», with its reason."""
    return page.eval_on_selector_all(
        "#steps li[data-state=failed], #steps li[data-state=waiting]",
        "items => items.map(i => [i.querySelector('strong').textContent, "
        "i.querySelector('p')?.textContent])",
    )


def note_progress(page, seen):
    """Adds to `seen` the states of each container, in the order the page shows them."""
    for container, state in page.eval_on_selector_all(
        "#progress li",
        "items => items.map(i => [i.querySelector('strong').textContent, i.dataset.state])",
    ):
        if seen.setdefault(container, [state])[-1] != state:
            seen[container].append(state)
    if {"running", "stopped"} <= {s[-1] for s in seen.values()} and not (
        evidence / "progress.png"
    ).exists():
        expect(page.locator("#log")).to_contain_text(f"Paso «{START}»: en curso.")
        page.locator("#log").scroll_into_view_if_needed()
        page.screenshot(path=evidence / "progress.png")


def hindered(page, seen):
    """The first «Instalar», in which the Entrance cannot start: the step stops and names it, the web server answers, and
    «Reintentar» is pressed once it can."""
    deadline = time.monotonic() + LISTO_WITHIN * 60 + WAIT
    while not page.locator("#install").is_visible():
        if page.locator("#listo").is_visible() or time.monotonic() > deadline:
            page.screenshot(path=evidence / "puerta-de-entrada.png")
            sys.exit(
                f"«{START}» did not stop without the Entrance: {page.inner_text('#steps')}"
            )
        note_progress(page, seen)
        page.wait_for_timeout(2000)
    page.screenshot(path=evidence / "puerta-de-entrada.png")
    reason = dict(red(page)).get(START) or ""
    if "Puerta de entrada" not in reason:
        sys.exit(f"«{START}» does not name the Entrance: {page.inner_text('#steps')}")
    got = [neighbour.asked(neighbour.NAME, port) for port in (443, 80)]
    if set(got) != {f"otro {neighbour.VISITOR}"}:
        sys.exit(f"without the Entrance the web server answers on 443 and 80: {got}")
    print(f"«{START}» stopped, and the web server answers: {reason}")
    machine(f"sudo rm {HINDRANCE}")
    page.click("#install")
    expect(page.locator("#install")).to_be_hidden()


def budget_refusal():
    """Let's Encrypt's refusal of the claimed name's certificate budget, when Caddy's log already tells it;
    a log the machine will not give is no refusal (#219)."""
    log = subprocess.run(
        [
            os.environ["MACHINE"],
            "sudo docker logs --timestamps nextcloud-aio-caddy 2>&1",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    return refusals.refusal(log.stdout) if log.returncode == 0 else None


def store(user, deadline):
    """`user` stores STORED in their own files at the suite's name with the first password the passwords file lists,
    once the suite answers there with its certificate."""
    password = first_password(provisionador_file(FILE), user) or sys.exit(
        f"the passwords file does not list {user}"
    )

    def spent(_error):
        refused = budget_refusal()
        if refused:
            identifier, when = refused
            sys.exit(
                f"Let's Encrypt refuses {identifier} a certificate: the name's duplicate-certificate "
                f"budget is spent, and the window opens {when} — after this check's wait"
            )

    status, _ = as_person_when_up(
        user,
        password,
        "PUT",
        f"{suite}/remote.php/dav/files/{user}/{quote(STORED)}",
        user.encode(),
        deadline,
        spent,
    )
    if status not in (
        201,
        204,
    ):  # 204: a retry after a PUT that timed out but stored it
        sys.exit(
            f"{user} does not store {STORED} in their files at {suite}: HTTP {status}"
        )


centre = provisionador_state()["centre"]  # as 15-wizard chose it
people = spreadsheet.read(spreadsheet.rows(CSV), DECLARED, centre["type"])[
    0
] or sys.exit("PEOPLE loads nobody")
passphrase, name = aio_config().get("password"), suite_name()
if not passphrase:  # it stays in memory: run.sh masks it in the log
    sys.exit("AIO stored no passphrase")
suite = f"https://{name}"
router = f"En el router, permite esas respuestas para {name.split('.', 1)[1]}"
dropped = (
    f"{suite}/**"  # what the page fetches to tell whether this computer opens the suite
)
evidence = Path(os.environ["EVIDENCE"])
link, printed = fresh_link()
url = urlsplit(link)


with (
    tempfile.TemporaryDirectory() as tmp,
    chromium(pinned=[verified(url.hostname, url.port, printed)]) as browser,
):
    har = Path(
        tmp, "wizard.har"
    )  # every answer the browser got, bodies included; it stays out of the evidence
    context = browser.new_context(
        viewport={"width": 1280, "height": 900},
        record_har_path=har,
        record_har_content="embed",
    )
    page = context.new_page()
    found = faults(page)
    page.goto(link)
    page.click("#continue")
    expect(page.get_by_role("heading", name="Equipos")).to_be_visible()
    lists(page, teams.declare([], [], STANDARD))
    expect(page.locator("#teams-status")).to_be_empty()
    planilla_waits(page)
    declare_teams(page)
    workbook = people_workbook(page)
    for file, kind, data in (
        ("planilla-personal.csv", "text/csv", CSV),
        (spreadsheet.FILE, XLSX, workbook),
    ):
        upload_people(page, file, kind, data, people)
    page.reload()
    page.click("#continue")
    lists(page, DECLARED)
    expect(page.locator("#teams-status")).to_be_empty()
    expect(page.locator("#people li span")).to_contain_text(
        [
            teams.ROLES[person["cargo"]][0].format(type=centre["type"])
            for person in people
        ]
    )
    page.screenshot(path=evidence / "equipos.png")
    if found or not {"Fraunces", "Nunito Sans"} <= set(fonts(page)):
        sys.exit(f"«Equipos» logged {found} or did not load the brand fonts")
    page.click("#teams-continue")
    expect(page.get_by_role("heading", name="Almacenamiento")).to_be_visible()
    data = machine(f"sudo blkid --label {os.environ['DATA_LABEL']}").strip()
    data_id = machine(f"sudo blkid --match-tag UUID --output value {data}").strip()
    expect(page.locator("#storage-files li")).to_have_count(2)
    expect(page.locator(f'#storage-files li[data-id="{data_id}"] span')).to_have_text(
        "Se usará"
    )
    expect(page.locator("#storage-backups li").first.locator("strong")).to_contain_text(
        BACKUP_FOLDER
    )
    expect(page.locator("#storage-backups li[data-state=chosen]")).to_have_count(0)
    expect(page.locator("#storage-continue")).to_be_disabled()
    other_computer(page, evidence)
    page.check('#storage-backups input[value="folder"]')
    expect(page.locator("#storage-ssh")).to_be_hidden()
    expect(page.locator('#storage-backups li[data-id="folder"] span')).to_have_text(
        "Se usará"
    )
    expect(page.locator("#storage-continue")).to_be_enabled()
    expect(page.locator("#storage-warning")).to_be_hidden()
    whole(page, evidence / "almacenamiento.png")
    page.click("#storage-continue")
    expect(page.get_by_role("heading", name="Revisar")).to_be_visible()
    expect(page.locator("#summary-files")).to_contain_text(data)
    expect(page.locator("#summary-address")).to_have_text(f"https://{name}")
    expect(page.locator("#summary-teams li")).to_have_text(
        [team["name"] for team in DECLARED]
    )
    expect(page.locator("#summary-people li")).to_contain_text(
        [f"{p['name']} ({p['user']})" for p in people]
    )
    expect(page.locator("#summary-cargo li")).to_have_text(
        [
            f"{account['name']} ({account['user']})"
            for account in teams.cargo_accounts(DECLARED, centre["type"])
        ]
    )
    expect(page.locator("#summary-groups li")).to_have_text(
        [
            f"{team['name']}: {count} integrante{'s' if count > 1 else ''}"
            for team in DECLARED
            if (group := teams.team_group(team))
            for count in [1 + sum(person["team"] == group for person in people)]
        ]
    )
    expect(page.locator("#summary-components li")).to_have_text(CHOSEN)
    expect(page.locator("#summary-backups")).to_have_text(
        f"Cada día, en la carpeta {BACKUP_FOLDER} del servidor."
    )
    offered = page.locator("#optional-apps input")  # every optional app, off by default
    expect(offered).to_have_count(len(OPTIONAL))
    for box in offered.all():
        expect(box).not_to_be_checked()
        box.check()
    local = page.locator(
        "#ai input[type=checkbox]"
    )  # «IA», off by default: its step runs the Model's community container
    expect(local).not_to_be_checked()
    # The Models the fit rule allows this CPU-only server at the Model's minimum: E2B alone, preselected, with
    # its download size — the operator can pick another fitting one, this VM offers none.
    models = page.locator("#ai ul")  # the Model radios under the row
    expect(models.locator("li")).to_have_count(1)
    expect(models.locator("li strong")).to_have_text("Gemma 4 E2B")
    expect(models.locator("li span")).to_contain_text("4,6 GB")
    expect(models.locator("input")).to_be_checked()
    local.check()
    whole(page, evidence / "revisar.png")

    page.route(
        dropped, lambda route: route.abort("namenotresolved")
    )  # a resolver that drops the name's answer
    if HINDERED:
        # the installer's trial of the Entrance loaded it, and nothing uses it now
        machine(
            f"echo 'install act_mirred /bin/false' | sudo tee {HINDRANCE} > /dev/null; "
            "sudo modprobe -r act_mirred"
        )
        if "act_mirred" in machine("cat /proc/modules"):
            sys.exit("the kernel still has act_mirred, which the Entrance needs")
    page.click("#install")
    expect(page.locator("#steps li")).not_to_have_count(0)
    seen = {}  # each container's states, in the order the page showed them
    if HINDERED:
        hindered(page, seen)
    page.click(".step-link[data-step=equipos]")
    lists(page, DECLARED)
    for field in FIELDS.values():
        expect(page.locator(f"#{field}")).to_be_disabled()
    page.check(f"#people input[value='{RETIRED}']")
    page.click("#retire")
    leaving = next(person["name"] for person in people if person["user"] == RETIRED)
    expect(page.locator("#retire-question")).to_contain_text(leaving)
    page.click("#retire-yes")
    expect(page.locator("#people li[data-state=retired] strong")).to_have_text(
        [leaving]
    )
    page.screenshot(path=evidence / "retirar.png")
    page.click("#teams-continue")
    page.click("#storage-continue")
    deadline, stored = time.monotonic() + LISTO_WITHIN * 60, False
    while not page.locator("#listo").is_visible():
        note_progress(page, seen)
        if (
            page.locator("#install").is_visible()
            and not stored
            and red(page) == [[ACCOUNTS, CHANGED]]
        ):
            page.screenshot(path=evidence / "retirar-reintentar.png")
            store(RETIRED, deadline)
            stored = True
            print(f"{RETIRED} stored {STORED}; «Reintentar» applies «Retirar»")
            page.click("#install")
        elif page.locator("#install").is_visible() or time.monotonic() > deadline:
            page.screenshot(path=evidence / "revisar-failed.png")
            sys.exit(
                f"no «Listo» within {LISTO_WITHIN} minutes: {page.inner_text('#install-status')}\n{page.inner_text('#steps')}"
            )
        page.wait_for_timeout(2000)
    progress = "".join(f"{c}: {' → '.join(s)}\n" for c, s in seen.items())
    (evidence / "progress.txt").write_text(progress, encoding="utf-8")
    print(progress, end="")
    expect(page.locator("#suite-address")).to_have_text(suite)
    expect(page.locator("#suite-address")).to_have_attribute("href", suite)
    expect(page.locator("#listo-title")).to_have_text("Falta la hoja de recuperación")
    expect(page.locator("#sheet")).to_be_visible()
    expect(page.locator("#passwords")).to_be_hidden()
    if page.evaluate("fetch('/api/state').then(r => r.status)") != 200:
        sys.exit("the wizard closed before the Recovery sheet was downloaded")
    page.screenshot(path=evidence / "falta-hoja.png")
    refusal = (
        "La hoja no se pudo preparar."  # a refused download leaves «Listo» unfinished
    )
    page.route(
        "**/api/sheet",
        lambda route: route.fulfill(status=503, json={"error": refusal}),
        times=1,
    )
    page.click("#sheet")
    expect(page.locator("#sheet-status")).to_have_text(refusal)
    expect(page.locator("#listo-title")).to_have_text("Falta la hoja de recuperación")
    sheet = recovery_sheet(page)
    with page.expect_download() as download:
        page.click("#passwords")
    handed = Path(download.value.path()).read_text(encoding="utf-8")
    if page.evaluate("fetch('/api/state').then(r => r.status, () => 'closed')") not in (
        "closed",
        401,
    ):
        sys.exit("the wizard's session still works after «Listo»")
    expect(page.locator("#reach")).to_contain_text(router, timeout=60_000)
    page.screenshot(path=evidence / "router.png")
    print(f"router: {page.inner_text('#reach')}")
    page.unroute(dropped)
    expect(page.locator("#reach")).to_have_text(
        f"Este equipo abre {suite} correctamente.", timeout=180_000
    )
    expect(page.locator("#files-place")).to_contain_text(data)
    expect(page.locator("#backups-place")).to_contain_text(BACKUP_FOLDER)
    page.screenshot(path=evidence / "listo.png")
    print(f"reach: {page.inner_text('#reach')}")
    context.close()
    answers = [
        (e["request"]["url"], e["response"]["content"].get("text", ""))
        for e in json.loads(har.read_text(encoding="utf-8"))["log"]["entries"]
    ]

unshown = [
    c
    for c in CHOSEN
    if c not in seen or seen[c][0] == "running" or seen[c][-1] != "running"
]
if unshown:
    sys.exit(
        f"the progress did not show these containers waiting or starting, then running: {unshown}"
    )

config = aio_config()
administrator = config["secrets"][
    "NEXTCLOUD_PASSWORD"
]  # never printed; run.sh masks it once AIO made it
backup_password = config["secrets"].get("BORGBACKUP_PASSWORD") or sys.exit(
    "AIO holds no backup encryption password"
)
if (
    aio_file("backupsecret") != backup_password
):  # AIO's own copy, written when it made the password; neither is printed
    sys.exit("AIO's backup encryption password is not the one it made")
carried = [
    url
    for url, text in answers
    if not url.endswith(("/api/close", "/api/sheet"))
    and (
        any(secret in text for secret in (passphrase, administrator, backup_password))
        or "PRIVATE KEY" in text
    )
]
if carried:
    sys.exit(
        f"these answers of the wizard carried AIO's passphrase, the administrator's password or the backup's "
        f"encryption password: {carried}"
    )
journal = machine("sudo journalctl --unit aps-provisionador --no-pager --output cat")
for place, texts in (
    ("a URL the browser requested", [unquote(url) for url, _ in answers]),
    ("the Provisionador's journal", [journal]),
):  # the key, the URL and the journal line are never printed
    if any(backup_password in text for text in texts):
        sys.exit(f"AIO's backup encryption password is in {place}")
kept = provisionador_file(FILE)
if not (
    handed == kept
    and passphrase in kept
    and administrator in kept
    and backup_password in kept
):
    sys.exit(
        "the passwords file «Listo» handed over is not the machine's copy with the administrator's first "
        "password, AIO's passphrase and AIO's backup encryption password"
    )
named = recovery.fields(sheet)
if named != {
    "Dirección de la suite": suite,
    "Carpeta": BACKUP_FOLDER,
    "Clave de las copias": backup_password,
    "Puerto de las videollamadas": f"{stored_ports()['calls']} (TCP y UDP)",
}:  # never printed: it holds the key
    sys.exit(
        "the Recovery sheet does not name the suite's address, the backup folder, AIO's backup key and the calls' port"
    )
if passphrase in sheet or administrator in sheet:
    sys.exit(
        "the Recovery sheet holds AIO's passphrase or the administrator's password"
    )
machine(f"sudo install -m 600 /dev/stdin {SHEET}", sheet)  # for 95-reboot
reported = {key: config.get(key) for key in SWITCHES}
backup = aio_file("daily_backup_time").splitlines()
print(f"AIO reports {reported}; daily backup {backup}")
if reported != SWITCHES or backup[:2] != [
    BACKUP_TIME,
    "",
]:  # line 2 names automatic updates off when AIO writes it
    sys.exit(
        f"AIO does not report our components, every other one off, nightly backups to {BACKUP_FOLDER} "
        "and its nightly update job on"
    )

store = machine(
    "sudo docker volume inspect --format '{{.Mountpoint}}' nextcloud_aio_mastercontainer"
).strip()
machine(
    f"sudo test -s {store}/data/configuration.json && ! test -r {store}/data/configuration.json"
)
print(
    f"«Listo» shows {suite} and hands over the passwords file; AIO keeps its passphrase in "
    f"{store}/data/configuration.json, which only root reads, and only the passwords file carried it to the browser"
)

point, folder = f"{MOUNTS}/{data_id}", f"{MOUNTS}/{data_id}/{FILES_FOLDER}"
source = machine(f"findmnt --noheadings --output SOURCE --target {point}").strip()
entry = [
    line.split()
    for line in machine("cat /etc/fstab").splitlines()
    if line.startswith(f"UUID={data_id} ")
]
if (
    source != data
    or not entry
    or entry[0][1] != point
    or "nofail" not in entry[0][3].split(",")
):
    sys.exit(
        f"{data} is not mounted for good at {point}: mounted from {source!r}, /etc/fstab holds {entry}"
    )
under = machine(
    f"sudo sh -c 'd=$(mktemp -d) && mount --bind {MOUNTS} $d && lsattr -d $d/{data_id}; "
    "umount $d; rmdir $d'"
)
if "i" not in under.split()[0]:
    sys.exit(f"the empty mount point under {point} is not immutable: {under.strip()}")
ncdata = machine(
    "sudo docker container inspect --format "
    "'{{range .Mounts}}{{if eq .Destination \"/mnt/ncdata\"}}{{.Source}}{{end}}{{end}}' "
    "nextcloud-aio-nextcloud"
).strip()
if files_folder() != folder or ncdata != folder:
    sys.exit(
        f"AIO does not keep the staff's files in {folder}: Nextcloud's data folder is {ncdata!r}"
    )
print(
    f"{data} is mounted for good at {point}, immutable underneath, and AIO keeps the staff's files in {folder}"
)
