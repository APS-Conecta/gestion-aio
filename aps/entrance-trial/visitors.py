# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Visitors of the trial's machine, from the runner: one question, or one after another without pause."""

import concurrent.futures
import os
import socket
import ssl
import subprocess
import threading
import time

V4, V6, V4B = "192.168.77.10", "fd77::10", "192.168.77.11"
MACHINE = os.environ.get("MACHINE", os.path.join(os.environ["RUNNER_TEMP"], "acceptance", "machine"))
context = ssl._create_unverified_context()
results = []


def machine(command, stdin=None, check=True):
    done = subprocess.run([MACHINE, command], input=stdin, capture_output=True, text=True)
    if check and done.returncode:
        raise RuntimeError(f"on the machine, {command[:120]}: {done.stdout[-1500:]} {done.stderr[-1500:]}")
    return done.stdout.strip()


def result(passed, what, detail=""):
    """One answer of the trial: True, False, or None for a measure or an observation with no pass mark."""
    line = f"{'note' if passed is None else 'ok' if passed else 'FAIL'} | {what} | {detail}"
    results.append((passed, line))
    print(f"RESULT {line}", flush=True)
    return passed


def finish(title):
    with open(os.environ.get("GITHUB_STEP_SUMMARY", os.devnull), "a", encoding="utf-8") as summary:
        summary.write(f"### {title}\n\n| | What | Detail |\n|---|---|---|\n" + "".join(f"| {line} |\n" for _, line in results))
    raise SystemExit(any(passed is False for passed, _ in results))


def get(name, server=V4, source=None, port=443, path="/", timeout=5, secure=None):
    """The first line of the answer's body, or of its status when it has none; an exception when nothing answers."""
    secure = port == 443 if secure is None else secure
    with socket.create_connection((server, port), timeout, (source, 0) if source else None) as raw:
        with context.wrap_socket(raw, server_hostname=name) if secure else raw as s:
            s.sendall(f"GET {path} HTTP/1.1\r\nHost: {name}\r\nConnection: close\r\n\r\n".encode())
            data = b""
            while part := s.recv(65536):
                data += part
    head, _, body = data.partition(b"\r\n\r\n")
    status = head.split(b"\r\n")[0].decode()
    if b" 30" in head[:13]:
        return status + " " + next(h for h in head.decode().split("\r\n") if h.lower().startswith("location"))
    if b"transfer-encoding: chunked" in head.lower():
        body = body.partition(b"\r\n")[2]  # the first chunk is enough for the first line
    return body.decode(errors="replace").strip().split("\n")[0][:200] or status


def attempt(*args, **options):
    try:
        return get(*args, **options)
    except Exception as error:  # noqa: BLE001 what the visitor saw
        return f"nothing ({type(error).__name__})"


class Unpaused:
    """Asks for a name every `every` seconds, whether or not the question before was answered, and notes each answer."""

    def __init__(self, name, wanted, every=0.1, **options):
        self.name, self.wanted, self.every, self.options = name, wanted, every, options
        self.asked, self.over = [], threading.Event()
        self.pool = concurrent.futures.ThreadPoolExecutor(120)
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def ask(self, began):
        answer = attempt(self.name, **self.options)
        self.asked.append((began, time.time(), answer))

    def run(self):
        while not self.over.is_set():
            self.pool.submit(self.ask, time.time())
            self.over.wait(self.every)

    def stop(self):
        self.over.set()
        self.thread.join()
        self.pool.shutdown(wait=True)

    def without_answer(self, since, until):
        """The longest time between two right answers, in seconds, counted from `since`."""
        good = sorted(done for _, done, answer in list(self.asked) if self.wanted(answer) and since <= done <= until)
        marks = [since, *good, until]
        return max(b - a for a, b in zip(marks, marks[1:]))

    def bad(self):
        return [(began, answer) for began, _, answer in sorted(self.asked) if not self.wanted(answer)]

    def slowest(self):
        return max((done - began for began, done, answer in self.asked if self.wanted(answer)), default=0)

    def slow(self):
        """When the right answers that took a second or more were asked for."""
        return [f"{time.strftime('%T', time.gmtime(began))} {done - began:.1f} s" for began, done, answer in sorted(self.asked) if self.wanted(answer) and done - began >= 1]

    def told(self):
        bad = self.bad()
        kinds = {}
        for _, answer in bad:
            kinds[answer] = kinds.get(answer, 0) + 1
        return f"{len(self.asked)} questions, {len(bad)} without the right answer {kinds or ''}, slowest {self.slowest():.2f} s, a second or more: {self.slow()[:8]}"


def other(answer):
    return answer.startswith("other ")


def suite(answer):
    return answer.startswith("suite ")
