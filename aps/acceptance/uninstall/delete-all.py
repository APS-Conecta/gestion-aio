#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The second installation on Ubuntu, uninstalled with everything deleted: the staff's files are on the second disk, and
the backups in the backup folder, on an earlier backup disk and on the runner over SSH (earlier-disk.py). What the first
uninstall kept is taken away first, as a centre would, and each disk gets a file that is not the suite's, as does the
folder of the runner that holds the suite's repository.

The page offers no last backup, warns that nothing can be recovered, and waits for one «Eliminar» for each deletion and
its own word. The machine loses its power while the suite's containers are being removed (#653): nothing of the suite
starts with it, nothing goes on by itself, and the same command ends the uninstall without asking anything again. Then
the machine, looked at from outside, is as it was before the suite, without Docker, and no staff file,
database, backup or key is left on any disk. The report is in root's home and says to take this server's key from the
other computer, where the suite's repository is gone and the other file stays. The centre's name is free: a test build
claims it again, and the workflow's last step releases it; a release only finds it free (centre.py). The machine boots,
and each disk has its format and that file alone."""

import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
from browser import aio_config, machine, suite_name
from centre import claim_again
from playwright.sync_api import expect
from server import PERSON, SAVED, as_before
from suite import MOUNTS
from uninstall_page import at_page, gone
from wizard import SSH, data_disk

from command import power_cut, reboot, run

REMOVED_WITHIN = 30  # minutes for the uninstall to end
OTHERS = "de-otro-programa.txt"  # the file that is not the suite's
NEIGHBOUR = f"{Path(SSH['folder']).parent}/{OTHERS}"
TEXT = "No es de la suite.\n"
FORMATS = "sudo blkid --cache-file /dev/null --output export /dev/disk/by-uuid/{} | grep -E '^(UUID|TYPE)=' | sort"
REPORTS = "/root/aps-conecta"
MASTER = "nextcloud-aio-mastercontainer"  # the first container that goes
# The uninstall held still once that one is gone, so that the power goes while the others are there.
HOLD = (
    f"timeout 1800 sh -c 'while sudo docker container inspect {MASTER} > /dev/null 2>&1; do sleep 0.1; done' "
    "&& sudo systemctl kill --signal STOP aps-uninstall "
    # what Docker was doing ends
    '&& timeout 60 sh -c \'until left=$(sudo docker ps --all --quiet --filter status=removing) && [ -z "$left" ]; '
    "do sleep 0.5; done'"
)
OF_THE_SUITE = (
    "sudo docker ps {} --filter name=^nextcloud-aio- --format '{{{{.Names}}}}'"
)
evidence = Path(os.environ["EVIDENCE"])


def on_the_runner(*command, stdin=""):
    return subprocess.run(
        ["sudo", *command], input=stdin, capture_output=True, text=True, check=False
    )


disks = machine(f"ls {MOUNTS}").split()
if len(disks) != 2 or data_disk() not in disks:
    sys.exit(f"the suite's disks are not that of the files and an earlier one: {disks}")
machine(f"sudo sh -c 'rm -r /srv/aps-conecta {MOUNTS}/*/aps-conecta/conservado-*'")
for disk in disks:
    machine(f"sudo tee {MOUNTS}/{disk}/{OTHERS} > /dev/null", stdin=TEXT)
on_the_runner("tee", NEIGHBOUR, stdin=TEXT).check_returncode()
on_the_runner("test", "-e", f"{SSH['folder']}/config").check_returncode()
formats = {disk: machine(FORMATS.format(disk)) for disk in disks}
name = suite_name()
key = aio_config()["secrets"]["BORGBACKUP_PASSWORD"]  # run.sh masked it in the log

with at_page() as page:
    page.get_by_role("list", name="Estado de este servidor").get_by_text(
        "Funciona"
    ).wait_for()
    page.get_by_role("button", name="Continuar").click()
    expect(page.locator("#backups")).to_contain_text(SSH["host"], timeout=60_000)
    expect(page.locator("#last")).to_be_visible()
    page.check('[name="files"][value="delete"]')
    page.check('[name="backups"][value="delete"]')
    expect(page.locator("#last")).to_be_hidden()
    expect(page.locator("#nothing")).to_be_visible()
    page.screenshot(path=evidence / "que-conservar.png", full_page=True)
    page.get_by_role("button", name="Continuar").click()
    button = page.get_by_role("button", name="Desinstalar", exact=True)
    summary = page.locator("#summary")
    expect(summary.locator('dd[data-state="failed"]')).to_have_count(2, timeout=60_000)
    expect(summary.get_by_text("se desconecta. No se formatea.")).to_have_count(2)
    page.fill("#word", "Desinstalar")
    page.fill("#delete-files input", "Eliminar")
    expect(button).to_be_disabled()
    page.fill("#delete-backups input", "Eliminar")
    page.screenshot(path=evidence / "revisar.png", full_page=True)
    button.click()
    machine(HOLD)
cut = machine(OF_THE_SUITE.format("--all")).split()
if not cut or MASTER in cut:
    sys.exit(
        f"the power would not go while the containers are removed: {cut} are there"
    )
power_cut()
if up := machine(OF_THE_SUITE.format("")).split():
    sys.exit(f"after the power cut the half removed suite started {up}")
# one more may be back: its removal had not been written yet
if not {*cut} <= {*machine(OF_THE_SUITE.format("--all")).split()}:
    sys.exit("after the power cut the uninstall went on before anybody asked")
if run("systemctl is-active aps-uninstall")[0] == 0:
    sys.exit("after the power cut the page opened by itself")
print(f"the power went with {cut} still there")

with at_page() as page:
    page.get_by_role("heading", name="Listo", exact=True).wait_for(
        timeout=REMOVED_WITHIN * 60_000
    )
    page.locator("#report ul").first.wait_for()
    page.screenshot(path=evidence / "listo.png", full_page=True)
    print(page.inner_text("main"))
    left = page.get_by_role("listitem").filter(has_text="Lo que no se pudo quitar")
    expect(left).to_contain_text("Nada")
    address = page.get_by_role("listitem").filter(has_text=f"La dirección {name}")
    expect(address).to_contain_text("Libre")
    page.evaluate("import('/page.js').then(({ api }) => api('POST', '/api/leave', {}))")
gone()
as_before()
claim_again(os.environ["JOB"])

if on_the_runner("test", "-e", SSH["folder"]).returncode == 0:
    sys.exit(f"the suite's repository is still in {SSH['folder']} on the runner")
if on_the_runner("cat", NEIGHBOUR).stdout != TEXT:
    sys.exit(f"the runner's {NEIGHBOUR} is not as it was")

found = machine(f"sudo find {REPORTS} -type f").split()
if len(found) != 1 or not found[0].endswith("/informe.txt"):
    sys.exit(f"root's home has {found}, not the report alone")
report = machine(f"sudo cat '{found[0]}'")
print(f"--- {found[0]}\n{report}")
if "authorized_keys" not in report or SSH["host"] not in report:
    sys.exit("the report does not say to take this server's key from the runner")

reboot()
for disk in disks:
    if (now := machine(FORMATS.format(disk))) != formats[disk]:
        sys.exit(f"the disk {disk} has the format\n{now}not\n{formats[disk]}")
    look = f"mount -o ro UUID={disk} /mnt && cd /mnt && find . -type f -exec grep -H '' {{}} +; cd / && umount /mnt"
    if (held := machine(f'sudo sh -c "{look}"')) != f"./{OTHERS}:{TEXT}":
        sys.exit(f"the disk {disk} holds more or less than the other file:\n{held}")
# The system's disk: the staff's files, a Borg repository, the database's copy, and the key in any file.
left = machine(
    f"sudo find / -xdev '(' -name '{SAVED}' -o -name base-de-datos.sql -o -name clave-de-las-copias.txt "
    f"-o -path '*/borg/config' -o -name '{PERSON}' ')'"
)
left += machine(
    "sudo grep --recursive --files-with-matches --fixed-strings --devices=skip --file=- "
    "/etc /home /opt /root /srv /tmp /var || test $? = 1",
    stdin=key + "\n",
)
if left:
    sys.exit(f"the system's disk still has\n{left}")
if key in machine("sudo journalctl --no-pager --output cat"):
    sys.exit("the backups' key is in the journal")
print("nothing of the centre is left, and each disk has its format and the other file")
