# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Speech model: Parakeet Ultra (8-bit), NVIDIA's Parakeet TDT 0.6B v3 as Moondream trained it further, through
transcribe.cpp, on the processor or the server's graphics card, behind a minimal OpenAI-style speech-to-text endpoint,
POST /v1/audio/transcriptions, which integration_openai's audio-to-text provider reaches through its speech address, and
the model list, GET /v1/models, which the connector's model-list call asks when its list refreshes: the one model under
the name the suite's connector asks for (gestion-aio#232 — it answered 501, and the refresh failed every time it ran),
with the device it runs on.

The request is multipart: `file` (required), `model` and `language` (optional: there is one model, and it finds the
language itself), `response_format` (`json`, the default, or `verbose_json`). The audio is decoded by its content
whatever the file is named, so WAV, WebM and MP4 all pass, and resampled to 16 kHz mono. The answer is OpenAI's JSON:
the text, and for verbose_json also the duration and one segment spanning the audio, which integration_openai reads as
the audio's length. Audio shorter than SHORTEST comes back empty; audio over MAX_SECONDS or a body over MAX_BYTES
is refused. Audio longer than WHOLE is cut, by parts(), and its parts' texts are joined.

The model runs on a dedicated graphics card of any brand, through Vulkan, once the card has passed check();
SPEECH_DEVICE=cpu keeps it on the processor. The processor answers whatever the card does not.

