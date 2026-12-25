#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«sudo aps-conecta abrir» on the installed server, with the usual web ports taken by another program: from another
computer's browser, the link under the suite's name opens AIO's login with no certificate warning and the passphrase
enters, with the suite running and with it stopped, its Caddy front too, and the page says the server's graphics card is
in use; the link with the server's address opens the login. Its stop button leaves a Nextcloud that updates itself
alone. Without the secret the port hangs up, and the secret is in no log, argument or process on the server. A second
opening and «cerrar» leave nothing that answers, and neither does an opening whose command was killed once its time is
up: the one minute this check gives it in place of the 30, for a check cannot wait that long."""

import http.client
import os
import ssl
import subprocess
import sys
import time
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]
from browser import aio_certificate, aio_config, chromium, machine, suite_name

from command import (
    COMMAND,
    MASTER,
    PAGE,
    answers_at,
    enter,
    expect,
    nextcloud_updating,
    open_page,
    run,
    visit,
)

ADDRESS = os.environ["ADDRESS"]
CARD = "La aceleración por hardware está activada con el dispositivo /dev/dri."  # run.sh's stand-in for one
USUAL = (81, 3000, 5000, 8000, 8081, 8082, 8088, 8181, 8443, 8888, 9000, 9090, 9443)
HOLDER = f"""import socket, time
held = []
for port in {USUAL}:
    try:
        held.append(socket.create_server(('0.0.0.0', port)))
    except OSError:
        pass  # the suite holds it already
time.sleep(3600)"""
STOP = f"sudo docker exec --user www-data {MASTER} php /var/www/docker-aio/php/src/Cron/StopContainers.php"
# The installed launcher and the image's own command, whose page lasts one minute.
SHORT = f"""sudo docker exec {MASTER} sed 's/^PAGE_MINUTES=30$/PAGE_MINUTES=1/' /aps/aps-conecta.sh > /tmp/short.sh
grep -qx PAGE_MINUTES=1 /tmp/short.sh && chmod +x /tmp/short.sh
sed 's|--entrypoint |--volume /tmp/short.sh:/aps/aps-conecta.sh:ro --entrypoint |' /usr/local/sbin/aps-conecta > /tmp/launcher.sh
grep -q /tmp/short.sh /tmp/launcher.sh"""

name, passphrase = suite_name(), aio_config()["password"]


def enters(link, stop_refused=False):
    """The link opens AIO's login in a browser that trusts the suite's roots alone, and the passphrase enters; then the
    stop button only says that the suite updates, when `stop_refused`."""
    with chromium() as browser:
        page = browser.new_page(locale="es-CL")
        enter(page, link, passphrase)
        if CARD not in page.content():
            sys.exit(f"AIO's page does not say «{CARD}»")
        if stop_refused:
            page.click("form[action='api/docker/stop'] input[type=submit]")
            page.frame_locator("#overlay-log").get_by_text(
                "La suite se está actualizando"
            ).wait_for(timeout=60_000)


def hangs_up(link):
    """Without its secret, the page's port ends each request with no answer at all."""
    context = ssl.create_default_context()
    context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
    for path in ("/", "/login", "/containers", link.path[:-4] + "AAAA"):
        client = http.client.HTTPSConnection(
            link.hostname, link.port, context=context, timeout=30
        )
        try:
            client.request("GET", path)
            sys.exit(
                f"without the secret the port answered {client.getresponse().status}"
            )
        except http.client.RemoteDisconnected:
            pass
        finally:
            client.close()


def closed(port, how):
    if answers_at(port):
        sys.exit(f"{how}, AIO's page still answers")


machine(f'sudo systemd-run --quiet --unit aps-check-ports python3 -c "{HOLDER}"')
try:
    links = open_page()
    link = links[name]
    if link.port in USUAL or set(links) != {name, ADDRESS, "localhost"}:
        sys.exit(f"the page is on port {link.port}, with links for {sorted(links)}")
    hangs_up(link)
    enters(link)
    with nextcloud_updating():
        enters(link, stop_refused=True)
    if not machine("sudo docker ps --quiet --filter name=^nextcloud-aio-nextcloud$"):
        sys.exit("AIO's page stopped a Nextcloud that updates itself")
    with chromium(pinned=[aio_certificate(f"{ADDRESS}:{link.port}")]) as browser:
        page = browser.new_page(locale="es-CL")
        visit(page, links[ADDRESS])
        page.wait_for_selector("#master-password")
    # What the server keeps or shows of it while the page is open.
    kept = machine(
        f"sudo journalctl --boot --no-pager; sudo docker logs {MASTER} 2>&1; sudo docker inspect {PAGE}; ps axww"
    )
    if link.path[1:] in kept:
        sys.exit(
            "the server keeps the link's secret in a log, an argument or a process"
        )
    again = open_page()[name]
    if again.port != link.port:
        closed(link.port, "after a second opening")
    expect(*run(f"{COMMAND} cerrar"), 0, "La página de AIO está cerrada.")
    closed(again.port, "after «cerrar»")
finally:
    machine("sudo systemctl stop aps-check-ports")
print("AIO's page opens and closes with the suite running")

try:
    machine(f"{STOP} && sudo docker stop nextcloud-aio-caddy")
    link = open_page()[name]
    enters(link)
    expect(*run(f"{COMMAND} cerrar"), 0, "La página de AIO está cerrada.")
    closed(link.port, "after «cerrar»")
finally:
    expect(*run(COMMAND, "s\n"), 0, "La suite volvió a responder.")
print("AIO's page opens with the suite and its Caddy front stopped")

# The command dies while it works: its page ends at its time all the same. What it says stays unprinted.
machine(SHORT)
with subprocess.Popen(
    [os.environ["MACHINE"], "sudo bash /tmp/launcher.sh abrir"],
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
) as command:
    RUNNING = f"sudo docker ps --quiet --filter name=^{PAGE}$"
    deadline = time.monotonic() + 60
    while not machine(RUNNING):
        if time.monotonic() > deadline:
            sys.exit("the page did not open within a minute")
        time.sleep(0.2)
    started = time.monotonic()
    machine("sudo docker kill aps-conecta-command > /dev/null 2>&1 || true")
    command.kill()
port = int(
    machine(
        f"sudo docker inspect --format '{{{{range .Config.Env}}}}{{{{println .}}}}{{{{end}}}}' {PAGE}"
        " | sed -n 's/^APS_PORT=//p'"
    )
)
while not answers_at(port):  # Caddy may still be starting
    if time.monotonic() > started + 40:
        sys.exit("the page did not outlive its command")
    time.sleep(0.2)
while answers_at(port) or machine(RUNNING):
    if time.monotonic() > started + 120:
        sys.exit("the page is still open two minutes after it opened for one")
    time.sleep(2)
print("AIO's page closes by itself, with its command killed")
