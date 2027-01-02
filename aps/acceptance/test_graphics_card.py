# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The release's test on a real graphics card (graphics-card/, #771), without the card: what counts as a model whole on
it, whether the machine's driver goes before the wizard installs one, how a card is held to 8 GB, and what the release
and the card's machine tell each other, against a stand-in for GitHub."""

import base64
import fnmatch
import http.server
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import ClassVar
from unittest import mock

import graphics_card

HERE = Path(__file__).resolve().parent
FOLDER = HERE / "graphics-card"
sys.path.insert(0, str(FOLDER))
import take_out

E2B = {"name": "gemma4:e2b-aps", "size": 387438345, "size_vram": 387438345}
BGE = {"name": "bge-m3:567m", "size": 689187061, "size_vram": 0}
WEIGHTS = "/root/.ollama/models/blobs/sha256-e2b"


def load(weights, *layers):
    """The engine's log of one load, as Ollama 0.40.16 writes it."""
    return (
        f'time=2026-12-31 level=INFO msg="starting llama-server" cmd="llama-server --model {weights} --port 41"\n'
        + "".join(f"load_tensors: offloaded {n} layers to GPU\n" for n in layers)
    )


WHOLE = load(WEIGHTS, "36/36", "5/5")  # the Model and what drafts for it
OTHER = load("/root/.ollama/models/blobs/sha256-bge", "0/25")


class Placement(unittest.TestCase):
    def placed(self, log, loaded=(BGE, E2B)):
        return graphics_card.placement(loaded, "gemma4:e2b-aps", log, WEIGHTS)

    def test_a_model_is_whole_on_the_card_when_every_layer_of_it_is_there(self):
        self.assertEqual(
            self.placed(OTHER + WHOLE + OTHER),
            (
                "gemma4:e2b-aps is loaded, all of it on the card (36/36 and 5/5 layers)",
                True,
            ),
        )

    def test_a_model_with_a_layer_off_the_card_is_not_though_the_engine_s_sizes_are_equal(
        self,
    ):
        """What the engine answered and logged of 10 layers on the card (#771): its sizes follow the last count alone."""
        for layers in (("10/36", "5/5"), ("36/36", "4/5"), ("0/36",), ()):
            with self.subTest(layers):
                said, whole = self.placed(WHOLE + load(WEIGHTS, *layers))
                self.assertFalse(whole)
                self.assertIn(
                    "gemma4:e2b-aps is loaded, NOT all of it on the card", said
                )

    def test_a_model_whose_sizes_differ_is_not(self):
        for there in (387438344, 0):
            with self.subTest(there):
                _, whole = self.placed(WHOLE, [{**E2B, "size_vram": there}])
                self.assertFalse(whole)

    def test_a_model_that_the_engine_does_not_have_loaded_is_not(self):
        said, whole = self.placed(WHOLE, [BGE])
        self.assertFalse(whole)
        self.assertIn("the engine does not have it loaded", said)


class AfterAChangeOfModel(unittest.TestCase):
    def alone(self, *loaded):
        return graphics_card.alone(loaded, "gemma4:e2b", "bge-m3:567m")

    def test_the_new_model_is_loaded_alone_or_beside_the_one_that_makes_the_vectors(
        self,
    ):
        new = {"name": "gemma4:e2b"}
        for loaded in ((new,), (new, BGE)):
            self.assertTrue(self.alone(*loaded)[1])
        self.assertEqual(
            self.alone(new, BGE)[0], "the engine has loaded gemma4:e2b and bge-m3:567m"
        )

    def test_the_replaced_one_still_there_or_the_new_one_missing_is_told(self):
        for loaded in (
            (),
            (BGE,),
            ({"name": "gemma4:e4b-aps"}, {"name": "gemma4:e2b"}),
            ({"name": "gemma4:e4b-aps"}, BGE),
        ):
            with self.subTest(loaded):
                self.assertFalse(self.alone(*loaded)[1])
        self.assertEqual(self.alone()[0], "the engine has loaded nothing")


