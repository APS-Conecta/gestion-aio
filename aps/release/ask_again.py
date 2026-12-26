# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tells a request that a service refused or dropped from one that it answered."""

import urllib.error


def ask_again(error):
    """Whether urllib's `error` is a refusal or a cut connection (429, 5xx, no answer). The script then says on stderr,
    in a line that starts with a letter, that the service «did not answer»: retry-refused.sh runs it again on those
    words."""
    return (
        not isinstance(error, urllib.error.HTTPError)
        or error.code == 429
        or error.code >= 500
    )
