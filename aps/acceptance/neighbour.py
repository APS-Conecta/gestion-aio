#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The other program of the machine: a web server, Debian's own Nginx, that holds 443 and 80, and visitors of the runner
who ask for it and for the suite. It answers each question with `otro` and the visitor's address, on 444 too, where the
Entrance never is: a question that 443 or 80 left unanswered while 444 answered is the Entrance's fault, and one that
none answered came while the machine was off.
Usage: neighbour.py install | neighbour.py ask <file>
`ask` asks on both ports without pause until it is told to stop (SIGTERM), leaves in the file each question that got no
right answer while 444 gave one, and fails when there is any."""

import concurrent.futures
import itertools
import json
import os
import signal
import socket
import ssl
import subprocess
import sys
import threading
import time
from pathlib import Path

ADDRESS = os.environ.get("ADDRESS", "192.168.77.10")
VISITOR = "192.168.77.1"  # the runner's address on the shared network
NAME = "otro.example"
SITE = f"""server {{
  listen 80; listen [::]:80; listen 443 ssl; listen [::]:443 ssl; listen 444 ssl;
  server_name {NAME}; ssl_certificate /srv/otro.pem; ssl_certificate_key /srv/otro.key;
  default_type text/plain; access_log /var/log/nginx/otro.log;
  location / {{ return 200 "otro $remote_addr"; }}
}}"""


def machine(command, stdin="", check=True):
    run = subprocess.run(
        [os.environ["MACHINE"], command],
        input=stdin,
        capture_output=True,
        text=True,
        check=False,
    )
    if check and run.returncode:
        sys.exit(f"on the machine, {command[:200]}: {run.stdout}{run.stderr}")
    return run.stdout.strip()


def install():
    machine(
        "sudo apt-get -qq update && sudo DEBIAN_FRONTEND=noninteractive apt-get -qq install -y nginx > /dev/null "
        "&& sudo rm -f /etc/nginx/sites-enabled/default "
        "&& sudo openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 30 "
        f"-subj /CN={NAME} -keyout /srv/otro.key -out /srv/otro.pem 2> /dev/null "
        "&& sudo tee /etc/nginx/conf.d/otro.conf > /dev/null && sudo systemctl restart nginx",
        SITE,
    )


def asked(name, port=443, server=ADDRESS, source=None, path="/", timeout=6):
    """What a visitor gets: the page's text, `moved <where>` for one that sends elsewhere, or `nothing (<why>)`. With no
    name, the visitor gives none."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    try:
        with socket.create_connection(
            (server, port), timeout, (source, 0) if source else None
        ) as raw:
            secure = port != 80
            with context.wrap_socket(raw, server_hostname=name) if secure else raw as s:
                question = f"GET {path} HTTP/1.1\r\nHost: {name or server}\r\nConnection: close\r\n\r\n"
                s.sendall(question.encode())
                data = b"".join(iter(lambda: s.recv(65536), b""))
    except OSError as error:
        return f"nothing ({type(error).__name__})"
    head, _, body = data.decode(errors="replace").partition("\r\n\r\n")
    for line in head.split("\r\n"):
        if line.lower().startswith("location: ") and " 30" in head[:12]:
            return "moved " + line[10:]
    return body.strip() or "nothing (an empty answer)"


class Unpaused:
    """Asks every `every` seconds, whether or not the question before was answered, and keeps each answer."""

    def __init__(self, ask, right, every=0.1):
        self.ask, self.right, self.every = ask, right, every
        self.answers, self.over = [], threading.Event()
        self.pool = concurrent.futures.ThreadPoolExecutor(80)
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def one(self, began):
        self.answers.append((began, time.time(), self.ask()))

    def run(self):
        while not self.over.is_set():
            self.pool.submit(self.one, time.time())
            self.over.wait(self.every)

    def stop(self):
        self.over.set()
        self.thread.join()
        self.pool.shutdown()
        return self

    def longest(self, since):
        """The longest time without a right answer from `since` until now, in seconds."""
        good = sorted(
            d for _, d, a in list(self.answers) if self.right(a) and d > since
        )
        return max(b - a for a, b in itertools.pairwise([since, *good, time.time()]))

    def wrong(self):
        return [answer for _, _, answer in self.answers if not self.right(answer)]


def ask_until_told(file):
    over = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: over.set())
    right, lost, count = f"otro {VISITOR}", [], 0
    while not over.wait(0.5):
        for port in (443, 80):
            count += 1
            began = time.time()
            got = asked(NAME, port)
            # once more after a moment: 444 may be back a moment before the rest, as the machine comes up
            if got != right and asked(NAME, 444) == right:
                time.sleep(3)
                got = f"{got}, then {asked(NAME, port)}"
                if not got.endswith(right) or time.time() - began > 9:
                    lost.append([time.strftime("%T", time.gmtime(began)), port, got])
    Path(file).write_text(json.dumps(lost, indent=1), encoding="utf-8")
    print(f"the web server was asked {count} times; without its answer: {lost}")
    if lost or not count:
        sys.exit("the suite kept visitors from the machine's web server")


if __name__ == "__main__":
    install() if sys.argv[1] == "install" else ask_until_told(sys.argv[2])