class TheDriverGoesOrStays(unittest.TestCase):
    FACTS: ClassVar = {
        "source": "packages",
        "secure_boot": False,
        "nouveau": {"built": True, "blacklisted": True},
        "offered": ["nvidia-headless-no-dkms-590-server", "nvidia-utils-590-server"],
        "refused": "",
    }

    def stays(self, **facts):
        return graphics_card.stays(**{**self.FACTS, **facts})

    def test_it_goes_when_the_wizard_can_install_one_without_a_restart(self):
        for facts in (
            {},
            {"source": "NVIDIA's own installer"},
            {"nouveau": {"built": False, "blacklisted": False}},
        ):
            with self.subTest(facts):
                self.assertIsNone(self.stays(**facts))

    def test_it_stays_when_a_fact_says_that_the_wizard_could_not(self):
        for facts, why in (
            ({"source": None}, "nothing tells where it came from"),
            ({"secure_boot": True}, "Secure Boot is on"),
            (
                {"nouveau": {"built": True, "blacklisted": False}},
                "nouveau would take the card",
            ),
            ({"offered": [], "refused": "there is none"}, "there is none"),
        ):
            with self.subTest(facts):
                self.assertEqual(self.stays(**facts), why)

    def test_the_log_gets_the_four_facts(self):
        self.assertEqual(
            graphics_card.told(**self.FACTS),
            "the driver came from packages; Secure Boot is off; nouveau is built for this kernel and blacklisted; the "
            "repositories have nvidia-headless-no-dkms-590-server nvidia-utils-590-server",
        )
        self.assertEqual(
            graphics_card.told(
                source=None,
                secure_boot=True,
                nouveau={"built": False, "blacklisted": False},
                offered=[],
                refused="there is none",
            ),
            "the driver came from nobody knows where; Secure Boot is on; nouveau is not built for this kernel and not "
            "blacklisted; there is none",
        )


class Machine:
    """A server with a card, as take_out.py reads and changes it: `has` is what it has, `refuses` the commands that
    fail. With `held`, the driver is loaded again while its packages go, and that many rmmod find it in use."""

    UNITS: ClassVar = {
        "nvidia-cdi-refresh.path": "active",
        "nvidia-cdi-refresh.service": "activating",
        "nvidia-fabricmanager.service": "failed",
        "nvidia-persistenced.service": "active",
    }

    def __init__(self, *refuses, held=None):
        self.has = {"driver", "module", "toolkit", "runtime"}
        self.refuses, self.held, self.ran, self.slept = refuses, held, [], []

    def host(self, *command, failed):
        """The units that systemd lists, by the states and names asked for."""
        states = next(word for word in command if word.startswith("--state="))
        return "".join(
            f"{name} loaded {state} - -\n"
            for name, state in self.UNITS.items()
            if state in states.removeprefix("--state=").split(",")
            and any(fnmatch.fnmatch(name, each) for each in command[2:])
        )

    def modules(self):
        return ["nvidia_uvm", "nvidia"] if "module" in self.has else []

    def run(self, *command, failed, **_):
        line = " ".join(command)
        self.ran.append(line)
        if any(line.startswith(each) for each in self.refuses):
            raise take_out.Unreachable(failed)
        if line.startswith("rmmod"):
            if "driver" not in self.has and self.held:
                self.held -= 1
                raise take_out.Unreachable(failed)
            self.has.discard("module")
        if line.startswith("modprobe"):
            self.has.add("module")
        if "runtime.py" in line:
            self.has.discard("runtime")
        return ""

    def apt_get(self, *words, failed, **_):
        self.run("apt-get", *words, failed=failed)
        if words[0] == "purge":
            self.has -= {"toolkit"} if words[-1] == TOOLKIT else {"driver"}
            if words[-1] == DRIVER and self.held is not None:
                self.has.add("module")

    def installed(self, toolkit):
        name, kind = (TOOLKIT, "toolkit") if toolkit else (DRIVER, "driver")
        return [name] if kind in self.has else []

    def left(self, driver):
        return sorted(self.has if driver else self.has & {"toolkit", "runtime"})


TOOLKIT, DRIVER = "nvidia-container-toolkit", "nvidia-utils-590"
PURGE = "apt-get purge --allow-change-held-packages"  # the image holds its driver's
RUNNING = [name for name, state in Machine.UNITS.items() if state != "failed"]


