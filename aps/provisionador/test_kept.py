# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Restaurar una copia» on a server where an uninstall set the copies aside, through the wizard's HTTP API over the fake
suite: it finds them by itself and opens them with the key beside them, which no answer, state or journal tells."""

import contextlib
import io
import json
from typing import ClassVar

import copies
from suite import FakeSuite
from test_provisionador import RestoreTest

import provisionador

KEPT = "/srv/aps-conecta/conservado-2026-12-27-los-castanos/copias"
OF = "Centro de Salud Familiar Los Castaños, 27 de diciembre de 2026, 13:40"
SYSTEM = FakeSuite.SYSTEM_DISK["id"]


class KeptCopies(RestoreTest):
    PLACE: ClassVar[dict] = {"kept": KEPT}

    def new_server(self, old=None):
        super().new_server(old)
        self.suite.found_disks[1:] = []  # as many servers: the system's disk alone
        self.suite.kept = {KEPT: (OF, self.KEY)}
        self.suite.copies_folders[KEPT] = self.suite.copies_folders.pop("copias")
        self.suite.copies["copies"] = [[self.ARCHIVE, 10**9]]

    def look(self, **changed):
        asked = {"place": self.PLACE, **changed}
        return self.browser.request("POST", "/api/copies", asked)

    def ask(self, **changed):
        """The restore as the page asks for it there: with no key, nor a word on another server."""
        asked = {"key": None, "files": SYSTEM, "place": self.PLACE}
        return super().ask(**{**asked, "old_server_off": None, **changed})

    def test_the_kept_copies_are_offered_with_their_centre_and_date_and_opened_with_their_key(
        self,
    ):
        status, body = self.browser.get("/api/copies")
        self.assertEqual((status, body["kept"]), (200, [{"folder": KEPT, "of": OF}]))
        status, body = self.look()
        self.assertEqual((status, len(body["copies"])), (200, 1), body)
        folder = str(self.suite.copies_folders[KEPT])
        self.assertEqual(self.suite.aio_tested, [(folder, self.KEY)])

    def test_they_come_back_on_the_one_disk_of_the_server_and_the_next_copy_goes_elsewhere(
        self,
    ):
        self.restored()
        self.assertEqual([key for _, key, _ in self.suite.restores], [self.KEY])
        self.suite.apps["aps_suite"] = {"teams": "[]"}
        self.assertEqual(self.address()[0], 200)
        self.assertEqual(self.install()[0], 202)
        self.until("done")
        self.assertEqual(self.suite.claims, ["999001"])
        folder = "/var/backups/aps-conecta"
        self.assertEqual(
            (self.suite.backup, self.suite.tested), ((folder, "06:00"), [folder])
        )
        self.assertIsNone(self.suite.repository, "a repository of its own")

    def test_the_folder_typed_by_hand_with_its_key_comes_back_too(self):
        """As LEEME.txt says; the word on the old server is then asked for."""
        typed = {"place": {"folder": f"{KEPT}/"}, "key": self.KEY}
        self.suite.copies_folders[f"{KEPT}/"] = self.suite.copies_folders[KEPT]
        self.refused(provisionador.OLD_SERVER, **typed)
        self.restored(**typed, old_server_off=True)

    def test_other_copies_of_the_files_own_disk_are_still_refused(self):
        self.suite.copies_folders["/srv/copias"] = self.suite.copies_folders[KEPT]
        place = {"folder": "/srv/copias"}
        self.refused(copies.SAME_DRIVE, place=place, key=self.KEY, old_server_off=True)

    def test_only_what_the_server_found_is_opened_without_a_key(self):
        for folder in ("/srv/copias", f"{KEPT}/../copias", KEPT[1:]):
            status, body = self.look(place={"kept": folder})
            self.assertEqual((status, body), (400, {"error": copies.KEPT_GONE}))
        self.assertEqual(self.look(place={"kept": 3})[1], {"error": copies.NO_PLACE})
        self.assertEqual(self.suite.viewed, [])

    def test_a_key_that_is_missing_or_does_not_open_them_says_where_to_type_the_right_one(
        self,
    ):
        for key in ("", "\n", "la-de-otra-instalacion"):
            self.suite.kept[KEPT] = (OF, key)
            status, body = self.look()
            self.assertEqual(
                (status, body), (400, {"error": copies.KEPT_KEY.format(KEPT)}), key
            )

    def test_the_address_that_somebody_else_took_meanwhile_is_told(self):
        self.restored()
        self.suite.in_use.add("999001")
        status, body = self.address()
        self.assertEqual(
            (status, "está en uso por otra" in body["error"]), (409, True), body
        )

    def test_the_key_is_in_no_answer_state_or_journal(self):
        said = io.StringIO()
        with contextlib.redirect_stderr(said), contextlib.redirect_stdout(said):
            answers = [self.browser.get("/api/copies"), self.look(), self.restored()]
            answers.append(self.browser.get("/api/state"))
        held = [f.read_text() for f in self.state.rglob("*") if f.is_file()]
        self.assertTrue(held)
        for text in (said.getvalue(), json.dumps(answers), *held):
            self.assertNotIn(self.KEY, text)
