# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The real suite port's answers to the name service's refusals and outages, with urlopen patched (and docker exec,
where a restored AIO holds the claim's credential)."""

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


class NvidiaGpu(unittest.TestCase):
    """The GPU the real port reports of a server with an NVIDIA card, from stand-ins of its device, docker and
    nvidia-smi."""

    def gpu(self, printed, runtimes='{"nvidia": {}, "runc": {}}'):
        """What gpu() reads where nvidia-smi prints `printed` (None: it is not installed), docker prints `runtimes`
        and the server has no render device."""

        def run(command, **kwargs):
            out = {"docker": runtimes, "nvidia-smi": printed}
            if out[command[0]] is None:
                raise FileNotFoundError(command[0])
            return subprocess.CompletedProcess(command, 0, out[command[0]], "")

        with (
            mock.patch.object(Path, "exists", return_value=True),
            mock.patch.object(Path, "glob", return_value=[]),
            mock.patch.object(subprocess, "run", run),
        ):
            return suite.Suite.gpu()

    def test_its_memory_is_what_its_driver_reports_of_the_first_card_rounded_up_to_gib(
        self,
    ):
        for printed, gib in (("8188\n", 8), ("24564\n", 24), ("12282\n4096\n", 12)):
            with self.subTest(printed):
                self.assertEqual(
                    self.gpu(printed), {"vendor": "nvidia", "memory_gib": gib}
                )

    def test_a_driver_that_reports_no_memory_keeps_the_nvidia_gpu_with_none_counted(
        self,
    ):
        for printed in ("[N/A]\n", None):
            with self.subTest(printed):
                self.assertEqual(
                    self.gpu(printed), {"vendor": "nvidia", "memory_gib": 0}
                )

    def test_without_dockers_nvidia_runtime_or_a_render_device_there_is_no_gpu(self):
        self.assertIsNone(self.gpu("8188\n", runtimes='{"runc": {}}'))


class AmdGpu(unittest.TestCase):
    """The GPU the real port reports of a server with no NVIDIA card, from stand-ins of the kernel's folder of GPUs
    and of /dev/kfd: a dedicated AMD card with the memory the kernel reports, and none for anything else, integrated
    graphics among them."""

    def gpu(self, *cards, kfd=True):
        """What gpu() reads where each of `cards` is the files (name: text) the kernel gives a render device, and
        /dev/kfd is there, or not."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "drm").mkdir()
        for number, files in enumerate(cards):
            device = root / "drm" / f"renderD{128 + number}" / "device"
            device.mkdir(parents=True)
            for name, text in files.items():
                (device / name).write_text(text, encoding="ascii")
        if kfd:
            (root / "kfd").touch()
        with (
            mock.patch.object(suite, "NVIDIA_DEVICE", root / "nvidia0"),
            mock.patch.object(suite, "DRM", root / "drm"),
            mock.patch.object(suite, "KFD", root / "kfd"),
        ):
            return suite.Suite.gpu()

    @staticmethod
    def card(memory, maker="samsung"):
        """The files of an AMD card whose video memory is `memory` bytes: amdgpu names the chip maker of a
        dedicated card's memory, and of no integrated GPU's."""
        return {
            "mem_info_vram_total": f"{memory}\n",
            "mem_info_vram_vendor": f"{maker}\n",
        }

    def test_a_dedicated_amd_card_s_memory_is_what_the_kernel_reports_rounded_up_to_gib(
        self,
    ):
        for memory, gib in ((17163091968, 16), (8573157376, 8), (4 * 2**30, 4)):
            with self.subTest(memory):
                self.assertEqual(
                    self.gpu(self.card(memory)), {"vendor": "amd", "memory_gib": gib}
                )

    def test_with_several_cards_the_biggest_dedicated_one_counts_and_an_integrated_one_does_not(
        self,
    ):
        small, big = self.card(8 * 2**30), self.card(16 * 2**30, "micron")
        integrated = self.card(32 * 2**30, "unknown")
        self.assertEqual(
            self.gpu(small, integrated, big), {"vendor": "amd", "memory_gib": 16}
        )

    def test_integrated_graphics_and_a_card_rocm_cannot_use_are_no_gpu(self):
        for label, cards, kfd in (
            (
                "an AMD APU, which the kernel gives no chip maker",
                [self.card(2**30, "unknown")],
                True,
            ),
            (
                "an AMD APU, whose newer kernel hides the chip maker",
                [{"mem_info_vram_total": f"{2**30}\n"}],
                True,
            ),
            ("Intel integrated graphics", [{"vendor": "0x8086\n"}], True),
            ("a card without AMD's compute interface", [self.card(16 * 2**30)], False),
            ("no render device", [], True),
        ):
            with self.subTest(label):
                self.assertIsNone(self.gpu(*cards, kfd=kfd))


if __name__ == "__main__":
    unittest.main()
