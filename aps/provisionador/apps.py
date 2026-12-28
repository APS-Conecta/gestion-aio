# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The suite's apps, as the pin file (aps/pins.json) lists them: every default app, and the optional apps the operator
ticked on «Revisar». The suite app installs them, as the first of its steps («Pasos de la suite», steps/suite_steps.py),
updates the store's every night and installs, that night, a default app a release adds. The apps of the components (Talk,
Euro-Office, the antivirus, full-text search) are AIO's, which installs them with each component's switch, but for
full-text search's files provider and Euro-Office's connector: the pin file's forks replace AIO's store copies
(aps/keep-list.txt says why).
"""

import json
from pathlib import Path

from suite import Unreachable

PINNED = json.loads(
    (Path(__file__).resolve().parents[1] / "pins.json").read_text(encoding="utf-8")
)
IA = next(app for app in PINNED if app.get("ai"))  # its own step installs it
APPS = [app for app in PINNED if app is not IA]
OPTIONAL = {app["id"] for app in APPS if app.get("optional")}
FAILED = "«{}»: {}"  # an app's name and why it did not install


def chosen(context):
    """Every default app and the optional ones the operator ticked, in the pin file's order."""
    return [
        app
        for app in APPS
        if app["id"] not in OPTIONAL or app["id"] in context.optional
    ]


def enabled(suite):
    """The apps that are on: enabled for anyone, so one an administrator limited to a group is on, as the suite app
    counts it too (aps/suite/lib/Migration/Settings.php, `appEnabled`)."""
    return {
        app
        for app, values in json.loads(suite.occ("config:list"))["apps"].items()
        if values.get("enabled", "no") != "no"
    }


def ensure(context, *wanted):
    """For «IA», which an operator may turn on once the suite app's steps ran: these apps, each as the pin
    file lists an app, enabled if they are off; the «name»: reason of each that failed, while every other goes on."""
    on, reasons = enabled(context.suite), []
    for app in wanted:
        try:
            if app["id"] not in on:
                context.suite.occ("app:enable", app["id"])
        except Unreachable as failure:
            reasons.append(FAILED.format(app["name"], failure))
    return reasons
