#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Entrance on a machine with a small stand-in for the suite and a real Nginx as the other program: who answers, whose
address each one sees, crashes, freezes, a new version, firewalls, reloads, a restart and the speed.
Usage: standin.py <system> <theirs | debian> [<part>...]"""

import concurrent.futures
import hashlib
import os
import resource
import socket
import statistics
import subprocess
import sys
import threading
import time

import visitors
from standin_tools import h3, reboot, until
from visitors import V4, V4B, V6, Unpaused, attempt, context, get, machine, other, result, suite

system, docker, *only = sys.argv[1:]
ENTRANCE, CADDY = os.environ["ENTRANCE"], os.environ["CADDY"]
do = lambda command: machine(f"sudo bash /srv/machine.sh {command}")


def part(function):
    if only and function.__name__ not in only:
        return
    print(f"::group::{function.__name__}", flush=True)
    try:
        function()
    except Exception as error:  # noqa: BLE001 the other parts still tell something
        result(False, function.__name__, f"stopped: {type(error).__name__} {error}"[:900])
        print(machine("sudo docker logs --tail 40 entrance 2>&1; sudo docker exec entrance nft list table inet aps_entrance 2>&1 | head -60", check=False))
    print("::endgroup::", flush=True)


def entrance_up(name="entrance", flags=""):
    do(f"entrance {ENTRANCE} {name} {flags}")
    if not until(lambda: "holding 443" in machine(f"sudo docker logs {name} 2>&1"), 30):
        raise RuntimeError(f"the Entrance does not hold: {machine(f'sudo docker logs {name} 2>&1')[-1200:]}")


def who(what, v6_other_sees_visitor=True):
    """Each name on 443 and 80, from two visitors, over IPv4 and IPv6 and at the machine's second address."""
    wrong = []
    for server, source in ((V4, "192.168.77.1"), (V4, "192.168.77.2"), (V4B, "192.168.77.2"), (V6, "fd77::1"), (V6, "fd77::2")):
        seen = source if v6_other_sees_visitor or ":" not in source else None
        for name, port, wanted in (("suite.test", 443, f"suite {source}"), ("other.test", 443, f"other {seen or ''}"),
                                   ("suite.test", 80, "301"), ("other.test", 80, f"other {seen or ''}")):
            got = attempt(name, server, source, port)
            right = "Location: https://suite.test/".lower() in got.lower() if wanted == "301" else got.startswith(wanted)
            if not right:
                wrong.append(f"{name}:{port} at {server} from {source}: {got}")
    return result(not wrong, what, "; ".join(wrong) or "each name reached its program, and both saw the visitor's own address")


def names():
    before = attempt("other.test"), attempt("other.test", port=80)
    result(all(map(other, before)), "before the Entrance, the other program answers", str(before))
    entrance_up()
    print(machine("sudo docker logs entrance 2>&1 | tail -3; sudo docker exec entrance nft list table inet aps_entrance"))
    who("names on 443 and 80, IPv4 and IPv6")
    log = machine("sudo tail -n 400 /srv/trial/other.log | cut -d ' ' -f 1 | sort | uniq -c")
    result(all(a in log for a in ("192.168.77.1", "192.168.77.2", "fd77::1", "fd77::2")), "the other program's log", " ".join(log.split()))


def inside_the_server():
    ask = "curl -sk --max-time 8 --resolve {0}.test:443:{1} https://{0}.test/ || echo nothing"
    for place, run in (("the server itself", "{}"), ("a container", "sudo docker run --rm curlimages/curl:8.17.0 sh -c '{}'")):
        for name in ("suite", "other"):
            got = machine(run.format(ask.format(name, V4)), check=False)
            result(got.startswith(name), f"{name}'s name asked from {place}", got)
    for name in ("suite", "other"):
        got = machine(ask.format(name, "127.0.0.1"), check=False)
        result(None, f"{name}'s name asked at 127.0.0.1", got)


def odd_visitors():
    import ssl

    def hello(name):
        i, o = ssl.MemoryBIO(), ssl.MemoryBIO()
        c = context.wrap_bio(i, o, server_hostname=name)
        try:
            c.do_handshake()
        except ssl.SSLWantReadError:
            pass
        return o.read()

    for name in ("suite.test", "other.test"):
        h, s = hello(name), socket.create_connection((V4, 443), 8)
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        for piece in (h[:3], h[3:120], h[120:]):
            s.sendall(piece)
            time.sleep(0.4)
        got = s.recv(9000)
        result(got[:1] == b"\x16", f"a greeting in three pieces for {name}", f"{len(got)} bytes")
    with socket.create_connection((V4, 443), 8) as raw, context.wrap_socket(raw) as s:
        s.sendall(b"GET / HTTP/1.0\r\n\r\n")
        result(b"other " in s.recv(9000) + s.recv(9000), "no name given on 443: the other program")
    with socket.create_connection((V4, 443), 8) as s:
        s.sendall(b"GET / HTTP/1.0\r\n\r\n")
        result(b"400" in s.recv(200), "not encrypted on 443: the other program's own refusal")
    began = time.time()
    with socket.create_connection((V4, 443), 12) as s:
        machine("true")
        s.settimeout(12)
        try:
            s.recv(1)
        except OSError:
            pass
    result(None, "a visitor that says nothing on 443", f"ended after {time.time() - began:.1f} s")


def suite_down():
    machine("sudo docker stop -t 2 suite")
    got = [attempt("suite.test") for _ in range(20)]
    result(not any(map(other, got)), "with the suite down its name never reaches the other program", str(set(got)))
    result(other(attempt("other.test")), "with the suite down the other program answers")
    result("holding" in machine("sudo docker logs entrance 2>&1") and "let 443" not in machine("sudo docker logs entrance 2>&1"),
           "with the suite down the Entrance stays")
    machine("sudo docker start suite")
    result(until(lambda: suite(attempt("suite.test")), 20), "the suite answers again on its socket after a stop and a start")
    machine("sudo docker kill suite; sudo docker start suite")
    result(until(lambda: suite(attempt("suite.test")), 20), "and after a kill, which leaves the old socket's file")


def ten_times(what, strike, mend, wait=9):
    times, suites = [], []
    program, front = Unpaused("other.test", other), Unpaused("suite.test", suite)
    time.sleep(2)
    for _ in range(10):
        began = time.time()
        machine(strike)
        time.sleep(wait)
        times.append(program.without_answer(began - 0.5, time.time()))
        if mend:
            machine(mend)
        back = until(lambda: suite(attempt("suite.test", timeout=2)), 40)
        suites.append(time.time() - began if back else 999)
        time.sleep(3)
    program.stop()
    front.stop()
    result(max(times) <= 3, f"{what}, ten times: the other program's longest time without an answer",
           f"{max(times):.2f} s (each: {', '.join(f'{t:.2f}' for t in times)}); {program.told()}")
    result(max(suites) < 60, f"{what}: the suite's name after it", f"answered again after at most {max(suites):.0f} s")
    wrongly = [a for _, a in front.bad() if other(a)]
    result(None, f"{what}: the suite's name meanwhile", f"{len(wrongly)} of {len(front.asked)} answers were the other program's")


