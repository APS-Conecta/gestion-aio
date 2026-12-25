# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The real suite port's answers to the name service's refusals and outages, with urlopen patched (and docker exec,
where a restored AIO holds the claim's credential), the GPU it finds on a server, from stand-ins of the kernel's folders,
and where Ollama says a Model runs."""

import contextlib
import io
import json
import subprocess
import tempfile
import unittest
import urllib.error
from pathlib import Path
from typing import ClassVar
from unittest import mock

import suite


class Answer:
    """The name service's answer to a request that succeeded, carrying `body` as its JSON."""

    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return json.dumps(self.body).encode()


def refusal(code):
    return urllib.error.HTTPError(
        "https://names.test/claim", code, "refused", {}, io.BytesIO(b'{"error": "no"}')
    )


class NameServiceAnswers(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        services = Path(tmp.name) / "services.json"
        services.write_text(
            json.dumps(
                {
                    "url": "https://names.test",
                    "suffix": "gestion.apsconecta.cl",
                    "acme_ca": "https://acme.test/directory",
                }
            ),
            encoding="utf-8",
        )
        self.suite = suite.Suite(services, Path(tmp.name) / "name-service.json")

    def call(self, path, outcome):
        with (
            mock.patch("suite.urllib.request.urlopen", side_effect=outcome),
            mock.patch("sys.stderr", io.StringIO()),
        ):
            return self.suite.call(path, {})

    def message(self, path, outcome):
        with self.assertRaises(suite.Unreachable) as raised:
            self.call(path, outcome)
        return str(raised.exception)

    def test_a_name_in_use_is_taken(self):
        with self.assertRaises(suite.Taken):
            self.call("/claim", refusal(409))

    def test_the_claim_limits_ask_to_retry_later_on_a_claim_only(self):
        self.assertEqual(self.message("/claim", refusal(429)), suite.LIMITED)
        self.assertEqual(
            self.message("/address", refusal(429)), suite.REFUSED.format(code=429)
        )

    def test_the_release_sends_the_stored_credential_for_its_own_name_and_drops_the_credential(
        self,
    ):
        self.suite.credential.write_text(
            json.dumps(
                {
                    "name": "cesfam-prueba.gestion.apsconecta.cl",
                    "username": "999009",
                    "password": "the-credentials-password",
                    "subdomain": "cesfam-prueba",
                    "server_url": "https://names.test",
                }
            ),
            encoding="utf-8",
        )
        seen = {}

        def urlopen(request, **_):
            seen["path"] = request.full_url
            seen["body"] = json.loads(request.data)
            seen["headers"] = {k.lower(): v for k, v in request.header_items()}
            return Answer({"name": "cesfam-prueba.gestion.apsconecta.cl"})

        with mock.patch("suite.urllib.request.urlopen", side_effect=urlopen):
            self.assertEqual(self.suite.free(), "cesfam-prueba.gestion.apsconecta.cl")
        self.assertEqual(seen["path"], "https://names.test/release")
        self.assertEqual(seen["body"], {"code": "999009"})
        self.assertEqual(seen["headers"]["x-api-user"], "999009")
        self.assertEqual(seen["headers"]["x-api-key"], "the-credentials-password")
        self.assertFalse(self.suite.credential.exists())

    RESTORED: ClassVar[dict] = {
        "domain": "cesfam-prueba.gestion.apsconecta.cl",
        "secrets": {
            "ACMEDNS_USERNAME": "999009",
            "ACMEDNS_PASSWORD": "the-previous-servers-password",
            "ACMEDNS_SUBDOMAIN": "cesfam-prueba",
            "ACMEDNS_SERVER_URL": "https://names.test",
        },
    }
    NEW: ClassVar[dict] = {
        "name": "cesfam-prueba.gestion.apsconecta.cl",
        "username": "999009",
        "password": "the-new-password",
        "subdomain": "cesfam-prueba",
        "server_url": "https://names.test",
    }

    @contextlib.contextmanager
    def restored_aio(self, config, answers):
        """The name service answering each path with `answers[path]` (a dict, or an HTTPError to raise) and AIO's
        mastercontainer holding `config` as its configuration.json (None: no file yet), through urlopen and docker
        exec. Yields what was asked of each: the name service's requests and the stdin of each php run."""
        asked = {"requests": [], "php": []}

        def urlopen(request, **_):
            path = request.full_url.removeprefix("https://names.test")
            headers = {k.lower(): v for k, v in request.header_items()}
            asked["requests"].append((path, headers.get("x-api-key")))
            answer = answers[path]
            if isinstance(answer, Exception):
                raise answer
            return Answer(answer)

        def run(command, **kwargs):
            if "php" in command:
                asked["php"].append(json.loads(kwargs["input"]))
                out = ""
            elif config is None:
                out = ""
            else:
                out = json.dumps(config)
            return subprocess.CompletedProcess(command, 0, out, "")

        with (
            mock.patch("suite.urllib.request.urlopen", side_effect=urlopen),
            mock.patch("suite.subprocess.run", side_effect=run),
            mock.patch("sys.stderr", io.StringIO()),
        ):
            yield asked

    def test_a_restored_aio_frees_its_name_with_the_restored_credential_then_claims_it(
        self,
    ):
        with self.restored_aio(
            self.RESTORED, {"/release": {}, "/claim": self.NEW}
        ) as asked:
            self.assertEqual(
                self.suite.claim("999009", "cesfam-prueba.gestion.apsconecta.cl"),
                "cesfam-prueba.gestion.apsconecta.cl",
            )
        self.assertEqual(
            asked["requests"],
            [("/release", "the-previous-servers-password"), ("/claim", None)],
        )
        self.assertEqual(json.loads(self.suite.credential.read_text()), self.NEW)
        self.assertEqual(
            asked["php"][-1]["secrets"]["ACMEDNS_PASSWORD"], "the-new-password"
        )

    def test_a_restored_credential_the_name_service_no_longer_knows_goes_on_to_the_claim(
        self,
    ):
        with self.restored_aio(
            self.RESTORED, {"/release": refusal(401), "/claim": self.NEW}
        ) as asked:
            self.suite.claim("999009", "cesfam-prueba.gestion.apsconecta.cl")
        self.assertEqual(
            [path for path, _ in asked["requests"]], ["/release", "/claim"]
        )
        self.assertEqual(json.loads(self.suite.credential.read_text()), self.NEW)

    def test_an_outage_during_the_free_claims_nothing_and_writes_nothing(self):
        with (
            self.restored_aio(
                self.RESTORED, {"/release": refusal(503), "/claim": self.NEW}
            ) as asked,
            self.assertRaises(suite.Unreachable) as raised,
        ):
            self.suite.claim("999009", "cesfam-prueba.gestion.apsconecta.cl")
        self.assertEqual(str(raised.exception), suite.UNREACHABLE)
        self.assertEqual([path for path, _ in asked["requests"]], ["/release"])
        self.assertEqual(asked["php"], [])
        self.assertFalse(self.suite.credential.exists())

    def test_a_release_without_a_stored_claim_answers_none_without_asking(self):
        with mock.patch(
            "suite.urllib.request.urlopen", side_effect=AssertionError("no request")
        ):
            self.assertIsNone(self.suite.free())

    def test_any_other_refusal_names_its_status_and_asks_to_contact_aps_conecta(self):
        for code in (400, 401, 403, 404):
            self.assertEqual(
                self.message("/claim", refusal(code)), suite.REFUSED.format(code=code)
            )
        self.assertIn("HTTP 401", suite.REFUSED.format(code=401))
        self.assertIn("Contacta a APS Conecta", suite.REFUSED.format(code=401))

    def test_a_server_error_or_a_network_failure_is_an_outage(self):
        for outcome in (
            refusal(500),
            refusal(502),
            urllib.error.URLError("no route"),
            TimeoutError("timed out"),
        ):
            self.assertEqual(
                self.message("/claim", outcome), suite.UNREACHABLE, outcome
            )


class Gpu(unittest.TestCase):
    """The GPU the real port reports, from stand-ins of the kernel's folders, of NVIDIA's device, of docker and of
    nvidia-smi: the dedicated one the engine is given, whatever its model, with the memory the Models are sized to."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for folder in ("drm", "pci"):
            (self.root / folder).mkdir()

    def card(self, address, vendor, files=None, renders=True, kind="0x030000"):
        """A card of the server as the kernel shows it: its folder by its PCI address, and its render device, a link to
        that folder, once a driver took it."""
        folder = self.root / "pci" / address
        for name, text in {"vendor": vendor, "class": kind, **(files or {})}.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(f"{text}\n", encoding="ascii")
        if renders:
            number = 128 + len(list((self.root / "drm").iterdir()))
            render = self.root / "drm" / f"renderD{number}"
            render.mkdir()
            (render / "device").symlink_to(folder)

    def gpu(self, driver=False, runtimes='{"runc": {}}', smi=None):
        """What gpu() answers, NVIDIA's driver loaded or not, where docker prints `runtimes` and nvidia-smi `smi` (None:
        it is not installed)."""

        def run(command, **kwargs):
            out = {"docker": runtimes, "nvidia-smi": smi}[command[0]]
            if out is None:
                raise FileNotFoundError(command[0])
            return subprocess.CompletedProcess(command, 0, out, "")

        if driver:
            (self.root / "nvidia0").touch()
        with (
            mock.patch.object(suite, "NVIDIA_DEVICE", self.root / "nvidia0"),
            mock.patch.object(suite, "DRM", self.root / "drm"),
            mock.patch.object(suite, "PCI", self.root / "pci"),
            mock.patch.object(subprocess, "run", run),
        ):
            return suite.Suite.gpu()

    TOOLKIT = '{"nvidia": {}, "runc": {}}'
    AMD, INTEL, NVIDIA = "0x1002", "0x8086", "0x10de"
    INTEGRATED: ClassVar = {"hwmon/hwmon3/in1_label": "vddnb"}

    def test_an_nvidia_gpu_s_memory_is_its_driver_s_of_the_first_one_rounded_up_to_gib(
        self,
    ):
        for printed, gib in (
            ("8188\n", 8),
            ("24564\n", 24),
            ("12282\n4096\n", 12),
            ("[N/A]\n", 0),  # used all the same
            ("", 0),
            (None, 0),
        ):
            with self.subTest(printed):
                self.assertEqual(
                    self.gpu(driver=True, runtimes=self.TOOLKIT, smi=printed),
                    {"vendor": "nvidia", "memory_gib": gib},
                )

    def test_an_nvidia_card_docker_does_not_reach_is_named_as_not_ready(self):
        """Without its driver, or with it and no NVIDIA Container Toolkit; a card's sound device is no card."""
        unready = {"vendor": "nvidia-unready", "memory_gib": 0}
        self.card("0000:01:00.1", self.NVIDIA, renders=False, kind="0x040300")
        self.assertIsNone(self.gpu())
        self.card("0000:01:00.0", self.NVIDIA, renders=False, kind="0x030200")
        self.assertEqual(self.gpu(), unready)
        self.assertEqual(self.gpu(driver=True, smi="8188\n"), unready)
        self.assertEqual(self.gpu(driver=True, runtimes="", smi="8188\n"), unready)

    def test_a_dedicated_amd_gpu_s_memory_is_the_kernel_s_rounded_up_to_gib(self):
        for number, (memory, gib) in enumerate(
            ((4 * 2**30, 4), (8573157376, 8), (17163091968, 16))
        ):
            files = {
                "mem_info_vram_total": memory,
                "hwmon/hwmon3/in0_label": "vddgfx",
            }
            self.card(f"0000:0{number}:00.0", self.AMD, files)
            with self.subTest(memory):  # beside the smaller ones: the biggest counts
                self.assertEqual(self.gpu(), {"vendor": "amd", "memory_gib": gib})

    def test_a_dedicated_gpu_whose_memory_cannot_be_read_is_used_all_the_same(self):
        for vendor, name, files in (
            (self.AMD, "amd", {}),
            (self.AMD, "amd", {"mem_info_vram_total": "N/A"}),
            (self.INTEL, "intel", {}),
        ):
            with self.subTest((name, files)):
                self.setUp()
                self.card("0000:03:00.0", vendor, files)
                self.assertEqual(self.gpu(), {"vendor": name, "memory_gib": 0})

    def test_integrated_graphics_and_other_devices_are_no_gpu(self):
        self.assertIsNone(self.gpu())  # nothing at all
        self.card(
            "0000:05:00.0",
            self.AMD,
            {"mem_info_vram_total": 32 * 2**30, **self.INTEGRATED},
        )
        self.card("0000:00:02.0", self.INTEL)
        self.card("0000:06:00.0", "0x1a03")  # a server board's own screen
        self.assertIsNone(self.gpu())

    def test_a_dedicated_gpu_counts_beside_integrated_graphics_and_before_an_unready_nvidia_one(
        self,
    ):
        self.card("0000:00:02.0", self.INTEL)
        self.card("0000:01:00.0", self.NVIDIA, renders=False)
        self.card("0000:03:00.0", self.INTEL)
        self.assertEqual(self.gpu(), {"vendor": "intel", "memory_gib": 0})
        self.card("0000:04:00.0", self.AMD, {"mem_info_vram_total": 16 * 2**30})
        self.assertEqual(self.gpu(), {"vendor": "amd", "memory_gib": 16})
        self.assertEqual(
            self.gpu(driver=True, runtimes=self.TOOLKIT, smi="8188\n"),
            {"vendor": "nvidia", "memory_gib": 8},
        )


