#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The suite that restore_kept.py restored, uninstalled once its database does not start (#653). «Antes de empezar» says
what fails and offers to go on without a last backup, which «Qué conservar» then does not offer. What is kept are the
staff's files, the last export that AIO made of the database, by its date, and the database's own folder, all as they
were; nothing else of the suite is left, and what the first uninstall kept is not touched. The suite's own folder in
/opt has older backups, which are kept too, and another server's and what an earlier uninstall kept, which stay there
(#721): Borg itself tells whose each repository is. The centre's name is free: a test build claims it again, and the
workflow's last step releases it; a release only finds it free (centre.py)."""

import os
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
from browser import machine, suite_name
from centre import claim_again
from playwright.sync_api import expect
from server import LATER, PERSON, SAVED, TEXT, as_before
from steps.backups import BACKUP_FOLDER
from suite import BORGBACKUP, MOUNTS
from uninstall_page import at_page, gone

from command import run

MINUTE = 60_000
REMOVED_WITHIN = 30  # minutes for the uninstall to end
DATABASE = "nextcloud-aio-database"
VOLUMES = "/var/lib/docker/volumes"
FOLDER = f"{VOLUMES}/nextcloud_aio_database/_data"
EXPORT = f"{VOLUMES}/nextcloud_aio_database_dump/_data/database-dump.sql"
CONTROL = "global/pg_control"  # without it PostgreSQL finds no database, and ends
SUITES = "/opt/aps-conecta"  # a folder that the uninstall removes with all it holds
OLD, OTHERS = f"{SUITES}/copias", f"{SUITES}/copias-2"
EARLIER = f"{SUITES}/conservado-2026-01-02-otro"
KEPT = "sudo sh -c 'ls -d /srv/aps-conecta/conservado-*'"
evidence = Path(os.environ["EVIDENCE"])


def files(folder):
    return machine(f"sudo sh -c 'cd {folder} && find . | sort'")


def summed(file):
    return machine(f"sudo sha256sum '{file}'").split()[0]


earlier = machine(KEPT).split()
before = {folder: files(folder) for folder in earlier}
disks = machine(f"ls {MOUNTS}").split()  # what the first uninstall kept is on one
machine(f"sudo mkdir -p {OLD} {OTHERS} {EARLIER}/archivos")
machine(f"sudo cp -al {BACKUP_FOLDER}/borg {OLD}/borg")  # links take no room
borg = machine(f"sudo docker inspect --format '{{{{.Image}}}}' {BORGBACKUP}").strip()
machine(
    f"sudo docker run --rm --entrypoint borg --env BORG_PASSPHRASE=de-otro --volume {OTHERS}:/copies {borg} "
    "init --encryption repokey-blake2 /copies/borg"
)
machine(f"echo de antes | sudo tee {EARLIER}/archivos/nota.txt")
old, stays = files(OLD), {folder: files(folder) for folder in (OTHERS, EARLIER)}
machine(f"sudo docker stop --time 300 {DATABASE}")
machine(f"sudo rm {FOLDER}/{CONTROL}")
# before it starts: each try of its start makes files there that last a moment, and Docker tries again and again
export, folder = summed(EXPORT), files(FOLDER)
run(f"sudo docker start {DATABASE}")
if run(f"sudo docker exec {DATABASE} pg_isready --timeout 30")[0] == 0:
    sys.exit("the database starts without its control file")
name = suite_name()
own = machine("hostname -I").split()[0]
ANSWERS = (
    f"curl -ksS --max-time 20 --resolve {name}:443:{own} https://{name}/status.php"
)
silent = f"timeout 300 sh -c 'while {ANSWERS} | grep -q maintenance.:false; do sleep 5; done'"
if run(silent)[0]:
    sys.exit("5 minutes without its database, the suite still answers")

with at_page() as page:
    facts = page.get_by_role("list", name="Estado de este servidor")
    expect(facts).to_contain_text("La base de datos no está en marcha", timeout=MINUTE)
    expect(page.get_by_text("Repararla primero.")).to_be_visible()
    page.screenshot(path=evidence / "suite-danada.png", full_page=True)
    page.get_by_role("button", name="Seguir sin última copia").click()
    expect(page.locator("#backups")).not_to_be_empty(timeout=MINUTE)
    expect(page.locator("#last")).to_be_hidden()
    page.get_by_role("button", name="Continuar").click()
    expect(page.locator("#summary")).to_contain_text("No se hace.", timeout=MINUTE)
    for told in (
        f"También las de {OLD}/borg.",
        f"Las que hay en {OTHERS}/borg no se abren con la clave de este servidor",
        f"Se queda en {EARLIER}.",
    ):
        expect(page.locator("#summary")).to_contain_text(told)
    page.fill("#word", "Desinstalar")
    page.get_by_role("button", name="Desinstalar", exact=True).click()
    page.get_by_role("heading", name="Listo", exact=True).wait_for(
        timeout=REMOVED_WITHIN * MINUTE
    )
    page.locator("#report ul").first.wait_for()
    page.screenshot(path=evidence / "listo.png", full_page=True)
    print(page.inner_text("main"))
    left = page.get_by_role("listitem").filter(has_text="Lo que no se pudo quitar")
    expect(left).to_contain_text("Nada")
    page.evaluate("import('/page.js').then(({ api }) => api('POST', '/api/leave', {}))")
gone()
as_before(
    {
        "boot mounts": lambda line: line.split()[0].removeprefix("UUID=") in disks,
        "mounts": lambda line: line.split()[0].removeprefix(f"{MOUNTS}/") in disks,
        "folders": lambda line: line in ("/srv/aps-conecta", MOUNTS, SUITES),
    }
)

new = [folder for folder in machine(KEPT).split() if folder not in earlier]
if len(new) != 1:
    sys.exit(f"what is kept is in {new}, not in one folder beside {earlier}")
[kept] = new
for file in (SAVED, LATER):
    if machine(f"sudo cat '{kept}/archivos/{PERSON}/files/{file}'") != TEXT:
        sys.exit(f"{file} is not as {PERSON} saved it")
there = machine(f"sudo ls {kept}").splitlines()
exports = [
    name for name in there if re.fullmatch(r"base-de-datos-[0-9-]{10}\.sql", name)
]
if len(exports) != 1 or "base-de-datos.sql" in there:
    sys.exit(f"{kept} has {there}, not one last export by its date")
if summed(f"{kept}/{exports[0]}") != export:
    sys.exit("the last export is not the one that the suite made")
if other := set(files(f"{kept}/base-de-datos").split()) ^ set(folder.split()):
    sys.exit(f"the database's folder is not as it was: {sorted(other)[:20]}")
note = machine(f"cat {kept}/LEEME.txt")
if exports[0] not in note or "PG_VERSION" not in note:
    sys.exit(f"the note does not say what is kept of the database:\n{note}")
if {folder: files(folder) for folder in earlier} != before:
    sys.exit("what the first uninstall kept is not as it was")
if files(f"{kept}/copias-2") != old:
    sys.exit(f"the backups that were in {OLD} are not in {kept}/copias-2 as they were")
if {folder: files(folder) for folder in stays} != stays:
    sys.exit(f"{OTHERS} and {EARLIER} are not as they were")
if {*machine(f"sudo ls -A {SUITES}").split()} != {Path(one).name for one in stays}:
    sys.exit(f"{SUITES} has more than what had to stay")
print(f"{kept} has the staff's files, {exports[0]} and the database's folder")
claim_again(os.environ["JOB"])