PIDS = "$(sudo docker inspect -f '{{.State.Pid}}' entrance)"


def crashes():
    ten_times("the container's process killed", f"sudo kill -9 {PIDS}", None)
    ten_times("HAProxy alone killed", f"sudo pkill -9 -P {PIDS} haproxy", None, wait=6)


def freezes():
    ten_times("the whole container frozen", "sudo docker pause entrance", "sudo docker unpause entrance")
    ten_times("HAProxy alone frozen", f"sudo pkill -STOP -P {PIDS} haproxy", None)


def busy():
    """The other program on a server with four times more work than processors, without the Entrance and with it."""
    for way in ("without", "with") * 4:
        machine("sudo docker start entrance" if way == "with" else "sudo docker stop entrance")
        if way == "with":
            until(lambda: suite(attempt("suite.test")), 40)
        time.sleep(5)
        machine("sudo docker logs entrance > /tmp/before 2>&1")
        program = Unpaused("other.test", other)
        control = Unpaused("other.test", other, port=444, secure=True)
        time.sleep(1)
        began = time.time()
        machine("for n in $(seq 16); do timeout 60 sh -c 'while :; do :; done' & done; timeout 60 dd if=/dev/zero of=/tmp/fill bs=1M count=8000 oflag=direct 2> /dev/null; wait; rm -f /tmp/fill", check=False)
        gap, base = (one.without_answer(began, time.time()) for one in (program, control))
        program.stop()
        control.stop()
        new = "sudo docker logs entrance 2>&1 | tail -n +$(($(wc -l < /tmp/before) + 1))"
        log = machine(f"{new} | grep -c 'failed greeting' || true")
        gone = machine(f"{new} | grep -c 'let 443' || true")
        result(gone == "0" and gap - base < 3, f"a minute with four times more work than processors, {way} the Entrance", f"longest without an answer {gap:.2f} s, on 444, which the Entrance never has, {base:.2f} s; {log} failed greetings, let go {gone} times; {program.told()}")


class Slow(threading.Thread):
    """One open connection that takes about half a minute, and the sum of what came."""

    def __init__(self, name, path="/slow"):
        super().__init__(daemon=True)
        self.name_, self.path, self.sum, self.seconds = name, path, None, 0
        self.start()

    def run(self):
        began = time.time()
        done = subprocess.run(["curl", "-sSk", "--max-time", "120", "--resolve", f"{self.name_}:443:{V4}", f"https://{self.name_}{self.path}"], capture_output=True)
        self.seconds = time.time() - began
        self.sum = hashlib.sha256(done.stdout).hexdigest() if done.returncode == 0 else done.stderr.decode()


def new_version():
    truth = machine("sudo sha256sum /srv/trial/www/slow").split()[0]
    program, front = Unpaused("other.test", other), Unpaused("suite.test", suite)
    web = Unpaused("other.test", other, port=80)
    opened = Slow("other.test")
    time.sleep(5)
    machine("sudo docker rename entrance entrance-old")
    entrance_up()
    machine("sudo docker update --restart no entrance-old")
    time.sleep(3)
    state = machine("sudo docker inspect -f '{{.State.Status}}' entrance-old")
    result(state == "running", "a new version beside the old one: the old one stays for its open connection", state)
    result(suite(attempt("suite.test")) and other(attempt("other.test")), "the new one has the new visitors")
    opened.join()
    result(opened.sum == truth, "a download open since before the change ended whole", f"{opened.seconds:.0f} s, {opened.sum[:12]}")
    result(until(lambda: machine("sudo docker inspect -f '{{.State.Status}} {{.State.ExitCode}}' entrance-old") == "exited 0", 40), "then the old one ended by itself")
    for asked in (program, front, web):
        asked.stop()
        result(not asked.bad(), f"no visitor of {asked.name} on {asked.options.get('port', 443)} noticed", asked.told())
    machine("sudo docker rm entrance-old")


def removed():
    truth = machine("sudo sha256sum /srv/trial/www/slow").split()[0]
    program = Unpaused("other.test", other)
    opened = Slow("other.test")
    time.sleep(3)
    machine("sudo docker stop -t 60 entrance >/dev/null && sudo docker rm entrance >/dev/null")
    left = do(f"left {ENTRANCE}")
    result(not left, "stopped and removed: nothing left on the machine", left or "no rule, route or port")
    opened.join()
    result(None, "a download open when the Entrance was told to stop", f"{'whole' if opened.sum == truth else 'cut: ' + opened.sum[:90]} after {opened.seconds:.0f} s (8 s to end)")
    entrance_up()
    program.stop()
    result(not program.bad(), "no visitor of the other program noticed the removal and the arrival", program.told())


def container_and_h3():
    """The other program in a container that Docker publishes, with HTTP/3 on 443 UDP."""
    do("other-container")
    until(lambda: other(attempt("other.test")), 30)
    who("the other program in a container: names on 443 and 80", v6_other_sees_visitor=False)
    print(attempt("other.test", V6, "fd77::1"))
    h3("beside the Entrance")
    machine("sudo docker rm -f other")
    result(suite(attempt("suite.test")), "with 443 and 80 of nobody else, the suite answers", attempt("other.test"))
    machine("sudo systemctl enable --now nginx")


def one_address():
    """A busy site whose visitors share one address, as behind one router: many open connections hold ports of that
    address, and a connection that the Entrance opens in the address's name must not be taken for one of them."""
    resource.setrlimit(resource.RLIMIT_NOFILE, (resource.getrlimit(resource.RLIMIT_NOFILE)[1],) * 2)
    machine("sudo sed -i -e 's/worker_connections.*/worker_connections 8192;/' -e '1i worker_rlimit_nofile 16384;' /etc/nginx/nginx.conf; sudo systemctl restart nginx; sleep 1")

    def hold(_):
        try:
            return context.wrap_socket(socket.create_connection((V4, 443), 8), server_hostname="other.test")
        except OSError:
            return None

    # The third round, after the Entrance let go, is a measure: a port that the other way held is not free for a minute.
    for way in ("without", "through", "without, a moment after"):
        if way == "through":
            machine("sudo docker start entrance")
            until(lambda: suite(attempt("suite.test")), 30)
        else:
            machine("sudo docker stop -t 20 entrance")
        with concurrent.futures.ThreadPoolExecutor(60) as pool:
            began = time.time()
            held = [one for one in pool.map(hold, range(2000)) if one]
            answers = list(pool.map(lambda _: attempt("other.test", timeout=8), range(2000)))
        wrong = [answer for answer in answers if not other(answer)]
        for one in held:
            one.close()
        result(None if "after" in way else len(held) == 2000 and not wrong, f"2000 open connections and 2000 questions of one address, {way} the Entrance",
               f"{len(held)} opened; {len(wrong)} questions without the right answer {sorted(set(wrong))}; {time.time() - began:.0f} s")
        if way == "through":
            print(machine("sudo docker logs --since 60s entrance 2>&1 | grep -c -E ' retries [1-9]'", check=False), "took a second try")
    machine("sudo docker start entrance")
    until(lambda: suite(attempt("suite.test")), 30)


