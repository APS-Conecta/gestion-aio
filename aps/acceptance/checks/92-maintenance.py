#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Caddy front keeps answering through AIO's night. With the suite held down, its address shows the branded
«En mantenimiento» page, and once its window has passed, «La suite no pudo volver a iniciar» and the next step. AIO's
own night (its backup job, which stops and starts the suite) leaves the front running, the same container since before
it, and the address answers the page while the suite is stopped. Neither page says «Nextcloud»."""

import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from browser import chromium, machine, suite_name, tls

evidence = Path(os.environ["EVIDENCE"])
name = suite_name()
suite = f"https://{name}"
NIGHT = "sudo docker exec --env DAILY_BACKUP=1 --env START_CONTAINERS=1 nextcloud-aio-mastercontainer /daily-backup.sh"
MAINTENANCE = "En mantenimiento"
FAILED = "La suite no pudo volver a iniciar"
STARTED = "sudo docker inspect --format '{{.State.StartedAt}}' nextcloud-aio-caddy"


def answer():
    """The address's status and page, or None while nothing answers."""
    try:
        with urllib.request.urlopen(suite, context=tls(), timeout=20) as page:
            return page.status, page.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode()
    except OSError:
        return None


def wait_for_the_suite(minutes):
    for _ in range(minutes * 6):
        found = answer()
        if found and found[0] < 500:
            return
        time.sleep(10)
    sys.exit(f"{suite} does not answer the suite within {minutes} minutes")


def shown(page):
    return page.inner_text("body")


def wrong(text, kind):
    return (
        [] if "nextcloud" not in text.lower() else [f"the {kind} page says «Nextcloud»"]
    )


problems = []
before = machine(STARTED)
with chromium() as browser:
    machine("sudo docker stop nextcloud-aio-apache")
    try:
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        page.clock.install()
        page.goto(suite)
        page.wait_for_selector("h1:visible")
        text = shown(page)
        page.screenshot(path=evidence / "maintenance.png")
        problems += wrong(text, "maintenance")
        if MAINTENANCE not in text or " hacia las " not in text:
            problems.append(f"the first page lacks «{MAINTENANCE}» and its return time")
        page.clock.fast_forward("01:00:00")
        page.wait_for_selector("#failed:visible")
        text = shown(page)
        page.screenshot(path=evidence / "failed.png")
        problems += wrong(text, "failed")
        if FAILED not in text or ":8080" not in page.inner_html("#aio"):
            problems.append(
                f"the page after the window lacks «{FAILED}» and AIO's address"
            )
        # A new tab starts its own window, so a visit hours later still shows the maintenance page.
        later = context.new_page()
        later.clock.install(time=datetime.now() + timedelta(hours=2))
        later.goto(suite)
        later.wait_for_selector("h1:visible")
        text = shown(later)
        if MAINTENANCE not in text or FAILED in text:
            problems.append(
                f"a new tab hours later lacks «{MAINTENANCE}» or shows «{FAILED}»"
            )
    finally:
        machine("sudo docker start nextcloud-aio-apache")
    wait_for_the_suite(10)

# AIO's night, with the address polled while it stops and starts the suite.
night = subprocess.Popen([os.environ["MACHINE"], NIGHT])
saw = False
while night.poll() is None:
    found = answer()
    saw = saw or bool(found and found[0] >= 500 and MAINTENANCE in found[1])
    time.sleep(5)
if night.returncode:
    sys.exit("AIO's night failed")
if not saw:
    problems.append(f"the address never showed «{MAINTENANCE}» during AIO's night")
if machine(STARTED) != before:
    problems.append("AIO's night restarted the Caddy front")
wait_for_the_suite(15)
if problems:
    sys.exit("\n".join(problems))
print(
    f"{suite} showed «{MAINTENANCE}» during AIO's night and «{FAILED}» past its window; the front never restarted"
)
