#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The other program of the machine: a web server, Debian's own Nginx or a container's, that holds 443 and 80, and visitors
of the runner who ask for it and for the suite. It answers each question with `otro` and the visitor's address, on 444 too, where the
Entrance never is: a question that 443 or 80 left unanswered while 444 answered is the Entrance's fault, and one that
none answered came while the machine was off.
Usage: neighbour.py install | publish | ask <file> | during <command> [<its arguments>]
`install` brings Nginx to the machine, and `publish` Docker, the container and a firewall that lets only SSH in.
`ask` asks on both ports without pause until it is told to stop (SIGTERM), leaves in the file each question that got no
right answer while 444 gave one, and fails when there is any. `during` runs the command while a visitor downloads a long
file and others ask on both ports five times a second, and fails when the command does, when the file does not arrive whole
or when one question gets no right answer while 444 gives each of its own."""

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

sys.path[:0] = [str(Path(__file__).resolve().parent)]  # run.sh starts it with -I
import command

ADDRESS = os.environ.get("ADDRESS", "192.168.77.10")
VISITOR = "192.168.77.1"  # the runner's address on the shared network
NAME = "otro.example"
NGINX = "nginx:1.29-alpine@sha256:5616878291a2eed594aee8db4dade5878cf7edcb475e59193904b198d9b830de"
LONG = 2 << 30  # bytes of the long file
SITE = f"""server {{
  listen 80; listen [::]:80; listen 443 ssl; listen [::]:443 ssl; listen 444 ssl;
  server_name {NAME}; ssl_certificate /srv/otro.pem; ssl_certificate_key /srv/otro.key;
  default_type text/plain; access_log /var/log/nginx/otro.log;
  location / {{ return 200 "otro $remote_addr"; }}
  location = /largo {{ root /srv; send_timeout 1h; }}
}}"""

CONF = "/etc/nginx/conf.d/otro.conf"
DOCKER = (  # from Docker's own packages
    ". /etc/os-release && sudo install -m 0755 -d /etc/apt/keyrings "
    '&& sudo curl -fsSL --retry 5 -o /etc/apt/keyrings/docker.asc "https://download.docker.com/linux/$ID/gpg" '
    '&& echo "deb [signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/$ID $VERSION_CODENAME stable" '
    "| sudo tee /etc/apt/sources.list.d/docker.list > /dev/null "
    "&& sudo apt-get -qq update && sudo DEBIAN_FRONTEND=noninteractive apt-get -qq install -y docker-ce > /dev/null"
)


def web_server(comes, starts):
    """The web server's site, between the commands that bring its program and those that start it."""
    code, out = command.run(
        f"{comes} "
        "&& sudo openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 30 "
        f"-subj /CN={NAME} -keyout /srv/otro.key -out /srv/otro.pem 2> /dev/null "
        f"&& sudo truncate -s {LONG} /srv/largo "
        f"&& sudo tee {CONF} > /dev/null && {starts}",
        SITE,
    )
    if code:
        sys.exit(f"the machine did not get its web server: {out}")


def install():
    web_server(
        "sudo apt-get -qq update && sudo DEBIAN_FRONTEND=noninteractive apt-get -qq install -y nginx > /dev/null "
        "&& sudo rm -f /etc/nginx/sites-enabled/default",
        "sudo systemctl restart nginx",
    )


def publish():
    """The container has the site, its log and its answers at the places of `install`'s. Its network has IPv6 too, so it sees
    each visitor's own address. What Docker publishes passes by `ufw`."""
    web_server(
        f"{DOCKER} && sudo mkdir -p {Path(CONF).parent} /var/log/nginx",
        f"for wait in 20 60 0; do sudo docker pull --quiet {NGINX} && break; sleep $wait; done "
        "&& sudo docker network create --ipv6 otro "
        "&& sudo docker run --detach --name otro --restart always --network otro -p 80:80 -p 443:443 -p 444:444 "
        f"-v /srv:/srv:ro -v {CONF}:/etc/nginx/conf.d/default.conf:ro -v /var/log/nginx:/var/log/nginx {NGINX} "
        "&& sudo apt-get -qq install -y ufw > /dev/null && sudo ufw allow 22/tcp && sudo ufw --force enable",
    )


def connected(name, port=443, server=ADDRESS, source=None, timeout=6, plain=False):
    """A visitor's open connection, its TLS greeting done, but on 80 or for one that does not encrypt (`plain`)."""
    raw = socket.create_connection(
        (server, port), timeout, (source, 0) if source else None
    )
    if plain or port == 80:
        return raw
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context.wrap_socket(raw, server_hostname=name)


