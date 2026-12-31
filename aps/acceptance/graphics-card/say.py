#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The card's side of a release's test on a real graphics card (#771): writes in the private repository's contents, under
the release's $ID, that the run started or how it ended ($OUTCOME) with what the test said (run.sh), for release.sh.
Python's own library alone, for the machine has nothing else when the run starts.
Usage: ID=<id> GH_TOKEN=<token> [OUTCOME=<outcome>] say.py started|ended"""

import base64
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

TRIES, PAUSE = 5, 10  # seconds between tries

env, moment = os.environ, sys.argv[1]
said = Path(env["RUNNER_TEMP"], "graphics-card.txt")
repository = env["GITHUB_REPOSITORY"]
result = {
    "outcome": env.get("OUTCOME", ""),
    "run": f"{env['GITHUB_SERVER_URL']}/{repository}/actions/runs/{env['GITHUB_RUN_ID']}",
    "said": said.read_text("utf-8") if said.exists() else "",
}
request = urllib.request.Request(
    f"{env['GITHUB_API_URL']}/repos/{repository}/contents/results/{env['ID']}/{moment}.json",
    data=json.dumps(
        {
            "message": f"{moment}: {env['ID']}",
            "content": base64.b64encode(json.dumps(result).encode()).decode(),
        }
    ).encode(),
    method="PUT",
    headers={"Authorization": f"Bearer {env['GH_TOKEN']}"},
)
for left in reversed(range(TRIES)):
    try:
        urllib.request.urlopen(request, timeout=30).close()
        break
    except OSError as error:
        if not left:
            sys.exit(f"the result was not written: {error}")
        time.sleep(PAUSE)
