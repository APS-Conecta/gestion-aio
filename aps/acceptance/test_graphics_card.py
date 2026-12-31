# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The release's test on a real graphics card (graphics-card/, #771), without the card: what counts as a model whole on
it, how a card is held to 8 GB, and what the release and the card's machine tell each other, against a stand-in for
GitHub."""

import base64
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import ClassVar

import graphics_card

HERE = Path(__file__).resolve().parent
FOLDER = HERE / "graphics-card"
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
                "gemma4:e2b-aps answered, all of it on the card (36/36 and 5/5 layers)",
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
                    "gemma4:e2b-aps answered, NOT all of it on the card", said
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


class Answered(unittest.TestCase):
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

    def test_it_runs_on_a_disposable_machine_alone(self):
        run = self.run_script("run.sh", "v1.6.0", GITHUB_ACTIONS="")
        self.assertEqual(run.returncode, 2)
        self.assertIn("disposable", run.stderr)


if __name__ == "__main__":
    unittest.main()
