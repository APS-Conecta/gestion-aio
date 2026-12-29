#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The suite removed from a server that had another program, or nothing. On the uninstall's page the button waits for the
word; the browser is closed once the removal is under way, and the one command gives another link to it; «Listo» finds
nothing left and the centre's address free. The machine, looked at from outside, is as it was before the suite, with the
Docker that it had or, when the one command brought it, without any, nor the packages that came with it (#651), but for
what is kept: the staff member's file, the database, the backups,
which the key beside them opens and nobody but root reads, the note and the report. The page ends and leaves nothing of
itself. Beside a web server on 443 and 80 (run.sh's beside_another_program), whoever asks for the suite does not read
that server while the suite is closed, and a download from it that is open when the Entrance leaves ends whole."""

import os
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
from browser import (
    aio_config,
    backup_archives,
    machine,
    suite_name,
)
from neighbour import Download, asked
from playwright.sync_api import expect
from server import LATER, LOOKS, PERSON, SAVED, TEXT, as_before, machine_before
from suite import MOUNTS
from uninstall_page import at_page, gone
from wizard import data_disk

from command import run

REMOVED_WITHIN = 40  # minutes for the last backup and the uninstall to end
evidence = Path(os.environ["EVIDENCE"])


had_docker = bool(machine_before()["docker"])
data_id = data_disk()
disks = machine(f"ls {MOUNTS}").split()  # an earlier backup disk too, on Debian
name = suite_name()
archives = backup_archives()
key = aio_config()["secrets"]["BORGBACKUP_PASSWORD"]  # run.sh masked it in the log


def until(true, what, seconds=60):
    end = time.monotonic() + seconds
    while not true():
        if time.monotonic() > end:
            sys.exit(f"after {seconds} s, not yet: {what}")
        time.sleep(0.2)


def of_the_web_server():
    """Whether whoever asks for the suite reads the web server."""
    return asked(name).startswith("otro ")


def the_entrance_waits(page, download):
    """It lets new visitors go to the web server at once, and the uninstall waits for the download."""
    log = page.get_by_role("list", name="Registro de la desinstalación")
    expect(log).to_contain_text(
        "Cerrando la puerta de entrada.", timeout=REMOVED_WITHIN * 60_000
    )
    until(of_the_web_server, "the Entrance let go of 443")
    since = time.monotonic()
    while time.monotonic() - since < 20:  # any other stop cuts after 8
        done = page.get_by_role("heading", name="Listo", exact=True).is_visible()
        if done or download.error or not of_the_web_server():
            sys.exit("the uninstall did not wait for the web server's download")
        time.sleep(1)
    page.screenshot(path=evidence / "esperando-la-descarga.png", full_page=True)
    if not download.whole():
        sys.exit("the download that was open when the Entrance left was cut")


with at_page() as page:
    page.get_by_role("list", name="Estado de este servidor").get_by_text(
        "Funciona"
    ).wait_for()
    page.get_by_role("button", name="Continuar").click()
    expect(page.locator("#files")).to_contain_text(" en el disco ")
    expect(page.locator("#backups")).to_contain_text(f"{len(archives)} copia")
    expect(page.locator("#last")).to_be_checked(timeout=60_000)
    page.screenshot(path=evidence / "que-conservar.png", full_page=True)
    page.get_by_role("button", name="Continuar").click()
    button = page.get_by_role("button", name="Desinstalar", exact=True)
    expect(page.locator("#summary")).to_contain_text(f"{name} queda libre")
    expect(page.locator("#summary")).to_contain_text("Se hace primero")
    stays = page.locator("#summary").get_by_text("sigue conectado, porque guarda")
    expect(stays).to_have_count(len(disks))
    expect(page.locator("#summary")).to_contain_text(
        "Se queda: ya estaba en este servidor."
        if had_docker
        else "Se quita: lo instaló la suite y ningún otro programa lo usa."
    )
    page.fill("#word", "Eliminar")
    expect(button).to_be_disabled()
    page.fill("#word", " desinstalar ")
    page.screenshot(path=evidence / "revisar.png", full_page=True)
    button.click()
    expect(
        page.get_by_role("list", name="Registro de la desinstalación")
    ).to_contain_text("La suite se cerró para el personal.", timeout=600_000)
    page.screenshot(path=evidence / "desinstalando.png", full_page=True)
download = None
if "BESIDE" in os.environ:
    if of_the_web_server():
        sys.exit("with the suite closed, its name reaches the web server")
    download = Download()
    until(lambda: download.taken, "the web server's download began")
# the browser is closed: the removal goes on, and the same command gives another link to it
with at_page() as page:
    if download:
        the_entrance_waits(page, download)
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
    docker = page.get_by_role("listitem").filter(has_text="Docker").first
    expect(docker).to_contain_text("ya estaba" if had_docker else "Quitado")
    # as «Salir» would; nobody waits here for its half hour, which the unit tests do
    page.evaluate("import('/page.js').then(({ api }) => api('POST', '/api/leave', {}))")
gone()

# The machine, but for the disks and the folders of what is kept.
as_before(
    {
        "boot mounts": lambda line: line.split()[0].removeprefix("UUID=") in disks,
        "mounts": lambda line: line.split()[0].removeprefix(f"{MOUNTS}/") in disks,
        "folders": lambda line: line in ("/srv/aps-conecta", MOUNTS),
    }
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
for file in (SAVED, LATER):
    if machine(f"sudo cat '{files}/archivos/{PERSON}/files/{file}'") != TEXT:
        sys.exit(f"{file} is not as {PERSON} saved it")
machine(f"sudo grep -q '^COPY public.oc_accounts ' '{files}/base-de-datos.sql'")
machine(f"sudo grep -q {PERSON} '{files}/base-de-datos.sql'")
for folder in (files, system):
    for note in ("LEEME.txt", "informe.txt"):
        if key in (
            said := machine(f"cat '{folder}/{note}'")
        ):  # whoever enters the server reads them
            sys.exit(f"{folder}/{note} tells the backups' key")
        if "no se pudieron quitar" in said:
            sys.exit(f"{folder}/{note} tells that packages stayed:\n{said}")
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
packages = machine(LOOKS["packages"]).splitlines()
machine(
    "sudo DEBIAN_FRONTEND=noninteractive apt-get -qq install -y borgbackup > /dev/null"
)
borgs = {*machine(LOOKS["packages"]).splitlines()} - {*packages}
borg = (
    f'sudo env BORG_PASSCOMMAND="cat {key_file}" BORG_BASE_DIR=/root/borg-de-prueba '
    "BORG_RELOCATED_REPO_ACCESS_IS_OK=yes borg"
)
repository = f"{system}/copias/borg"
opened = machine(f"{borg} list --short '{repository}'").split()
if archives[-1] not in opened:
    sys.exit(f"the key opens the backups, but {archives[-1]} is not among {opened}")
if opened[-1] in archives:
    sys.exit(f"the uninstall made no last backup: there are only {opened}")
saved = f"nextcloud_aio_volumes/nextcloud_aio_nextcloud_data/{PERSON}/files/{LATER}"
if machine(f"{borg} extract --stdout '{repository}::{opened[-1]}' '{saved}'") != TEXT:
    sys.exit(f"{LATER} is not in the last backup, {opened[-1]}")
# delete-all.py compares the machine with the one before the suite once more
names = " ".join(line.split()[1] for line in borgs)
machine(f"sudo DEBIAN_FRONTEND=noninteractive apt-get -qq purge -y {names} > /dev/null")
print(
    f"what is kept is in {files} and {system}, and its key opens the backups {opened}"
)
