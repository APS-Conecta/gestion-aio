# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Speech model: NVIDIA's Parakeet TDT 0.6B v3 (int8) through sherpa-onnx, behind a minimal
OpenAI-style speech-to-text endpoint, POST /v1/audio/transcriptions, which integration_openai's audio-to-text provider
reaches through its speech address, and the model list, GET /v1/models, which the connector's model-list call asks
when its list refreshes: the one model under the name the suite's connector asks for (gestion-aio#232 — it answered
501, and the refresh failed every time it ran). The list also names the device in use, «gpu» or «cpu»: load() picks
it at start from SPEECH_DEVICE.

The request is multipart: `file` (required), `model` and `language` (optional: there is one model, and it finds the
language itself), `response_format` (`json`, the default, or `verbose_json`). The audio is decoded by its content
whatever the file is named, so WAV, WebM and MP4 all pass, and resampled to 16 kHz mono. The answer is OpenAI's JSON:
the text, and for verbose_json also the duration and one segment spanning the audio, which integration_openai reads as
the audio's length. Audio shorter than SHORTEST comes back empty; audio over MAX_SECONDS or a body over MAX_BYTES
is refused.

It answers one request at a time (HTTPServer handles each before it accepts the next), with threads() threads, and
reads nothing from the network: the model is part of the image.
"""

import ctypes
import io
import json
import os
import sys
from email.parser import BytesParser
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, HTTPServer

import av
import numpy
import sherpa_onnx

MODEL = "/opt/parakeet"  # the model's files, which the image's build checked against their checksum
MODEL_NAME = "parakeet"  # the one model's name, as the suite's connector asks for it (local_ai.SPEECH_MODEL)
PORT = 8000
PATH = "/v1/audio/transcriptions"
MODELS = "/v1/models"  # the connector's model-list call, as integration_openai's refresh asks it
RATE = 16000  # samples per second the model takes
MAX_SECONDS = 60  # twice the longest piece «Escriba Virtual» sends
SHORTEST = (
    RATE // 10
)  # samples: no word is shorter than a tenth of a second, and the model fails under 80 samples
MAX_BYTES = 25 * 1024 * 1024  # OpenAI's own limit on an upload
FORMATS = ("json", "verbose_json")
DEVICES = ("auto", "gpu", "cpu")  # SPEECH_DEVICE's values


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
    """SPEECH_DEVICE when it is set, otherwise auto."""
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
            resampler = av.AudioResampler(format="flt", layout="mono", rate=RATE)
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


def transcribe(recognizer, audio):
    """The text the recognizer hears in the samples."""
    stream = recognizer.create_stream()
    stream.accept_waveform(RATE, audio)
    recognizer.decode_stream(stream)
    return stream.result.text.strip()


def answer(recognizer, form):
    """OpenAI's JSON for the form's audio."""
    if "file" not in form:
        raise Refused(400, "The request has no file.")
    response_format = form.get("response_format", b"json").decode()
    if response_format not in FORMATS:
        raise Refused(400, f"The response_format must be one of {', '.join(FORMATS)}.")
    audio = samples(form["file"])
    text = transcribe(recognizer, audio) if audio.size >= SHORTEST else ""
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


def model_list(used):
    """OpenAI's model list for the one model this image serves, under the name the suite's connector asks for,
    which its model-list call reads when the list refreshes, and the device in use."""
    return {
        "object": "list",
        "data": [{"id": MODEL_NAME, "object": "model"}],
        "device": used,
    }


def error(refusal):
    """The body a request the endpoints do not take gets, as OpenAI's errors read it."""
    return {"error": {"message": str(refusal), "type": "invalid_request_error"}}


def handler(recognizer, used):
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
                body = model_list(used)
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
                    recognizer,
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


def transducer(provider, count):
    """The model's recognizer on sherpa-onnx's provider, «cpu» or «cuda». A build without CUDA would answer «cuda»
    on the CPU without saying so, and only a driver that shows a GPU can run it, so both are checked first."""
    if provider == "cuda":
        if "+cuda" not in sherpa_onnx.__version__:
            raise RuntimeError("this image's sherpa-onnx is built without CUDA")
        if ctypes.CDLL("libcuda.so.1").cuInit(0) != 0:
            raise RuntimeError("the NVIDIA driver shows no GPU")
    return sherpa_onnx.OfflineRecognizer.from_transducer(
        encoder=f"{MODEL}/encoder.int8.onnx",
        decoder=f"{MODEL}/decoder.int8.onnx",
        joiner=f"{MODEL}/joiner.int8.onnx",
        tokens=f"{MODEL}/tokens.txt",
        num_threads=count,
        provider=provider,
        decoding_method="greedy_search",
        model_type="nemo_transducer",
    )


def load(wanted, count, build=transducer):
    """The recognizer and the device it runs on. The GPU is used only when the model loads on it and answers a warm-up
    of one second of silence; otherwise the log says why and the CPU is used: speech never stops because of the GPU."""
    if wanted != "cpu":
        try:
            recognizer = build("cuda", count)
            transcribe(recognizer, numpy.zeros(RATE, numpy.float32))
            return recognizer, "gpu"
        except (OSError, RuntimeError, ValueError, MemoryError) as failure:
            print(f"GPU not used, running on the CPU: {failure}", flush=True)
    return build("cpu", count), "cpu"


def main():
    count = threads()
    recognizer, used = load(device(), count)
    server = HTTPServer(("", PORT), handler(recognizer, used))
    print(f"Speech model ready on port {PORT} with {count} threads", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
