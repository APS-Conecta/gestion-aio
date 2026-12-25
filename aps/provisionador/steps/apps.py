# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The suite's apps, as the Suite manifest (apps.json) lists them: every default app, and the optional apps the operator
ticked on «Revisar». The apps of the components (Talk, Euro-Office, the antivirus, full-text search) are AIO's, which
installs them with each component's switch, but for full-text search's files provider and Euro-Office's connector: the
manifest's forks replace AIO's store copies (aps/keep-list.txt says why).

An own or fork app is enabled from the code our Nextcloud image carries, at the tag aps/pins.json pins: the image's
start installs or moves each one, so no app comes from GitHub here. A store app comes from Nextcloud's open app store, as
in vanilla Nextcloud.

An app that fails to install or move is named with its reason while every other app installs or moves; «Reintentar»
does again what failed.
Deck, Notes and Tasks, which AIO's startup apps added before the bootstrap left them out (gestion-aio#296), go once per
server, by Nextcloud's own removal, data and all; the record keeps that they went, so one an administrator installs
later stays, as those a restored copy brings do.
A step that configures an app gets it through `ensure`, not by needing this step, so another app's failure never holds
it back.
"""

import json
from pathlib import Path

from suite import Unreachable

import steps

NAME = "Aplicaciones"
NEEDS = ("start",)
MANIFEST = json.loads(
    (Path(__file__).resolve().parents[1] / "apps.json").read_text(encoding="utf-8")
)
BY_ID = {app["id"]: app for app in MANIFEST}


OPTIONAL = {app["id"] for app in MANIFEST if app.get("optional")}
STORE = [
    app["id"] for app in MANIFEST if app["source"] == "store"
]  # the store apps, in the manifest's order
UNCHOSEN = [
    {"id": "deck", "name": "Deck"},
    {"id": "notes", "name": "Notas"},
    {"id": "tasks", "name": "Tareas"},
]  # AIO's startup apps the suite never chose, as the manifest would list them
KIND = "removed_startup_apps"  # in the record: that UNCHOSEN went from this server
FAILED = "«{}»: {}"  # an app's name and why it did not install
DISABLED = (
    "Estas aplicaciones no están activadas en Nextcloud: {}. Presiona «Reintentar»; si vuelve a ocurrir, "
    "contacta a APS Conecta."
)


def chosen(context):
    """Every default app and the optional ones the operator ticked, in the manifest's order."""
    return [
        app
        for app in MANIFEST
        if app["id"] not in OPTIONAL or app["id"] in context.optional
    ]


def enabled(suite):
    return {
        app
        for app, values in json.loads(suite.occ("config:list"))["apps"].items()
        if values.get("enabled") == "yes"
    }


def failures(wanted, act):
    """`act` on each of the wanted apps in turn; the «name»: reason of each that failed, while every other goes on."""
    reasons = []
    for app in wanted:
        try:
            act(app)
        except Unreachable as failure:
            reasons.append(FAILED.format(app["name"], failure))
    return reasons


def install_missing(context, wanted):
    """Enable each of the wanted apps that is not enabled yet: a store app as `occ app:enable` downloads it, an own or
    fork app from the code the image carries; the «name»: reason of each that failed."""
    suite = context.suite
    on = enabled(suite)
    return failures(
        [app for app in wanted if app["id"] not in on],
        lambda app: suite.occ("app:enable", app["id"]),
    )


def ensure(context, *wanted):
    """For a step that configures apps: these apps, a manifest app by its id and an app outside the manifest by its own
    record, as the manifest would list it, installed as this step installs them if they are missing; the «name»: reason
    of each that failed, none when they are installed."""
    return install_missing(
        context, [BY_ID[app] if isinstance(app, str) else app for app in wanted]
    )


def remove_unchosen(context):
    """UNCHOSEN removed, as `occ app:remove` without --keep-data removes an app with its data, unless the record says they
    went; the «name»: reason of each that failed, and the record keeps that they went once none did."""
    if KIND in steps.records(context):
        return []
    listed = json.loads(context.suite.occ("app:list", "--output=json"))
    held = [
        a
        for a in UNCHOSEN
        if a["id"] in {**listed["enabled"], **listed["disabled"]}
        and not context.restored
    ]
    reasons = failures(held, lambda app: context.suite.occ("app:remove", app["id"]))
    return steps.record(context, KIND, {"apps": [a["id"] for a in UNCHOSEN]}, reasons)


def run(context):
    reasons = install_missing(context, chosen(context))
    reasons += remove_unchosen(context)
    context.suite.browser_texts()  # an app the theme overrides texts of may be new
    return reasons


def check(context):
    on = enabled(context.suite)
    off = [app["name"] for app in chosen(context) if app["id"] not in on]
    return [DISABLED.format(", ".join(off))] if off else []