class TakeOut(unittest.TestCase):
    """take_out.py's order and what it says, on a server of this file's own: what each command does to a real driver is
    seen on the card's machine alone."""

    def take(self, machine, **facts):
        """How it ended, what it said and what it told the wizard's test that it took."""
        said = []
        with tempfile.TemporaryDirectory() as folder:
            etc = Path(folder, "apt")
            lists = etc / "sources.list.d"
            lists.mkdir(parents=True)
            (lists / "cuda.list").write_text("deb https://developer.NVIDIA.com/cuda /")
            (lists / "ubuntu.sources").write_text("URIs: http://archive.ubuntu.com")
            taken = Path(folder, "taken")
            with (
                mock.patch.multiple(
                    take_out,
                    facts=lambda: {**TheDriverGoesOrStays.FACTS, **facts},
                    installed=machine.installed,
                    left=machine.left,
                    modules=machine.modules,
                    host=machine.host,
                    say=said.append,
                ),
                mock.patch.multiple(
                    take_out.nvidia, run=machine.run, apt_get=machine.apt_get, APT=etc,
                    DAEMON=Path(folder, "daemon.json"),
                ),
                mock.patch.object(take_out.shutil, "which", return_value=None),
                mock.patch.object(time, "sleep", machine.slept.append),
            ):  # fmt: skip
                code = 0
                try:
                    take_out.main(taken)
                except SystemExit as ended:
                    code = ended.code
            self.lists = sorted(path.name for path in lists.iterdir())
            return code, said[1:], taken.read_text() if taken.exists() else None

    def test_driver_toolkit_and_runtime_go_and_the_wizard_has_them_to_install(self):
        machine = Machine()
        code, said, taken = self.take(machine)
        self.assertEqual((code, taken, machine.has), (0, "driver toolkit", set()))
        self.assertEqual(
            said,
            ["the driver, the toolkit and Docker's runtime are out of the machine"],
        )
        self.assertEqual(self.lists, ["ubuntu.sources"])
        ran = machine.ran
        self.assertLess(ran.index("rmmod nvidia"), ran.index(f"{PURGE} {DRIVER}"))
        self.assertEqual(ran[-1], "systemctl restart docker")
        self.assertFalse([line for line in ran if line.startswith("journalctl")])

    def test_a_driver_loaded_again_while_its_packages_go_is_unloaded_after_them(self):
        for held, refuses in ((0, ()), (2, ()), (0, ("journalctl",))):
            with self.subTest(held=held, refuses=refuses):
                machine = Machine(*refuses, held=held)
                code, said, taken = self.take(machine)
                self.assertEqual((code, taken), (0, "driver toolkit"))
                self.assertEqual(machine.has, set())
                self.assertEqual(
                    said,
                    [
                        "the driver was loaded again while its packages went",
                        "the driver, the toolkit and Docker's runtime are out of the machine",
                    ],
                )
                self.assertEqual(len(machine.slept), held)
                after = machine.ran[machine.ran.index(f"{PURGE} {DRIVER}") + 1 :]
                self.assertRegex(after[0], r"^journalctl .*--since @\d+ .*nvidia")
                self.assertIn("rmmod nvidia", after)

    def test_one_that_something_holds_is_red_within_half_a_minute(self):
        machine = Machine(held=1000)
        code, said, taken = self.take(machine)
        self.assertEqual((code, taken), (1, None))
        self.assertEqual(said[-1], "left on the machine: module")
        self.assertGreater(len(machine.slept), 1)
        self.assertLessEqual(sum(machine.slept), 30)

    def test_what_may_load_the_driver_stops_before_the_modules_go(self):
        machine = Machine()
        self.take(machine)
        before = machine.ran[: machine.ran.index("rmmod nvidia_uvm")]
        self.assertEqual(
            [line for line in before if line.startswith("systemctl")],
            [f"systemctl stop {name}" for name in RUNNING],
        )

    def test_a_driver_that_cannot_be_unloaded_is_put_back_and_only_the_toolkit_goes(
        self,
    ):
        machine = Machine("rmmod nvidia")
        code, said, taken = self.take(machine)
        self.assertEqual((code, taken), (0, "toolkit"))
        self.assertEqual(machine.has, {"driver", "module"})
        self.assertIn("modprobe nvidia_uvm", machine.ran)
        self.assertEqual(
            [line for line in machine.ran if line.startswith("systemctl start")],
            [f"systemctl start {name}" for name in RUNNING],
        )
        self.assertEqual(
            said,
            [
                "the driver's install was not tried on this machine: it is in use and could not be unloaded",
                "the toolkit and Docker's runtime are out of the machine",
            ],
        )

    def test_a_driver_that_does_not_come_back_is_red(self):
        machine = Machine("rmmod nvidia", "nvidia-smi -L")
        code, said, taken = self.take(machine)
        self.assertEqual((code, taken), (1, None))
        self.assertIn("the driver that stays does not find the card", said[0])

    def test_with_a_fact_against_it_the_driver_is_not_touched(self):
        machine = Machine()
        code, said, taken = self.take(
            machine, nouveau={"built": True, "blacklisted": False}
        )
        self.assertEqual((code, taken), (0, "toolkit"))
        self.assertFalse([line for line in machine.ran if line.startswith("rmmod")])
        self.assertEqual(
            said[0],
            "the driver's install was not tried on this machine: nouveau would take the card",
        )

    def test_with_secure_boot_on_nothing_goes_as_the_wizard_would_install_nothing(self):
        machine = Machine()
        code, said, taken = self.take(machine, secure_boot=True)
        self.assertEqual((code, taken, machine.ran), (0, "", []))
        self.assertEqual(
            said,
            [
                "the driver's install was not tried on this machine: Secure Boot is on",
                "nor was the toolkit's: with Secure Boot on the wizard installs nothing",
            ],
        )

    def test_a_removal_that_fails_half_way_is_red_and_says_what_is_left(self):
        for refused in (
            f"{PURGE} {DRIVER}",
            f"{PURGE} {TOOLKIT}",
            "systemctl restart docker",
        ):
            with self.subTest(refused):
                code, said, taken = self.take(Machine(refused))
                self.assertEqual((code, taken), (1, None))
                self.assertIn("the removal failed: ", said[-2])
                self.assertIn("left on the machine: ", said[-1])