def asked(
    name, port=443, server=ADDRESS, source=None, path="/", timeout=6, plain=False
):
    """What a visitor gets: the page's text, `moved <where>` for one that sends elsewhere, or `nothing (<why>)`. With no
    name, the visitor gives none."""
    try:
        with connected(name, port, server, source, timeout, plain) as s:
            itself = f"[{server}]" if ":" in server else server  # as RFC 3986 writes it
            return answer(s, name or itself, path)
    except OSError as error:
        return f"nothing ({type(error).__name__})"


def answer(s, host, path="/"):
    """What `asked` tells, on a connection that is open."""
    question = f"GET {path} HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n"
    s.sendall(question.encode())
    data = b"".join(iter(lambda: s.recv(65536), b""))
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
        got = self.ask()
        self.answers.append((began, time.time(), got))

    def run(self):
        while not self.over.is_set():
            self.pool.submit(self.one, time.time())
            self.over.wait(self.every)

    def stop(self):
        self.over.set()
        self.thread.join()
        self.pool.shutdown()
        return self

    def without(self, since):
        """Each time without a right answer from `since` until now, as its beginning and its end."""
        good = sorted(
            d for _, d, a in list(self.answers) if self.right(a) and d > since
        )
        return list(itertools.pairwise([since, *good, time.time()]))

    def longest(self, since, beside=None):
        """The longest time without a right answer from `since` until now, in seconds. What `beside`, asked meanwhile, was
        missing in that time does not count: its longest there."""
        own = beside.without(since) if beside else [(since, since)]
        return max(
            b - a - max(0, *(min(b, d) - max(a, c) for c, d in own))
            for a, b in self.without(since)
        )

    def wrong(self):
        return [answer for _, _, answer in self.answers if not self.right(answer)]


class Download:
    """A visitor who downloads the web server's long file, slowly, until `whole` has them take the rest at once."""

    def __init__(self):
        self.taken, self.error, self.hurry = 0, None, threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        try:
            with connected(NAME, timeout=60) as s:
                s.sendall(
                    f"GET /largo HTTP/1.1\r\nHost: {NAME}\r\nConnection: close\r\n\r\n".encode()
                )
                while part := s.recv(65536):
                    self.taken += len(part)
                    self.hurry.wait(0.05)
        except OSError as error:
            self.error = error

    def whole(self):
        """Whether all of it arrived, with the few lines before it."""
        self.hurry.set()
        self.thread.join()
        print(f"of the long file {self.taken} of {LONG} bytes arrived; {self.error}")
        return not self.error and LONG <= self.taken < LONG + 4096


def missed(ports):
    """The questions on 443 and 80 without the right answer, but for those that 444 did not answer either about then."""
    machine = [(b, d) for b, d, a in ports[444].answers if not ports[444].right(a)]
    return [
        (time.strftime("%T", time.gmtime(began)), port, got)
        for port in (443, 80)
        for began, done, got in ports[port].answers
        if not ports[port].right(got)
        and not any(b - 1 < done and began < d + 1 for b, d in machine)
    ]


def during(command):
    right = f"otro {VISITOR}".__eq__
    ports = {
        port: Unpaused(lambda port=port: asked(NAME, port), right, 0.2)
        for port in (443, 80, 444)
    }
    download = Download()
    code = subprocess.run(command, check=False).returncode
    whole = download.whole()
    lost = missed({port: visitor.stop() for port, visitor in ports.items()})
    count = sum(len(visitor.answers) for visitor in ports.values())
    print(
        f"meanwhile the web server was asked {count} times; without its answer: {lost}"
    )
    if code or not whole or lost:
        sys.exit("the command failed, or the web server's visitors noticed it")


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
                again = asked(NAME, port)
                # and 444 too, for the machine may have gone off in between
                if again != right and asked(NAME, 444) == right:
                    got = f"{got}, then {again}"
                    lost.append([time.strftime("%T", time.gmtime(began)), port, got])
    Path(file).write_text(json.dumps(lost, indent=1), encoding="utf-8")
    print(f"the web server was asked {count} times; without its answer: {lost}")
    if lost or not count:
        sys.exit("the suite kept visitors from the machine's web server")


if __name__ == "__main__":
    if sys.argv[1] == "install":
        install()
    elif sys.argv[1] == "publish":
        publish()
    elif sys.argv[1] == "during":
        during(sys.argv[2:])
    else:
        ask_until_told(sys.argv[2])
