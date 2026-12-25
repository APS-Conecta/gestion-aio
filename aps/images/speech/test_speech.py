# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Speech model image from outside, through its HTTP API. Each check starts the image with no network at all
(docker run --network none) and posts to it from a second container that shares only its loopback, as
integration_openai's audio-to-text provider would: the file always named file.mp3, whatever it holds. The fixtures'
WebM (Opus) and MP4 (AAC) are their WAV encoded as a browser records it. The model list, GET /v1/models, is asked the
same way: the connector's model-list call, which its refresh makes and speech once answered with 501.

Usage: SPEECH_IMAGE=<image reference> python3 -I aps/images/speech/test_speech.py
"""

import json
import os
import random
import re
import struct
import subprocess
import time
import unittest
import uuid
import wave
from io import BytesIO
from pathlib import Path

IMAGE = os.environ.get("SPEECH_IMAGE", "")
FIXTURES = Path(__file__).resolve().parent / "fixtures"
ROOT = "http://127.0.0.1:8000"
URL = f"{ROOT}/v1/audio/transcriptions"
MODELS_URL = f"{ROOT}/v1/models"
SPEECH_MODEL = "parakeet"  # the one model's name, as the suite's connector asks for it (local_ai.SPEECH_MODEL)
READY = "Speech model ready on port 8000 with {} threads"
MEMORY = "2g"  # each container's ceiling
PACKAGES = "/usr/local/lib/python3.13/site-packages"
NATIVE = f"{PACKAGES}/transcribe_cpp_native-*.dist-info/licenses"
# Each part of the image: its licence file, and words only that licence holds.
LICENCES = {
    "transcribe.cpp": (
        f"{PACKAGES}/transcribe_cpp-*.dist-info/licenses/LICENSE",
        "The transcribe.cpp authors",
    ),
    "transcribe.cpp's libraries": (f"{NATIVE}/LICENSE", "The transcribe.cpp authors"),
    "ggml": (f"{NATIVE}/ggml/LICENSE", "The ggml authors"),
    "Silero VAD": (f"{NATIVE}/src/third_party/silero_vad/LICENSE", "Silero Team"),
    "miniz": (f"{NATIVE}/src/third_party/miniz/LICENSE", "RAD Game Tools"),
    "numpy": (f"{PACKAGES}/numpy-*.dist-info/licenses/LICENSE.txt", "NumPy Developers"),
    "PyAV": (f"{PACKAGES}/av-*.dist-info/licenses/LICENSE.txt", "original committers"),
    "the libraries PyAV bundles": (
        "/usr/share/doc/pyav/PYAV-LICENSES",
        "inside libavcodec Source: https://github.com/basswood-io/lamer",
    ),
    "the model": ("/usr/share/doc/parakeet/MODEL-LICENSE", "NVIDIA Corporation"),
}
# Runs in the client container: asks argv[1] with argv[3]'s method, argv[2]'s Content-Type on a body, and prints the
# answer's status, then its body.
CLIENT = """
import sys, urllib.error, urllib.request
data = None if sys.argv[3] == "GET" else sys.stdin.buffer.read()
headers = {} if data is None else {"Content-Type": sys.argv[2]}
request = urllib.request.Request(sys.argv[1], data, headers, method=sys.argv[3])
try:
    with urllib.request.urlopen(request, timeout=600) as response:
        status, body = response.status, response.read()
except urllib.error.HTTPError as error:
    status, body = error.code, error.read()