NONE = "the wizard finds none in the repositories for this card and kernel"
# dpkg's list of packages, and what apt says that purging the driver's takes.
STATUS = """Package: nvidia-utils-590
Status: hold ok installed

Package: linux-image-6.17
Status: hold ok installed

Package: libnvidia-cfg1-590
Status: hold ok installed

Package: nvidia-utils-590-doc
Status: install ok installed
"""
PURGED = """The following packages will be REMOVED:
  libnvidia-cfg1-590* nvidia-utils-590*
Purg nvidia-utils-590 [590.48.01]
Purg libnvidia-cfg1-590:amd64 [590.48.01]
"""


class TheMachineIsRead(unittest.TestCase):
    """take_out.py's own reading of the machine, over what the server's commands and files say."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        (self.folder / "daemon.json").write_text("{}")
        (self.folder / "status").write_text(STATUS)
        self.says = {"dpkg-query": "bash installed\n", "docker": '{"runc":{}}'}
        self.refuses, self.found, self.apt, self.ran = set(), set(), [], []
        nvidia = take_out.nvidia
        for patch in (
            mock.patch.multiple(
                take_out, host=self.host, CDI=(), STATUS=self.folder / "status"
            ),
            mock.patch.multiple(
                nvidia,
                DAEMON=self.folder / "daemon.json",
                LOADED=self.folder / "loaded",
                NOUVEAU=self.folder / "nouveau",
                APT=self.folder / "apt",
                run=self.run_command,
                apt_get=self.apt_get,
            ),
            mock.patch.object(
                take_out.shutil,
                "which",
                lambda name: f"/usr/bin/{name}" if name in self.found else None,
            ),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def host(self, *command, failed):
        if command[0] in self.refuses:
            raise take_out.Unreachable(failed)
        return self.says.get(command[0], "")

    def run_command(self, *command, failed):
        self.ran.append(command)
        if command[0] == "python3":
            subprocess.run(command, check=True)

    def apt_get(self, *words, failed):
        self.apt.append(words)
        if {*words} & self.refuses:
            raise take_out.Unreachable(failed)
        return PURGED if "-s" in words else ""

    def has(self, *names):
        self.says["dpkg-query"] = "".join(f"{name} installed\n" for name in names)

    def test_the_toolkit_s_packages_are_told_from_the_driver_s(self):
        self.has(
            "nvidia-utils-590-server",
            "libnvidia-compute-590-server:amd64",
            "libnvidia-container1:amd64",
            "nvidia-container-toolkit",
            "bash",
        )
        self.says["dpkg-query"] += "nvidia-settings config-files\n"
        self.assertEqual(
            take_out.installed(toolkit=True),
            ["libnvidia-container1:amd64", "nvidia-container-toolkit"],
        )
        self.assertEqual(
            take_out.installed(toolkit=False),
            ["nvidia-utils-590-server", "libnvidia-compute-590-server:amd64"],
        )

    def facts(self):
        with (
            mock.patch.object(take_out, "offered", lambda: (["a"], "")),
            mock.patch.object(take_out.nvidia, "secure_boot", lambda: False),
        ):
            return take_out.facts()

    def test_where_the_driver_came_from(self):
        for found, refuses, source in (
            ({"nvidia-smi"}, set(), "packages"),
            ({"nvidia-smi", "nvidia-uninstall"}, {"dpkg"}, "NVIDIA's own installer"),
            ({"nvidia-smi"}, {"dpkg"}, None),
        ):
            with self.subTest(source):
                self.found, self.refuses = found, refuses
                self.assertEqual(self.facts()["source"], source)

    def test_whether_nouveau_would_take_the_card(self):
        for line, off in (
            ("blacklist nouveau", True),
            ("alias nouveau off", True),
            ("install nouveau /bin/false", True),
            ("options nouveau modeset=0", False),
        ):
            with self.subTest(line):
                self.says["modprobe"] = f"options snd index=0\n{line}\n"
                self.assertIs(self.facts()["nouveau"]["blacklisted"], off)
        for refuses, built in (({"modinfo"}, False), (set(), True)):
            with self.subTest(built=built):
                self.refuses = refuses
                self.assertIs(self.facts()["nouveau"]["built"], built)

    def offered(self, brought=(), refused="", distribution="ubuntu"):
        """The driver offered and what apt did, when the tool that finds it brings those packages. `self.read` is the
        list of packages that the wizard's reading had before it."""

        def driver():
            yield [take_out.FINDER]
            settings = Path(os.environ["APT_CONFIG"]).read_text()
            self.read = Path(settings.split('"')[1]).read_text()
            if refused:
                raise take_out.Unreachable(refused)
            yield ["a", "b"]

        self.apt.clear()
        with mock.patch.multiple(
            take_out.nvidia,
            system=lambda: (distribution, ""),
            ubuntu_driver=driver,
            simulated=lambda _: (list(brought), []),
        ):
            found = take_out.offered()
        self.assertNotIn("APT_CONFIG", os.environ)
        return found, self.apt

    def test_the_wizard_s_driver_is_found_and_the_tool_that_finds_it_goes(self):
        finder = take_out.FINDER
        came_and_went = [
            ("install", "--no-install-recommends", finder),
            ("purge", "--allow-change-held-packages", "-s"),
            ("purge", finder, "dep"),
        ]
        self.assertEqual(
            self.offered([finder, "dep"]), ((["a", "b"], ""), came_and_went)
        )
        none = take_out.nvidia.NO_DRIVER
        self.assertEqual(
            self.offered([finder, "dep"], refused=none),
            (([], f"{NONE}: {none}"), came_and_went),
        )

    def test_the_repositories_are_read_as_if_the_machine_had_no_driver(self):
        self.has("nvidia-utils-590", "libnvidia-cfg1-590:amd64", "linux-image-6.17")
        _, [simulation] = self.offered()
        self.assertEqual(simulation[-2:], ("nvidia-utils-590", "libnvidia-cfg1-590:amd64"))  # fmt: skip
        self.assertEqual(
            self.read,
            "Package: linux-image-6.17\nStatus: hold ok installed\n\n"
            "Package: nvidia-utils-590-doc\nStatus: install ok installed\n",
        )
        self.assertEqual((self.folder / "status").read_text(), STATUS)

    def test_a_refusal_of_apt_is_not_told_as_repositories_that_have_none(self):
        finder, silent = take_out.FINDER, ([], take_out.NO_ANSWER)
        self.assertEqual(self.offered(refused=take_out.nvidia.NOT_FOUND)[0], silent)
        for refused in ("-s", "install"):
            with self.subTest(refused):
                self.refuses = {refused}
                found, apt = self.offered([finder])
                self.assertEqual((found, apt[-1]), (silent, ("purge", finder)))

    def test_apt_is_not_asked_for_a_tool_that_was_there_or_outside_ubuntu(self):
        found, [simulation] = self.offered()
        self.assertEqual((found, simulation[0]), ((["a", "b"], ""), "purge"))
        self.assertIn("-s", simulation)
        self.assertEqual(
            self.offered([take_out.FINDER], distribution="debian"),
            (([], "this test reads Ubuntu's alone"), []),
        )

    def test_nothing_is_left_on_a_clean_server(self):
        self.assertEqual(take_out.left(driver=True), [])

    def test_all_that_is_left_is_named(self):
        self.has("nvidia-utils-590-server", "nvidia-container-toolkit")
        self.found = {"nvidia-ctk", "nvidia-smi"}
        self.says["docker"] = '{"nvidia":{}}'
        for name in ("loaded", "nouveau"):
            (self.folder / name).touch()
        self.assertEqual(
            take_out.left(driver=True),
            [
                "nvidia-container-toolkit",
                "nvidia-ctk",
                "Docker's nvidia runtime",
                "nvidia-utils-590-server",
                "nvidia-smi",
                "the driver in the kernel",
                "nouveau in the kernel",
            ],
        )

    def test_a_driver_that_stays_is_not_told_as_left(self):
        self.has("nvidia-utils-590-server", "nvidia-container-toolkit")
        self.found = {"nvidia-smi"}
        self.says["docker"] = "{}"
        (self.folder / "daemon.json").write_text('{"runtimes":{"nvidia":{}}}')
        (self.folder / "loaded").touch()
        self.assertEqual(
            take_out.left(driver=False),
            ["nvidia-container-toolkit", "Docker's nvidia runtime"],
        )

    def test_docker_s_settings_keep_all_but_the_card_s_runtime(self):
        daemon = self.folder / "daemon.json"
        daemon.write_text(
            '{"default-runtime":"nvidia","runtimes":{"nvidia":{"path":"nvidia-container-runtime"}},"log-driver":"local"}'
        )
        take_out.take_toolkit()
        self.assertEqual(json.loads(daemon.read_text()), {"log-driver": "local"})
        self.assertEqual(self.ran[-1], ("systemctl", "restart", "docker"))


