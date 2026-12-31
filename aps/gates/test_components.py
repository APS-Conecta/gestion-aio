#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Components an administrator turns on or off (php/src/Data/ApsComponents.php), through AIO's own settings route
(ApsSuiteController) and the night's step, over stand-ins for AIO's configuration, for Docker and for the server's
hardware. The least a server needs is read from the one command's own installer."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
COMPONENTS = ("talk", "eurooffice", "clamav", "fulltextsearch")
PHP = r"""
namespace AIO { class ContainerDefinitionFetcher {
    public function GetContainerById(string $id): never { throw new \Exception('no address container'); }
} }
namespace AIO\Docker { class DockerActionManager {} }
namespace AIO\Data {
    class ConfigurationManager {
        public string $aioToken = 'token';
        public bool $isTalkEnabled = true;
        public OfficeSuite $officeSuite = OfficeSuite::Eurooffice;
        public bool $isClamavEnabled = true;
        public bool $isFulltextsearchEnabled = true;
        public bool $collaboraSeccompDisabled = false;
        public array $apsChosenComponents = [];
        public string $time = '06:00', $backupMode = '', $borgBackupHostLocation = '', $borgRemoteRepo = '';
        public function getDailyBackupTime(): string { return $this->time; }
        public function getLastBackupTime(): string { return ''; }
        public function areAutomaticUpdatesEnabled(): bool { return false; }
        public function startTransaction(): void {}
        public function commitTransaction(): void {}
    }
}
namespace AIO\Controller { function shell_exec(string $command): ?string { return null; } } // no Docker
namespace {
    [, $repo, $root, $case] = $argv;
    spl_autoload_register(fn($name) => require $repo . '/php/src/' . strtr(substr($name, 4), '\\', '/') . '.php');
    ini_set('error_log', '/dev/null');
    if (!function_exists('apcu_fetch')) {
        function apcu_fetch(string $key): bool { return false; }
        function apcu_add(string $key, mixed $value): bool { return true; }
    }
    $case = json_decode($case, true);
    $config = new AIO\Data\ConfigurationManager();
    foreach ($case['config'] as $name => $value) {
        $config->$name = $value;
    }
    $components = new AIO\Data\ApsComponents($config, $root, $case['architecture']);
    $suite = new AIO\Controller\ApsSuiteController(new AIO\Auth\AuthManager($config), $config,
        new AIO\Docker\DockerActionManager(), new AIO\ContainerDefinitionFetcher(), $components);
    $answers = [];
    foreach ($case['asked'] as $asked) {
        if ($asked === 'night') {
            $components->Apply();
            $answers[] = $suite->ReadSettings('token')['components'];
        } else {
            $answer = $suite->ChangeSetting($case['token'], $asked);
            $answers[] = is_array($answer) ? $answer['components'] : $answer;
        }
    }
    echo json_encode($answers);
}
"""


class Components(unittest.TestCase):
    def asked(
        self,
        *asked,
        memory_kib=8 * 2**20,
        cpus=4,
        architecture="x86_64",
        token="token",
        **config,
    ):
        """What AIO answers to each change asked for, a dict or the text of a body, or its Components after a "night"."""
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / "proc").mkdir()
            (Path(root) / "aps").symlink_to(REPO / "aps")
            (Path(root) / "proc/meminfo").write_text(f"MemTotal:  {memory_kib} kB\n")
            (Path(root) / "proc/cpuinfo").write_text(
                "".join(f"processor\t: {n}\n\n" for n in range(cpus))
            )
            case = {
                "config": config,
                "architecture": architecture,
                "token": token,
                "asked": [a if isinstance(a, str) else json.dumps(a) for a in asked],
            }
            r = subprocess.run(
                ["php", "-r", PHP, "--", str(REPO), root, json.dumps(case)],
                capture_output=True,
                check=False,
                text=True,
            )
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        return json.loads(r.stdout)

    def state(self, answer, name):
        """Whether the Component is on, and whether it will be after the night."""
        return answer[name]["on"], answer[name]["chosen"]

    def test_each_component_goes_off_and_comes_back_by_night_alone(self):
        for name in COMPONENTS:
            with self.subTest(name):
                off, night, on, second = self.asked(
                    {name: False}, "night", {name: True}, "night"
                )
                self.assertEqual(
                    [(True, False), (False, False), (False, True), (True, True)],
                    [self.state(a, name) for a in (off, night, on, second)],
                )
                for other in {*COMPONENTS} - {name}:
                    self.assertEqual((True, True), self.state(night, other))

    def test_a_choice_taken_back_before_the_night_changes_nothing(self):
        *_, back, night = self.asked({"talk": False}, {"talk": True}, "night")
        self.assertEqual((True, True), self.state(back, "talk"))
        self.assertEqual((True, True), self.state(night, "talk"))

    def test_the_choices_of_one_day_are_applied_together(self):
        *_, night = self.asked({"talk": False}, {"clamav": False}, "night")
        self.assertEqual(
            {"talk": False, "eurooffice": True, "clamav": False, "fulltextsearch": True},
            {name: night[name]["on"] for name in COMPONENTS},
        )  # fmt: skip

    def test_a_body_that_is_no_choice_changes_nothing(self):
        bodies = (
            {"talk": 0},
            {"talk": "false"},
            {"talk": None},
            {"imaginary": False},
            {"talk": False, "clamav": False},
            "[false]",
        )
        *answers, night = self.asked(*bodies, "night")
        self.assertEqual([False] * len(bodies), answers)
        self.assertTrue(all(night[name]["on"] for name in COMPONENTS))
        self.assertEqual([None], self.asked({"talk": False}, token="another"))

    def test_without_a_daily_backup_no_night_comes_and_no_choice_is_taken(self):
        self.assertEqual([False], self.asked({"talk": False}, time=""))

    def test_a_server_too_small_for_a_component_says_so_and_takes_no_choice(self):
        for server, said in (
            ({"memory_kib": 7 * 2**20}, "tiene 7 GiB de memoria"),
            ({"cpus": 1}, "tiene 1 núcleo(s) de CPU"),
            ({"architecture": "aarch64"}, "tiene un procesador aarch64"),
        ):
            with self.subTest(said):
                refused, night = self.asked(
                    {"clamav": True}, "night", isClamavEnabled=False, **server
                )
                self.assertFalse(refused)
                self.assertEqual((False, False), self.state(night, "clamav"))
                self.assertIn(said, night["clamav"]["refused"])
                # What is on may still go off, and that be taken back.
                off, back = self.asked({"talk": False}, {"talk": True}, **server)
                self.assertEqual((True, False), self.state(off, "talk"))
                self.assertEqual((True, True), self.state(back, "talk"))

    def test_the_installers_least_server_takes_every_component(self):
        # A server of 8 GiB shows less: the kernel keeps some. The installer rounds it up, and so does this.
        (night,) = self.asked("night", memory_kib=int(7.6 * 2**20), cpus=2)
        self.assertEqual({None}, {night[name]["refused"] for name in COMPONENTS})

    def test_the_search_is_refused_on_a_server_without_seccomp(self):
        off = {"isFulltextsearchEnabled": False, "isClamavEnabled": False}
        search, clamav = self.asked(
            {"fulltextsearch": True},
            {"clamav": True},
            collaboraSeccompDisabled=True,
            **off,
        )
        self.assertFalse(search)
        self.assertIn("seccomp", clamav["fulltextsearch"]["refused"])
        self.assertEqual((False, True), self.state(clamav, "clamav"))


if __name__ == "__main__":
    unittest.main()
