# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The unified-search requests a page sends, as 80-search records them: each one's start time, status and end time,
told apart as «no answer» (the search stalled) or answered (the results section never rendered) (#223). Pure, so
the gates unit-test it without Playwright."""

import time


def asked_request(asked, request):
    """Record a unified-search request with its start time; any other request is left out."""
    if "/search/providers/" in request.url:
        asked.setdefault(request, [time.monotonic(), None, None])


def answered(asked, response):
    """Record the status and time to answer of a recorded unified-search request."""
    if response.request in asked:
        asked[response.request][1:] = [response.status, time.monotonic()]


def report(asked):
    """Each unified-search request with its status and time to answer, or «no answer»."""
    return [
        f"{request.url.split('/search/providers/')[1].split('/')[0]}: "
        + (f"{status} in {end - start:.1f} s" if status else "no answer")
        for request, (start, status, end) in asked.items()
    ] or ["no request sent"]


def verdict(asked):
    """Why the results section did not show: the search stalled, or every request answered."""
    if asked and all(status for _, status, _ in asked.values()):
        return "the results section never rendered"
    return "the search stalled"
