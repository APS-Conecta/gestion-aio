#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The suite removed from a server that had another program, or nothing. On the uninstall's page the button waits for the
word; the browser is closed once the removal is under way, and the one command gives another link to it; «Listo» finds
nothing left and the centre's address free. The machine, looked at from outside, is as it was before the suite but for the
Docker that the one command brought, which stays, and what is kept: the staff member's file, the database, the backups,
which the key beside them opens and nobody but root reads, the note and the report. The page ends and leaves nothing of
itself."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
from browser import (
    SHOT_VIEWPORT,
    aio_config,
    backup_archives,
    chromium,
    faults,
    machine,
    suite_name,
    verified,
    wizard_link,
)
from playwright.sync_api import expect
from server import DOCKER, PERSON, SAVED, TEXT, look
from suite import MOUNTS
from wizard import data_disk

from command import run

REMOVED_WITHIN = 30  # minutes for the uninstall to end
WORD = f"{os.environ['COMMAND']} -s -- desinstalar"
evidence = Path(os.environ["EVIDENCE"])


def link():
    """The link that the one command prints for the uninstall's page, at a terminal of its own; one-command.sh masks it."""
    with tempfile.NamedTemporaryFile() as console:
        subprocess.run(
            [
                REPO / "aps/acceptance/one-command.sh",
                console.name,
                f"script --quiet --return --command '{WORD}' /dev/null",
            ],
            check=True,
        )
        return wizard_link(Path(console.name).read_text(encoding="utf-8"))


def at_page(browser, url):
    page = browser.new_page(viewport=SHOT_VIEWPORT)
    found = faults(page)
    page.goto(url)
    return page, found


def differs(what, wanted, found):
    sys.exit(
        f"{what} are not as before the suite.\nGone: {wanted - found}\nNew: {found - wanted}"
    )


data_id = data_disk()
name = suite_name()
archives = backup_archives()
key = aio_config()["secrets"]["BORGBACKUP_PASSWORD"]  # run.sh masked it in the log

first, fingerprint = link()
url = urlsplit(first)
trusted = [verified(url.hostname, url.port, fingerprint)]
with chromium(pinned=trusted) as browser:
    page, found = at_page(browser, first)
    page.get_by_role("list", name="Estado de este servidor").get_by_text(
        "Funciona"
    ).wait_for()
    page.get_by_role("button", name="Continuar").click()
    expect(page.locator("#files")).to_contain_text(" en el disco ")
    expect(page.locator("#backups")).to_contain_text(f"{len(archives)} copia")
    page.screenshot(path=evidence / "que-conservar.png", full_page=True)
    page.get_by_role("button", name="Continuar").click()
    button = page.get_by_role("button", name="Desinstalar", exact=True)
    expect(page.locator("#summary")).to_contain_text(f"{name} queda libre")
    page.fill("#word", "Eliminar")
    expect(button).to_be_disabled()
    page.fill("#word", " desinstalar ")
    page.screenshot(path=evidence / "revisar.png", full_page=True)
    button.click()
    expect(
        page.get_by_role("list", name="Registro de la desinstalación")
    ).to_contain_text("La suite se cerró para el personal.", timeout=600_000)
    page.screenshot(path=evidence / "desinstalando.png", full_page=True)
    if found:
        sys.exit(f"the page's faults: {found}")
# the browser is closed: the removal goes on, and the same command gives another link to it
second, _ = link()
with chromium(pinned=trusted) as browser:
    page, found = at_page(browser, second)
    page.get_by_role("heading", name="Listo", exact=True).wait_for(
        timeout=REMOVED_WITHIN * 60_000
    )
    page.locator("#report ul").first.wait_for()
    page.screenshot(path=evidence / "listo.png", full_page=True)
    told = page.inner_text("main")
    if key in told:
        sys.exit("the page tells the backups' key")
    print(told)
    left = page.get_by_role("listitem").filter(has_text="Lo que no se pudo quitar")
    expect(left).to_contain_text("Nada")
    address = page.get_by_role("listitem").filter(has_text=f"La dirección {name}")
    expect(address).to_contain_text("Libre")
    if found:
        sys.exit(f"the page's faults: {found}")
    # as «Salir» would; nobody waits here for its half hour, which the unit tests do
    page.evaluate("import('/page.js').then(({ api }) => api('POST', '/api/leave', {}))")
