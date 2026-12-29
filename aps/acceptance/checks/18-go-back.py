#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«sudo aps-conecta» goes back to the release before (#422), on a clean machine after its other checks (run.sh): the
night installed a release whose Nextcloud never starts, and here the update also leaves the data half changed: a file
of the staff's, an account and Nextcloud's own version. With the internet cut, a wrong name changes nothing, and with
the centre's name the command goes back; the power is cut in the middle of the restore, the server starts nothing of
the suite by itself, and the same command ends it. The suite then runs the images it ran before that night, with that
night's files, accounts, setting and app versions, the staff member signs in, and the server says when it went back,
shows the copy made before it, which AIO does not list, and holds the mark of the release that failed (FAILED_MARK)."""

import json
import os
import posixpath
import subprocess
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]
from browser import (
    aio_file,
    as_person,
    data_folder,
    failed_mark,
    images,
    machine,
    occ,
    provisionador_state,
    suite_name,
)

from command import (
    COMMAND,
    boot_id,
    expect,
    internet_cut,
    rebooted,
    run,
    tell_qemu,
    until,
)

FAILED = "18-go-back-falla"  # run.sh gives the failed release this version
STEP = "sudo docker exec nextcloud-aio-mastercontainer cat /mnt/docker-aio-config/release-before/going-back"
RESTORING = "sudo docker exec aps-conecta-copy ls /tmp/borg/nextcloud_aio_volumes"
seeded = json.loads(Path(os.environ["SEEDED"]).read_text(encoding="utf-8"))
before = json.loads(Path(os.environ["IMAGES_BEFORE"]).read_text(encoding="utf-8"))
apps = json.loads(Path(os.environ["APPS_BEFORE"]).read_text(encoding="utf-8"))
user, setting, tag = seeded["user"], seeded["setting"], os.environ["TAG"]
centre = provisionador_state()["centre"]["name"]
file = posixpath.join(data_folder()[0], user, "files", seeded["file"])


def signs_in():
    """Whether the staff member reads, with their password, the file as they saved it."""
    url = f"https://{suite_name()}/remote.php/dav/files/{user}/{seeded['file']}"
    try:
        answer = as_person(user, os.environ["TEST_PASSWORD"], "GET", url)
    except OSError:
        return False
    return answer == (200, seeded["text"].encode())


def one_entrance():
    """Its image, once the version before it ended; one Entrance has one set of rules."""
    until(
        lambda: not [each for each in images() if "entrance-before" in each],
        "The server, with one Entrance,",
    )
    sets = machine("sudo nft list table inet aps_entrance").count("set alive_")
    rules = machine("sudo iptables -S; sudo ip6tables -S").count("aps-entrance")
    if (sets, rules) != (1, 2):
        sys.exit(f"the Entrance left {sets} sets and {rules} accept rules")
    return next(each for each in images() if "aio-entrance " in each)


if one_entrance() in before:
    sys.exit("the night did not change the Entrance")
machine(f"sudo test -f '{file}' && sudo tee '{file}' > /dev/null", "A medias.\n")
machine(
    "sudo docker exec --interactive nextcloud-aio-database "
    'sh -c \'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" "$POSTGRES_DB"\'',
    f"DELETE FROM oc_users WHERE uid = '{user}';\n",
)
volume = machine(
    "sudo docker volume inspect -f '{{.Mountpoint}}' nextcloud_aio_nextcloud"
).strip()
machine(
    f"sudo sed -i \"s/'version' => .*/'version' => '99.0.0.0',/\" {volume}/config/config.php"
)

with internet_cut():
    offer = (
        f"La actualización a la versión {FAILED} falló",
        f"Puedes volver a la versión {tag}",
        centre,
    )
    code, out = run(COMMAND, "Otro establecimiento\n")
    expect(code, out, 1, *offer, "El nombre no coincide.", "No se cambió nada.")
    if run(STEP)[0] == 0 or machine(f"sudo cat '{file}'") != "A medias.\n":
        sys.exit("a wrong name began to go back")

    boot = boot_id()
    with subprocess.Popen(
        [os.environ["MACHINE"], COMMAND], stdin=subprocess.PIPE, text=True
    ) as command:
        command.stdin.write(f"{centre}\n")
        command.stdin.flush()
        machine(f"timeout 1800 sh -c 'until {RESTORING}; do :; done' > /dev/null 2>&1")
        tell_qemu(("system_reset", {}))
        until(lambda: rebooted(boot), "The machine, its power cut, with Docker,")
        command.kill()
    until(lambda: run(STEP)[0] == 0, "AIO's mastercontainer")
    if "step=restoring\n" not in (step := machine(STEP)):
        sys.exit(f"the power was not cut in the restore: {step}")
    up = {line.split()[0] for line in images()}
    front = {"/nextcloud-aio-caddy", "/nextcloud-aio-entrance"}  # AIO leaves them up
    if left := up - {"/nextcloud-aio-mastercontainer", *front}:
        sys.exit(f"with the data half restored the server started {left}")

    said = f"El servidor volvió a la versión {tag}"
    expect(*run(COMMAND, "s\n"), 0, "no alcanzó a terminar", said)
    until(signs_in, f"{user}'s file, at the suite's name,")

one_entrance()
if (now := images()) != before:
    sys.exit(f"the suite is not on the images of {tag}: {before} → {now}")
if (users := sorted(json.loads(occ("user:list --output=json")))) != seeded["users"]:
    sys.exit(f"the accounts are not that night's: {seeded['users']} → {users}")
if (now := json.loads(occ("app:list --output=json"))) != apps:
    sys.exit(f"the apps are not that night's: {apps} → {now}")
value = occ(f"config:app:get {setting['app']} {setting['key']}").strip()
if value != setting["value"]:
    sys.exit(f"the setting is {value!r}, not {setting['value']!r}")
if (mark := failed_mark()) != os.environ["FAILED_MARK"]:
    sys.exit(f"the failed release's mark is {mark!r}")
history = f"este servidor volvió de la versión {FAILED} a la versión {tag}"
code, out = run(COMMAND)
expect(code, out, 0, "La suite funciona.", history, "- Copia hecha antes de volver")
if "before-going-back" in aio_file("backup_archives.list"):
    sys.exit("AIO lists the copy made before going back among the nights'")
print(
    f"the command went back from {FAILED} to {tag}, through a power cut and without internet, with that night's data"
)
