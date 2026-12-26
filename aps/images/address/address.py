# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The address container: every 10 minutes it publishes the server's inside address at the claimed name, through the
name service, with the claim's credential, which AIO passes it as it does to Caddy. It runs on the host's network, so
the default route's source is the server's own address. Without a claim there is nothing to publish. Each publish logs
whether it held, which AIO reads (php/src/Controller/ApsSuiteController.php); what goes wrong is logged without the claim
and tried again at the next tick."""

import json
import os
import socket
import sys
import time
import urllib.request

EVERY = 10 * 60  # seconds


def inside_address():
    """The address other machines on the network reach this server by: the default route's source."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))  # TEST-NET-1: a route lookup, no packet is sent
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def once(claim, address):
    """Point the claimed name at `address`; nothing without a claim, for AIO passes a secret nobody set as random text."""
    url = claim.get("ACMEDNS_SERVER_URL", "")
    if "://" not in url:
        return
    try:
        request = urllib.request.Request(
            url + "/address",
            data=json.dumps({"address": address}).encode(),
            method="POST",
            headers={
                "Content-Type": "application/json",
                "User-Agent": "aps-conecta-gestion",
                "X-Api-User": claim["ACMEDNS_USERNAME"],
                "X-Api-Key": claim["ACMEDNS_PASSWORD"],
            },
        )
        urllib.request.urlopen(request, timeout=30).close()
        print("address published", file=sys.stderr, flush=True)
    except Exception as error:  # noqa: BLE001 any failure waits for the next tick
        # HTTPError and URLError name the status or the reason; another error's text may name the credential.
        reason = error if isinstance(error, OSError) else type(error).__name__
        print(f"address not published: {reason}", file=sys.stderr, flush=True)


if __name__ == "__main__":
    while True:
        once(os.environ, inside_address())
        time.sleep(EVERY)
