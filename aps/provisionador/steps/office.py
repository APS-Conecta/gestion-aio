# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Office as in vanilla Nextcloud: Nextcloud's own Office entry, on for every staff member, creates and lists the
documents, and Euro-Office opens them by default. Its connector is the Suite manifest's fork, which the step ensures in
place of the copy AIO's Nextcloud container installs with the component (aps/keep-list.txt says why). Staff's browsers
reach Euro-Office at the suite's name; Nextcloud and Euro-Office reach each other inside the suite's network, as AIO
wires Collabora (apache's plain internal listener), so they never depend on its certificate."""

import json

from steps import apps, configure, differences, until

NAME = "Office con Euro-Office"
NEEDS = ("start",)
OFFICE, EUROOFFICE = (
    "office",
    "eurooffice",
)  # Nextcloud's Office entry, and Euro-Office's connector
WAIT = (
    5 * 60
)  # seconds: Euro-Office may still be starting once AIO reports its container running
ODF = json.dumps(dict.fromkeys(("odt", "ods", "odp"), True), separators=(",", ":"))
SETTINGS = {
    "apps": {
        OFFICE: {"enabled": "yes"},
        EUROOFFICE: {
            "enabled": "yes",
            # ODF opens and edits (lossy) in Euro-Office, as in old gestion; OOXML keeps the connector's default.
            "defFormats": ODF,
            "editFormats": ODF,
            # A document opens in the same tab, under the suite's top bar; either other value opens a new tab.
            "sameTab": "true",
            "enableSharing": "false",
            "DocumentServerInternalUrl": "http://nextcloud-aio-eurooffice/",
            "StorageUrl": "http://nextcloud-aio-apache.nextcloud-aio:23973/",
        },
    }
}
SILENT = (
    "Euro-Office no responde a Nextcloud. Presiona «Reintentar» en unos minutos; si vuelve a ocurrir, contacta "
    "a APS Conecta."
)


def run(context):
    if failed := apps.ensure(context, EUROOFFICE):
        return failed
    context.suite.occ("app:enable", OFFICE)
    wrong = configure(context.suite, SETTINGS)
    if wrong:
        return wrong
    return [] if until(context.suite.eurooffice_answers, bool, WAIT) else [SILENT]


def check(context):
    return differences(context.suite, SETTINGS)