It answers one request at a time (HTTPServer handles each before it accepts the next), with threads() threads, and
reads nothing from the network: the model is part of the image.
"""

import difflib
import glob
import io
import json
import multiprocessing
import os
import re
import sys
from email.parser import BytesParser
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import av
import numpy

MODEL = "/opt/parakeet/parakeet-ultra-Q8_0.gguf"  # the image's build checked it against its checksum
MODEL_NAME = "parakeet"  # the one model's name, as the suite's connector asks for it (local_ai.SPEECH_MODEL)
PORT = 8000
PATH = "/v1/audio/transcriptions"
MODELS = "/v1/models"  # the connector's model-list call, as integration_openai's refresh asks it
RATE = 16000  # samples per second the model takes
MAX_SECONDS = 60  # twice the longest piece «Escriba Virtual» sends
SHORTEST = (
    RATE // 10
)  # samples: no word is shorter than a tenth of a second, and the model fails under 80 samples
WHOLE = 20 * RATE  # samples: in longer audio the model loses sentences
LONGEST = 19 * RATE  # samples of a part cut from longer audio, at most
LEFT = 5 * RATE  # samples a cut leaves for the last part, at least
PAUSE = RATE // 2  # samples: about the pause between two sentences
MAX_BYTES = 25 * 1024 * 1024  # OpenAI's own limit on an upload
FORMATS = ("json", "verbose_json")
DEVICES = ("auto", "gpu", "cpu")  # SPEECH_DEVICE's values
CARDS = ("/dev/dri/renderD*", "/dev/nvidia[0-9]*")  # a graphics card, as AIO passes it
CARD_WAIT = 120  # seconds the card has to load the model, or to write a part
CHECK = ("chilean-exercise.wav", "chilean-question.wav", "chilean-exercise.wav")
# the words the processor writes for the 32 seconds of CHECK
EXERCISE = """voy a hacer ejercicio con mi amiga verónica y estamos buscando gimnasio no te entiendo nada
hoy voy a realizar uno de mis sueños de la infancia"""
QUESTION = "tú sabes si esta persona ha presentado este tipo de obras artísticas en otros países"
CHECK_WORDS = f"{EXERCISE} {QUESTION} {EXERCISE}".split()
MISSES = 3  # of them, at most: four in a row are a lost sentence (gestion-aio#484)


class Refused(Exception):
    """A request this endpoint does not take: its HTTP status and why."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def threads():
    """SPEECH_THREADS when it is set, otherwise half the cores this process may run on, at least 1 and at most 4."""
    configured = os.environ.get("SPEECH_THREADS", "")
    if configured:
        if not configured.isdigit() or int(configured) < 1:
            sys.exit(
                f"SPEECH_THREADS must be a whole number of at least 1, not {configured!r}"
            )
        return int(configured)
    return max(1, min(4, os.process_cpu_count() // 2))


def device():
    """SPEECH_DEVICE when it is set, otherwise auto. Both auto and gpu mean the card when it works."""
    configured = os.environ.get("SPEECH_DEVICE", "") or "auto"
    if configured not in DEVICES:
        sys.exit(
            f"SPEECH_DEVICE must be one of {', '.join(DEVICES)}, not {configured!r}"
        )
    return configured


def fields(content_type, body):
    """The multipart form's fields, each by its name, as bytes."""
    message = BytesParser(policy=HTTP).parsebytes(
        b"Content-Type: " + content_type.encode("latin-1") + b"\r\n\r\n" + body
    )
    if not message.is_multipart():
        raise Refused(400, "The request is not multipart/form-data.")
    return {
        part.get_param("name", header="content-disposition"): part.get_payload(
            decode=True
        )
        for part in message.iter_parts()
    }


def samples(data):
    """The audio in data, whatever its container, as 16 kHz mono float samples."""
    pieces, count = [], 0
    try:
        with av.open(io.BytesIO(data)) as container:
            # one thread: by default the resampler starts one per core, which stay until Python collects it
            resampler = av.AudioResampler(
                format="flt", layout="mono", rate=RATE, threads=1
            )
            for frame in container.decode(audio=0):
                for piece in resampler.resample(frame):
                    pieces.append(piece.to_ndarray().reshape(-1))
                    count += pieces[-1].size
                if count > MAX_SECONDS * RATE:
                    raise Refused(
                        400, f"The audio is longer than {MAX_SECONDS} seconds."
                    )
            pieces += [
                piece.to_ndarray().reshape(-1) for piece in resampler.resample(None)
            ]
    except (
        av.FFmpegError,
        IndexError,
    ) as error:  # IndexError: the file holds no audio stream
        raise Refused(400, "The file is not audio this endpoint can decode.") from error
    return numpy.concatenate(pieces) if pieces else numpy.zeros(0, numpy.float32)


def parts(audio):
    """The audio in the parts the model takes: whole up to WHOLE, else each part cut in the middle of its quietest
    PAUSE between half of LONGEST and LONGEST."""
    cut = []
    while audio.size > (LONGEST if cut else WHOLE):
        low, high = LONGEST // 2, min(LONGEST, audio.size - LEFT)
        energy = numpy.cumsum(numpy.square(audio[low:high], dtype=numpy.float64))
        quietest = numpy.argmin(energy[PAUSE:] - energy[:-PAUSE])
        at = low + quietest + PAUSE // 2
        cut.append(audio[:at])
        audio = audio[at:]
    return [*cut, audio]


def transcribe(run, audio):
    """The text of the audio, each of its parts written by `run`."""
    return " ".join(" ".join(run(part) for part in parts(audio)).split())


class CardFailed(Exception):
    """The graphics card did not do what was asked of it, and why."""


def card_process(pipe, count):
    """The card's own process: it sends the name of the dedicated card with the most memory once the model is on it,
    then the text of each part it receives, each as (text, None), or (None, why) when the engine fails."""
    import transcribe_cpp

    transcribe_cpp.set_log_callback(None)
    # integrated graphics, «igpu», count as the processor, as for the Models (gestion-aio#237)
    cards = [c for c in transcribe_cpp.backends() if c.device_type == "gpu"]
    if not cards:
        pipe.send((None, "Vulkan finds no dedicated graphics card"))
        return
    card = max(cards, key=lambda c: c.memory_total)
    try:
        model = transcribe_cpp.Model(MODEL, backend="vulkan", device=card)
        session = model.session(n_threads=count)
    except transcribe_cpp.TranscribeError as failure:
        pipe.send((None, str(failure)))
        return
    pipe.send((card.description, None))
    while True:
        part = pipe.recv()
        try:
            pipe.send((session.run(part, timestamps="none").text, None))
        except transcribe_cpp.TranscribeError as failure:
            pipe.send((None, str(failure)))


class Card:
    """The model on the graphics card, in a process of its own: a driver that fails can end its process or never
    answer, and the server goes on."""

    def __init__(self, count):
        context = multiprocessing.get_context("spawn")
        self.pipe, far = context.Pipe()
        self.process = context.Process(
            target=card_process, args=(far, count), daemon=True
        )
        self.process.start()
        far.close()
        self.lost = False

    def receive(self):
        """The next text its process sends, or CardFailed; the card is lost when the process ended or is silent."""
        try:
            if not self.pipe.poll(CARD_WAIT):
                self.stop()
                raise CardFailed(f"no answer in {CARD_WAIT} seconds")
            text, failure = self.pipe.recv()
        except (EOFError, OSError) as error:
            self.stop()
            raise CardFailed("its process ended") from error
        if failure is not None:
            raise CardFailed(failure)
        return text

    def run(self, part):
        try:
            self.pipe.send(part)
        except OSError as error:
            self.stop()
            raise CardFailed("its process ended") from error
        return self.receive()

    def stop(self):
        self.lost = True
        self.process.kill()


def check(card):
    """CardFailed when the card writes more than MISSES of CHECK_WORDS wrong for the recordings of CHECK: with an old
    driver it writes empty or cut text without an error."""
    folder = Path(__file__).parent
    audio = [samples((folder / name).read_bytes()) for name in CHECK]
    written = transcribe(card.run, numpy.concatenate(audio)).lower()
    words = difflib.SequenceMatcher(
        None, CHECK_WORDS, re.findall(r"\w+", written), False
    )
    changes = words.get_opcodes()
    wrong = sum(max(b - a, d - c) for kind, a, b, c, d in changes if kind != "equal")
    if wrong > MISSES:
        raise CardFailed(
            f"it wrote {wrong} of the check's {len(CHECK_WORDS)} words wrong"
        )


class Engine:
    """The model on the processor, always, and on the graphics card while it works."""

    def __init__(self, wanted, count):
        self.card, why = None, "the suite gave it no graphics card"
        if wanted == "cpu":
            why = "SPEECH_DEVICE is cpu"
        elif any(glob.glob(path) for path in CARDS):
            self.card = Card(count)
        # the card's process has started: in this one no graphics driver loads, for a faulty one would end it too
        os.environ["VK_LOADER_DRIVERS_DISABLE"] = "*"
        import transcribe_cpp

        transcribe_cpp.set_log_callback(None)  # it logs lines on every request
        self.processor = transcribe_cpp.Model(MODEL, backend="cpu").session(
            n_threads=count
        )
        if self.card:
            try:
                name = self.card.receive()
                check(self.card)
                print(f"Speech runs on the graphics card: {name}", flush=True)
                return
            except CardFailed as failure:
                self.card.stop()
                self.card, why = None, f"the graphics card is not used: {failure}"
        print(f"Speech runs on the processor: {why}", flush=True)

    @property
    def device(self):
        return "gpu" if self.card else "cpu"

    def run(self, part):
        """The part's text, from the processor when the card fails, and from then on once the card is lost."""
        if self.card:
            try:
                return self.card.run(part)
            except CardFailed as failure:
                print(f"The processor answers for the card: {failure}", flush=True)
                if self.card.lost:
                    self.card = None
                    print(
                        "Speech runs on the processor: the graphics card is lost",
                        flush=True,
                    )
        return self.processor.run(part, timestamps="none").text


def answer(engine, form):
    """OpenAI's JSON for the form's audio."""
    if "file" not in form:
        raise Refused(400, "The request has no file.")
    response_format = form.get("response_format", b"json").decode()
    if response_format not in FORMATS:
        raise Refused(400, f"The response_format must be one of {', '.join(FORMATS)}.")
    audio = samples(form["file"])
    text = transcribe(engine.run, audio) if audio.size >= SHORTEST else ""
    if response_format == "json":
        return {"text": text}
    duration = round(audio.size / RATE, 3)
    return {
        "task": "transcribe",
        "language": form.get("language", b"").decode(),
        "duration": duration,
        "text": text,
        "segments": [{"id": 0, "start": 0.0, "end": duration, "text": text}],
    }


def model_list(device):
    """OpenAI's model list for the one model this image serves, under the name the suite's connector asks for,
    which its model-list call reads when the list refreshes, and the device it runs on, gpu or cpu."""
    model = {"id": MODEL_NAME, "object": "model", "device": device}
    return {"object": "list", "data": [model]}


def error(refusal):
    """The body a request the endpoints do not take gets, as OpenAI's errors read it."""
    return {"error": {"message": str(refusal), "type": "invalid_request_error"}}


def handler(engine):
    class Handler(BaseHTTPRequestHandler):
        def reply(self, status, body):
            """One JSON answer, as both endpoints send it."""
            data = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            try:
                if self.path.split("?")[0] != MODELS:
                    raise Refused(404, f"Only {MODELS} is served.")
                body = model_list(engine.device)
            except Refused as refusal:
                self.reply(refusal.status, error(refusal))
                return
            self.reply(200, body)

        def do_POST(self):
            try:
                if self.path.split("?")[0] != PATH:
                    raise Refused(404, f"Only {PATH} is served.")
                length = int(self.headers.get("Content-Length") or 0)
                if length > MAX_BYTES:
                    while length > 0 and (
                        chunk := self.rfile.read(min(length, 1 << 20))
                    ):  # read, so the client
                        length -= len(chunk)  # gets the answer, but keep none of it
                    raise Refused(413, f"The request is larger than {MAX_BYTES} bytes.")
                body = answer(
                    engine,
                    fields(
                        self.headers.get("Content-Type", ""), self.rfile.read(length)
                    ),
                )
                status = 200
            except Refused as refusal:
                self.reply(refusal.status, error(refusal))
                return
            self.reply(status, body)

        def log_message(
            self, format, *args
        ):  # format is the base class's name: no request line reaches the log
            pass

    return Handler


def main():
    count = threads()
    engine = Engine(device(), count)
    server = HTTPServer(("", PORT), handler(engine))
    print(f"Speech model ready on port {PORT} with {count} threads", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