def own_nft():
    """The machine's own nft, as its administrator or its firewall uses it, beside a table that the Entrance's nft made."""
    machine("command -v nft > /dev/null || { if command -v apt-get > /dev/null; then sudo DEBIAN_FRONTEND=noninteractive apt-get -qq install -y nftables; else sudo dnf -q -y install nftables; fi; } > /dev/null 2>&1; sudo systemctl stop nftables", check=False)
    result(None, "the machine's nft", machine("sudo nft --version; dpkg -l nftables 2> /dev/null | tail -n 1", check=False))

    def works():
        told = []
        for what, command, words in (("list ruleset", "sudo nft list ruleset", None), ("-f", "sudo nft -f -", "table inet machine {\n chain input {\n tcp dport 22 accept\n}\n}\n"),
                                     ("delete table", "sudo nft delete table inet machine", None)):
            done = subprocess.run([visitors.MACHINE, f"{command} > /dev/null"], input=words, capture_output=True, text=True)
            told.append(f"{what}: {done.returncode} {" ".join(done.stderr.split())[-90:]}".strip())
        return all(": 0" in one for one in told), "; ".join(told)

    machine("sudo docker stop -t 20 entrance; sudo docker rm -f entrance; sudo nft flush table inet aps_entrance; sudo nft delete table inet aps_entrance", check=False)
    result(*(lambda ok, told: (ok, "the machine's nft without the Entrance", told))(*works()))
    entrance_up()
    result(*(lambda ok, told: (ok, "the machine's nft beside the Entrance", told))(*works()))
    machine("sudo docker rm -f entrance")
    result(*(lambda ok, told: (ok, "the machine's nft after the Entrance was killed", told))(*works()))
    entrance_up()


def firewalls():
    kinds = {"debian-12": ("ufw-open", "nftables"), "debian-13": ("ufw-open", "nftables"),
             "ubuntu-24.04": ("ufw-open", "nftables"), "almalinux-9": ("firewalld", "nftables")}[system]
    for kind in kinds:
        machine("sudo docker rm -f -v entrance >/dev/null; sleep 3", check=False)
        print(do(f"firewall {kind}"))
        blocked = attempt("other.test", timeout=3), attempt("suite.test", timeout=3)
        result(None, f"{kind}, without the Entrance", f"the other program's name: {blocked[0]}; the suite's: {blocked[1]}")
        entrance_up()
        inner = machine("sudo docker run --rm curlimages/curl:8.17.0 -sk --max-time 4 --resolve suite.test:443:192.168.77.10 https://suite.test/ || echo nothing", check=False)
        result(None, f"{kind}: a container of this server, as the first visitor", inner)
        got = [attempt(name, server, timeout=4) for name in ("suite.test", "other.test") for server in (V4, V6)]
        right = all(map(suite, got[:2])) and all(map(other, got[2:]))
        result(right if kind != "nftables" else None, f"{kind}, with the Entrance: both names over IPv4 and IPv6", str(got))
        if kind.startswith("ufw"):
            machine("sudo ufw reload")
        if kind == "firewalld":
            machine("sudo firewall-cmd -q --reload")
        if kind != "nftables":
            time.sleep(2)
            got = attempt("suite.test"), attempt("other.test")
            result(suite(got[0]) and other(got[1]), f"{kind}, reloaded", str(got))
        else:
            steady = Unpaused("other.test", other, timeout=8)
            time.sleep(12)
            steady.stop()
            result(None, "nftables by hand: the other program with visitors without pause", steady.told())
            print(machine("sudo docker logs entrance 2>&1 | grep -v ' to ' | tail -5"))
        do("firewall off")
        if kind == "firewalld":
            machine("sudo systemctl disable --now firewalld; sudo systemctl restart docker", check=False)
            time.sleep(8)


VISITORS = ((V4, "192.168.77.1"), (V4, "192.168.77.2"), (V6, "fd77::1"), (V6, "fd77::2"), ("192.168.78.10", "192.168.78.1"))  # the last one comes by a second card
FIRST, SECOND, SECOND6 = "192.168.77.1", "192.168.77.2/31", "fd77::2/127"  # one address, and two networks without it


def by_hand(*rules):
    return "nft -f - << 'NFT'\nadd table inet machine\ndelete table inet machine\ntable inet machine {\n chain input {\n" \
        " type filter hook input priority filter; policy accept;\n ct state established,related accept\n iif \"lo\" accept\n" + "".join(f" {rule}\n" for rule in rules) + " }\n}\nNFT"


