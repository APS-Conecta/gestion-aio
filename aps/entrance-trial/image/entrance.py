# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Entrance: runs HAProxy, raises the kernel's rules and holds 443 and 80 only while a real greeting through itself
is answered. A new instance takes over from the one that runs by replacing the rules in one step; the old one sees that
its sets are gone, takes no more visitors and ends when its last connection does."""

import json
import os
import re
import signal
import socket
import ssl
import subprocess
import sys
import time

NAME = os.environ["NC_DOMAIN"]
PERIOD, CHECK, LEASE, FAILS = 0.3, 0.8, 2500, 2  # seconds, seconds, milliseconds, failed checks in a row that close
HEAL = 5  # seconds without a good check after which HAProxy is started anew
DRAIN = int(os.environ.get("DRAIN", "8"))  # seconds the open connections get when the Entrance is told to stop
context = ssl._create_unverified_context()


def say(*words):
    print(time.strftime("%T"), *words, flush=True)


def run(*command, text=None):
    return subprocess.run(command, input=text, capture_output=True, text=True)


def ok(*command, text=None):
    return run(*command, text=text).returncode == 0


def free_ports(count):
    held, port = [], 24430
    while len(held) < count:
        s = socket.socket(socket.AF_INET6)
        try:
            s.bind(("::", port))
            held.append(s)
        except OSError:
            s.close()
        port += 1
    ports = [s.getsockname()[1] for s in held]
    for s in held:
        s.close()
    return ports


ports = dict(zip(("TLS", "WEB", "TLS_INSIDE", "WEB_INSIDE"), free_ports(4)))
TLS = ports["TLS"]


def inside():
    """The bridges that no network card is part of: Docker's and the like. Who calls from them is inside this server."""
    links = json.loads(run("ip", "-j", "-d", "link").stdout or "[]")
    kind = lambda link: link.get("linkinfo", {}).get("info_kind")
    outward = {link.get("master") for link in links if kind(link) not in ("veth", "tun")}
    return sorted(link["ifname"] for link in links if kind(link) == "bridge" and link["ifname"] not in outward)


def filled(path, bridges=()):
    text = open(path, encoding="utf-8").read()
    names = ", ".join(f'"{bridge}"' for bridge in bridges)
    values = {**ports, "NAME": NAME, "LEASE": LEASE, "INSIDE": f"elements = {{ {names} }}" if names else ""}
    return re.sub("@(" + "|".join(values) + ")@", lambda found: str(values[found[1]]), text)


def raise_rules(bridges):
    done = run("nft", "-f", "-", text=filled("/entrance.nft", bridges))
    if done.returncode:
        sys.exit(f"the kernel refused the rules: {done.stderr}")
    routes("add")


def routes(verb):
    for family in ("-4", "-6"):
        if verb == "add":
            if "0x4150" not in run("ip", family, "rule").stdout:
                ok("ip", family, "rule", "add", "fwmark", "0x4150", "lookup", "4150")
            ok("ip", family, "route", "replace", "local", "default", "dev", "lo", "table", "4150")
        else:
            while ok("ip", family, "rule", "del", "fwmark", "0x4150", "lookup", "4150"):
                pass
            ok("ip", family, "route", "flush", "table", "4150")


def ways(bridges):
    """Which network card each visitor's network comes by, the narrowest network first."""
    found = []
    for family, protocol, match in (("-4", "ip", "ip"), ("-6", "ipv6", "ip6")):
        for route in json.loads(run("ip", family, "-j", "route", "show", "table", "main").stdout or "[]"):
            network = {"default": "0.0.0.0/0" if family == "-4" else "::/0"}.get(route["dst"], route["dst"])
            card = route.get("dev") or route.get("nexthops", [{}])[0].get("dev")
            if card and card != "lo" and card not in bridges and not network.startswith("fe80:"):
                found.append((-int(network.partition("/")[2] or 128), protocol, match, network, card))
    return list(dict.fromkeys(sorted(found)))


FIRST = 41510  # the place of the first of our filters on lo


