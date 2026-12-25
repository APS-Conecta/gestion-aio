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

REPO = Path(__file__).resolve().parents[2]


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
    """The GPU the real port reports of a server with no NVIDIA card, from stand-ins of the kernel's folders of GPUs
    and of /dev/kfd: a dedicated AMD card the pinned ROCm image runs on, with the memory the kernel reports, and none
    for anything else, integrated graphics among them."""

    def gpu(self, *cards, kfd=True):
        """What gpu() reads where each of `cards` is the target KFD gives a card, None when it lists none, and the
        files (name: text) the kernel gives its render device, and /dev/kfd is there, or not."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "drm").mkdir()
        nodes = [(0, 0)]  # the processor's own node: no target and no render device
        for number, (target, files) in enumerate(cards):
            device = root / "drm" / f"renderD{128 + number}" / "device"
            device.mkdir(parents=True)
            if target:
                nodes.append((target, 128 + number))
            for name, text in files.items():
                (device / name).write_text(text, encoding="ascii")
        for number, (target, minor) in enumerate(nodes):
            (root / "nodes" / str(number)).mkdir(parents=True)
            (root / "nodes" / str(number) / "properties").write_text(
                f"simd_count 64\ngfx_target_version {target}\ndrm_render_minor {minor}\n",
                encoding="ascii",
            )
        if kfd:
            (root / "kfd").touch()
        with (
            mock.patch.object(suite, "NVIDIA_DEVICE", root / "nvidia0"),
            mock.patch.object(suite, "DRM", root / "drm"),
            mock.patch.object(suite, "KFD", root / "kfd"),
            mock.patch.object(suite, "KFD_NODES", root / "nodes"),
        ):
            return suite.Suite.gpu()

    @staticmethod
    def card(memory, maker="samsung", target=100300):
        """An AMD card whose video memory is `memory` bytes: amdgpu names the chip maker of a dedicated card's memory,
        and of no integrated GPU's. Its target is an RX 6800's, gfx1030, unless said."""
        return target, {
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
        integrated = self.card(32 * 2**30, "unknown", 110501)
        self.assertEqual(
            self.gpu(small, integrated, big), {"vendor": "amd", "memory_gib": 16}
        )

    def test_a_card_the_pinned_rocm_image_is_not_built_for_does_not_count(self):
        newer = self.card(8 * 2**30, target=100300)
        for target in (90000, 100100, 100301, 100302):  # Vega, RX 5700, 6700 XT, 6600
            with self.subTest(target):
                other = self.card(16 * 2**30, target=target)
                self.assertIsNone(self.gpu(other))
                self.assertEqual(
                    self.gpu(other, newer), {"vendor": "amd", "memory_gib": 8}
                )

    def test_integrated_graphics_and_a_card_rocm_cannot_use_are_no_gpu(self):
        for label, cards, kfd in (
            (
                "an AMD APU, which the kernel gives no chip maker",
                [self.card(2**30, "unknown", 110501)],
                True,
            ),
            (
                "an AMD APU, whose newer kernel hides the chip maker",
                [(110501, {"mem_info_vram_total": f"{2**30}\n"})],
                True,
            ),
            ("Intel integrated graphics", [(None, {"vendor": "0x8086\n"})], True),
            ("a card without AMD's compute interface", [self.card(16 * 2**30)], False),
            ("no render device", [], True),
        ):
            with self.subTest(label):
                self.assertIsNone(self.gpu(*cards, kfd=kfd))


# AIO's services as SWITCH_CONTAINER reaches them, standing in for the mastercontainer's: the community containers AIO
# runs come in on argv, and what the script does to Docker is printed, then the list it leaves.
AIO_STAND_IN = r"""<?php
namespace AIO { class DependencyInjection { static function GetContainer() { return new \Services(); } } }
namespace {
    class Config {
        public $aioCommunityContainers;
        private $kept = [];
        function set($key, $value) { $this->kept[$key] = $value; }
        function get($key, $default) { return $this->kept[$key] ?? $default; }
    }
    class Docker { function __call($method, $args) { echo "$method $args[0]\n"; } }
    class Fetcher {
        function __construct(private Config $config) {}
        function GetContainerById($id) { return "$id of " . implode(',', $this->config->aioCommunityContainers); }
    }
    class Services {
        function get($class) {
            global $config, $docker, $fetcher;
            return match ($class) { 'AIO\Data\ConfigurationManager' => $config, 'AIO\Docker\DockerActionManager' => $docker,
                'AIO\ContainerDefinitionFetcher' => $fetcher };
        }
    }
    $config = new Config(); $config->aioCommunityContainers = json_decode($argv[1]);
    $docker = new Docker(); $fetcher = new Fetcher($config);
    register_shutdown_function(fn() => print('list ' . implode(',', $config->aioCommunityContainers) . "\n"));
"""


class OllamaEngine(unittest.TestCase):
    """«IA»'s engine as AIO runs it: one definition per image, «ollama» and «ollama-rocm», under one container name
    and one volume, so a switch leaves one engine running and the downloaded models in place."""

    @staticmethod
    def definition(name):
        path = REPO / "community-containers" / name / f"{name}.json"
        return json.loads(path.read_text(encoding="utf-8"))["aio_services_v1"]

    def switch(self, listed, settings):
        """What the real port's switch does to Docker and to the community containers `listed`, run by PHP over
        stand-ins of AIO's services."""
        port = mock.Mock()
        suite.Suite.switch_ollama(port, settings)
        (_, _, script), kwargs = port.mastercontainer.call_args
        body = "\n".join(line for line in script.splitlines() if "autoload" not in line)
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "switch.php"
            file.write_text(f"{AIO_STAND_IN}{body}\n}}\n", encoding="utf-8")
            return subprocess.run(
                ["php", str(file), json.dumps(listed)],
                input=kwargs["stdin"],
                capture_output=True,
                text=True,
                check=True,
            ).stdout.splitlines()