# What an administrator does one after another, and what each step leaves open is not written here: it is asked for.
STEPS = {
    "ufw": (
        ("SSH only", "command -v ufw > /dev/null || apt-get -qq install -y ufw > /dev/null; ufw --force reset; ufw allow 22/tcp; ufw --force enable"),
        ("443 opened", "ufw allow 443"),
        ("443 closed again", "ufw delete allow 443"),
        ("443 from closed to one address", f"ufw allow proto tcp from {FIRST} to any port 443; ufw allow proto tcp from fd77::1 to any port 443"),
        ("both opened", "ufw allow 80; ufw allow 443"),
        ("both from open to one address", f"ufw allow proto tcp from {FIRST} to any port 80; ufw delete allow 80; ufw delete allow 443"),
        ("443 to a network instead", f"ufw allow proto tcp from {SECOND} to any port 443; ufw allow proto tcp from {SECOND6} to any port 443; ufw delete allow proto tcp from {FIRST} to any port 443; ufw delete allow proto tcp from fd77::1 to any port 443"),
        ("both to the network card alone", "ufw allow in on $card to any port 443; ufw allow in on $card to any port 80"),
        ("one visitor banned, as fail2ban does", "iptables -I INPUT -s 192.168.77.2 -p tcp -m multiport --dports 80,443 -j REJECT; ip6tables -I INPUT -s fd77::2 -p tcp -m multiport --dports 80,443 -j REJECT"),
        ("the ban lifted, and reloaded", "iptables -D INPUT -s 192.168.77.2 -p tcp -m multiport --dports 80,443 -j REJECT; ip6tables -D INPUT -s fd77::2 -p tcp -m multiport --dports 80,443 -j REJECT; ufw reload"),
    ),
    "firewalld": (
        ("no web", "command -v firewall-cmd > /dev/null || dnf -q -y install firewalld; systemctl is-active -q firewalld || { systemctl enable --now firewalld; systemctl restart docker; sleep 8; }; "
                   "firewall-cmd --permanent --remove-service=http --remove-service=https; firewall-cmd --reload"),
        ("443 opened", "firewall-cmd --add-service=https"),
        ("443 closed again", "firewall-cmd --remove-service=https"),
        ("443 from closed to one address", f"firewall-cmd --add-rich-rule='rule family=ipv4 source address={FIRST} service name=https accept'"),
        ("both opened", "firewall-cmd --add-service=http --add-service=https"),
        ("both from open to one address", "firewall-cmd --remove-service=http --remove-service=https"),
        ("a network in a zone that opens all", f"firewall-cmd --zone=trusted --add-source={SECOND}"),
        ("the network card in a zone that opens 443", "firewall-cmd --zone=dmz --add-service=https; firewall-cmd --zone=dmz --change-interface=$card"),
        ("reloaded", "firewall-cmd --zone=public --change-interface=$card; firewall-cmd --reload"),
    ),
    "nftables by hand": (
        ("both closed", "command -v nft > /dev/null || apt-get -qq install -y nftables > /dev/null || dnf -q -y install nftables; " + by_hand("tcp dport { 80, 443 } drop")),
        ("443 opened", by_hand("tcp dport 80 drop")),
        ("both closed again, with a refusal", by_hand("tcp dport { 80, 443 } reject with tcp reset")),
        ("443 from closed to one address", by_hand(f"tcp dport 443 ip saddr {FIRST} accept", "tcp dport { 80, 443 } drop")),
        ("both opened", by_hand()),
        ("both from open to one address", by_hand(f"tcp dport {{ 80, 443 }} ip saddr != {FIRST} drop", "tcp dport { 80, 443 } ip6 saddr != fd77::1 drop")),
    ),
}


def doors(timeout):
    """Whom the other program answers: each visitor on 443 and 80, by its name and by the server's address."""
    asked = [(server, source, port, name) for server, source in VISITORS for port in (443, 80) for name in ("other.test", server)]
    with concurrent.futures.ThreadPoolExecutor(len(asked)) as pool:
        answers = list(pool.map(lambda one: attempt(one[3], one[0], one[1], one[2], timeout=timeout), asked))
    return {one: other(answer) for one, answer in zip(asked, answers)}


def opened(truth):
    return " ".join(f"{source}:{port}" for (server, source, port, name), yes in truth.items() if yes and name == "other.test") or "nobody"


class Visits:
    """The other program asked by each visitor on each port without pause, against what the firewall alone does."""

    def __init__(self):
        self.streams = {(server, source, port, "other.test"): Unpaused("other.test", other, every=0.25, server=server, source=source, port=port, timeout=8)
                        for server, source in VISITORS for port in (443, 80)}
        self.refused, self.passed, self.meanwhile, self.judged, self.noticed = [], [], [], 0, 0

    def judge(self, what, before, after, began, ended):
        """`began` and `ended`: of the firewall's change. A question that was open meanwhile may meet what the firewall does
        for a moment, so when both sides stop it and it got through, it is counted apart."""
        for one, stream in self.streams.items():
            for asked, done, answer in list(stream.asked):
                if asked >= ended:
                    wanted = after[one]
                elif done <= began or before[one] == after[one]:
                    wanted = before[one]
                else:
                    continue
                self.judged += 1
                if other(answer) != wanted:
                    apart = asked < ended and done > began
                    (self.refused if wanted else self.meanwhile if apart else self.passed).append(f"{what}, {one[1]}:{one[2]}, asked {asked - ended:+.2f} s from the change's end: {answer}")
                    if not apart:
                        self.noticed = max(self.noticed, asked - ended)
            stream.asked.clear()

    def stop(self):
        for stream in self.streams.values():
            stream.stop()


def hidden():
    """A program that the firewall hides stays hidden, and one that it lets through is never refused."""
    machine("sudo bash -s", "second=$(ip -o link | sed -n 's/^[0-9]*: \\([^:]*\\):.*52:54:00:12:34:57.*/\\1/p'); nmcli device set $second managed no; ip link set $second up; ip address replace 192.168.78.10/24 dev $second; ip -br address", check=False)
    for program in ("Nginx", "Nginx published by Docker"):
        if "Docker" in program:
            do("other-container")
        for kind in ("firewalld",) if system == "almalinux-9" else ("ufw",):
            compare(program, kind)
        compare(program, "nftables by hand")
    machine("sudo docker rm -f other; sudo systemctl enable --now nginx", check=False)


def from_inside():
    return [machine(f"{where} curl -sk --max-time 8 --resolve other.test:443:{V4} https://other.test/ || echo nothing", check=False) for where in ("", "sudo docker run --rm --entrypoint curl curlimages/curl:8.17.0")]


