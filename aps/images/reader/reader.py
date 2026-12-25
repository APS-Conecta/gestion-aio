# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The reader: one file in, its passages out, for «IA» to index. It keeps nothing.

  POST /v1/passages?name=<the file's name>[&ocr_pages=<n>], the file's bytes as the body

answers 200 and one of
  {"passages": [{"text", "place"}, …], "pages": n, "scanned": bool}   scanned: some page was read with OCR
  {"needs_ocr": n, "pages": n}   more pages need OCR than `ocr_pages` allows, and nothing was read
  {"reason": r}                  the file cannot be read: one of REASONS
or 4xx for a request it does not take, and 503 while its parser is not there; both carry {"error": why}.

The same image runs as two containers that share the folder WORK and nothing else (docs/adr/0008):
  READER_PART=supervisor   answers on the network and never opens what it receives
  READER_PART=parser       opens it, in a child process it can end, and needs no network
A job is three names in WORK: <id>.file, <id>.request (last, so it is only seen whole) and <id>.answer. One job at a
time; WORK is empty between jobs. Neither prints a document's text or name."""

import json
import os
import select
import shutil
import signal
import socket
import stat
import subprocess
import sys
import time
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

WORK = Path("/work")
ALIVE = WORK / "alive"  # the parser touches it while it runs
PORT = 8000
PATH = "/v1/passages"
REASONS = {"password", "damaged", "too_large", "unsupported", "no_text", "timeout"}
MAX_BYTES = 250 * 1024**2
# 4000 full passages. The supervisor may take ten times it to pass it on, so it stays well under its container's cap.
MAX_ANSWER = 8 * 1024**2
SILENT = 15  # seconds without a sign of the parser before it counts as gone
STALLED = 300  # seconds a file may take without finishing a page
LONGEST = 3600  # seconds a file may take in all


class Refused(Exception):
    """A request the reader does not take, or cannot now: its HTTP status and why."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def age(path):
    """Seconds since `path` was touched; endless when it is not there."""
    try:
        return time.time() - path.lstat().st_mtime
    except FileNotFoundError:
        return float("inf")


def clear(waiting=False):
    """Removes whatever a job left in WORK, following no link; not that of a job still `waiting`, which has its file."""
    for path in WORK.iterdir():
        job = path.name.partition(".")[0]
        if path == ALIVE or (waiting and (WORK / f"{job}.file").exists()):
            continue
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path, ignore_errors=True)
        else:
            path.unlink(missing_ok=True)


# The supervisor


def passages(body, name, ocr_pages, left):
    """The parser's answer for the file `body(file)` writes, unless the client `left()`."""
    job = uuid.uuid4().hex
    request, answer = WORK / f"{job}.request", WORK / f"{job}.answer"
    try:
        with open(WORK / f"{job}.file", "wb") as file:
            body(file)
        if age(ALIVE) > SILENT:
            raise Refused(503, "The parser is not running.")
        draft = WORK / f"{job}.draft"
        draft.write_text(json.dumps({"name": name, "ocr_pages": ocr_pages}), "utf-8")
        draft.rename(request)
        while True:
            gone = not request.exists() or age(ALIVE) > SILENT
            if os.path.lexists(answer):
                return checked(answer)
            if gone or left():
                raise Refused(503, "The parser stopped, or nobody waits for it.")
            time.sleep(0.05)
    finally:
        clear()


def checked(path):
    """The answer, trusted no more than the file it came from: a regular file, of a size and shape the reader gives."""
    try:
        with open(
            os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
        ) as file:
            found = os.fstat(file.fileno())
            if not stat.S_ISREG(found.st_mode):
                raise ValueError
            if found.st_size > MAX_ANSWER:
                return {"reason": "too_large"}
            answer = json.loads(file.read(MAX_ANSWER))
        if set(answer) == {"reason"} and answer["reason"] in REASONS:
            return answer
        if set(answer) == {"needs_ocr", "pages"}:
            return {key: int(value) for key, value in answer.items()}
        return {
            "passages": [
                {"text": str(p["text"]), "place": str(p["place"])}
                for p in answer["passages"]
            ],
            "pages": int(answer["pages"]),
            "scanned": bool(answer["scanned"]),
        }
    except (
        *(OSError, ValueError, KeyError, TypeError),
        *(OverflowError, RecursionError),
    ) as error:
        raise Refused(503, "The parser gave no answer.") from error