sys.stdout.write(f"{status}\\n{body.decode()}")
"""


def docker(*args, stdin=None):
    return subprocess.run(
        ["docker", *args], input=stdin, capture_output=True, check=True
    ).stdout.decode()


def serve(*options):
    """Starts the image with no network and the docker run options; its id and its log once it is ready (or ended)."""
    container = docker(
        "run", "--detach", "--network", "none", "--memory", MEMORY, *options, IMAGE
    ).strip()
    for _ in range(240):
        log = subprocess.run(
            ["docker", "logs", container], capture_output=True, check=False, text=True
        ).stdout
        running = (
            docker("inspect", "--format", "{{.State.Running}}", container).strip()
            == "true"
        )
        if "ready" in log or not running:
            return container, log
        time.sleep(0.5)
    raise AssertionError(f"the Speech model was not ready within 2 minutes: {log}")


def stop(container):
    subprocess.run(
        ["docker", "rm", "--force", container], capture_output=True, check=False
    )


def ask(container, url, method, content_type="application/octet-stream", stdin=b""):
    """The status and JSON body the Speech model running in `container` answers to the `method` request at `url`
    with the `stdin` body: the image runs the CLIENT script in a second container sharing only the model's loopback,
    interactive only when a body is sent, as the script treats a GET as bodyless."""
    body = method != "GET"
    out = docker(
        "run",
        "--rm",
        *("--interactive",) if body else (),
        "--network",
        f"container:{container}",
        "--memory",
        MEMORY,
        "--entrypoint",
        "python3",
        IMAGE,
        "-I",
        "-c",
        CLIENT,
        url,
        content_type,
        method,
        stdin=stdin if body else None,
    )
    status, _, answer = out.partition("\n")
    return int(status), json.loads(answer)


def multipart(fields):
    """The multipart/form-data body of the fields, a file field as (file name, bytes); its Content-Type and body."""
    boundary = uuid.uuid4().hex
    body = BytesIO()
    for name, value in fields.items():
        if isinstance(value, tuple):
            head = f'name="{name}"; filename="{value[0]}"\r\nContent-Type: audio/mpeg'
            value = value[1]
        else:
            head, value = f'name="{name}"', value.encode()
        body.write(
            f"--{boundary}\r\nContent-Disposition: form-data; {head}\r\n\r\n".encode()
            + value
            + b"\r\n"
        )
    body.write(f"--{boundary}--\r\n".encode())
    return f"multipart/form-data; boundary={boundary}", body.getvalue()


def in_image(*command):
    """What the command prints in a container of the image that has no network and does not start the model."""
    options = ("--rm", "--network", "none", "--memory", MEMORY, "--entrypoint")
    return docker("run", *options, command[0], IMAGE, *command[1:])


def wav(samples, rate=16000):
    """A 16-bit mono WAV of the samples, each between -1 and 1."""
    out = BytesIO()
    with wave.open(out, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(rate)
        file.writeframes(b"".join(struct.pack("<h", round(s * 32767)) for s in samples))
    return out.getvalue()


def room(seconds):
    """A quiet room: low noise at about -54 dBFS, the same on every run."""
    noise = random.Random(71)
    return wav([noise.gauss(0, 0.002) for _ in range(seconds * 16000)])


def seconds(path):
    with wave.open(str(path)) as file:
        return file.getnframes() / file.getframerate()


class Transcriptions(unittest.TestCase):
    """POST /v1/audio/transcriptions on one running Speech model."""

    @classmethod
    def setUpClass(cls):
        cls.container, _ = serve()

    @classmethod
    def tearDownClass(cls):
        stop(cls.container)

    def post(self, body, content_type="application/octet-stream", url=URL):
        """The status and JSON body the Speech model answers to the request body."""
        return ask(self.container, url, "POST", content_type, body)

    def transcribe(self, audio, **fields):
        return self.post(*reversed(multipart({"file": ("file.mp3", audio), **fields})))

    def assertRefused(self, status, answer, expected):
        self.assertEqual(
            (status, answer["error"]["type"]),
            (expected, "invalid_request_error"),
            answer,
        )

    def test_a_chilean_spanish_question_comes_back_with_capitals_punctuation_and_its_duration(
        self,
    ):
        sample = FIXTURES / "chilean-question.wav"
        status, answer = self.transcribe(
            sample.read_bytes(),
            model="parakeet",
            language="es",
            response_format="verbose_json",
        )
        self.assertEqual(status, 200, answer)
        self.assertEqual((answer["task"], answer["language"]), ("transcribe", "es"))
        self.assertRegex(answer["text"], r"[A-ZÁÉÍÓÚÑ]")
        self.assertRegex(answer["text"], r"[?.!,¿]")
        self.assertAlmostEqual(answer["duration"], seconds(sample), places=2)
        self.assertEqual(
            [(s["start"], s["end"], s["text"]) for s in answer["segments"]],
            [(0.0, answer["duration"], answer["text"])],
        )

    def test_spanish_comes_back_in_spanish(self):
        # Parakeet TDT 0.6B v3 answered «I'm sorry with my amiga Veronica and gymnasium» (gestion-aio#505)
        sample = (FIXTURES / "chilean-exercise.wav").read_bytes()
        status, answer = self.transcribe(sample)
        self.assertEqual(status, 200, answer)
        self.assertEqual(
            " ".join(re.findall(r"\w+", answer["text"].lower())),
            "voy a hacer ejercicio con mi amiga verónica y estamos buscando gimnasio no te entiendo nada"
            " hoy voy a realizar uno de mis sueños de la infancia",
        )

    def test_webm_and_mp4_named_file_mp3_are_decoded_by_their_content(self):
        length = seconds(FIXTURES / "chilean-question.wav")
        for name in ("chilean-question.webm", "chilean-question.mp4"):
            with self.subTest(name):
                status, answer = self.transcribe(
                    (FIXTURES / name).read_bytes(), response_format="verbose_json"
                )
                self.assertEqual(status, 200, answer)
                self.assertTrue(answer["text"])
                self.assertAlmostEqual(answer["duration"], length, delta=0.1)

    def test_a_question_asked_twice_over_30_seconds_comes_back_twice_as_one_segment(
        self,
    ):
        sample = FIXTURES / "chilean-question.wav"
        with wave.open(str(sample)) as file:
            rate, question = file.getframerate(), file.readframes(file.getnframes())
        silence = bytes(2 * rate * 16)
        out = BytesIO()
        with wave.open(out, "wb") as file:
            file.setparams((1, 2, rate, 0, "NONE", ""))
            file.writeframes(question + silence + question)
        once = self.transcribe(sample.read_bytes())[1]["text"]
        status, answer = self.transcribe(out.getvalue(), response_format="verbose_json")
        self.assertEqual((status, answer["text"]), (200, f"{once} {once}"))
        self.assertAlmostEqual(answer["duration"], 2 * seconds(sample) + 16, places=2)
        self.assertEqual(
            [(s["start"], s["end"], s["text"]) for s in answer["segments"]],
            [(0.0, answer["duration"], answer["text"])],
        )

    def test_a_request_writes_nothing_to_the_log(self):
        def log():
            return subprocess.run(
                ["docker", "logs", self.container],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                check=True,
            ).stdout

        before = log()
        self.assertIn(b"ready", before)
        sample = (FIXTURES / "chilean-question.wav").read_bytes()
        self.assertEqual(self.transcribe(sample)[0], 200)
        self.assertEqual(log(), before)

    def test_30_seconds_of_a_quiet_room_come_back_empty(self):
        status, answer = self.transcribe(
            room(30), language="es", response_format="verbose_json"
        )
        self.assertEqual(
            (status, answer["text"], answer["duration"]), (200, "", 30.0), answer
        )

    def test_json_is_the_default_format_and_carries_the_text_alone(self):
        status, answer = self.transcribe(
            (FIXTURES / "chilean-question.wav").read_bytes()
        )
        self.assertEqual((status, list(answer)), (200, ["text"]), answer)
        self.assertTrue(answer["text"])

    def test_a_tenth_of_a_second_is_read(self):
        self.assertEqual(self.transcribe(wav([0.1] * 1600))[0], 200)

    def test_a_wav_with_no_samples_or_under_a_tenth_of_a_second_comes_back_empty(self):
        for count in (0, 79, 1599):
            with self.subTest(count=count):
                status, answer = self.transcribe(
                    wav([0.1] * count), response_format="verbose_json"
                )
                self.assertEqual(
                    (status, answer["text"], answer["duration"]),
                    (200, "", round(count / 16000, 3)),
                )

    def test_audio_over_60_seconds_is_refused_and_60_pass(self):
        self.assertEqual(
            self.transcribe(wav([0.0] * 60 * 16000), response_format="verbose_json")[1][
                "duration"
            ],
            60.0,
        )
        self.assertRefused(*self.transcribe(room(61)), 400)

    def test_a_body_over_25_mib_is_refused(self):
        self.assertRefused(*self.post(b"x" * (25 * 1024 * 1024 + 1)), 413)

    def test_a_request_with_no_file_is_refused(self):
        self.assertRefused(*self.post(*reversed(multipart({"language": "es"}))), 400)

    def test_a_body_that_is_not_multipart_is_refused(self):
        self.assertRefused(*self.post(b"audio"), 400)

    def test_a_file_that_is_not_audio_is_refused(self):
        self.assertRefused(*self.transcribe(b"no audio here" * 100), 400)

    def test_a_response_format_other_than_json_and_verbose_json_is_refused(self):
        self.assertRefused(*self.transcribe(wav([]), response_format="srt"), 400)

    def test_another_path_is_not_served(self):
        self.assertRefused(*self.post(b"", url=MODELS_URL), 404)


class ModelList(unittest.TestCase):
    """GET /v1/models, the connector's model-list call, on one running Speech model: the one model under the
    name the suite's connector asks for, as OpenAI's list reads it, which integration_openai's refresh of the
    speech models offers the admin to pick from (gestion-aio#232: it answered 501, and the refresh failed)."""

    @classmethod
    def setUpClass(cls):
        cls.container, _ = serve()

    @classmethod
    def tearDownClass(cls):
        stop(cls.container)

    def get(self, url):
        """The status and JSON body the Speech model answers to a GET at `url`."""
        return ask(self.container, url, "GET")

    def test_the_connector_s_model_list_call_answers_the_one_model(self):
        status, answer = self.get(MODELS_URL)
        self.assertEqual(status, 200, answer)
        self.assertEqual(
            answer,
            {"object": "list", "data": [{"id": SPEECH_MODEL, "object": "model"}]},
            answer,
        )

    def test_another_path_is_not_served(self):
        status, answer = self.get(URL)
        self.assertEqual(
            (status, answer["error"]["type"]),
            (404, "invalid_request_error"),
            answer,
        )


class Licence(unittest.TestCase):
    def test_the_model_s_cc_by_4_0_licence_and_its_credits_ship_inside_the_image(self):
        text = in_image("cat", "/usr/share/doc/parakeet/MODEL-LICENSE")
        self.assertIn("Moondream trained NVIDIA's Parakeet TDT 0.6B v3", text)
        self.assertIn("handy-computer converted", text)
        self.assertIn(
            "Creative Commons Attribution 4.0 International Public License", text
        )

    def test_every_part_has_its_licence_file(self):
        for part, (file, words) in LICENCES.items():
            with self.subTest(part, file=file):
                found = in_image("sh", "-c", f"cat {file}")
                self.assertIn(words, " ".join(found.split()))

    def test_every_library_pyav_bundles_is_named_with_its_licence(self):
        notice = in_image("cat", "/usr/share/doc/pyav/PYAV-LICENSES")
        named = " ".join(re.findall(r"^Libraries: (.*)", notice, re.MULTILINE)).split()
        bundled = in_image("ls", f"{PACKAGES}/av.libs").split()
        self.assertGreater(len(bundled), 20)
        for library in bundled:
            with self.subTest(library):  # libx264-d6533a8d.so.165 is libx264
                self.assertIn(re.sub(r"-[0-9a-f]{8}\.so.*", "", library), named)
        full = set(re.findall(r"^Licence: .* in (\S+): (.*)", notice, re.MULTILINE))
        self.assertTrue(full)
        for folder, names in full:
            for name in names.split():
                with self.subTest(name):
                    self.assertIn(
                        "GENERAL PUBLIC LICENSE", in_image("cat", f"{folder}/{name}")
                    )


class Parts(unittest.TestCase):
    """How speech.py cuts long audio, on audio whose pauses are known: `parts` in the image, without the model."""

    def parts(self, seconds, *pauses):
        """Each part's first and last second, for a steady 440 Hz tone with the pauses, each (start, length, level)."""
        script = f"""
import json, sys
sys.path.insert(0, "/opt/speech")
import numpy, speech
audio = numpy.sin(numpy.arange(round({seconds} * 16000)) * 0.1728, dtype=numpy.float32) * 0.3
for start, length, level in {pauses!r}:
    audio[round(start * 16000) : round((start + length) * 16000)] *= level
parts = speech.parts(audio)
assert numpy.array_equal(numpy.concatenate(parts), audio), "a sample is lost or read twice"
print(json.dumps([part.size / 16000 for part in parts]))
"""
        ends, at = [], 0
        for length in json.loads(in_image("python3", "-I", "-c", script)):
            ends.append((at, at + length))
            at += length
        return ends

    def test_20_seconds_or_less_go_in_one_part(self):
        for length in (0.1, 19.5, 20):
            with self.subTest(length):
                self.assertEqual(self.parts(length, (12, 0.5, 0)), [(0, length)])

    def test_one_sample_over_20_seconds_is_cut(self):
        self.assertEqual(len(self.parts(20 + 1 / 16000)), 2)

    def test_a_cut_leaves_5_seconds_for_the_last_part(self):
        parts = self.parts(20.1, (18, 0.5, 0))
        self.assertLessEqual(parts[0][1], 15.1)

    def test_30_seconds_are_cut_at_the_pause(self):
        # a stop consonant's 50 ms of silence at 14 s is no pause, and the pause at 13 s holds the room's noise
        parts = self.parts(30, (13, 0.6, 0.01), (14, 0.05, 0))
        self.assertEqual(len(parts), 2)
        self.assertTrue(13 < parts[0][1] < 13.6, parts)

    def test_60_seconds_are_cut_at_a_pause_each_time(self):
        pauses = (12, 26, 41)
        parts = self.parts(60, *((start, 0.5, 0) for start in pauses))
        self.assertEqual(len(parts), 4)
        for (_, end), start in zip(parts, pauses, strict=False):
            self.assertTrue(start < end < start + 0.5, parts)

    def test_audio_without_a_pause_is_cut_too_and_no_part_is_over_19_seconds(self):
        for length in (20.5, 30, 38.1, 60):
            with self.subTest(length):
                sizes = [end - start for start, end in self.parts(length)]
                self.assertLessEqual(max(sizes), 19.0001)
                self.assertGreaterEqual(min(sizes), 4.9999)


class Threads(unittest.TestCase):
    """The threads the Speech model takes, for the cores Python sees (PYTHON_CPU_COUNT stands in for the machine)."""

    def threads(self, *environment):
        container, log = serve(
            *[part for variable in environment for part in ("--env", variable)]
        )
        stop(container)
        return log

    def test_200_requests_leave_no_thread_behind(self):
        def count():
            return int(docker("exec", container, "sh", "-c", "ls /proc/1/task | wc -l"))

        container, _ = serve()
        self.addCleanup(stop, container)
        content_type, body = multipart({"file": ("file.mp3", wav([0.0] * 16000))})
        send = f"""
import sys, urllib.request
body = sys.stdin.buffer.read()
for _ in range(int(sys.argv[1])):
    request = urllib.request.Request("{URL}", body, {{"Content-Type": "{content_type}"}})
    urllib.request.urlopen(request, timeout=600).read()
"""
        counts = []
        for requests in ("5", "195"):
            client = ("exec", "-i", container, "python3", "-I", "-c", send, requests)
            docker(*client, stdin=body)
            counts.append(count())
        self.assertLessEqual(counts[1], counts[0])

    def test_half_the_cores_at_least_1_and_at_most_4(self):
        for cores, threads in ((1, 1), (3, 1), (4, 2), (8, 4), (16, 4)):
            with self.subTest(cores=cores):
                self.assertIn(
                    READY.format(threads), self.threads(f"PYTHON_CPU_COUNT={cores}")
                )

    def test_speech_threads_overrides_them(self):
        self.assertIn(
            READY.format(3), self.threads("PYTHON_CPU_COUNT=16", "SPEECH_THREADS=3")
        )

    def test_a_speech_threads_below_1_or_not_a_number_stops_it_naming_the_variable(
        self,
    ):
        for value in ("0", "two"):
            with self.subTest(value):
                log = subprocess.run(
                    [
                        "docker",
                        "run",
                        "--rm",
                        "--network",
                        "none",
                        "--memory",
                        MEMORY,
                        "--env",
                        f"SPEECH_THREADS={value}",
                        IMAGE,
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertNotEqual(log.returncode, 0)
                self.assertIn(
                    "SPEECH_THREADS must be a whole number of at least 1", log.stderr
                )
                self.assertNotIn("ready", log.stdout)


if __name__ == "__main__":
    if not IMAGE:
        raise SystemExit(
            "usage: SPEECH_IMAGE=<image reference> python3 -I aps/images/speech/test_speech.py"
        )
    unittest.main()
