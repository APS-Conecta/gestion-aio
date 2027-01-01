#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The upgrade through AIO's own night, which the candidate's one command begins at once (run.sh). The previous release
was installed with its one command; its mastercontainer was recreated under a run-only channel that first named the
previous release's own master digest, the channel moved to the candidate's, and the candidate's one command had AIO's
nightly job run (night.sh). The mastercontainer runs the candidate's image under that channel, which it would not had
the one command started its own, and every other container runs an image the candidate pins. The server remembers the
previous release and that
night's backup, and has the images it ran then; it has no other image but the ones that run, each of ours with the label
the night finds them by (#420). The staff's files, the accounts and the settings are as seed.py left them,
allow_local_remote_servers has Nextcloud's default, the staff member signs in with their password and reads the file they
saved, the server keeps the APS Conecta theme, whose help page answers, the custom menu gets the theme's logo for it and
«Inicio» as the app it lists first, and the suite's data stays where the previous release kept it (run.sh's KEPT). «IA»,
which the previous release's install turned on, runs its pinned App release, is for the groups it starts with and keeps
Dirección's and Subdirección's folders out, and a jefatura's question finds the document it saved before, once «IA» has
read the suite's documents, which an update can have it read anew.

With HELD_IMAGES, it instead follows a night whose backup failed (#409): every container runs the image it ran before,
the mastercontainer's own included, and the administrator's notices report the failed backup — and, with updates on,
that the update was held back and why.

With FAILED_MARK too, the night's backup was good and the channel's release was marked as failed on the server (#421): the
images stay, the server remembers the previous release with that night's backup, the notice of the good backup says why
the update was held back, and the mark is there. The upgrade itself takes the mark away.

With NIGHT_AFTER, it follows the next good night: the server remembers the candidate, and nothing is left of the previous
release's images that the candidate replaced.

On the last night of either run, which leaves this release running, the suite app has checked the suite and found
nothing wrong: the administrator has no notification of it (#334), and no night's change of the Entrance is told as a
failure of it."""

import json
import os
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
import apps
import ia
import teams
from browser import (
    HOME_APP,
    LABEL,
    MENU_LOGO,
    NEXTCLOUD,
    aio_config,
    as_person,
    entrance_told,
    failed_mark,
    images,
    layout,
    machine,
    occ,
    release_before,
    server_setting,
    suite_name,
)

from brand import HELP, THEME

MASTER = "nextcloud-aio-mastercontainer"
OURS = "ghcr.io/aps-conecta/gestion-"
IA_STARTS_WITH = {  # the app config of «IA» the suite writes once (APS-Conecta/ia#309)
    "ia_groups": [teams.JEFATURAS, "role-secretario-direccion"],
    "protected_folders": ["Unidades/Dirección", "Unidades/Subdirección"],
}
QUESTION = "¿Qué archivo existía antes de la noche de AIO?"  # seed.py's file says it
READ_WITHIN = 10  # minutes for the reader and Elasticsearch to be up, and for «IA» to read the suite's documents
READY_WITHIN = 10  # minutes for Nextcloud to finish its own upgrade
NOTICE_WITHIN = 10  # minutes for the night's job, which sends the notice last
CHECKED_WITHIN = 20  # minutes for Nextcloud's cron, every 5, to update the store's apps and then check the night
FAILED = "¡Falló la copia de seguridad diaria!"
GOOD = "¡Copia de seguridad diaria exitosa!"
HELD_FOR_RELEASE = "La actualización de esta noche quedó retenida porque la versión nueva falló en este servidor"
HELD = (
    "La actualización de esta noche quedó retenida porque la copia de seguridad falló"
)


def docker(command):
    """What `docker <command>` printed on the machine."""
    return machine(f"sudo docker {command}").strip()


def holds(image):
    """The image's layers and configuration. Its id tells less: containerd's store takes it from the manifest, and the
    channel has one of its own."""
    return docker(
        f"image inspect -f '{{{{json .RootFS}}}} {{{{json .Config}}}}' {image}"
    )


def community(name):
    """The image@digest a community container's own definition, which the candidate's mastercontainer holds, pins."""
    service = json.loads(
        docker(
            f"exec {MASTER} cat /var/www/docker-aio/community-containers/{name}/{name}.json"
        )
    )["aio_services_v1"][0]
    return f"{service['image']}@{service['image_tag']}"


def read_notices():
    """Each of the administrator's notices, None when the notifications API does not answer 200."""
    try:
        code, text = as_person(
            "admin",
            aio_config()["secrets"]["NEXTCLOUD_PASSWORD"],
            "GET",
            f"https://{suite_name()}/ocs/v2.php/apps/notifications/api/v2/notifications?format=json",
            headers={"OCS-APIRequest": "true"},
        )
    except OSError:
        return None
    return json.loads(text)["ocs"]["data"] if code == 200 else None


def notices(subject):
    """The messages of the administrator's notices with that subject; none while Nextcloud does not answer."""
    return [
        notice["message"]
        for notice in read_notices() or []
        if subject in notice["subject"]
    ]


def healthy_night():
    """The suite app has checked the last night, by Nextcloud's own cron, and tells the administrator nothing of it. What
    it told of anything else stays: a release's machine has «IA»'s change of Model, which 95-reboot brings about."""
    ended = int(
        docker(
            f"exec {MASTER} cat /mnt/docker-aio-config/release-before/night"
        ).split()[0]
    )
    deadline = time.monotonic() + CHECKED_WITHIN * 60
    while int(occ("config:app:get aps_suite night_checked --default-value=0")) != ended:
        if time.monotonic() > deadline:
            sys.exit(f"the night was not checked in {CHECKED_WITHIN} minutes")
        time.sleep(10)
    while (found := read_notices()) is None:
        if time.monotonic() > deadline:
            sys.exit(
                "the night was checked, but the administrator's notifications could not be read"
            )
        time.sleep(10)
    if told := [
        each["message"]
        for each in found
        if (each["app"], each["object_type"]) == ("aps_suite", "night")
    ]:
        sys.exit(f"a healthy night leaves the administrator a notification: {told}")
    if stopped := entrance_told()[1]:
        sys.exit(f"after the nights the administrator is told: {stopped}")
    print(
        "the suite app checked the night, and the administrator has no notification of it"
    )


def night_without_backup(before):
    if (now := images()) != before:
        sys.exit(f"a night without a backup changed the images: {before} → {now}")
    paused = bool(os.environ["UPDATES_PAUSED"])
    deadline = time.monotonic() + NOTICE_WITHIN * 60
    while True:
        found = notices(FAILED)
        if found and (paused or any(HELD in message for message in found)):
            break
        if time.monotonic() > deadline:
            sys.exit(f"no notice of the failed backup as expected: {found}")
        time.sleep(10)
    if paused and any(HELD in message for message in found):
        sys.exit("with updates paused, a notice says an update was held back")
    print(
        f"the suite is back on the images it ran, updates {'paused' if paused else 'held back'}, "
        "and the administrator is told the backup failed"
    )


def night_with_the_release_marked(before, mark):
    if (now := images()) != before:
        sys.exit(f"the failed release's night changed the images: {before} → {now}")
    release_before(os.environ["PREVIOUS"])
    if (now := failed_mark()) != mark:
        sys.exit(f"the failed release's mark is {now!r}, not {mark!r}")
    deadline = time.monotonic() + NOTICE_WITHIN * 60
    while not any(HELD_FOR_RELEASE in message for message in notices(GOOD)):
        if time.monotonic() > deadline:
            sys.exit(f"no notice says the update was held back: {notices(GOOD)}")
        time.sleep(10)
    print(
        "the night made its backup, left out the release that failed and told the administrator"
    )


def ia_after(seeded):
    """«IA» at its pin, with its starting lists, finds for a jefatura a document from before the upgrade."""
    version = json.loads(occ("app:list --output=json"))["enabled"].get("ia")
    if f"v{version}" != apps.IA["tag"]:
        sys.exit(f"after AIO's night «IA» runs {version}, not {apps.IA['tag']}")
    for key, expected in IA_STARTS_WITH.items():
        value = occ(f"config:app:get ia {key} --default-value=null").strip()
        if json.loads(value) != expected:
            sys.exit(f"after AIO's night «IA»'s {key} is {value}, not {expected}")
    deadline = time.monotonic() + READ_WITHIN * 60
    # it fails, saying why, while the reader or Elasticsearch does not answer yet
    while "Archivos en el índice" not in (
        said := machine(f"{NEXTCLOUD} php occ --no-ansi ia:index || true")
    ):
        if time.monotonic() > deadline:
            sys.exit(f"«IA» did not read the documents in {READ_WITHIN} minutes: {said}")  # fmt: skip
        time.sleep(15)
    status, found = ia.ocs(
        seeded["user"], os.environ["TEST_PASSWORD"], "POST", f"{ia.API}/search",
        {"question": QUESTION},
    )  # fmt: skip
    if status != 200 or seeded["file"] not in [p["name"] for p in found["passages"]]:
        sys.exit(
            f"«IA» answered {status} without the document saved before the upgrade"
        )
    print(
        f"«IA» {version} has its starting lists, and finds a document from before the upgrade"
    )


if held_images := os.environ.get("HELD_IMAGES"):
    ran = json.loads(Path(held_images).read_text(encoding="utf-8"))
    if mark := os.environ.get("FAILED_MARK"):
        night_with_the_release_marked(ran, mark)
        if os.environ["PREVIOUS"] == os.environ["TAG"]:  # the way back's night
            healthy_night()
    else:
        night_without_backup(ran)
    sys.exit(0)

tag, channel = os.environ["TAG"], os.environ["UPGRADE_CHANNEL"]
if os.environ.get("NIGHT_AFTER"):
    release_before(tag)
    healthy_night()
    print(f"after the next night the server remembers {tag}, and has no older image")
    sys.exit(0)

if mark := failed_mark():
    sys.exit(
        f"the channel names another release, and the failed one's mark stays: {mark}"
    )
before = json.loads(Path(os.environ["IMAGES_BEFORE"]).read_text(encoding="utf-8"))
remembered = release_before(os.environ["PREVIOUS"])
if lost := set(before) - {f"/{name} {image}" for name, image in remembered.items()}:
    sys.exit(f"the server does not remember these images it ran: {lost}")
lock = Path(os.environ["CANDIDATE_LOCK"]).read_text(encoding="utf-8").splitlines()
seeded = json.loads(Path(os.environ["SEEDED"]).read_text(encoding="utf-8"))
kept = json.loads(Path(os.environ["KEPT"]).read_text(encoding="utf-8"))

bundle = machine("cat /opt/aps-conecta/gestion/VERSION").strip()
if bundle != tag:
    sys.exit(f"the machine holds the bundle of {bundle}, not the one command's, {tag}")
master = next(line for line in lock if line.startswith(f"{OURS}mastercontainer@"))
docker(
    f"pull --quiet {master}"
)  # the candidate's image, whose layers the night already pulled
runs, running = docker(
    f"inspect -f '{{{{.Config.Image}}}} {{{{.Image}}}}' {MASTER}"
).split()
if runs != f"{master.split('@')[0]}:{channel}" or holds(running) != holds(master):
    sys.exit(f"after AIO's night the mastercontainer runs {runs}, not {tag}'s {master}")
pins = set(lock)
labelled = docker(f"image ls -q --no-trunc --filter label={LABEL}").split()
for name in docker("ps --filter name=^nextcloud-aio- --format '{{.Names}}'").split():
    if name == MASTER:
        continue
    image = docker(f"inspect -f '{{{{.Config.Image}}}}' {name}")
    if image not in pins:
        pins.add(community(name.removeprefix("nextcloud-aio-")))
    if image not in pins:
        sys.exit(f"after AIO's night {name} runs {image}, which {tag} does not pin")
    if (
        image.startswith(OURS)
        and docker(f"inspect -f '{{{{.Image}}}}' {name}") not in labelled
    ):
        sys.exit(f"{image} carries no label {LABEL}")
    print(f"{name} runs {image}")

deadline = time.monotonic() + READY_WITHIN * 60
while (status := json.loads(occ("status --output=json")))["maintenance"] or status[
    "needsDbUpgrade"
]:
    if time.monotonic() > deadline:
        sys.exit(f"Nextcloud is not ready {READY_WITHIN} minutes after AIO's night")
    time.sleep(10)
if (users := sorted(json.loads(occ("user:list --output=json")))) != seeded["users"]:
    sys.exit(f"the accounts changed: {seeded['users']} → {users}")
setting = seeded["setting"]
value = occ(f"config:app:get {setting['app']} {setting['key']}").strip()
if value != setting["value"]:
    sys.exit(
        f"the setting {setting['app']} {setting['key']} is {value!r}, not {setting['value']!r}"
    )
if (theme := server_setting("theme")) != THEME:
    sys.exit(f"after AIO's night the server's theme is {theme!r}, not {THEME!r}")
page = f"https://{suite_name()}/themes/{THEME}/{HELP}"
code, _ = as_person(seeded["user"], os.environ["TEST_PASSWORD"], "GET", page)
if code != 200:
    sys.exit(f"after AIO's night the theme's help page {page} answers HTTP {code}")
code, text = as_person(
    seeded["user"],
    os.environ["TEST_PASSWORD"],
    "GET",
    f"https://{suite_name()}/remote.php/dav/files/{seeded['user']}/{seeded['file']}",
)
if (code, text.decode()) != (200, seeded["text"]):
    sys.exit(f"{seeded['user']} does not read the file they saved: HTTP {code}")
menu = {}
for part in ("js/config", "nav/items"):
    page = f"https://{suite_name()}/index.php/apps/side_menu/{part}"
    code, text = as_person(seeded["user"], os.environ["TEST_PASSWORD"], "GET", page)
    if code != 200:
        sys.exit(f"after AIO's night the custom menu's {part} answers HTTP {code}")
    menu |= json.loads(text)
names = {
    app: entry["name"]
    for category in menu["items"]
    for app, entry in category["apps"].items()
}
first = menu["default-app"]  # which the menu lists first
if (first, names.get(first)) != (HOME_APP, "Inicio"):
    sys.exit(f"after AIO's night the custom menu lists {first} first, of {names}")
if (logo := menu.get("horizontal-logo")) != f"/themes/{THEME}/{MENU_LOGO}":
    sys.exit(f"after AIO's night the custom menu's logo is {logo}")
code, text = as_person(
    seeded["user"], os.environ["TEST_PASSWORD"], "GET", f"https://{suite_name()}{logo}"
)
if code != 200 or b"<svg" not in text or b"var(--aps-" in text:
    sys.exit(f"after AIO's night {logo} is no drawing in its colours: HTTP {code}")
if (held := server_setting("allow_local_remote_servers")) is not None:
    sys.exit(
        f"after AIO's night allow_local_remote_servers is {held!r}, not the default"
    )
if (now := layout()) != kept:
    sys.exit(f"AIO's night moved the suite's data: {kept} → {now}")

ia_after(seeded)

# «sudo aps-conecta» runs what the night's mastercontainer ships, so it says the new release.
said = machine("sudo aps-conecta < /dev/null || true")
if f"APS Conecta Gestión {tag}\n" not in said:
    sys.exit(f"after AIO's night the command does not say {tag}:\n{said}")

print(
    f"AIO's night moved the server to {tag}'s images through the channel {channel} alone, with the staff's files, the "
    f"accounts, the settings, the theme and its menu in place, and the server keeps {os.environ['PREVIOUS']}'s "
    "images alone beside them"
)
