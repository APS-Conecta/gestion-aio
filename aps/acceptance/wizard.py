# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The wizard past «Dirección», as the checks that walk it to «Listo» share it. 17-install, which checks each step on
its way, takes from here the teams and the people «Equipos» declares, a fresh one-time link and the runner as the
backup's other computer; the restore run (run.sh restore), which walks it on each of its two servers, also the second
disk's id, a page on a fresh link, the way from there to «Almacenamiento», the search for copies, a Provisionador killed
meanwhile and the wait for «Listo».

Checks import it after `sys.path[:0] = [<aps/acceptance>, <aps/provisionador>]`.
"""

import contextlib
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

import spreadsheet
import teams
from browser import (
    PEOPLE,
    SHOT_VIEWPORT,
    chromium,
    machine,
    provisionador_state,
    upload_people,
    verified,
    wizard_link,
)
from playwright.sync_api import expect
from suite import BORGBACKUP, VIEW

REPO = Path(__file__).resolve().parents[2]
LISTO_WITHIN = (
    20  # minutes: the install's GitHub downloads alone can take several on a slow day
)
SSH = {
    field: os.environ[f"BACKUP_SSH_{field.upper()}"]
    for field in ("host", "user", "folder")
}  # run.sh's target
SECTORS, PROGRAMS, UNIDADES = (
    ["Norte", "Sector Sur"],
    ["Cardiovascular"],
    ["SOME", "Farmacia", "Vacunatorio", "OIRS", "Estadística-REM"],
)  # as an operator types them, the unidades with Dental removed and Vacunatorio added; 45-equipos checks them
DECLARED = teams.declare(SECTORS, PROGRAMS, UNIDADES)
FIXED = (
    "Dirección",
    "Subdirección",
)  # the fixed private unidades «Equipos» always shows
# As Excel saves a Spanish sheet as plain CSV: «;» and Windows-1252.
CSV = "".join(";".join(row) + "\r\n" for row in (spreadsheet.COLUMNS, *PEOPLE)).encode(
    "cp1252"
)


def print_link(console):
    """What `provisionador.py link` prints, a fresh one-time link to the wizard, kept in the file `console`;
    one-command.sh masks the link's secret before a check reads it."""
    subprocess.run(
        [
            REPO / "aps" / "acceptance" / "one-command.sh",
            console,
            "sudo python3 /opt/aps-conecta/gestion/provisionador/provisionador.py link",
        ],
        check=True,
    )


def fresh_link():
    """A fresh one-time link to the wizard and the fingerprint printed with it, as an operator who comes back asks for
    them."""
    with tempfile.NamedTemporaryFile() as console:
        print_link(console.name)
        return wizard_link(Path(console.name).read_text(encoding="utf-8"))


def authorize(key):
    """AIO's public key, as a page showed it, authorized for the backup's account on the runner."""
    if not key.startswith("ssh-") or "PRIVATE" in key:
        sys.exit(f"the page shows no public key for AIO's remote backups: {key!r}")
    authorized = f"/home/{SSH['user']}/.ssh/authorized_keys"
    subprocess.run(
        [
            "sudo",
            "sh",
            "-c",
            f"cat >> {authorized} && chown {SSH['user']}: {authorized} && chmod 600 {authorized}",
        ],
        input=key + "\n",
        text=True,
        check=True,
    )


def other_computer(page, evidence):
    """«Almacenamiento»'s other computer, the runner over SSH: refused until AIO's key, which the page shows, is
    authorized there, then chosen."""
    page.check('#storage-backups input[value="ssh"]')
    for field, value in SSH.items():
        page.fill(f"#ssh-{field}", value)
    page.click("#ssh-test")  # the first test also pulls AIO's borg image
    expect(page.locator("#ssh-status")).to_contain_text(
        "no acepta la clave de AIO", timeout=600_000
    )
    page.screenshot(path=evidence / "almacenamiento-ssh-clave.png")
    authorize(page.inner_text("#ssh-key").strip())
    page.click("#ssh-test")
    expect(page.locator("#ssh-status")).to_contain_text(
        "El otro computador responde", timeout=300_000
    )
    expect(page.locator('#storage-backups li[data-id="ssh"] span')).to_have_text(
        "Se usará"
    )
    page.screenshot(path=evidence / "almacenamiento-ssh.png")
    print(
        f"the backup's other computer {SSH['user']}@{SSH['host']} refused AIO's key until it was authorized, then "
        f"answered with Borg"
    )