class WhereTheModelRuns(unittest.TestCase):
    """How much of a Model Ollama has on the GPU, from its API's list of loaded ones."""

    def on_gpu(self, model, *loaded):
        """What on_gpu() answers where Ollama lists `loaded`, each its name, size and size on the GPU."""
        listed = [
            {"name": name, "size": size, "size_vram": vram}
            for name, size, vram in loaded
        ]
        port = suite.Suite.__new__(suite.Suite)
        with mock.patch.object(
            suite.Suite, "execute", return_value=json.dumps({"models": listed})
        ) as asked:
            answer = port.on_gpu(model)
        self.assertTrue(asked.call_args.args[1][-1].endswith("/api/ps"))
        return answer

    def test_it_is_all_part_or_none_by_the_sizes_ollama_gives(self):
        size = 7 * 10**9
        for vram, answer in ((size, "all"), (size - 1, "part"), (0, "none")):
            with self.subTest(vram):
                self.assertEqual(
                    self.on_gpu("uno:1b", ("otro:1b", 5, 5), ("uno:1b", size, vram)),
                    answer,
                )

    def test_a_model_ollama_has_not_loaded_is_unreachable(self):
        with self.assertRaises(suite.Unreachable):
            self.on_gpu("uno:1b", ("otro:1b", 5, 5))


if __name__ == "__main__":
    unittest.main()