class Answered(unittest.TestCase):
    def test_an_answer_s_detail_with_no_text_and_a_sentence_with_no_label_count_too(
        self,
    ):
        """«IA» v0.5.0: a statement is a sentence, with no label, or a detail, whose text may be empty."""
        statements = [
            {"text": "Cada 48 horas.", "sources": [1], "label": None},
            {"text": "", "sources": [], "label": "Plazo"},
        ]
        self.assertEqual(
            graphics_card.answered(statements),
            "«IA» answered: 2 statements, 14 characters",
        )

    def test_the_log_gets_the_shape_of_the_answer_and_none_of_its_text(self):
        statements = [{"text": "Cada 48 horas."}, {"text": "Como máximo."}]
        self.assertEqual(
            graphics_card.answered(statements),
            "«IA» answered: 2 statements, 26 characters",
        )


class HeldTo8GB(unittest.TestCase):
    def test_what_a_card_of_8_gb_does_not_have_is_taken_until_the_test_ends(self):
        self.assertEqual(graphics_card.beyond(16384), 8594128896)
        cuda = """class Call:
    def __init__(self, name): self.__name__ = name
    def __call__(self, *given): return 2 * (self.__name__ == "cuMemAlloc_v2" and given[1].value > 2**33)
class CDLL:
    def __init__(self, name): pass
    def __getattr__(self, name): return Call(name)
import ctypes; ctypes.CDLL = CDLL
"""
        for asked, ended in (
            (1024, (0, "held\n", "")),
            (2**34, (1, "", "cuMemAlloc_v2 answered 2\n")),
        ):
            run = subprocess.run(
                [sys.executable, "-c", cuda + graphics_card.HOLD, str(asked)],
                input="",
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual((run.returncode, run.stdout, run.stderr), ended)

    def smi(self, *asked, status=0):
        """What the stand-in prints when the real nvidia-smi, of a card of 16 GB, is beside it."""
        with tempfile.TemporaryDirectory() as folder:
            real = Path(folder, "nvidia-smi")
            real.write_text(
                "#!/bin/sh\n"
                f"[ {status} = 0 ] || exit {status}\n"
                'case "$*" in\n'
                "  *=memory.total*) echo 16384 ;;\n"
                "  *=name,memory.total*) echo 'Tesla T4, 16384, 116384' ;;\n"
                "esac\n"
            )
            real.chmod(0o755)
            stand_in = Path(folder, "held")
            stand_in.write_text(graphics_card.stand_in(real))
            return subprocess.run(
                ["bash", stand_in, *asked], capture_output=True, text=True, check=False
            )

    def test_the_stand_in_says_8_gb_wherever_the_driver_says_the_card_s_memory(self):
        for query, said in (
            ("memory.total", "8188\n"),
            ("name,memory.total", "Tesla T4, 8188, 116384\n"),
        ):
            run = self.smi(f"--query-gpu={query}", "--format=csv,noheader,nounits")
            self.assertEqual((run.returncode, run.stdout), (0, said))

    def test_a_driver_that_does_not_answer_fails_the_stand_in_too(self):
        self.assertNotEqual(
            self.smi("--query-gpu=memory.total", status=9).returncode, 0
        )


# GitHub's contents of the private repository: a file for each path asked, there after $AFTER looks.
GH = """#!/usr/bin/env bash
echo "$*" >> "$FAKE/calls"
case "$*" in
  *dispatches*) cat > "$FAKE/dispatched"; exit "$REFUSED" ;;
esac
path="${!#}"
echo x >> "$FAKE/looks"
if [ "$(wc -l < "$FAKE/looks")" -gt "$AFTER" ] && [ -e "$FAKE/$(basename "$path")" ]; then
  cat "$FAKE/$(basename "$path")"
else
  echo '{"message": "Not Found", "status": "404"}' # as gh does, on its standard output
  echo 'gh: Not Found (HTTP 404)' >&2
  exit 1
fi
"""


class Fakes(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.fake = Path(folder.name)
        (self.fake / "temp").mkdir()
        for name, text in (
            ("gh", GH),
            ("sleep", '#!/bin/sh\necho "$1" >> "$FAKE/slept"\n'),
        ):
            (self.fake / name).write_text(text)
            (self.fake / name).chmod(0o755)

    def run_script(self, name, *args, **env):
        return subprocess.run(
            ["bash", FOLDER / name, *args],
            env={
                "PATH": f"{self.fake}:{os.environ['PATH']}",
                "FAKE": str(self.fake),
                "AFTER": "0",
                "REFUSED": "0",
                "ID": "51698654589-1",
                "VERSION": "v1.7.0",
                "COMMIT": "a" * 40,
                "RUNNER_TEMP": str(self.fake / "temp"),
                **env,
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def waited(self):
        slept = self.fake / "slept"
        return sum(map(int, slept.read_text().split())) if slept.exists() else 0


class TheRelease(Fakes):
    def test_it_sends_the_version_the_commit_and_its_id_and_waits_for_a_machine(self):
        (self.fake / "started.json").write_text('{"run": "https://example/1"}')
        run = self.run_script("release.sh", "start", AFTER="3")
        self.assertEqual(run.returncode, 0, run.stderr)
        sent = json.loads((self.fake / "dispatched").read_text())
        until = sent["client_payload"].pop("until")
        self.assertAlmostEqual(until, time.time() + 50 * 60, delta=60)
        self.assertEqual(
            sent,
            {
                "event_type": "release",
                "client_payload": {
                    "version": "v1.7.0",
                    "commit": "a" * 40,
                    "id": "51698654589-1",
                },
            },
        )
        self.assertIn(
            "repos/APS-Conecta/release-gpu/contents/results/51698654589-1/started.json",
            (self.fake / "calls").read_text(),
        )
        self.assertEqual(
            run.stdout,
            "The machine with the graphics card started: https://example/1\n",
        )

    def test_no_machine_within_the_limit_is_red_and_says_so(self):
        run = self.run_script("release.sh", "start")
        self.assertEqual(run.returncode, 1)
        self.assertIn("::error::No machine with a graphics card started", run.stdout)
        self.assertEqual(self.waited(), 50 * 60)

    def test_a_refused_start_is_red_at_once(self):
        run = self.run_script("release.sh", "start", REFUSED="1")
        self.assertNotEqual(run.returncode, 0)
        self.assertFalse((self.fake / "looks").exists())

    def ended(self, outcome):
        said = "16 GB: a answered, all of it on the card\n::error::8 GB: b answered"
        (self.fake / "ended.json").write_text(
            json.dumps({"outcome": outcome, "run": "https://example/1", "said": said})
        )
        return self.run_script("release.sh", "wait", AFTER="2")

    def test_it_repeats_what_the_card_s_run_said_which_commands_nothing_here(self):
        run = self.ended("success")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("> 16 GB: a answered, all of it on the card\n", run.stdout)
        self.assertIn("> ::error::8 GB: b answered\n", run.stdout)
        self.assertEqual(self.waited(), 2 * 60)

    def test_any_other_outcome_is_red(self):
        for outcome in ("failure", "cancelled", "skipped", ""):
            with self.subTest(outcome):
                run = self.ended(outcome)
                self.assertEqual(run.returncode, 1)
                self.assertIn(
                    "::error::The suite failed on the graphics card", run.stdout
                )

    def test_a_run_that_never_answers_is_red_within_the_token_s_hour(self):
        run = self.run_script("release.sh", "wait")
        self.assertEqual(run.returncode, 1)
        self.assertIn("::error::The graphics card's run did not answer", run.stdout)
        self.assertEqual(self.waited(), 57 * 60)


class GitHub(http.server.BaseHTTPRequestHandler):
    """GitHub's contents, which take a file at the second time it is sent."""

    asked: ClassVar = []

    def do_PUT(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.asked.append((self.path, self.headers["Authorization"], json.loads(body)))
        self.send_response(502 if len(self.asked) == 1 else 201)
        self.end_headers()

    def log_message(self, *_):
        pass


class TheMachine(Fakes):
    def said(self, moment, **env):
        """What the machine writes at that moment: its path, its authorization and the result."""
        GitHub.asked.clear()
        with http.server.HTTPServer(("127.0.0.1", 0), GitHub) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            say = (FOLDER / "say.py").read_text(encoding="utf-8")
            run = subprocess.run(
                [sys.executable, "-", moment],
                input=say.replace("PAUSE = 5, 10", "PAUSE = 5, 0"),
                env={
                    "ID": "51698654589-1",
                    "RUNNER_TEMP": str(self.fake),
                    "GITHUB_REPOSITORY": "APS-Conecta/release-gpu",
                    "GITHUB_RUN_ID": "7",
                    "GITHUB_SERVER_URL": "https://github.com",
                    "GITHUB_API_URL": f"http://127.0.0.1:{server.server_port}",
                    "GH_TOKEN": "a-token",
                    **env,
                },
                capture_output=True,
                text=True,
                check=False,
            )
            server.shutdown()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(len(GitHub.asked), 2)
        path, authorization, body = GitHub.asked[-1]
        return path, authorization, json.loads(base64.b64decode(body["content"]))

    def test_it_writes_under_the_release_s_id_how_its_run_ended(self):
        (self.fake / "graphics-card.txt").write_text("16 GB: a answered\n")
        self.assertEqual(
            self.said("ended", OUTCOME="success"),
            (
                "/repos/APS-Conecta/release-gpu/contents/results/51698654589-1/ended.json",
                "Bearer a-token",
                {
                    "outcome": "success",
                    "run": "https://github.com/APS-Conecta/release-gpu/actions/runs/7",
                    "said": "16 GB: a answered\n",
                },
            ),
        )

    def test_it_says_that_it_started_before_the_test_said_anything(self):
        path, _, result = self.said("started")
        self.assertTrue(path.endswith("/started.json"))
        self.assertEqual((result["outcome"], result["said"]), ("", ""))

    def test_the_test_runs_for_a_release_s_version_alone(self):
        for version in ("", "v0.0.0-ci.9", "v1.6", "v1.6.0; true", "main"):
            with self.subTest(version):
                run = self.run_script("run.sh", version, GITHUB_ACTIONS="true")
                self.assertEqual(run.returncode, 2)
                self.assertIn("usage: ", run.stderr)

    def test_the_server_gets_a_test_build_s_services_and_roots(self):
        """run.sh's own lines with the real package.sh, which refuses another number of images than it asks for."""
        lines = re.findall(
            r"(?m)^(?:export TAG=|image=|aps/release/package\.sh |sudo tar ).*$",
            (FOLDER / "run.sh").read_text(encoding="utf-8"),
        )
        self.assertEqual(len(lines), 4, lines)
        run = subprocess.run(
            ["bash", "-euc", "\n".join(['sudo() { "$@"; }', *lines])],
            cwd=HERE.parents[1],
            env={**os.environ, "work": str(self.fake), "INSTALLED": str(self.fake)},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        services = json.loads((self.fake / "services.json").read_text(encoding="utf-8"))
        self.assertIs(services["test_build"], True)
        self.assertTrue(list((self.fake / "trusted-cacerts").glob("*.crt")))

    def test_it_runs_on_a_disposable_machine_alone(self):
        run = self.run_script("run.sh", "v1.6.0", GITHUB_ACTIONS="")
        self.assertEqual(run.returncode, 2)
        self.assertIn("disposable", run.stderr)


if __name__ == "__main__":
    unittest.main()
