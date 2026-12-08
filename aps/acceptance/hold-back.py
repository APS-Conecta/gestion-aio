# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The upgrade path's one app held back (run.sh runs it on the VM as root before the upgrade: sudo python3 - <app id>):
the previous release installed that own or fork app at its newest admitted App release, and it goes back to the App
release published before that one, the next in GitHub's releases feed (a page: GitHub's API limits the address a runner
shares), through the installed Provisionador's own install: the lock file names that tag, so the install proves it,
unpacks it, has Nextcloud enable it, which refuses a release it does not admit, and records it.
Both installs of one run take the newest App releases minutes apart; without this the upgrade would find nothing newer
to move to. Prints {"app", "held", "newest"} as JSON, the tag it went back to and the one the previous release locked,
for 18-upgrade to find the app at the newer one after the upgrade."""

import json
import sys
import xml.etree.ElementTree as ET
from types import SimpleNamespace

ATOM = "{http://www.w3.org/2005/Atom}"  # the releases feed's namespace
# The installed bundle's Provisionador: the previous release's.
sys.path[:0] = ["/opt/aps-conecta/gestion/provisionador"]
from steps import apps

import provisionador

app = apps.BY_ID[sys.argv[1]]
context = SimpleNamespace(
    suite=provisionador.Suite(provisionador.SERVICES), folder=provisionador.STATE_DIR
)
lock = apps.read_lock(context)
newest = lock[app["id"]]
feed = ET.fromstring(
    context.suite.download(
        f"https://github.com/{app['repo']}/releases.atom", "releases.atom"
    )
)
# Newest first, each entry linking to its release's page, .../releases/tag/<tag>.
tags = [
    entry.find(f"{ATOM}link").get("href").rsplit("/", 1)[1]
    for entry in feed.iter(f"{ATOM}entry")
]
held = tags[tags.index(newest) + 1]
lock[app["id"]] = held
# The lock names the tag, so the install looks up no newest release and needs no Nextcloud version.
apps.install(context, app, lock, None)
print(json.dumps({"app": app["id"], "held": held, "newest": newest}))