def turned():
    """The network cards of our filters on lo, in their order."""
    told = run("tc", "filter", "show", "dev", "lo", "egress").stdout
    return [card for place, card in re.findall(r"pref (\d+) (?:(?!\bpref\b).)*?to device (\S+?)\)", told, re.S) if FIRST <= int(place) < FIRST + 400]


known = []  # the networks the filters were last written for


def turn(wanted):
    """What is opened in a visitor's name comes back in through that visitor's network card. A packet that finds no filter
    while they change is dropped by the table, and sent again."""
    if turned() == [card for *_, card in wanted] and known in ([], wanted):
        known[:] = wanted  # shortcut: a new version trusts the old one's filters when their cards are right, compare the networks too in #687
        return
    known[:] = wanted
    text = "".join(f"filter add dev lo egress pref {FIRST + n} protocol {protocol} u32 match mark 0x4151 0xffffffff match {match} src {network} "
                   f"action mirred ingress redirect dev {card}\n" for n, (_, protocol, match, network, card) in enumerate(wanted))
    turn_back()
    ok("tc", "qdisc", "add", "dev", "lo", "clsact")
    done = run("tc", "-batch", "-", text=text)
    say(f"visitors come by {[(network, card) for *_, network, card in wanted]} {done.stderr.strip()}")


def turn_back():
    places = re.findall(r"pref (\d+) ", run("tc", "filter", "show", "dev", "lo", "egress").stdout)
    for place in {int(place) for place in places if FIRST <= int(place) < FIRST + 400}:
        ok("tc", "filter", "del", "dev", "lo", "egress", "pref", str(place))
    if not any(run("tc", "filter", "show", "dev", "lo", way).stdout.strip() for way in ("ingress", "egress")):
        ok("tc", "qdisc", "del", "dev", "lo", "clsact")


ACCEPT = ["INPUT", "-p", "tcp", "-m", "multiport", "--dports", ",".join(map(str, ports.values())), "-m", "conntrack",
          "--ctstate", "DNAT", "-m", "comment", "--comment", "aps-entrance", "-j", "ACCEPT"]


def firewall():
    """In memory only: what came in through 443 and 80 may reach the private ports. Put back if a reload dropped it."""
    for tables in ("iptables", "ip6tables"):
        ok(tables, "-w", "-C", *ACCEPT) or ok(tables, "-w", "-I", *ACCEPT)


def clear_firewall(gone):
    """Takes out the accept rules of the instances whose first private port `gone` says is no longer theirs."""
    for tables in ("iptables", "ip6tables"):
        for line in run(tables, "-S", "INPUT").stdout.splitlines():
            first = re.search(r"--dports (\d+)", line)
            if "aps-entrance" in line and first and gone(int(first[1])):
                ok(tables, "-w", "-D", *line.split()[1:])


def listens(port):
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def ask(port, deadline, secure):
    with socket.create_connection(("127.0.0.1", port), max(0.05, deadline - time.monotonic())) as raw:
        with context.wrap_socket(raw, server_hostname="entrance.invalid") if secure else raw as s:
            s.settimeout(max(0.05, deadline - time.monotonic()))
            s.sendall(b"GET / HTTP/1.1\r\nHost: entrance.invalid\r\nConnection: close\r\n\r\n")
            return s.recv(64).startswith(b"HTTP/1.1 200")


def good():
    deadline = time.monotonic() + CHECK
    try:
        return ask(TLS, deadline, True) and ask(ports["WEB"], deadline, False)
    except OSError:
        return False


def start_proxy():
    return subprocess.Popen(["haproxy", "-db", "-f", "/run/haproxy.cfg"])


def renew():
    """443 and 80 for another LEASE; False when this instance's set is gone."""
    text = ""
    for port in (443, 80):
        one = f"element inet aps_entrance alive_{TLS} {{ {port}"
        text += f"add {one} timeout {LEASE}ms }}\ndelete {one} }}\nadd {one} timeout {LEASE}ms }}\n"
    return ok("nft", "-f", "-", text=text)


