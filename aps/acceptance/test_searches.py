# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""80-search's record of the page's unified-search requests: what its failure prints and which verdict it gives (#223)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import searches


class Fake:
    """A request or response stand-in: hashable like Playwright's request, with the fields the record reads."""

    def __init__(self, **fields):
        self.__dict__.update(fields)


BASE = "https://x/ocs/v2.php/search/providers/"
FULLTEXT = Fake(url=f"{BASE}fulltextsearch/search?term=x")
FILES = Fake(url=f"{BASE}files/search?term=x")


class SearchesTest(unittest.TestCase):
    def test_nothing_recorded_is_a_stall(self):
        self.assertEqual(searches.report({}), ["no request sent"])
        self.assertEqual(searches.verdict({}), "the search stalled")

    def test_unanswered_request_is_no_answer(self):
        asked = {FULLTEXT: [10.0, None, None]}
        self.assertEqual(searches.report(asked), ["fulltextsearch: no answer"])
        self.assertEqual(searches.verdict(asked), "the search stalled")

    def test_all_answered_means_the_section_never_rendered(self):
        asked = {FULLTEXT: [10.0, 200, 11.5], FILES: [10.0, 200, 10.2]}
        self.assertEqual(
            searches.report(asked),
            ["fulltextsearch: 200 in 1.5 s", "files: 200 in 0.2 s"],
        )
        self.assertEqual(searches.verdict(asked), "the results section never rendered")

    def test_one_unanswered_among_answered_is_a_stall(self):
        asked = {FULLTEXT: [10.0, None, None], FILES: [10.0, 200, 10.2]}
        self.assertEqual(searches.verdict(asked), "the search stalled")

    def test_only_unified_search_requests_are_recorded(self):
        asked = {}
        searches.asked_request(asked, Fake(url="https://x/index.php/apps/files"))
        self.assertEqual(asked, {})
        searches.asked_request(asked, FULLTEXT)
        self.assertEqual(list(asked), [FULLTEXT])

    def test_a_response_to_an_unrecorded_request_changes_nothing(self):
        asked = {FULLTEXT: [10.0, None, None]}
        searches.answered(asked, Fake(request=FILES, status=200))
        self.assertEqual(asked, {FULLTEXT: [10.0, None, None]})

    def test_a_response_to_a_recorded_request_sets_status(self):
        asked = {FULLTEXT: [10.0, None, None]}
        searches.answered(asked, Fake(request=FULLTEXT, status=200))
        self.assertEqual(asked[FULLTEXT][1], 200)


if __name__ == "__main__":
    unittest.main()
