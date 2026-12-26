#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The restore run's server that restores over SSH (run.sh restore), right after its one command: the first server's
copies stay on the runner, another computer, and the operator types what the Recovery sheet says. The wizard says what
is missing until the runner takes this server's key, which the page shows, and tells apart a port that does not answer,
a folder with no copies, a wrong key of the copies and a runner that identifies itself differently. Then it lists the
first server's one copy, says how much it may download and restores it onto the second disk.

The files of the copies stay as they were, and neither key is in the journal. «Dirección» is kept from claiming the
first server's name, which the next server takes back."""

import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
import copies
import notes
from browser import machine
from playwright.sync_api import expect
from steps.backups import remote
from suite import AIO_DATA, MASTERCONTAINER, remote_refusal
from wizard import (
    SSH,
    at_fresh_link,
    authorize,
    copies_look,
    data_disk,
    restored_files,
)

MINUTE = 60_000  # as Playwright counts
KEY = os.environ["RESTORE_ENCRYPTION"]
HOSTS = f"{AIO_DATA}/id_borg.hosts"  # how the runner identified itself, as the server keeps it
kept = notes.read()
evidence = Path(os.environ["EVIDENCE"])
data_id = data_disk()


def as_they_are():
    """Each file of the copies on the runner, with its size and times."""
    return subprocess.run(
        ["sudo", "find", SSH["folder"], "-type", "f", "-printf", "%p %s %T@ %C@\\n"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def shot(page, name):
    page.screenshot(
        path=evidence / name, full_page=True, mask=[page.locator("#copies-key")]
    )


def refused(page, reason, key=KEY, port=22, folder=SSH["folder"]):
    """The page says the reason, a key of suite.REMOTE or the copies' own text, and lists nothing."""
    computer = {**SSH, "port": port, "folder": folder}
    text = reason if " " in reason else str(remote_refusal(reason, remote(computer)))
    said = copies_look(page, {**computer, "port": str(port)}, key)
    if said != text or page.locator("#copies-found").is_visible():
        sys.exit(f"the page says «{said}», not «{text}»")
    print(f"{SSH['host']}, port {port}, {folder}: {said}")


def in_aio(command):
    machine(f"sudo docker exec {MASTERCONTAINER} sh -c '{command}'")


before = as_they_are()
with at_fresh_link() as page:
    page.click("#restore")
    refused(page, "key")
    shot(page, "clave-del-servidor.png")
    authorize(page.inner_text("#ssh-key").strip())
    refused(page, "unreachable", port=2222)
    refused(page, "empty", folder=str(Path(SSH["folder"]).parent))
    refused(page, copies.WRONG_KEY, key="clave-equivocada")
    # the runner known by another key: the server's own stands in for it
    in_aio(
        f"cp {HOSTS} /tmp/hosts && read -r kind key rest < {AIO_DATA}/id_borg.pub "
        f'&& echo {SSH["host"]} "$kind" "$key" > {HOSTS}'
    )
    refused(page, "changed")
    in_aio(f"cat /tmp/hosts > {HOSTS} && rm /tmp/hosts")

    said = copies_look(page, {**SSH, "port": "22"}, KEY)
    if said != "Se encontró 1 copia.":
        sys.exit(f"with the sheet's computer and key the page says «{said}»")
    page.check("#copies-list input")
    expect(page.locator("#restore-download")).to_contain_text(
        "se puede descargar completa dos veces, hasta"
    )
    page.check(f'#restore-files input[value="{data_id}"]')
    page.check("#restore-lost")
    page.check("#old-server-off")
    shot(page, "restaurar.png")
    page.route("**/api/address", lambda route: route.abort())
    page.click("#restore-start")
    expect(page.get_by_role("heading", name="Dirección")).to_be_visible(
        timeout=40 * MINUTE
    )
print(f"restored {kept['archive']} from {SSH['host']} over SSH")

if as_they_are() != before:
    sys.exit("the restore changed the copies on the runner")
restored_files(data_id, kept["user"], KEY)
machine(
    f'sudo bash -c \'line=$(docker exec {MASTERCONTAINER} sed -n 3p {AIO_DATA}/id_borg) && [ -n "$line" ] '
    '&& ! journalctl --no-pager --output cat | grep -qF -f <(echo "$line")\''
)
print("the copies are as they were, and AIO's private key is not in the journal")