def compare(program, kind):
    act = lambda command: machine("sudo bash -s", "card=$(ip -o -4 route show default | sed -n '1s/.* dev \\([^ ]*\\).*/\\1/p')\n" + command, check=False)
    machine("sudo docker rm -f -v entrance > /dev/null; sleep 3", check=False)
    truths, alone, spans = [], Visits(), []
    for what, command in STEPS[kind]:
        began = time.time()
        act(command)
        spans.append((began, time.time()))
        time.sleep(1)
        truths.append(doors(4))
        time.sleep(3)
        alone.judge(what, truths[-2] if len(truths) > 1 else truths[-1], truths[-1], *spans[-1])
        print(f"{program}, {kind}, {what}, without the Entrance: {opened(truths[-1])}", flush=True)
    alone.stop()
    result(None, f"{program}, {kind}: callers inside the server, the server itself and a container, without the Entrance", str(from_inside()))
    result(None, f"{program}, {kind}: without the Entrance, let through for a moment while the firewall changed", f"{len(alone.meanwhile)}; {alone.meanwhile[:2]}; otherwise {len(alone.refused)} and {len(alone.passed)} wrong of {alone.judged}")
    act(STEPS[kind][0][1])
    entrance_up()
    began = time.time()
    if not truths[0][V4, "192.168.77.1", 443, "other.test"]:
        gone = attempt("other.test", timeout=30)
        result(time.time() - began < 8, f"{program}, {kind}: how long a visitor waits that the firewall stops", f"{time.time() - began:.1f} s, {gone}")
    stray = subprocess.Popen(["sudo", "tcpdump", "-nli", "aps0", "(icmp[0] == 3) or (icmp6 and ip6[40] == 1)"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    visits, before = Visits(), truths[0]
    for (what, command), truth in zip(STEPS[kind], truths):
        began = time.time()
        if truth is not truths[0]:
            act(command)
        ended = time.time()
        time.sleep(4)
        found = doors(8)
        wrong = [f"{one[3]}:{one[2]} from {one[1]}: {'let through' if found[one] else 'refused'}" for one in truth if found[one] != truth[one]]
        suites = [attempt("suite.test", server, source, port) for server, source in VISITORS for port in (443, 80)]
        good = all(suite(answer) or "301" in answer for answer in suites)
        result(not wrong and good, f"{program}, {kind}, {what}: as without the Entrance", f"open to {opened(truth)}; the suite answers {'all' if good else suites}; {wrong or 'no difference'}")
        time.sleep(6)
        visits.judge(what, before, truth, began, ended)
        before = truth
        if "to one address" in what:
            machine("sudo docker rename entrance entrance-old")
            entrance_up()
            machine("sudo docker update --restart no entrance-old")
            machine("sudo docker stop -t 20 entrance-old; sudo docker rm -f entrance-old")
            machine("sudo docker stop -t 20 entrance; sudo docker rm -f entrance")
            time.sleep(2)
            entrance_up()
            time.sleep(8)
            visits.judge(f"{what}, a new version, a removal and a new start", truth, truth, time.time(), time.time())
    inner = from_inside()
    result(all(map(other, inner)), f"{program}, {kind}: callers inside the server", str(inner))
    visits.stop()
    subprocess.run(["sudo", "pkill", "-P", str(stray.pid)], check=False)
    told = [line for line in stray.communicate(timeout=20)[0].splitlines() if line]
    result(not visits.refused, f"{program}, {kind}: visitors that the firewall lets through and the Entrance refused", f"{len(visits.refused)} of {visits.judged} questions judged; {visits.refused[:6]}")
    result(not visits.passed, f"{program}, {kind}: visitors that the firewall stops and the Entrance let through", f"{len(visits.passed)} of {visits.judged}; {visits.passed[:6]}")
    result(None, f"{program}, {kind}: with the Entrance, let through for a moment while the firewall changed", f"{len(visits.meanwhile)}; {visits.meanwhile[:2]}")
    result(None, f"{program}, {kind}: the last wrong answer was asked for", f"{visits.noticed:.2f} s after a change ended")
    result(None, f"{program}, {kind}: refusals by ICMP seen on the network", f"{len(told)}; {told[:2]}")
    print(machine("sudo docker logs entrance 2>&1 | grep -v ' to ' | tail -5"))
    act({"ufw": "ufw --force disable", "firewalld": "systemctl disable --now firewalld; systemctl restart docker; sleep 8", "nftables by hand": "nft delete table inet machine"}[kind])


def wiped():
    """What a visitor meets while ufw reloads, without the Entrance and with it, and when somebody removes the Entrance's filters."""
    act = lambda command: machine("sudo bash -s", command)
    filters = lambda: machine("sudo docker exec entrance tc filter show dev lo egress | grep -c mirred", check=False)
    act(STEPS["ufw"][0][1])
    for way in ("without", "with"):
        if way == "with":
            entrance_up()
        else:
            machine("sudo docker rm -f -v entrance > /dev/null; sleep 3", check=False)
        stopped = Unpaused("other.test", other, every=0.05, timeout=8)
        time.sleep(3)
        for _ in range(5):
            act("ufw reload")
            time.sleep(4)
        time.sleep(6)
        stopped.stop()
        through = [began for began, answer in ((began, answer) for began, _, answer in stopped.asked) if other(answer)]
        result(None, f"ufw reloaded five times, {way} the Entrance: visitors that it stops and that got through", f"{len(through)} of {len(stopped.asked)}")
    for state, command in (("closed", "true"), ("open", "ufw allow 443")):
        act(command)
        time.sleep(2)
        asked, there, back = Unpaused("other.test", other, timeout=8), filters(), []
        time.sleep(1)
        for _ in range(5):
            began = time.time()
            machine("sudo docker exec entrance tc qdisc del dev lo clsact")
            back.append(time.time() - began if until(lambda: filters() == there, 20) else 99)
            time.sleep(2)
        time.sleep(7)
        asked.stop()
        wrong = [answer for _, _, answer in asked.asked if other(answer) != (state == "open")]
        result(not wrong and max(back) < 20, f"the filters removed five times, 443 {state}", f"back after {max(back):.1f} s at most; {len(wrong)} of {len(asked.asked)} answered as they should not; slowest {asked.slowest():.1f} s")
    act("ufw --force disable")
    entrance_up() if "entrance" not in machine("sudo docker ps --format '{{.Names}}'") else None


def reloads():
    machine("sudo docker exec entrance nft flush ruleset")
    time.sleep(2)
    got = attempt("suite.test"), attempt("other.test")
    result(other(got[1]) and suite(got[0]), "every rule of the machine wiped (nft flush ruleset)", str(got))
    program = Unpaused("other.test", other)
    machine("sudo systemctl restart docker")
    back = until(lambda: suite(attempt("suite.test")), 60)
    program.stop()
    result(back, "Docker restarted: the suite's name answers again")
    result(None, "Docker restarted: the other program meanwhile", f"{program.told()}")
    reboot()
    until(lambda: suite(attempt("suite.test")), 90)
    who("the machine restarted: both came back by themselves")


def cpu():
    first = machine("head -n 1 /proc/stat; cat /sys/fs/cgroup/system.slice/docker-$(sudo docker inspect -f '{{.Id}}' entrance).scope/cpu.stat 2>/dev/null | head -n 1 || true")
    lines = first.split("\n")
    ticks = [int(n) for n in lines[0].split()[1:]]
    return sum(ticks) - ticks[3] - ticks[4], int(lines[1].split()[1]) / 1e6 if len(lines) > 1 else 0


def speed():
    """1 GB from each program through the Entrance and without it, three times in turn."""
    figures = {}
    client = machine("sudo docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' suite")
    machine(f"sudo iptables -t nat -I PREROUTING -p tcp --dport 4443 -j DNAT --to-destination {client}:443; sudo iptables -I FORWARD -d {client} -p tcp --dport 443 -j ACCEPT")
    for _ in range(3):
        for way in ("other through", "other without", "suite through", "suite without"):
            name = f"{way.split()[0]}.test"
            port = 4443 if way == "suite without" else 443
            if way == "other without":
                machine("sudo docker stop -t 5 entrance")
            busy, own = cpu()
            began = time.time()
            done = subprocess.run(["curl", "-sSk", "--max-time", "300", "-o", "/dev/null", "-w", "%{size_download} %{time_total}", "--resolve", f"{name}:{port}:{V4}", f"https://{name}:{port}/big"], capture_output=True, text=True)
            size, seconds = done.stdout.split()
            after, mine = cpu()
            if way == "other without":
                machine("sudo docker start entrance")
                until(lambda: suite(attempt("suite.test")), 30)
            if int(float(size)) != 1 << 30:
                raise RuntimeError(f"{way}: {size} bytes {done.stderr}")
            figures.setdefault(way, []).append((float(seconds), (after - busy) / 100, max(0, mine - own)))
    for way, runs in figures.items():
        middle = [statistics.median(column) for column in zip(*runs)]
        result(None, f"1 GiB, {way} the Entrance", f"{middle[0]:.2f} s, {8.59 / middle[0]:.1f} Gbit/s, processor time of the whole machine {middle[1]:.2f} s, of the Entrance {middle[2]:.2f} s")


act = lambda command: machine("sudo bash -s", "set -e; card=$(ip -o -4 route show default | sed -n '1s/.* dev \\([^ ]*\\).*/\\1/p')\n" + command)
logs = lambda: machine("sudo docker logs entrance 2>&1", check=False)


def own_containers():
    """A container of the suite reaches the other program no more than without the Entrance."""
    act("command -v ufw > /dev/null || apt-get -qq install -y ufw > /dev/null; ufw --force reset; ufw allow 22/tcp; ufw --force enable")

    def asks(network, name="other.test", port=443, where=V4):
        scheme = "https" if port == 443 else "http"
        there = f"--resolve {name}:{port}:{where}" if where else ""
        return machine(f"sudo docker run --rm --network {network} curlimages/curl:8.17.0 -sk --max-time 4 {there} {scheme}://{name}/ || echo nothing", check=False)

    machine("sudo docker rm -f -v entrance; sleep 3", check=False)
    before = {(n, p): asks(n, port=p) for n in ("nextcloud-aio", "bridge") for p in (443, 80)}
    result(None, "ufw with SSH alone, a container asks for the other program, without the Entrance", str(before))
    entrance_up()
    after = {(n, p): asks(n, port=p) for n in ("nextcloud-aio", "bridge") for p in (443, 80)}
    result(all(after["nextcloud-aio", p] == before["nextcloud-aio", p] for p in (443, 80)), "a container of the suite reaches it no more with the Entrance", str(after))
    got = asks("nextcloud-aio", "suite.test", where=None)
    result(suite(got), "a container of the suite asks for the suite by its name", got)
    machine("sudo ufw --force disable")
    got = {p: asks("nextcloud-aio", port=p) for p in (443, 80)}
    result(all(map(other, got.values())), "and with no firewall it reaches the other program, as before the Entrance", str(got))


def link_local():
    """A visitor from an IPv6 link-local address gets the other program's own answer."""
    there = machine("ip -6 -o address show dev $(cat /tmp/card) scope link | sed 's/.*inet6 \\([^/]*\\).*/\\1/' | head -1")
    machine("sudo docker stop entrance")
    before = [attempt(name, f"{there}%aps0", port=port) for name in ("other.test", "suite.test") for port in (443, 80)]
    machine("sudo docker start entrance")
    until(lambda: suite(attempt("suite.test")), 40)
    after = [attempt(name, f"{there}%aps0", port=port) for name in ("other.test", "suite.test") for port in (443, 80)]
    result(before == after and all(map(other, after)), "link-local visitors", f"without {before}, with {after}")


def local(command):
    return subprocess.run(["sudo", "bash", "-c", command], capture_output=True, text=True, check=True).stdout.strip()


def wireguard(ufw):
    """ufw with these rules, both ends' keys and the runner's end, 10.77.0.2; what puts the machine's end up."""
    act("command -v wg > /dev/null || apt-get -qq install -y wireguard-tools > /dev/null; command -v ufw > /dev/null || apt-get -qq install -y ufw > /dev/null; "
        f"ufw --force reset; ufw allow 22/tcp; ufw allow 51820/udp; {ufw}; ufw --force enable")
    local("umask 077; wg genkey > /tmp/wg.key; wg pubkey < /tmp/wg.key > /tmp/wg.pub")
    act("umask 077; wg genkey > /tmp/wg.key; wg pubkey < /tmp/wg.key > /tmp/wg.pub")
    theirs, ours = machine("sudo cat /tmp/wg.pub"), local("cat /tmp/wg.pub")
    if "entrance" not in machine("sudo docker ps --format '{{.Names}}'"):
        entrance_up()
    local(f"ip link del wg0 2> /dev/null; ip link add wg0 type wireguard; wg set wg0 private-key /tmp/wg.key peer {theirs} allowed-ips 10.77.0.0/24 endpoint {V4}:51820 persistent-keepalive 1; ip address add 10.77.0.2/24 dev wg0; ip link set wg0 up")
    return f"ip link add wg0 type wireguard; wg set wg0 listen-port 51820 private-key /tmp/wg.key peer {ours} allowed-ips 0.0.0.0/0; ip link set wg0 up; "


def unheld():
    """A visitor who can't be handed back, by WireGuard or from a link-local address, on 443 and 80: the suite by its name
    and nothing else while nobody holds them; whoever takes them, with a firewall that closes them to WireGuard and with
    one that opens them there."""
    by = lambda name, port=443, source=None: attempt(name, "10.77.0.1", source, port, timeout=4)
    closed = lambda got: not other(got) and not suite(got) and "301" not in got
    machine("sudo systemctl disable --now nginx")
    up = wireguard("ufw allow in on $card to any port 443 proto tcp; ufw allow in on $card to any port 80 proto tcp")
    act(up + "ip address add 10.77.0.1/24 dev wg0")
    # Counts what comes in by the ordinary card as if from the visitor of WireGuard: what is opened in their name would.
    nft = "sudo docker exec -i entrance nft"
    machine(f"card=$(cat /tmp/card); printf 'table inet stray {{\\n chain seen {{\\n type filter hook prerouting priority -400;\\n iifname \"%s\" ip saddr 10.77.0.0/24 counter\\n }}\\n}}\\n' $card | {nft} -f -")
    result(until(lambda: suite(by("suite.test")), 15), "nobody on the ports: the suite answers a visitor of WireGuard by its name", by("suite.test"))
    result("location: https://suite.test/" in by("suite.test", 80).lower(), "and on 80 sends them to its secure address", by("suite.test", 80))
    began = time.time()
    got = {(name, port): by(name, port) for name in ("other.test", "10.77.0.1", "entrance.invalid") for port in (443, 80)}
    result(all(map(closed, got.values())) and time.time() - began < 3, "any other name is closed at once", f"{got} in {time.time() - began:.1f} s")
    there = machine("ip -6 -o address show dev $(cat /tmp/card) scope link | sed 's/.*inet6 \\([^/]*\\).*/\\1/' | head -1")
    got = [attempt(name, f"{there}%aps0", port=port, timeout=4) for name in ("suite.test", "other.test") for port in (443, 80)]
    result(suite(got[0]) and "301" in got[1] and all(map(closed, got[2:])), "and so does a link-local visitor", str(got))
    got = [attempt("suite.test"), attempt("suite.test", V6, "fd77::1"), attempt("other.test"), attempt("other.test", port=80)]
    result(suite(got[0]) and suite(got[1]) and all(map(closed, got[2:])), "an ordinary visitor meanwhile", str(got))

    def held_at_one_address():
        machine("sudo systemd-run -q --unit one-address python3 -m http.server 80 --bind 192.168.77.11 --directory /srv/trial/www; sleep 2")
        got = by("suite.test", 80), attempt("other.test", V4B, port=80), attempt("suite.test", V4B, port=80)
        result("301" in got[0] and "DOCTYPE" in got[1] and "301" in got[2], "a program at another address of the server alone holds that address alone", str(got))
        machine("sudo systemctl stop one-address")

    held_at_one_address()
    programs = {
        "Nginx": ("sudo systemctl start nginx", "sudo systemctl stop nginx"),
        "Docker without userland-proxy": ("sudo bash /srv/machine.sh other-container", "sudo docker rm -f other"),
        "Docker": ("sudo bash /srv/machine.sh other-container", "sudo docker rm -f other"),
    }
    for program, (start, stop) in programs.items():
        if "Docker" in program:
            machine(f"echo '{{\"userland-proxy\": {'false' if 'without' in program else 'true'}}}' | sudo tee /etc/docker/daemon.json; sudo docker pull -q nginx:1.29-alpine; sudo systemctl restart docker")
            until(lambda: suite(attempt("suite.test")), 60)
            print(machine(f"ps -C docker-proxy -o args= | head -3; docker_rule=$(sudo iptables -C DOCKER-USER -i wg0 -j DROP 2> /dev/null || sudo iptables -I DOCKER-USER -i wg0 -j DROP); sudo iptables -S DOCKER-USER"))
        streams = {(name, port): Unpaused(name, other, every=0.05, server="10.77.0.1", port=port, timeout=4) for name in ("other.test", "suite.test") for port in (443, 80)}
        ordinary = Unpaused("suite.test", suite, timeout=6)
        rounds = []
        for _ in range(5):
            machine(start)
            time.sleep(4)
            if "Docker" in program and not rounds:
                print(machine("sudo docker ps --format '{{.Names}} {{.Ports}}'; ps -C docker-proxy -o args= | head -3", check=False))
            rounds.append((other(attempt("other.test")), other(attempt("other.test", port=80)), closed(by("suite.test")), closed(by("other.test"))))
            machine(stop)
            rounds.append((until(lambda: suite(by("suite.test")), 10),))
            time.sleep(2)
        for one in (*streams.values(), ordinary):
            one.stop()
        read = {asked: sum(other(answer) for *_, answer in stream.asked) for asked, stream in streams.items()}
        questions = sum(len(stream.asked) for stream in streams.values())
        result(not any(read.values()), f"{program} takes the ports five times, closed to WireGuard: that visitor never reads it", f"{read} of {questions} questions; the suite's name got the suite {sum(suite(a) for *_, a in streams['suite.test', 443].asked)} times")
        result(all(map(all, rounds)), f"{program}: the ordinary visitor reads it, and once it goes the suite answers by WireGuard again", str(rounds))
        result(not ordinary.bad(), f"{program}: no ordinary visitor of the suite noticed", ordinary.told())
        # open to WireGuard
        machine("sudo ufw allow in on wg0 to any port 443 proto tcp; sudo ufw allow in on wg0 to any port 80 proto tcp; sudo iptables -D DOCKER-USER -i wg0 -j DROP", check=False)
        wrong, all_asked = [], 0
        for _ in range(5):
            asked = Unpaused("suite.test", other, every=0.05, server="10.77.0.1", timeout=4)
            time.sleep(1)
            machine(start)
            until(lambda: other(by("suite.test")), 10)
            since = time.time()
            time.sleep(4)
            asked.stop()
            all_asked += len(asked.asked)
            wrong += [answer for began, answer in asked.bad() if began > since]
            got = [by(name, port) for name in ("other.test", "suite.test") for port in (443, 80)]
            wrong += [answer for answer in got if not other(answer)]
            if program == "Nginx":
                ends = [by("other.test", 80, "10.77.0.2") for _ in range(3)]
                wrong += [answer for answer in ends if not other(answer)]
            if _ < 4:
                machine(stop)
                until(lambda: suite(by("suite.test")), 10)
        result(not wrong, f"{program}, open to WireGuard: from its first answer on that visitor has it alone", f"{len(wrong)} of {all_asked} otherwise {wrong[:5]}")
        if program == "Nginx":
            one_port()
        machine(stop)
        machine("sudo ufw delete allow in on wg0 to any port 443 proto tcp; sudo ufw delete allow in on wg0 to any port 80 proto tcp", check=False)
    stray = machine(f"{nft} list table inet stray", check=False)
    result(None if "packets" not in stray else "packets 0 " in stray, "nothing came in by the ordinary card in the name of WireGuard's visitor", " ".join(stray.split()))
    print(machine("sudo docker exec entrance nft list table inet aps_entrance; sudo docker logs --tail 15 entrance 2>&1"))
    act("ip link del wg0; ufw --force disable; rm /etc/docker/daemon.json; systemctl restart docker; systemctl enable --now nginx")
    machine(f"{nft} delete table inet stray", check=False)
    local("ip link del wg0")
    until(lambda: suite(attempt("suite.test")), 60)
    ports = set(__import__("re").findall(r"'\w+': (\d+)", logs().split("holding 443 and 80 on")[-1].split("\n")[0]))
    outside = [attempt("suite.test", port=port, secure=port % 2 == 0, timeout=3) for port in map(int, ports)]
    result(len(ports) == 6 and all(map(closed, outside)), "the private ports answer nobody who asks for them, with no firewall", str(outside))


def free_port():
    """The same with no firewall and no VPN, on any system: a link-local visitor while nobody has the ports, and after."""
    there = machine("ip -6 -o address show dev $(cat /tmp/card) scope link | sed 's/.*inet6 \\([^/]*\\).*/\\1/' | head -1")
    asks = lambda: [attempt(name, f"{there}%aps0", port=port, timeout=4) for name in ("suite.test", "other.test") for port in (443, 80)]
    machine("sudo systemctl stop nginx")
    got = asks()
    result(suite(got[0]) and "301" in got[1] and not any(map(other, got)) and not suite(got[2]), "nobody on the ports: a link-local visitor gets the suite by its name alone", str(got))
    machine("sudo systemctl start nginx")
    got = asks()
    result(all(map(other, got)), "Nginx on them: that visitor gets it alone", str(got))


def one_port():
    """A visitor whose connections all come from one port: each meets the one before, which waits to end."""
    got = []
    for _ in range(30):
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.settimeout(4)
            try:
                s.bind(("10.77.0.2", 45001))
                until(lambda: s.connect_ex(("10.77.0.1", 80)) in (0, 106), 5)  # the runner's own end of the one before is closing
                s.sendall(b"GET / HTTP/1.1\r\nHost: other.test\r\nConnection: close\r\n\r\n")
                got.append(b"".join(iter(lambda: s.recv(4096), b"")).split(b"\r\n\r\n")[-1].decode())
            except OSError as error:
                got.append(repr(error))
    waiting = machine("ss -Htan state time-wait | grep -c 45001", check=False)
    result(all(map(other, got)), "thirty connections from one port of that visitor", f"{sorted(set(got))}; waiting to end on the machine: {waiting}")


def vpn():
    """ufw opens 443 on a WireGuard card alone, which appears while the Entrance runs; then the same with its routes in a
    table of their own."""
    up = wireguard("ufw allow in on wg0 to any port 443 proto tcp")
    for what, routes in (("its routes in main", "ip address add 10.77.0.1/24 dev wg0"),
                         ("its routes in a table of their own", "ip address add 10.77.0.1/32 dev wg0; ip route add 10.77.0.0/24 dev wg0 table 123; ip rule add to 10.77.0.0/24 lookup 123")):
        act(up + routes)
        until(lambda: other(attempt("other.test", "10.77.0.1", timeout=2)), 15)
        appeared = attempt("other.test", "10.77.0.1", timeout=2)
        asked = Unpaused("other.test", other, server="10.77.0.1", timeout=6)
        time.sleep(8)
        asked.stop()
        outside = [attempt("other.test", server, source, timeout=8) for server, source in ((V4, "192.168.77.1"), (V6, "fd77::1"))]
        result(other(appeared) and not asked.bad() and not any(map(other, outside)), f"a card of WireGuard that ufw opens, {what}", f"by it {asked.told()}; by the network {outside}")
        result(None, f"the suite's name by WireGuard, {what}", attempt("suite.test", "10.77.0.1"))
        print(machine("sudo docker exec entrance nft list chain inet aps_entrance visitors; ip route; ip rule"))
        act("ip link del wg0; ip rule del lookup 123 2> /dev/null || true")
    local("ip link del wg0")
    machine("sudo ufw --force disable")


def dropped():
    """A firewall written after the install that drops all but what it names: both ports go back to the other program, and
    the Entrance tries again more and more rarely."""
    if "entrance" not in machine("sudo docker ps --format '{{.Names}}'"):
        entrance_up()
    asked = [Unpaused("other.test", other, 0.5, source=source, timeout=20) for source in ("192.168.77.1", "192.168.77.2")]
    time.sleep(3)
    began = time.time()
    print(do("firewall nftables"))
    time.sleep(100)
    for one in asked:
        one.stop()
    print(logs()[-2500:])
    waits = [line for line in logs().splitlines() if "drops the visitors" in line]
    result(len(waits) == 2 and "for 1 min" in waits[0] and "for 10 min" in waits[1], "a firewall that drops the rest: the tries get rarer", str(waits))
    for one in asked:
        late = [round(at - began, 1) for at, _ in one.bad()]
        result(len(late) == 0, f"the other program meanwhile, asked by {one.options['source']}", f"{one.told()}; no answer to those asked at {late[:9]}")
    act("nft -f - << 'NFT'\nflush ruleset\ntable inet machine {\n chain input {\n type filter hook input priority filter; policy accept;\n }\n}\nNFT")
    began = time.time()
    back = until(lambda: suite(attempt("suite.test", timeout=2)), 20)
    result(back, "the firewall written anew, open: the suite answers", f"after {time.time() - began:.1f} s")
    act("nft delete table inet machine; systemctl restart docker")
    until(lambda: suite(attempt("suite.test")), 60)


def banned():
    """One visitor whom the server's iptables ban on every port, who goes on asking, takes nothing from the others."""
    act("iptables -I INPUT 1 -s 192.168.77.2 -p tcp --dport 22 -j ACCEPT; iptables -I INPUT 2 -s 192.168.77.2 -j DROP")
    since = len(logs())
    bad = Unpaused("other.test", other, 0.2, source="192.168.77.2", timeout=4)
    time.sleep(20)
    good = Unpaused("suite.test", suite, 0.2, source="192.168.77.1", timeout=4)
    time.sleep(20)
    good.stop()
    got = [attempt("suite.test", source="192.168.77.1"), attempt("other.test", source="192.168.77.1")]
    bad.stop()
    act("iptables -D INPUT -s 192.168.77.2 -j DROP; iptables -D INPUT -s 192.168.77.2 -p tcp --dport 22 -j ACCEPT")
    told = [line for line in logs()[since:].splitlines() if "let 443" in line]
    result(suite(got[0]) and other(got[1]) and not good.bad() and len(told) < 2 and len(bad.bad()) == len(bad.asked), "a visitor banned on every port", f"{bad.told()}; another visitor {got} {good.told()}; let go {told}; {logs()[since:]}")


def wrong_filter():
    """A new version after one that was killed, whose filter names the right card and another network."""
    act("""docker rm -f entrance
line=$(docker run --rm --network host --cap-add NET_ADMIN --entrypoint tc """ + ENTRANCE + """ filter show dev lo egress | grep -m 1 'pref 4[0-9]*' )
echo "$line"
docker run --rm --network host --cap-add NET_ADMIN --entrypoint sh """ + ENTRANCE + """ -c 'tc filter show dev lo egress > /tmp/all; pref=$(grep -B3 "c0a84d00/ffffff00" /tmp/all | sed -n "s/.*pref \\([0-9]*\\) .*/\\1/p" | tail -1); echo "was $pref"; tc filter del dev lo egress pref $pref; tc filter add dev lo egress pref $pref protocol ip u32 match mark 0x4151 0xffffffff match ip src 10.99.0.0/24 action mirred ingress redirect dev '$card""")
    entrance_up()
    told = machine("sudo docker exec entrance tc filter show dev lo egress")
    result("c0a84d00/ffffff00" in told and "0a630000" not in told, "a new version writes the networks of its own", told[:1500])
    who("and each name reaches its program")


machine("sudo tee /srv/machine.sh > /dev/null", open(os.path.join(os.path.dirname(__file__), "machine.sh")).read())
print(do(f"docker {docker}"))
do("other-host")
do(f"suite {CADDY}")
time.sleep(3)
for one in (names, unheld, free_port, inside_the_server, odd_visitors, suite_down, new_version, removed, crashes, freezes, busy, container_and_h3, reloads, speed, one_address, own_nft, firewalls, hidden, wiped, own_containers, link_local, vpn, dropped, banned, wrong_filter):
    part(one)
version = machine("docker --version; uname -r; sudo iptables --version", check=False).replace("\n", "; ")
result(None, "versions", version)
visitors.finish(f"Stand-in on {system}, Docker {docker}")