code, out = run(
    "timeout 30 sh -c 'while systemctl is-active aps-uninstall || test -e /run/aps-uninstall; do sleep 1; done'"
)
if code:
    sys.exit(f"the page did not end:\n{out}")

# The machine, but for the disk and the folders of what is kept.
kept_on = {
    "boot mounts": lambda line: line.startswith(f"UUID={data_id} "),
    "mounts": lambda line: line.startswith(f"{MOUNTS}/{data_id} "),
    "folders": lambda line: line in ("/srv/aps-conecta", MOUNTS),
}
before = json.loads(Path(os.environ["MACHINE_BEFORE"]).read_text(encoding="utf-8"))
for what, found in look().items():
    allowed = kept_on.get(what, lambda line: False)
    now = {line for line in found if line.strip() and not allowed(line)}
    wanted = {line for line in before[what] if line.strip()}
    if not before["docker"]:
        wanted |= DOCKER.get(what, set())
    if now != wanted:
        differs(f"the machine's {what}", wanted, now)
print(
    "the machine is as it was before the suite, with any other program running since then"
)

files, system = (
    machine(f"sudo sh -c 'ls -d {place}/aps-conecta/conservado-*'").split()
    for place in (f"{MOUNTS}/{data_id}", "/srv")
)
if len(files) != 1 or len(system) != 1:
    sys.exit(f"what is kept is in {files} and {system}, not in one folder on each disk")
[files], [system] = files, system
slug = name.split(".", 1)[0]
if not files.endswith(slug) or not system.endswith(slug):
    sys.exit(f"{files} and {system} do not name the centre, {slug}")
if machine(f"sudo cat '{files}/archivos/{PERSON}/files/{SAVED}'") != TEXT:
    sys.exit(f"{SAVED} is not as {PERSON} saved it")
machine(f"sudo grep -q '^COPY public.oc_accounts ' '{files}/base-de-datos.sql'")
machine(f"sudo grep -q {PERSON} '{files}/base-de-datos.sql'")
for folder in (files, system):
    for note in ("LEEME.txt", "informe.txt"):
        if key in (
            said := machine(f"cat '{folder}/{note}'")
        ):  # whoever enters the server reads them
            sys.exit(f"{folder}/{note} tells the backups' key")
        if folder == system:
            print(f"--- {note}\n{said}")
key_file = f"{system}/clave-de-las-copias.txt"
if machine(f"sudo stat --format '%a %U' '{key_file}'").strip() != "600 root":
    sys.exit("somebody besides root may read the backups' key")
if not run(f"cat '{key_file}'")[0]:
    sys.exit("the operator's account reads the backups' key without sudo")
if machine(f"sudo cat '{key_file}'").strip() != key:
    sys.exit("the key beside the backups is not the suite's")
if key in machine("sudo journalctl --no-pager --output cat"):
    sys.exit("the backups' key is in the journal")
machine(
    "sudo DEBIAN_FRONTEND=noninteractive apt-get -qq install -y borgbackup > /dev/null"
)
opened = machine(
    f'sudo env BORG_PASSCOMMAND="cat {key_file}" BORG_BASE_DIR=/root/borg-de-prueba '
    f"BORG_RELOCATED_REPO_ACCESS_IS_OK=yes borg list --short '{system}/copias/borg'"
).split()
if archives[-1] not in opened:
    sys.exit(f"the key opens the backups, but {archives[-1]} is not among {opened}")
print(
    f"what is kept is in {files} and {system}, and its key opens the backups {opened}"
)