def declare_teams(page):
    """The sectors, programs and unidades typed on «Equipos», and its list showing them: the page sends them a moment
    after the last key, and a people spreadsheet uploaded before that names teams nobody declared yet."""
    page.fill("#sectors", "\n".join(SECTORS))
    page.fill("#programs", "\n".join(PROGRAMS))
    page.fill("#unidades", "\n".join(UNIDADES))
    expect(page.locator("#teams li strong")).to_have_text(
        [team["name"] for team in DECLARED] + list(FIXED)
    )


def data_disk():
    """The id of the machine's second disk, the one run.sh labels DATA_LABEL."""
    return machine(
        f"sudo blkid --match-tag UUID --output value $(sudo blkid --label {os.environ['DATA_LABEL']})"
    ).strip()


@contextlib.contextmanager
def at_fresh_link():
    """A page on the wizard, opened from a fresh link in a browser that trusts the certificate printed with it."""
    link, printed = fresh_link()
    url = urlsplit(link)
    with chromium(pinned=[verified(url.hostname, url.port, printed)]) as browser:
        page = browser.new_page(viewport=SHOT_VIEWPORT)
        page.goto(link)
        yield page


@contextlib.contextmanager
def at_almacenamiento():
    """A page on «Almacenamiento», as the operator reaches it from a fresh link: «Dirección» goes on to «Equipos», where
    the sectors, programs and unidades are typed and the people uploaded as Excel saves them; it fails the check unless
    «Equipos» loads them."""
    centre = provisionador_state()["centre"]  # as 15-wizard chose it
    people = spreadsheet.read(spreadsheet.rows(CSV), DECLARED, centre["type"])[
        0
    ] or sys.exit("CSV loads nobody")
    with at_fresh_link() as page:
        page.click("#continue")
        expect(page.get_by_role("heading", name="Equipos")).to_be_visible()
        declare_teams(page)
        upload_people(page, "planilla-personal.csv", "text/csv", CSV, people)
        page.click("#teams-continue")
        expect(page.get_by_role("heading", name="Almacenamiento")).to_be_visible()
        yield page


def look_for_copies(page, place, key):
    """The place, the disk's id or a folder, and the key typed, and the copies looked for."""
    folder = place.startswith("/")
    page.check(f'#copies input[value="{"folder" if folder else place}"]')
    if folder:
        page.fill("#copies-folder", place)
    page.fill("#copies-key", key)
    page.click("#copies-look")


def kill_during(mode):
    """The Provisionador killed while AIO's borg container runs in that mode, `test` or `restore`. systemd starts it
    again and it leaves nothing of the look or the restore; AIO's page is waited for, as the wizard may have restarted
    it."""
    machine(
        f'timeout 600 sh -c \'until sudo docker container inspect --format "{{{{.Config.Env}}}}" {BORGBACKUP} '
        f"2> /dev/null | grep -q BORG_MODE={mode}; do sleep 0.1; done' "
        "&& sudo systemctl kill --signal=KILL aps-provisionador"
    )
    machine(f"timeout 180 sh -c 'while sudo test -e {VIEW}; do sleep 1; done'")
    machine(
        'timeout 180 sh -c \'until curl -fsko /dev/null --header "Sec-Fetch-Site: none" https://127.0.0.1:8080/login; '
        "do sleep 2; done'"
    )


def recovery_sheet(page):
    """The Recovery sheet, downloaded on «Listo» as the operator does, then the wizard closed: its text, which holds the
    backup's key, so a check keeps it in memory."""
    with page.expect_download() as download:
        page.click("#sheet")
    sheet = Path(download.value.path()).read_text(encoding="utf-8")
    expect(page.locator("#listo-title")).to_have_text("Listo")
    expect(page.locator("#closed")).to_contain_text(
        "se cerró y su enlace ya no funciona"
    )
    return sheet


def install(page, evidence):
    """«Instalar» pressed on «Revisar» and waited on to «Listo», whose Recovery sheet it downloads; an install that
    stops fails the check with the page's reasons."""
    page.click("#install")
    expect(page.locator("#install")).to_be_hidden(timeout=60_000)
    deadline = time.monotonic() + LISTO_WITHIN * 60
    while not page.locator("#listo").is_visible():
        if page.locator("#install").is_visible() or time.monotonic() > deadline:
            page.screenshot(path=evidence / "revisar-failed.png")
            sys.exit(
                f"no «Listo» within {LISTO_WITHIN} minutes: {page.inner_text('#install-status')}\n"
                f"{page.inner_text('#steps')}"
            )
        page.wait_for_timeout(2000)
    recovery_sheet(page)
