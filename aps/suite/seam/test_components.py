# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Seam 2 of the Components (test_seam.py): an administrator turns Talk, Euro-Office, the antivirus and the search on or
off in «Administración de la suite», and AIO, here a stand-in, applies it by night."""

import json
import secrets
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler

import test_seam
from playwright.sync_api import expect
from test_seam import SETTINGS, listening

NAMES = {
    "talk": "Talk",
    "eurooffice": "Euro-Office",
    "clamav": "Antivirus",
    "fulltextsearch": "Búsqueda de texto completo",
}
OFF, ON = ("{} {} a partir de la próxima ventana nocturna.".format(did, "{}") for did in ("Apagó", "Encendió"))  # fmt: skip
UNCHANGED = "No se pudo cambiar la configuración de AIO."
TOO_SMALL = "Este servidor tiene 5 GiB de memoria y este componente necesita uno con al menos 6 GiB."


class ComponentsSeam(test_seam.PlacePage):
    """The four Components, all on as the install leaves them until a test says otherwise."""

    def setUp(self):
        super().setUp()
        self.components = {
            name: {"on": True, "chosen": True, "refused": None} for name in NAMES
        }
        self.asked = []  # each change AIO was asked for
        self.occ("config:system:set", "default_timezone", "--value=UTC")

    @contextmanager
    def aio(self, **settings):
        """AIO's settings route, which keeps a Component's choice for the night (php/src/Data/ApsComponents.php)."""
        seam, answer = self, {**SETTINGS, **settings, "components": self.components}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.reply(200)

            def do_POST(self):
                length = int(self.headers["Content-Length"])
                ((name, on),) = json.loads(self.rfile.read(length)).items()
                seam.asked.append({name: on})
                if answer["daily_backup"]:
                    seam.components[name]["chosen"] = on
                self.reply(200 if answer["daily_backup"] else 400)

            def reply(self, status):
                right = self.headers.get("X-APS-Token") == seam.aio_token
                body = json.dumps(answer).encode() if right else b""
                self.send_response(status if right else 401)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        with listening(self.aio_address, Handler):
            yield

    def night(self):
        """AIO turns its switches to what was chosen, as the night does while the suite is stopped."""
        for component in self.components.values():
            component["on"] = component["chosen"]

    def choose(self, component, enabled, user="admin"):
        """The place's switch for one Component, as its page asks for it."""
        return self.place(
            user, "components", "--request", "PUT",
            "--data", f"component={component}", "--data", f"enabled={enabled}",
        )  # fmt: skip

    def shown(self, answer):
        """Each Component that is not simply on, as (whether it is on, whether it will be after the night)."""
        self.assertEqual(200, answer[0], answer)
        self.assertEqual(list(NAMES), [each["id"] for each in answer[1]])
        return {
            each["id"]: (each["on"], each["chosen"])
            for each in answer[1]
            if not (each["on"] and each["chosen"])
        }

    def test_a_change_waits_for_the_night_and_leaves_one_history_and_one_audit_line(
        self,
    ):
        self.occ("aps_suite:steps")
        self.record_audit()
        name = f"Administradora {secrets.token_hex(4)}"
        admin = self.staff("--group", "admin", "--display-name", name)
        with self.aio():
            self.assertEqual({}, self.shown(self.place(admin, "components")))
            for _ in range(2):  # the second changes nothing and is not recorded
                waits = self.shown(self.choose("talk", "false", admin))
                self.assertEqual({"talk": (True, False)}, waits)
            self.night()
            self.assertEqual(
                {"talk": (False, False)}, self.shown(self.place(admin, "components"))
            )
            self.assertEqual(
                {"talk": (False, True)}, self.shown(self.choose("talk", "true", admin))
            )
        self.assertEqual([{"talk": False}, {"talk": True}], self.asked)
        off, on = OFF.format("Talk"), ON.format("Talk")
        self.assertEqual([(name, on), (name, off)], self.history())
        self.assertEqual([(admin, off)], self.audited(off))
        self.assertEqual([(admin, on)], self.audited(on))

    def test_a_change_taken_back_before_the_night_is_recorded_as_such(self):
        with self.aio():
            self.choose("clamav", "false")
            self.assertEqual({}, self.shown(self.choose("clamav", "true")))
            self.components["fulltextsearch"] |= {"on": False, "chosen": False}
            self.choose("fulltextsearch", "true")
            self.choose("fulltextsearch", "false")
        search = "la búsqueda de texto completo"
        self.assertEqual(
            [
                f"Canceló encender {search}.",
                ON.format(search),
                "Canceló apagar el antivirus.",
                OFF.format("el antivirus"),
            ],
            [what for _, what in self.history()],
        )

    def test_a_component_the_server_cannot_run_is_refused_with_the_reason(self):
        self.components["clamav"] = {
            "on": False,
            "chosen": False,
            "refused": TOO_SMALL,
        }
        with self.aio():
            status, data = self.choose("clamav", "true")
            self.assertEqual((409, TOO_SMALL), (status, data["message"]))
            page = self.open_place()
            page.get_by_text(TOO_SMALL).wait_for()
            expect(page.get_by_role("switch", name="Antivirus")).to_be_disabled()
            expect(page.get_by_role("switch", name="Talk")).to_be_enabled()
        self.assertEqual(([], []), (self.asked, self.history()))

    def test_what_is_no_component_and_an_aio_that_does_not_answer_change_nothing(self):
        with self.aio():
            for component in ("imaginary", "daily_backup_time", ""):
                self.assertEqual(400, self.choose(component, "false")[0], component)
        self.assertEqual([], self.asked)
        with self.aio(daily_backup=False, daily_backup_time=""):  # AIO refuses it
            status, data = self.choose("talk", "false")
            self.assertEqual((502, UNCHANGED), (status, data["message"]))
        status, data = self.choose("talk", "false")
        self.assertEqual((502, UNCHANGED), (status, data["message"]))
        self.assertEqual(502, self.place("admin", "components")[0])
        self.assertEqual([], self.history())

    def test_nobody_but_an_administrator_reads_or_changes_the_components(self):
        staff = self.staff()
        with self.aio():
            self.assertEqual(403, self.place(staff, "components")[0])
            self.assertEqual(403, self.choose("talk", "false", staff)[0])
        self.assertEqual([], self.asked)

    def test_an_administrator_turns_each_component_off_and_on_on_the_page(self):
        self.occ("aps_suite:steps")
        with self.aio():
            page = self.open_place()
            page.get_by_text("Las conversaciones se guardan y vuelven").wait_for()
            for size in ({"width": 1280, "height": 900}, {"width": 390, "height": 844}):
                page.set_viewport_size(size)
                for id, name in NAMES.items():
                    with self.subTest(name, size=size["width"]):
                        item = page.get_by_role("listitem").filter(
                            has=page.get_by_role("switch", name=name)
                        )
                        switch = item.get_by_role("switch")
                        expect(switch).to_be_checked()
                        item.get_by_text(name, exact=True).click()
                        item.get_by_text(
                            "Se apaga en la próxima ventana nocturna, que empieza a las 06:00."
                        ).wait_for()
                        expect(switch).not_to_be_checked()
                        self.assertEqual({id: False}, self.asked[-1])
                        self.night()
                        page.reload()
                        expect(switch).not_to_be_checked()
                        self.assertEqual(0, item.get_by_text("Se apaga en").count())
                        item.get_by_text(name, exact=True).click()
                        item.get_by_text(
                            "Se enciende en la próxima ventana nocturna, que empieza a las 06:00."
                        ).wait_for()
                        # The newest line of the page's history is this change's.
                        expect(
                            page.get_by_role("listitem").filter(has_text="· admin").first
                        ).to_contain_text("Encendió")  # fmt: skip
                        self.night()
                        page.reload()
                        self.assertLessEqual(
                            page.evaluate("document.documentElement.scrollWidth"),
                            size["width"],
                        )

    def test_the_page_says_the_new_hour_once_the_window_moves(self):
        self.components["talk"]["chosen"] = False
        with test_seam.aio_stand_in(
            self.aio_address, self.aio_token, [], {**SETTINGS, "components": self.components}
        ):  # fmt: skip
            page = self.open_place()
            page.get_by_text("que empieza a las 06:00.").wait_for()
            page.get_by_role("combobox", name=test_seam.WINDOW).focus()
            page.keyboard.type("13")
            page.keyboard.press("Enter")
            page.get_by_text("que empieza a las 13:00.").wait_for()

    def test_the_page_says_that_a_choice_was_not_read_not_saved_or_has_no_night(self):
        page = self.open_place()
        page.get_by_text("No se pudieron leer los componentes.").wait_for()
        with self.aio():
            page.reload()
            talk = page.get_by_role("switch", name="Talk")
            expect(talk).to_be_enabled()
        page.get_by_text("Talk", exact=True).click()
        page.get_by_text("No se pudo guardar el cambio.").wait_for()
        expect(talk).to_be_checked()
        with self.aio(daily_backup=False, daily_backup_time=""):
            page.reload()
            page.get_by_text("no hay ventana nocturna en que aplicar").wait_for()
            expect(talk).to_be_disabled()