class Handler(BaseHTTPRequestHandler):
    timeout = 60  # seconds a client may stay silent: the reader serves one at a time

    def do_POST(self):
        try:
            url = urlsplit(self.path)
            if url.path != PATH:
                raise Refused(404, f"Only {PATH} is served.")
            query = parse_qs(url.query)
            limit = query.get("ocr_pages", [None])[0]
            if "name" not in query or not (limit is None or limit.isdecimal()):
                raise Refused(400, "It takes the file's name and, at most, ocr_pages.")
            length = self.headers.get("Content-Length", "")
            if not length.isdecimal():
                raise Refused(411, "The request has no Content-Length.")
            if int(length) > MAX_BYTES:
                self.receive(int(length))  # so the client gets the answer
                self.reply(200, {"reason": "too_large"})
                return
            self.reply(
                200,
                passages(
                    lambda file: self.receive(int(length), file),
                    query["name"][0],
                    None if limit is None else int(limit),
                    self.left,
                ),
            )
        except Refused as refusal:
            self.reply(refusal.status, {"error": str(refusal)})

    def left(self):
        """Whether the client closed the connection: its file would hold up the next one's."""
        ready, _, _ = select.select([self.connection], [], [], 0)
        try:
            return bool(ready) and not self.connection.recv(1, socket.MSG_PEEK)
        except OSError:
            return True

    def receive(self, length, file=None):
        while length > 0:
            chunk = self.rfile.read(min(length, 1 << 20))
            if not chunk:
                raise Refused(400, "The request ended early.")
            length -= len(chunk)
            if file:
                file.write(chunk)

    def reply(self, status, body):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8", "replace")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format, *args):  # the request line holds the file's name
        pass


class Server(HTTPServer):
    def handle_error(self, request, client_address):  # a client that left, a full disk
        print(f"supervisor: {sys.exc_info()[0].__name__}", file=sys.stderr, flush=True)


def supervisor():
    clear()
    # So the job under way ends in its clear().
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())
    server = Server(("", PORT), Handler)
    print(f"Reader ready on port {PORT}", flush=True)
    server.serve_forever()


# The parser


def parse(request):
    """Answers one request: runs its child until it ends, stalls, takes too long, or the supervisor gave the job up."""
    base = request.with_suffix("")
    progress, result = base.with_suffix(".progress"), base.with_suffix(".result")
    scratch = base.with_suffix(".tmp")
    scratch.mkdir()
    progress.touch()
    started = time.monotonic()
    child = subprocess.Popen(
        [
            sys.executable,
            *("-W", "ignore"),  # a library's warning can quote the document
            Path(__file__).with_name("parse.py"),
            *(base.with_suffix(".file"), request, progress, result),
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        start_new_session=True,
        env={
            "PATH": os.environ["PATH"],
            "PYTHONUTF8": "1",
            "OMP_THREAD_LIMIT": "1",  # Tesseract's threads: «IA» reads behind everything else
            "TMPDIR": str(scratch),
        },
    )
    reason = None
    try:
        while child.poll() is None and reason is None:
            ALIVE.touch()
            if not request.exists():
                return
            if age(progress) > STALLED or time.monotonic() - started > LONGEST:
                reason = "timeout"
            time.sleep(0.1)
        if reason is None and child.returncode:
            # Killed from outside: the memory ran out.
            reason = "too_large" if child.returncode == -signal.SIGKILL else "damaged"
    finally:
        # Everything else in this container, so that nothing a document started sees the next one.
        try:
            os.kill(-1, signal.SIGKILL)
        except ProcessLookupError:
            pass
        child.wait()
        shutil.rmtree(scratch, ignore_errors=True)
    if reason:
        result.unlink(missing_ok=True)
        result.write_text(json.dumps({"reason": reason}), "utf-8")
    result.rename(base.with_suffix(".answer"))
    request.unlink(missing_ok=True)


def parser():
    if not Path("/.dockerenv").exists():
        sys.exit(
            "The parser ends every process it can: it runs in its container alone."
        )
    # A job from before a restart is given up: its file may be what ended the last run.
    for request in WORK.glob("*.request"):
        request.unlink(missing_ok=True)
    print("Parser ready", flush=True)
    while True:
        try:
            ALIVE.touch()
            for request in WORK.glob("*.request"):
                parse(request)
            clear(waiting=True)  # what was written after the supervisor gave a job up
        except OSError as error:  # a full disk, or a job the supervisor just cleared
            print(f"parser: {type(error).__name__}", file=sys.stderr, flush=True)
            for request in WORK.glob("*.request"):
                request.unlink(missing_ok=True)
        time.sleep(0.1)


if __name__ == "__main__":
    {"supervisor": supervisor, "parser": parser}[os.environ["READER_PART"]]()