def counted():
    """How many visitors the rules brought, and how many of them no firewall of the machine dropped."""
    found = json.loads(run("nft", "-j", "list", "counters", "table", "inet", "aps_entrance").stdout or "{}").get("nftables", [])
    packets = {one["counter"]["name"]: one["counter"]["packets"] for one in found if "counter" in one}
    return packets.get("brought", 0), packets.get("arrived", 0)


def let_go():
    ok("nft", "flush", "set", "inet", "aps_entrance", f"alive_{TLS}")


def drain(seconds):
    """No new visitor; the open connections end by themselves, or when the time is over."""
    proxy.send_signal(signal.SIGUSR1)
    try:
        proxy.wait(seconds)
    except subprocess.TimeoutExpired:
        proxy.kill()


stop = []
signal.signal(signal.SIGTERM, lambda *_: stop.append(True))
run("openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-days", "3650",
    "-subj", "/CN=entrance.invalid", "-keyout", "/run/self.key", "-out", "/run/self.crt")
with open("/run/self.pem", "w", encoding="utf-8") as pem:
    pem.write(open("/run/self.crt").read() + open("/run/self.key").read())
with open("/run/haproxy.cfg", "w", encoding="utf-8") as config:
    config.write(filled("/haproxy.cfg"))
proxy = start_proxy()
while not good():
    if stop or proxy.poll() is not None:
        sys.exit("HAProxy did not start")
    time.sleep(0.1)
bridges = inside()
firewall()
turn(ways(bridges))
if not turned():
    sys.exit("the kernel does not turn packets back in through a network card")
raise_rules(bridges)
clear_firewall(lambda port: not listens(port))
say(f"holding 443 and 80 on {ports}; inside: {bridges}")
held, failed, last_good, looked = True, 0, time.monotonic(), time.monotonic()
seen, blocked_until = counted(), 0
while not stop:
    if held:
        now = counted()
        if now[0] - seen[0] >= 2 and now[1] == seen[1]:
            let_go()
            held, blocked_until = False, time.monotonic() + 60
            say("a firewall of this machine drops the visitors brought here: let 443 and 80 go, for a minute")
        if now[1] != seen[1] or now[0] < seen[0]:
            seen = now
    if time.monotonic() < blocked_until:
        firewall()
        time.sleep(PERIOD)
        continue
    if good():
        failed, last_good = 0, time.monotonic()
        if not renew():
            if ok("nft", "list", "table", "inet", "aps_entrance"):
                say("another instance took over: ending with the last open connection")
                drain(None)
                clear_firewall(lambda port: port == TLS)
                say("ended")
                sys.exit(0)
            raise_rules(bridges)
            seen = counted()
            say("the rules were gone: put back")
        if not held:
            seen = counted()
            say("holding 443 and 80")
        held = True
    else:
        failed += 1
        say(f"failed check {failed}")
        if failed >= FAILS and held:
            let_go()
            held = False
            say("let 443 and 80 go")
        if proxy.poll() is not None or time.monotonic() - last_good > HEAL:
            proxy.kill()
            proxy.wait()
            proxy = start_proxy()
            last_good = time.monotonic()
            say("HAProxy started anew")
    firewall()
    if time.monotonic() - looked > 1:
        looked = time.monotonic()
        routes("add")
        if (now := inside()) != bridges:
            bridges = now
            names = ", ".join(f'"{bridge}"' for bridge in bridges)
            ok("nft", "-f", "-", text=f"flush set inet aps_entrance inside_{TLS}\n"
               + (f"add element inet aps_entrance inside_{TLS} {{ {names} }}\n" if names else ""))
            say(f"inside: {bridges}")
        turn(ways(bridges))
    time.sleep(PERIOD)
let_go()
say("told to stop: let 443 and 80 go")
drain(DRAIN)
ok("nft", "delete", "table", "inet", "aps_entrance")
routes("remove")
turn_back()
clear_firewall(lambda port: port == TLS)
say("closed, nothing left")
