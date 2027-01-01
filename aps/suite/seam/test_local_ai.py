# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Seam 2 of «IA» (test_seam.py): the suite app sets the AI connector and «IA»'s contract from the choice the wizard
hands over, and leaves the Model in use alone while the server can run it. Ollama is a stand-in."""

import json
import shutil
from http.server import BaseHTTPRequestHandler

import test_seam
from test_seam import APP, HOST, SUITE, bridge_gateway, docker, listening

STEP = "0021-ia"
JOB = "OCA\\ApsSuite\\BackgroundJob\\SetUpIa"
CONNECTOR, IA = "integration_openai", "ia"
MODEL_LIST = SUITE.parent / "provisionador/model.json"
E2B, E4B, QWEN, G12B, VECTORS = json.loads(MODEL_LIST.read_text(encoding="utf-8"))
QUIET = '{"reasoning_effort": "none"}'
BUILT = "-aps"
TEAM = {"id": "sector-norte", "kind": "sector", "name": "Norte", "folder": "Sectores/Sector Norte", "jefatura": "jefe.norte"}  # fmt: skip
# What the wizard hands over on a server of 16 GiB without a graphics card, whose operator picked E2B.
CHOICE = {
    "model": E2B["model"],
    "cpus": 4,
    "room": 7,
    "room_in_use": 8,
    "gpu_room": 0,
    "gpu_vendor": "",
    "speech": True,
    "embeddings": False,
    "escriba_teams": [TEAM],
    "escriba_managers": ["role-director-cesfam"],
}
# The starting lists of APS-Conecta/ia#309: who uses «IA» beside the administrators, and the folders it does not read.
STARTING_LISTS = {
    "ia_groups": ["cat-jefaturas", "role-secretario-direccion"],
    "protected_folders": ["Unidades/Dirección", "Unidades/Subdirección"],
}


class Ollama:
    """Ollama's API over the models it holds, by tag: each one's digest and size. `asked` keeps each request that
    changes something, or loads a model, as (what, model): of the requests to generate, one without a prompt is a
    "load", or an "unload" when it keeps the model for no time. `loaded` is the one model in memory, which stays there
    when it is deleted. `card` is how much of a loaded model a card holds."""

    def __init__(self):
        self.models, self.asked, self.loaded, self.card = {}, [], None, 1
        self.registry = {m["model"]: m for m in (E2B, E4B, QWEN, G12B, VECTORS)}
        self.refuses, self.meanwhile = (), None

    def hold(self, *models):
        """Each model at its pin, and the one the suite builds from it."""
        for model in models:
            held = {"digest": model["digest"], "size": model["memory_gib"] * 2**30}
            self.models |= {model["model"]: held, model["model"] + BUILT: held}

    def answer(self, action, sent):
        """The status and body of one request."""
        if action == "tags":
            return 200, {
                "models": [
                    {"name": tag, "size": m["size"], "digest": m["digest"].removeprefix("sha256:")}
                    for tag, m in self.models.items()
                ]
            }  # fmt: skip
        if action == "ps":
            size = self.models[self.loaded]["size"]
            loaded = {"name": self.loaded, "size": size, "size_vram": self.card}
            return 200, {"models": [loaded]}
        tag = sent["model"]
        if action == "generate" and "prompt" not in sent:
            action = "unload" if sent.get("keep_alive") == 0 else "load"
            self.options = sent.get("options")
        self.asked.append((action, tag))
        if action in self.refuses:
            return 500, {"error": "refused"}
        if action == "pull":
            pin = self.registry[tag]
            self.models[tag] = {"digest": pin["digest"], "size": pin["memory_gib"] * 2**30}  # fmt: skip
            if self.meanwhile:
                self.meanwhile()
        elif action == "create":
            self.models[tag] = self.models[sent["from"]]
            self.threads = sent["parameters"]["num_thread"]
        elif action in ("generate", "load"):
            self.loaded = tag
        elif action == "unload" and self.loaded == tag:
            self.loaded = None
        elif action == "delete":
            del self.models[tag]
        return 200, {"status": "success"}

    def handler(self):
        engine = self

        class Handler(BaseHTTPRequestHandler):
            def reply(self):
                sent = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                action = self.path.removeprefix("/api/")
                status, told = engine.answer(action, json.loads(sent or b"{}"))
                body = json.dumps(told).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST = do_DELETE = reply

            def log_message(self, *args):
                pass

        return Handler


class LocalAiSeam(test_seam.Seam):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        shutil.copy(MODEL_LIST, cls.app / APP / "lib/model.json")

    def setUp(self):
        super().setUp()
        for app in (CONNECTOR, IA):
            self.place_code(app, "custom_apps")
            self.addCleanup(docker, "exec", self.name, "rm", "-rf", f"custom_apps/{app}")  # fmt: skip
            self.occ("app:enable", app)
        self.engine = Ollama()
        port = self.enterContext(listening((bridge_gateway(), 0), self.engine.handler()))  # fmt: skip
        self.url = f"http://{HOST}:{port}/"

    def list_models(self, *models):
        """A release whose Model list holds these alone."""
        file = self.app / APP / "lib/model.json"
        file.write_text(json.dumps(models), encoding="utf-8")
        self.addCleanup(shutil.copy, MODEL_LIST, file)

    def steps(self, **choice):
        """The wizard hands the choice over and runs the step; what the step said of its failure."""
        self.occ("config:app:set", APP, "ia", f"--value={json.dumps({**CHOICE, **choice})}")  # fmt: skip
        return self.run_step()

    def run_step(self):
        return self.occ("aps_suite:steps", STEP, env={"APS_IA_ENGINE": self.url}, check=False).strip()  # fmt: skip

    def installed(self, model=E2B, **choice):
        """A server whose operator picked `model`, set up; the engine forgets what that took."""
        self.engine.hold(model)
        self.assertEqual("", self.steps(model=model["model"], **choice))
        self.engine.asked.clear()

    def an_update(self, **choice):
        """What a later run finds: the server's facts, and no pick."""
        return self.steps(**{"model": "", **choice})

    def ia(self, key):
        return json.loads(self.occ("config:list"))["apps"][IA].get(key)

    def starting_lists(self):
        return {key: self.ia(key) for key in STARTING_LISTS}

    def the_centre_sets(self, **lists):
        for key, value in lists.items():
            self.occ("config:app:set", IA, key, "--type=array", f"--value={json.dumps(value)}")  # fmt: skip

    def connector(self, key="default_completion_model_id"):
        return self.occ("config:app:get", CONNECTOR, key, check=False).strip()

    def admin_picks(self, model, extra=QUIET):
        """What «IA»'s page leaves in the connector once an administrator switched the Model."""
        self.engine.hold(model)
        del self.engine.models[model["model"] + BUILT]
        for key, value in (("llm_extra_params", extra), ("default_completion_model_id", model["model"])):  # fmt: skip
            self.occ("config:app:set", CONNECTOR, key, f"--value={value}", "--lazy")

    def assert_uses(self, model):
        self.assertEqual(model["model"] + BUILT, self.connector())
        self.assertIn(model["model"] + BUILT, self.engine.models)

    def assert_let_go_and_deleted(self, model):
        for tag in (model["model"], model["model"] + BUILT):
            self.assertEqual(
                [("unload", tag), ("delete", tag)],
                [call for call in self.engine.asked if call[1] == tag and call[0] in ("unload", "delete")],
            )  # fmt: skip
            self.assertNotIn(tag, self.engine.models)

    def waiting(self):
        """Whether «IA»'s job is to run the step again."""
        return JOB in [job["class"] for job in json.loads(self.occ("background-job:list", "--output=json"))]  # fmt: skip

    def run_waiting(self):
        """The job, once its time has come."""
        self.occ("background-job:execute", "--force-execute", str(self.job(JOB)), env={"APS_IA_ENGINE": self.url})  # fmt: skip

    def told(self):
        """The notifications the administrators have."""
        status, held = self.ocs("admin", "/apps/notifications/api/v2/notifications")
        self.assertEqual(200, status)
        return [each["message"] for each in held if each["app"] == APP]

    def test_the_choice_sets_the_connector_and_ias_contract(self):
        self.engine.hold(E2B, VECTORS)
        self.assertEqual("", self.steps(embeddings=True))
        self.assert_held(
            {
                f"{CONNECTOR}/{key}": value
                for key, value in {
                    "url": self.url + "v1",
                    "default_completion_model_id": E2B["model"] + BUILT,
                    "chat_endpoint_enabled": "1",
                    "request_timeout": "900",
                    "max_tokens": "1000",
                    "llm_extra_params": QUIET,
                    "stt_url": "http://nextcloud-aio-speech:8000/v1",
                    "default_stt_model_id": "parakeet",
                }.items()
            }
        )
        self.assertEqual(4, self.engine.threads)
        cargos = {
            id
            for id, group in json.loads((SUITE / "lib/groups.json").read_text()).items()
            if "category" in group
        }
        self.assertEqual(cargos, set(self.ia("cargos")))
        for key, value in {
            "engine_url": self.url,
            "reader_url": "http://nextcloud-aio-reader:8000/",
            "models": [
                {key: model[key] for key in ("model", "name", "download_gb")}
                | {"settings": {"llm_extra_params": QUIET}}
                for model in (E2B, E4B)
            ],
            "preselected_model": E2B["model"],
            "off_list_model": "",
            "gpu_vendor": "",
            "embeddings": {"url": self.url, "model": VECTORS["model"]},
            "embeddings_device": "cpu",
            "escriba_teams": [TEAM],
            "escriba_managers": ["role-director-cesfam"],
            **STARTING_LISTS,
        }.items():
            with self.subTest(key):
                self.assertEqual(value, self.ia(key))

    def test_a_server_without_speech_leaves_it_out_of_the_connector(self):
        self.engine.hold(E2B)
        self.assertEqual("", self.steps(speech=False))
        self.assert_uses(E2B)
        for key in ("stt_url", "default_stt_model_id"):
            self.assertEqual("", self.connector(key), key)

    def test_the_backup_time_is_aios_and_stays_when_aio_does_not_say_it(self):
        with test_seam.aio_stand_in(self.aio_address, self.aio_token, self.aio_seen):
            self.installed()
        self.assertEqual("06:00", self.ia("backup_time"))
        self.assertEqual("", self.an_update())
        self.assertEqual("06:00", self.ia("backup_time"))

    def test_a_server_without_ia_shows_no_failure(self):
        for value in (None, ""):
            with self.subTest(value):
                if value is not None:
                    self.occ("config:app:set", APP, "ia", f"--value={value}")
                self.assertEqual("", self.run_step())
                self.assertEqual("", self.connector())
                self.assertEqual("success", self.warning()[0])
        self.occ("app:disable", IA)
        self.assertEqual("", self.steps())
        self.assertEqual("", self.connector())
        self.assertEqual(dict.fromkeys(STARTING_LISTS), self.starting_lists())

    def test_an_update_brings_the_starting_lists_before_the_engine_runs(self):
        """No wizard runs at night: the choice is the one v1.6.0 handed over, which names neither list, and nobody else
        uses «IA» while its engine starts."""
        self.installed()
        for key in STARTING_LISTS:
            self.occ("config:app:delete", IA, key)
        self.release()
        self.assertTrue(self.waiting())
        self.assertEqual(STARTING_LISTS, self.starting_lists())

    def test_the_starting_lists_are_written_once(self):
        """What the centre leaves in them stays, an empty list too: in a second run, in an update and once «IA» was
        turned off and on again."""
        for lists in (
            {"ia_groups": ["all-staff"], "protected_folders": ["Unidades/SOME"]},
            {"ia_groups": [], "protected_folders": []},
        ):
            with self.subTest(lists):
                self.setUp()
                self.installed()
                self.the_centre_sets(**lists)
                self.assertEqual("", self.an_update())
                self.assertEqual(lists, self.starting_lists())
                self.release()
                self.run_waiting()
                self.assertEqual(lists, self.starting_lists())
                self.occ("config:app:set", APP, "ia", "--value=")
                self.occ("app:disable", IA)
                self.assertEqual("", self.run_step())
                self.occ("app:enable", IA)
                self.assertEqual("", self.an_update())
                self.assertEqual(lists, self.starting_lists())

    def test_an_update_keeps_the_model_an_administrator_chose(self):
        """Also once the Model list holds it no more, and «IA» is told so."""
        for name, models, off_list in (
            ("on the list", None, ""),
            ("off the list", (E2B, VECTORS), E4B["model"]),
        ):
            with self.subTest(name):
                self.setUp()
                self.installed()
                self.admin_picks(E4B, extra='{"seed": 7}')
                if models:
                    self.list_models(*models)
                self.assertEqual("", self.an_update())
                self.assert_uses(E4B)
                self.assertEqual('{"seed": 7}', self.connector("llm_extra_params"))
                self.assertEqual(off_list, self.ia("off_list_model"))
                self.assertNotIn("pull", dict(self.engine.asked))
                self.assertEqual([], self.told())

    def test_a_model_the_server_cannot_run_gives_way_once_the_preselected_one_answers(
        self,
    ):
        """The old Model leaves in a later run, for what was asked of it before is answered first."""
        self.installed(G12B, gpu_room=8, gpu_vendor="nvidia")
        seen = []
        self.engine.meanwhile = lambda: seen.append((self.connector(), set(self.engine.models)))  # fmt: skip
        self.assertEqual("", self.an_update())
        new, old = E2B["model"], G12B["model"]
        self.assertEqual(
            [
                ("pull", new),
                ("create", new + BUILT),
                ("generate", new + BUILT),
                ("load", new + BUILT),
            ],
            [call for call in self.engine.asked if call[1].startswith(new)],
        )
        self.assertEqual([(old + BUILT, {old, old + BUILT, new})], seen)
        self.assert_uses(E2B)
        self.assertIn(old, self.engine.models)
        self.assertEqual(1, len(self.told()))
        self.assertIn(G12B["name"], self.told()[0])
        self.engine.asked.clear()
        self.assertEqual("", self.an_update())
        self.assertIn(old, self.engine.models)
        self.occ("config:app:set", APP, "ia_moved", "--type=integer", "--value=1")
        self.assertEqual("", self.an_update())
        self.assertEqual({new, new + BUILT}, set(self.engine.models))
        self.assertEqual(1, len(self.told()))

    def told_of_a_card(self):
        """Each notice of a card that can use a larger Model: its text and where it leads."""
        held = self.ocs("admin", "/apps/notifications/api/v2/notifications")[1]
        return [
            (each["message"], each["link"])
            for each in held
            if (each["app"], each["object_id"]) == (APP, "card")
        ]

    def test_a_card_new_to_the_server_offers_a_larger_model_once(self):
        self.installed()
        card = {"gpu_vendor": "nvidia", "gpu_room": 8, "offer": E4B["model"]}
        for _ in range(2):  # each start hands the same over
            self.assertEqual("", self.an_update(**card))
            [(text, link)] = self.told_of_a_card()
        self.assertEqual(
            "El servidor tiene una tarjeta gráfica que puede usar Gemma 4 E4B, que responde bien más preguntas. "
            "Puedes cambiar el modelo en «Modelo».",
            text,
        )
        self.assertTrue(link.endswith("#configuracion"), link)
        self.assert_uses(E2B)
        self.assertNotIn(E4B["model"], [tag for _, tag in self.engine.asked])
        # Another card's notice takes the place of the one before. The card goes, the notice too; a known one tells
        # nothing new, and another one does.
        larger, another = {**card, "gpu_room": 24}, {**card, "gpu_room": 16}
        for found, told in ((larger, 1), ({}, 0), (card, 0), (another, 1)):
            with self.subTest(found):
                self.assertEqual("", self.an_update(**found))
                self.assertEqual(told, len(self.told_of_a_card()))
        # On «IA»'s page, with no run of the step in between.
        self.admin_picks(E4B)
        self.assertEqual([], self.told_of_a_card())

    def test_a_card_offers_nothing_that_is_not_larger_or_that_the_engine_cannot_use(
        self,
    ):
        self.installed()
        card = {"gpu_vendor": "nvidia", "gpu_room": 8, "offer": E4B["model"]}
        self.engine.card = 0
        self.assertEqual("", self.an_update(**card))
        self.engine.card = 1
        for nothing in ({"offer": ""}, {"offer": E2B["model"]}, {"offer": "otro:1b"}):
            with self.subTest(nothing):
                self.assertEqual("", self.an_update(**{**card, **nothing}))
                self.assertEqual([], self.told_of_a_card())
        self.assertEqual("", self.an_update(**card))
        self.assertEqual(1, len(self.told_of_a_card()))
        self.admin_picks(E4B)
        self.assertEqual("", self.an_update(**{**card, "gpu_room": 24}))
        self.assertEqual([], self.told_of_a_card())

    def test_the_old_model_stays_while_the_new_one_does_not_come_or_does_not_answer(
        self,
    ):
        for refused in ("pull", "generate"):
            with self.subTest(refused):
                self.setUp()
                self.installed(G12B, gpu_room=8, gpu_vendor="nvidia")
                self.engine.refuses = (refused,)
                for _ in range(2):
                    self.assertIn(STEP, self.an_update())
                self.assert_uses(G12B)
                self.assertNotIn("delete", dict(self.engine.asked))
                self.assertEqual(1, len(self.told()))
                self.engine.refuses = ()
                self.assertEqual("", self.an_update())
                self.assert_uses(E2B)

    def test_a_model_that_is_not_the_one_the_release_pins_is_not_used(self):
        self.installed(G12B, gpu_room=8, gpu_vendor="nvidia")
        self.engine.registry[E2B["model"]] = E2B | {"digest": "sha256:" + "0" * 64}
        said = self.an_update()
        self.assertIn(STEP, said)
        self.assertIn("ya no es el que fija esta versión", said)
        self.assert_uses(G12B)
        self.assertNotIn(("create", E2B["model"] + BUILT), self.engine.asked)

    def test_a_connector_an_administrator_moved_during_the_download_stays_as_they_left_it(
        self,
    ):
        self.installed(G12B, gpu_room=8, gpu_vendor="nvidia")
        self.engine.meanwhile = lambda: self.admin_picks(E4B)
        self.assertEqual("", self.an_update())
        self.assertEqual(E4B["model"], self.connector())
        self.assertIn(G12B["model"], self.engine.models)

    def test_a_connector_that_points_elsewhere_is_left_alone(self):
        self.installed()
        for key, value in (("url", "https://otro.cl/v1"), ("default_completion_model_id", "otro")):  # fmt: skip
            self.occ("config:app:set", CONNECTOR, key, f"--value={value}")
        self.assertEqual("", self.an_update())
        self.assertEqual(("https://otro.cl/v1", "otro"), (self.connector("url"), self.connector()))  # fmt: skip
        self.assertEqual([], self.engine.asked)

    def test_a_pick_is_written_once(self):
        self.installed()
        self.assertEqual("", self.steps(model=E4B["model"]))
        self.assert_uses(E4B)
        self.assertEqual([], self.told())
        self.admin_picks(E2B)
        self.assertEqual("", self.run_step())
        self.assert_uses(E2B)

    def test_a_model_for_a_card_ollama_does_not_use_gives_way(self):
        """A pick leaves the Model in use and goes at once, for nothing was asked of it; the one in use gives way to
        the preselected one. What the card holds in part stays."""
        self.installed(E4B, gpu_room=8, gpu_vendor="nvidia")
        self.engine.hold(QWEN)
        self.engine.card = 0
        card = {"gpu_room": 8, "gpu_vendor": "nvidia"}
        self.assertEqual("", self.steps(model=QWEN["model"], **card))
        self.assert_uses(E4B)
        self.assertNotIn(QWEN["model"], self.engine.models)
        self.engine.card = 1
        self.assertEqual("", self.steps(model=QWEN["model"], **card))
        self.assert_uses(QWEN)
        self.engine.card = 0
        self.assertEqual("", self.an_update(**card))
        self.assert_uses(E2B)
        self.assertIn(QWEN["model"], self.engine.models)
        self.assertEqual([E2B["model"], E4B["model"], QWEN["model"], G12B["model"]], [m["model"] for m in self.ia("models")])  # fmt: skip

    def test_a_model_in_use_that_the_engine_lost_is_downloaded_or_gives_way(self):
        """As on a restored server: one of the list comes again, one off it has nowhere to come from."""
        for name, models, left in (("on the list", None, E4B), ("off the list", (E2B, VECTORS), E2B)):  # fmt: skip
            with self.subTest(name):
                self.setUp()
                self.installed(E4B)
                self.engine.models.clear()
                if models:
                    self.list_models(*models)
                self.assertEqual("", self.an_update())
                self.assert_uses(left)

    def test_vectors_leave_with_the_room_for_them(self):
        self.installed(embeddings=True)
        self.assertTrue(self.ia("embeddings"))
        self.assertIn(VECTORS["model"], self.engine.models)
        self.assertEqual("", self.an_update(embeddings=True, room=5, room_in_use=6))
        self.assertEqual([], self.ia("embeddings"))
        self.assertEqual("", self.ia("embeddings_device"))
        self.assert_uses(E2B)

    def test_vectors_go_to_the_processor_where_the_card_does_not_hold_them_beside_the_model(self):  # fmt: skip
        """A Model that the card holds whole takes none of the server's room; one that it does not, all of it."""
        for card, room, vectors, device in (
            (8, 2, True, "cpu"),
            (8, 1, False, ""),
            (9, 1, True, ""),
            (6, 9, True, "cpu"),
            (6, 8, False, ""),
        ):
            with self.subTest(card=card, room=room):
                self.installed(E4B, embeddings=True, gpu_room=card, room=room, room_in_use=room + 1)  # fmt: skip
                self.assert_uses(E4B)
                self.assertEqual(vectors, bool(self.ia("embeddings")))
                self.assertEqual(device, self.ia("embeddings_device"))

    def test_an_update_leaves_every_model_where_the_last_choice_put_it(self):
        """No wizard runs at night: a card of 8 GB that held the Model and speech keeps both, and the search its words."""
        self.installed(E4B, gpu_room=8, gpu_vendor="nvidia")
        self.release()
        self.run_waiting()
        self.assert_uses(E4B)
        self.assertEqual([], self.ia("embeddings"))
        self.assertEqual("", self.ia("embeddings_device"))
        self.assertNotIn(VECTORS["model"], self.engine.models)

    def test_a_setting_an_administrator_tuned_stays(self):
        self.installed()
        self.occ("config:app:set", CONNECTOR, "max_tokens", "--value=2000")
        self.assertEqual("", self.an_update())
        self.assertEqual("2000", self.connector("max_tokens"))

    def test_an_update_leaves_the_engine_to_a_job_once_nextcloud_is_up(self):
        """Nextcloud's update runs the steps in maintenance mode, and the engine may not have started yet."""
        self.installed(G12B, gpu_room=8, gpu_vendor="nvidia")
        self.occ("config:app:set", APP, "ia", f"--value={json.dumps({**CHOICE, 'model': ''})}")  # fmt: skip
        self.release()
        self.assert_uses(G12B)
        self.assertTrue(self.job(JOB))
        self.run_job(JOB, APS_IA_ENGINE=f"http://{HOST}:1/")
        self.assertTrue(self.job(JOB), "it waits for the engine")
        self.assert_uses(G12B)
        self.run_waiting()
        self.assert_uses(E2B)

    def test_the_model_in_use_is_loaded_at_every_run_of_the_step(self):
        """As the engine starts again without it: with no prompt it writes nothing, and with no option of its own a
        question finds it loaded as it needs it."""
        self.installed()
        self.engine.loaded = None
        self.assertEqual("", self.run_step())
        self.assertEqual(E2B["model"] + BUILT, self.engine.loaded)
        self.assertIn(("load", self.engine.loaded), self.engine.asked)
        self.assertNotIn("generate", dict(self.engine.asked))
        self.assertIsNone(self.engine.options)
        self.assertFalse(self.waiting())

    def test_a_load_that_fails_is_tried_again_later_and_fails_nothing(self):
        self.installed()
        self.engine.loaded = None
        self.engine.refuses = ("load",)
        self.assertEqual("", self.run_step())
        self.assertIsNone(self.engine.loaded)
        self.assertTrue(self.waiting())
        self.run_job(JOB, APS_IA_ENGINE=self.url)
        self.assertEqual(1, self.engine.asked.count(("load", E2B["model"] + BUILT)), "it is not its time yet")  # fmt: skip
        self.engine.refuses = ()
        self.run_waiting()
        self.assertEqual(E2B["model"] + BUILT, self.engine.loaded)
        self.assertFalse(self.waiting())

    def test_a_step_that_finds_no_engine_or_no_answer_runs_again_later(self):
        card = {"gpu_room": 8, "gpu_vendor": "nvidia"}
        for name, engine in (("no engine", f"http://{HOST}:1/"), ("no answer", None)):  # fmt: skip
            with self.subTest(name):
                self.setUp()
                self.installed(G12B, **card)
                self.engine.loaded = None
                self.engine.refuses = ("generate",)
                answering, self.url = self.url, engine or self.url
                self.assertIn(STEP, self.run_step())
                self.url = answering
                self.engine.refuses = ()
                self.run_waiting()
                self.assertEqual(G12B["model"] + BUILT, self.engine.loaded)
                self.assertFalse(self.waiting())

    def test_a_model_that_gives_way_is_let_go_of_before_it_is_deleted(self):
        """The engine keeps a deleted model loaded, and by itself lets go of none. One it refuses to let go of goes too:
        the one in use before, in a later run that nobody has to start, and a pick that its card does not hold."""
        card = {"gpu_room": 8, "gpu_vendor": "nvidia"}
        for refuses in ((), ("unload",)):
            with self.subTest("the one in use before", refuses=refuses):
                self.setUp()
                self.installed(G12B, **card)
                self.assertEqual("", self.an_update())
                self.assertTrue(self.waiting())
                self.engine.asked.clear()
                self.engine.refuses = refuses
                self.occ("config:app:set", APP, "ia_moved", "--type=integer", "--value=1")  # fmt: skip
                self.run_waiting()
                self.assert_let_go_and_deleted(G12B)
                self.assertFalse(self.waiting())
            with self.subTest("a pick", refuses=refuses):
                self.setUp()
                self.installed(E4B, **card)
                self.engine.hold(QWEN)
                self.engine.card = 0
                self.engine.refuses = refuses
                self.assertEqual("", self.steps(model=QWEN["model"], **card))
                self.assert_let_go_and_deleted(QWEN)
                self.assertEqual(E4B["model"] + BUILT, self.engine.loaded)
