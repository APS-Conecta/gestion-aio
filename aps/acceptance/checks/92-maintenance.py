#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Caddy front keeps answering while the suite is down, and its page follows the server's own state, whatever the
clock of the browser says. Held down by hand, the suite's address promises no hour. Through AIO's own night (its backup
job, which stops and starts the suite) it shows «En mantenimiento» with the hour counted from the night's start. A night
whose Nextcloud does not start until the restart brings the suite back with that one and nobody's help; one whose
Nextcloud never starts restarts it once too, restores no copy and leaves «La suite no pudo volver a iniciar» with the
repair command, for whoever opens the address hours later and also after the front itself starts again. The suite comes
back once repaired, and the page's state goes. The server remembers the release and the last night's backup, and has no
image of the suite but the ones it runs (#420). The first of the two nights has updates on and the channel's release
marked as failed on the server: it makes its backup and updates nothing (#421), and the mark stays for 95-reboot. While
the registry has no such channel, the night cannot read it and updates nothing either. The front is the same container
since before both nights. No page says «Nextcloud»."""

import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from browser import (
    NIGHT,
    chromium,
    failed_mark,
    fonts,
    images,
    machine,
    mark_failed,
    release_before,
    suite_name,
    tls,
)
from playwright.sync_api import Error

evidence = Path(os.environ["EVIDENCE"])
suite = f"https://{suite_name()}"
NEXTCLOUD = "nextcloud-aio-nextcloud"
MAINTENANCE = "En mantenimiento"
FAILED = "La suite no pudo volver a iniciar"
DOWN = "La suite no está disponible"
COMMAND = "sudo aps-conecta"
RESTART = "Restarting the suite, once"  # daily-backup.sh's line in its log
HELD = "The channel names the release that failed on this server"  # and its line of a night that skips it
UPDATING = NIGHT.replace("START_CONTAINERS", "AUTOMATIC_UPDATES")
STARTED = "sudo docker inspect --format '{{.State.StartedAt}}' nextcloud-aio-caddy"
STATE = "sudo docker exec nextcloud-aio-caddy sh -c 'cat /data/aps-night.json 2> /dev/null || true'"
USUAL = timedelta(minutes=45)  # the page's WINDOW
# With the file install.failed in its data folder, Nextcloud's container ends each time it starts, before it changes
# anything (Containers/nextcloud/entrypoint.sh). The folder on the server: a container that ends runs no command.
DATA = (
    "sudo docker inspect --format "
    "'{{range .Mounts}}{{if eq .Destination \"/mnt/ncdata\"}}{{.Source}}{{end}}{{end}}' "
    + NEXTCLOUD
)


def digest_of(tag):
    """The digest the night reads for that tag of the mastercontainer's image, "" when the registry has no such tag."""
    return machine(
        "sudo docker exec --user www-data nextcloud-aio-mastercontainer php "
        f"/var/www/docker-aio/php/src/Cron/ChannelDigest.php {image} {tag} || true"
    ).strip()


def wait_for_the_suite(minutes):
    for _ in range(minutes * 6):
        try:
            with urllib.request.urlopen(suite, context=tls(), timeout=20):
                return
        except urllib.error.HTTPError as error:
            if error.code < 500:
                return
        except OSError:
            pass
        time.sleep(10)
    sys.exit(f"{suite} does not answer the suite within {minutes} minutes")


def page_says(browser, hours=0, shot=None):
    """What a person who opens the address reads on the front's page, their browser's clock `hours` ahead of ours; ""
    when the suite answers."""
    context = browser.new_context(
        locale="es-CL",
        timezone_id="America/Santiago",
        viewport={"width": 1280, "height": 900},
    )
    try:
        page = context.new_page()
        page.clock.install(time=datetime.now() + timedelta(hours=hours))
        if "x-aps-maintenance" not in page.goto(suite).headers:
            return ""
        page.wait_for_selector("main:visible")
        text = page.inner_text("body")
        if "nextcloud" in text.lower():
            problems.append(f"the page says «Nextcloud»: {text}")
        if shot:
            page.screenshot(path=evidence / f"{shot}.png")
            if not {"Fraunces", "Nunito Sans"} <= set(fonts(page)):
                problems.append(f"the page «{shot}» does not wear the brand's fonts")
        return text
    except (
        Error
    ):  # the suite came back while the page opened, or the front started again
        return ""
    finally:
        context.close()


def night(browser, name, repaired, command=NIGHT):
    """AIO's night, whose Nextcloud does not start, or not until the night's restart when `repaired`: what the page said
    meanwhile, in a browser whose clock is hours behind."""
    machine(f"sudo touch '{fault}'")
    said = set()
    log = evidence / f"night-{name}.txt"
    with log.open("w", encoding="utf-8") as out:
        job = subprocess.Popen(
            [os.environ["MACHINE"], command], stdout=out, stderr=subprocess.STDOUT
        )
        while job.poll() is None:
            if repaired and RESTART in log.read_text(encoding="utf-8"):
                machine(f"sudo rm -f '{fault}'")
            said.add(page_says(browser, -5))
            time.sleep(5)
    printed = log.read_text(encoding="utf-8")
    print(printed)
    if job.returncode:
        sys.exit("AIO's night failed")
    if printed.count(RESTART) != 1:
        problems.append(
            f"the night recorded {printed.count(RESTART)} restarts, not one"
        )
    if "BORG_MODE=backup\n" not in machine(
        "sudo docker inspect --format '{{range .Config.Env}}{{println .}}{{end}}' nextcloud-aio-borgbackup"
    ):
        problems.append("the backup container last did something else than a backup")
    if machine(STARTED) != before:
        problems.append("AIO's night restarted the Caddy front")
    if (HELD in printed) != (command == UPDATING):
        problems.append(f"the night «{name}» did not say as expected: {HELD}")
    return said


problems = []
image, channel = (
    machine(
        "sudo docker inspect --format '{{.Config.Image}}' nextcloud-aio-mastercontainer"
    )
    .strip()
    .rsplit(":", 1)
)
before = machine(STARTED)
fault = f"{machine(DATA).strip()}/install.failed"
with chromium() as browser:
    machine("sudo docker stop nextcloud-aio-apache")
    try:
        text = page_says(browser, shot="down")
        if DOWN not in text or COMMAND not in text or " hacia las " in text:
            problems.append(f"the suite held down by hand shows: {text}")
    finally:
        machine("sudo docker start nextcloud-aio-apache")
    wait_for_the_suite(10)

    began = datetime.now().astimezone() - timedelta(minutes=1)  # two clocks differ
    pinned = machine(f"grep -m 1 '^{image}@' /opt/aps-conecta/gestion/images.lock")
    release = pinned.strip().partition("@")[2]
    if (read := digest_of(os.environ["TAG"])) != release:
        problems.append(f"the server reads {read!r} for its own release, not {release}")
    ran, mark = images(), digest_of(channel) or release
    mark_failed(mark)
    said = night(browser, "repaired", True, UPDATING)
    wait_for_the_suite(2)
    if (now := images()) != ran:
        problems.append(f"the failed release's night changed the images: {ran} → {now}")
    if failed_mark() != mark:
        problems.append("the night lost the mark of the release that failed")
    hours = {
        hour for text in said for hour in re.findall(r"hacia las (\d\d:\d\d)", text)
    }
    if len(hours) != 1 or not all(MAINTENANCE in text for text in said if text):
        problems.append(f"the page of a night showed: {said}")
    for hour in hours:
        expected = machine(
            f"TZ=America/Santiago date --date @{int((began + USUAL).timestamp())} +%H:%M"
        ).strip()
        late = (
            datetime.strptime(hour, "%H:%M") - datetime.strptime(expected, "%H:%M")
        ).seconds
        if late > 6 * 60:
            problems.append(f"the page promised {hour}, and the night began at {began}")
    if machine(STATE):
        problems.append("the suite is back and the page's state stays")

    night(browser, "down", False)
    for shot, hours in (("failed", 0), ("failed-hours-later", 9)):
        text = page_says(browser, hours, shot)
        if FAILED not in text or COMMAND not in text or "avísale" not in text:
            problems.append(f"the suite that could not come back shows: {text}")
    machine("sudo docker restart nextcloud-aio-caddy")
    for _ in range(12):
        if FAILED in (text := page_says(browser)):
            break
        time.sleep(5)
    else:
        problems.append(f"the front started again without Nextcloud shows: {text}")
    machine(f"sudo rm '{fault}'")
    print(machine(COMMAND, "s\n"))
    wait_for_the_suite(5)
    for _ in range(12):  # cron.sh looks every 30 seconds
        if not machine(STATE):
            break
        time.sleep(10)
    else:
        problems.append("the suite was repaired and the page's state stays")
if problems:
    sys.exit("\n".join(problems))
release_before(os.environ["TAG"])
print(
    f"{suite} showed «{MAINTENANCE}» through a night that needed one restart, and «{FAILED}» with the command after one "
    "that stayed down; the suite came back with the command, no copy was restored, "
    "the server remembers its release with the last backup, and the night with the channel's release marked as failed "
    "updated nothing"
)
