# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Let's Encrypt's refusal of a name's certificate budget, as Caddy's log tells it: the
duplicate-certificate limit — five certificates for one exact name per 168 hours — answers a claim with
HTTP 429 rateLimited naming when the window opens again. 17-install reads Caddy's log while it waits for
the suite's certificate, so a spent budget fails the check in minutes with the reason, not as a TLS alert
once the wait is over (#219)."""

import json
import re

RETRY_AFTER = re.compile(r"retry after (\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} UTC)")


def refusal(log):
    """The refused name and when its window opens, as Caddy's log tells it, or None: only a certificate
    Caddy could not obtain because of a rate limit counts; the log's other lines never do."""
    for line in log.splitlines():
        start = line.find("{")
        if start < 0:
            continue
        try:
            entry = json.loads(line[start:])
        except ValueError:
            continue
        if entry.get("msg") != "could not get certificate from issuer":
            continue
        error = entry.get("error", "")
        when = (
            RETRY_AFTER.search(error)
            if "rateLimited" in error and "too many certificates" in error
            else None
        )
        if when and entry.get("identifier"):
            return entry["identifier"], when.group(1)
    return None
