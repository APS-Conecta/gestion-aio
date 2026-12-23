# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The address container: every 10 minutes it publishes the server's inside address at the name the claim in its
volume holds, through the name service. It runs on the host's network, so the default route's source is the
server's own address. Until the Provisionador hands over a claim there is nothing to publish; a refusal or an
outage is logged without the claim and tried again at the next tick."""

import json
import os
import socket
import sys
import time
import urllib.request
from pathlib import Path

CLAIM = Path(os.environ.get("ADDRESS_CLAIM", "/data/claim.json"))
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
    """Point the claimed name at `address`; nothing before the claim."""
    try:
        held = json.loads(claim.read_text(encoding="utf-8"))
        request = urllib.request.Request(
            held["url"] + "/address",
            data=json.dumps({"address": address}).encode(),
            method="POST",
            headers={
                "Content-Type": "application/json",
                "User-Agent": "aps-conecta-gestion",
                "X-Api-User": held["username"],
                "X-Api-Key": held["password"],
            },
        )
        urllib.request.urlopen(request, timeout=30).close()
    except FileNotFoundError:
        pass
    except (
        OSError
    ) as error:  # HTTPError and URLError name the status or the reason, never the claim
        print(f"address not published: {error}", file=sys.stderr, flush=True)


if __name__ == "__main__":
    while True:
        once(CLAIM, inside_address())
        time.sleep(EVERY)