    def test_an_amd_gpu_gets_ollama_s_pinned_rocm_image_and_the_devices_rocm_needs_and_no_other_does(
        self,
    ):
        (standard,), (rocm,) = self.definition("ollama"), self.definition("ollama-rocm")
        # ollama/ollama:0.40.16-rocm, the version the standard image is pinned to; the devices are the ones of
        # `docker run` for AMD GPUs in Ollama's docs/docker.mdx at v0.40.16.
        self.assertEqual(
            (rocm["image"], rocm["image_tag"]),
            (
                "ollama/ollama",
                "sha256:85b3c895222b1ddc9d63c40b20fc74f37a37593dcbbdfbf28910a925e43ead00",
            ),
        )
        self.assertEqual(rocm["devices"], ["/dev/kfd", "/dev/dri"])
        # Ollama's Vulkan backend would use a dedicated GPU that «Revisar» does not count.
        self.assertNotIn("devices", standard)
        differing = ("display_name", "image_tag", "devices", "enable_nvidia_gpu")
        self.assertEqual(
            {k: v for k, v in rocm.items() if k not in differing},
            {k: v for k, v in standard.items() if k not in differing},
        )

    def test_the_switch_leaves_one_engine_under_the_definition_the_gpu_asks_for(self):
        for listed, gpu, left in (
            (["caddy"], None, "caddy,ollama"),
            (["caddy"], "amd", "caddy,ollama-rocm"),
            (["caddy", "ollama"], "amd", "caddy,ollama-rocm"),
            (["caddy", "ollama-rocm"], "nvidia", "caddy,ollama"),
            (["caddy", "ollama-rocm"], None, "caddy,ollama"),
            (["caddy", "ollama-rocm"], "amd", "caddy,ollama-rocm"),
        ):
            with self.subTest((listed, gpu)):
                done = self.switch(listed, {"gpu": gpu, "memory_gib": 8})
                # The engine AIO ran is stopped and removed, by the one name both definitions carry, before the
                # other's is created: its volume, with the models, is not touched.
                running = [
                    f"{step} nextcloud-aio-ollama of {','.join(listed)}"
                    for step in ("StopContainer", "DeleteContainer")
                    if {"ollama", "ollama-rocm"} & set(listed)
                ]
                self.assertEqual(done[: len(running)], running)
                self.assertEqual(
                    [line for line in done if line.startswith("CreateContainer")],
                    [f"CreateContainer nextcloud-aio-ollama of {left}"],
                )
                self.assertEqual(done[-1], f"list {left}")

    def test_off_removes_whichever_engine_is_listed(self):
        for engine in ("ollama", "ollama-rocm"):
            with self.subTest(engine):
                done = self.switch(["caddy", engine], None)
                self.assertIn(
                    f"DeleteContainer nextcloud-aio-ollama of caddy,{engine}", done
                )
                self.assertEqual(done[-1], "list caddy")


if __name__ == "__main__":
    unittest.main()
