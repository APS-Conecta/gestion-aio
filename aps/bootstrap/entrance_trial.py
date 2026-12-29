# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The installer's trial of the Entrance, before the suite's downloads (ADR 0010): whether this server can share 443 and 80.
install.sh runs it in the Entrance's own image, from the release's bundle, as AIO runs the Entrance.

The Entrance starts with a stand-in for the suite behind it. Whoever asks for the stand-in's name has to reach it, and
the other program has to answer the same before, meanwhile and after. Who asks is a visitor of the server's own network,
or from beyond it where it has no free address, by an address that nobody has: what they send leaves through `lo`, where
tc turns it back in through the server's network card, so the server's firewall judges it as anybody else's, and the
answer is routed back here. No rule of the firewall is read. On a card that takes nothing back, a VPN's, there is no
such visitor: with nobody on the ports the server itself asks, for the Entrance answers that card's visitors too, and
with another program on them the suite has no way in.

It prints the ports that another program has and ends with 0, or prints why the suite cannot be installed and ends with 1.
Either way nothing of it stays on the server, and `clear` takes away what one that was killed left.
Usage: entrance_trial.py [clear]"""

import contextlib
import functools
import ipaddress
import itertools
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

BUNDLE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BUNDLE / "provisionador"), "/opt/entrance"]
import entrance
import others

NAME = "probando.invalid"  # the stand-in's, as long as the Entrance's own name
HELLO = entrance.HELLO.replace(b"entrance.invalid", NAME.encode())
QUESTION = entrance.QUESTION.replace(b"entrance.invalid", NAME.encode())
SOCKET = Path("/entrance/suite.sock")  # where the Entrance looks for our Caddy
MARK, BACK = 0x4153, 0x4154  # marks: what the visitor sends, and the answers to it
TABLE = "aps_entrance_trial"
PLACE = "40510"  # our filter's on lo, before the Entrance's own
STOPS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)
WAIT = 30  # seconds for the Entrance to have 443 and 80
REACH = 5  # seconds from then on for the visitor to be answered: meanwhile the other program's may be waiting too
RULES = f"""table inet {TABLE} {{
  chain leaving {{
    type filter hook output priority raw; policy accept;
    meta mark {MARK} notrack
  }}
  chain coming {{
    type filter hook prerouting priority raw; policy accept;
    iifname "lo" meta mark {MARK} drop
  }}
  chain answers {{
    type filter hook prerouting priority mangle - 5; policy accept;
    meta mark {MARK} ct mark set {MARK} meta mark set 0
    ct mark {MARK} ct direction reply meta mark set {BACK}
  }}
  chain answers_from_here {{
    type route hook output priority mangle - 5; policy accept;
    ct mark {MARK} ct direction reply meta mark set {BACK}
  }}
}}
"""

NO_KERNEL = (
    "el sistema de este servidor no permite que la suite comparta los puertos 443 y 80"
)
NO_CARD = (
    "otro programa usa el puerto {}, y por la conexión de red de este servidor, como una VPN, la suite no puede "
    "compartirlo"
)
FIREWALL = "el firewall de este servidor descarta las visitas que la puerta de entrada de la suite recibe"
UNREACHED = "la puerta de entrada de la suite no respondió en la prueba"
CHANGED = "durante la prueba, el programa que usa el puerto {} dejó de responder igual que antes"


class Refused(Exception):
    """Why the suite cannot be installed here, for whoever installs it."""


def both(ports):
    return " y el ".join(map(str, sorted(ports)))


def inside_address():
    """The address that the suite's name will have: the default route's source (provisionador/page.py)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("192.0.2.1", 9))  # TEST-NET-1: a route lookup, no packet is sent
        return s.getsockname()[0]


def visitor(address):
    """The network card of that address, and an address that nobody is seen to have and that the Entrance turns back into
    that card: of its network or, where that has none free, of the /24 around it. None when the card takes nobody back."""
    links = entrance.listed("-d", "link")
    routes = entrance.listed("-4", "route", "show", "table", "main")
    ways = entrance.ways(links, {"ip": routes}, entrance.bridges(links))
    here = [
        (link["ifname"], one["local"], one["prefixlen"])
        for link in entrance.listed("-4", "address")
        for one in link.get("addr_info", ())
    ]
    [(card, _, length)] = [one for one in here if one[1] == address]
    network = ipaddress.ip_network(f"{address}/{length}", strict=False)
    # a hosted server's own network may have no other address, or none free: its neighbours are beyond the gateway
    around = ipaddress.ip_network(f"{address}/24", strict=False)
    near = itertools.islice(network.hosts(), 1024) if length <= 30 else ()
    taken = {one for _, one, _ in here} | {route.get("gateway") for route in routes}
    taken |= {one["dst"] for one in entrance.listed("-4", "neigh", "show")}
    # a broadcast's addresses, from which the kernel takes no visitor
    taken |= {str(network.network_address), str(network.broadcast_address)}
    for one in itertools.chain(near, around.hosts()):
        way = next((by for _, there, by in ways if one in there), None)
        if str(one) not in taken and way == card:
            return card, str(one)
    return None


def connect(source, place, timeout):
    """A connection that the visitor of that address opens."""
    s = socket.socket()
    try:
        s.settimeout(timeout)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_MARK, MARK)
        s.setsockopt(socket.SOL_IP, socket.IP_TRANSPARENT, 1)
        s.bind((source, 0))
        s.connect(place)
    except OSError:
        s.close()
        raise
    return s


def bring(card, source):
    """The visitor's way in through that card, and the way back of what they are answered."""
    entrance.ok("tc", "qdisc", "add", "dev", "lo", "clsact")  # it may be there
    turned = (
        f"filter add dev lo egress pref {PLACE} protocol ip u32 match mark {MARK:#x} 0xffffffff "
        f"match ip src {source}/32 action mirred ingress redirect dev {card}\n"
    )
    for command, text in (
        (("nft", "-f", "-"), RULES),
        (("tc", "-batch", "-"), turned),
        (("ip", "rule", "add", "fwmark", str(BACK), "lookup", str(BACK)), None),
        (
            ("ip", "route", "add", "local", "default", "dev", "lo", "table", str(BACK)),
            None,
        ),
    ):
        done = entrance.run(*command, text=text)
        if done.returncode:
            entrance.say(*command, done.stderr.strip())
            raise Refused(NO_KERNEL)


def clear():
    """Nothing of the trial stays in the kernel, nor of its Entrance, which clears itself unless it was killed."""
    entrance.ok("nft", "delete", "table", "inet", TABLE)
    while entrance.ok("ip", "rule", "del", "fwmark", str(BACK), "lookup", str(BACK)):
        pass
    entrance.ok("ip", "route", "flush", "table", str(BACK))
    entrance.unturn([PLACE])
    entrance.clear()
    entrance.clear_firewall(lambda port: True)
    # iptables made these for the Entrance's rule. It refuses to delete one that has a rule or a policy other than accept;
    # `nft delete chain` would take another's rules with it
    entrance.ok("iptables", "-w", "-X", "INPUT")
    entrance.ok("ip6tables", "-w", "-X", "INPUT")


def stand_in(listener):
    """In the suite's place: it answers each connection with the visitor's address, as the Entrance gives it (the PROXY
    protocol, version 2, over IPv4)."""
    while True:
        with contextlib.suppress(OSError), listener.accept()[0] as s:
            s.settimeout(3)
            head = b""
            # what is left unread would end the connection before its answer
            while len(head) < 28 + len(HELLO) and (more := s.recv(4096)):
                head += more
            s.sendall(b"suite " + socket.inet_ntoa(head[16:20]).encode())


def reached(ask, address, source):
    """Whether that visitor reaches the suite by its name on 443, as themselves, and 80 sends them there."""
    try:
        with ask((address, 443), timeout=3) as s:
            s.sendall(HELLO)
            if s.recv(64) != f"suite {source}".encode():
                return False
        with ask((address, 80), timeout=3) as s:
            s.sendall(QUESTION)
            return s.recv(64).startswith(b"HTTP/1.1 301")
    except OSError:
        return False


def dropped(source):
    """Whether the Entrance brought that visitor in and none of its own came past the server's firewalls."""
    brought = entrance.addresses()[4]
    return source in brought and source not in entrance.addresses("came")[4]


def until_reached(running, ask, address, source):
    """Waits until the visitor reaches the suite; Refused says why they do not."""
    deadline, holds = time.monotonic() + WAIT, False
    while not reached(ask, address, source):
        if not holds and entrance.ok("nft", "list", "table", "inet", "aps_entrance"):
            deadline, holds = time.monotonic() + REACH, True
        if running.poll() is not None:
            raise Refused(NO_KERNEL)  # it ends by itself only where the kernel refuses
        if dropped(source):
            raise Refused(FIREWALL)
        if time.monotonic() > deadline:
            # on a busy server others are dropped first, and the Entrance lets go before it brings ours
            brought, arrived = entrance.counted()
            nobody = brought >= entrance.LOST and not arrived
            raise Refused(FIREWALL if nobody else UNREACHED)
        time.sleep(0.3)


@contextlib.contextmanager
def the_entrance():
    running = subprocess.Popen(
        [sys.executable, "-u", entrance.__file__],
        env={**os.environ, "NC_DOMAIN": NAME},
        stdout=sys.stderr,
    )
    try:
        yield running
    finally:
        running.terminate()
        running.wait()


def compare(before, asks, address):
    """Refused when the other program does not answer each of them as before, three times in a row, as one question may
    fail by itself. Whoever got nothing before gets nothing: an empty connection of the Entrance's is not an answer."""
    for _ in range(3):
        changed = set()
        for was, ask in zip(before, asks, strict=True):
            now = others.answers(address, ask)
            for port in (443, 80):
                got = now.get(port)
                if got != was.get(port) and (port in was or any(got or ())):
                    changed.add(port)
        if not changed:
            return
    raise Refused(CHANGED.format(both(changed)))


def trial():
    """The ports that another program has, once the Entrance worked and that program noticed nothing."""
    address = inside_address()
    found = visitor(address)
    asks, source = [socket.create_connection], address
    if found:
        card, source = found
        bring(card, source)
        asks.append(functools.partial(connect, source))
    entrance.say(f"asking {address} as {source}, by {found and card}")
    before = [others.answers(address, ask) for ask in asks]
    held = sorted({port for was in before for port in was})
    entrance.say("another program has", held)
    if held and not found:
        raise Refused(NO_CARD.format(both(held)))
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(str(SOCKET))
        SOCKET.chmod(0o666)  # HAProxy is another user
        listener.listen()
        threading.Thread(target=stand_in, args=(listener,), daemon=True).start()
        with the_entrance() as running:
            until_reached(running, asks[-1], address, source)
            compare(before, asks, address)
    compare(before, asks, address)
    return held


def told_to_stop(*_):
    """Once: what clears the server is not cut by a second one, as `docker stop` after Ctrl-C."""
    for one in STOPS:
        signal.signal(one, signal.SIG_IGN)
    sys.exit(1)


def main():
    if sys.argv[1:] == ["clear"]:
        return clear()
    for one in STOPS:
        signal.signal(one, told_to_stop)
    try:
        with contextlib.redirect_stdout(sys.stderr):  # what the Entrance's code says
            clear()  # what an earlier one left, if it was killed
            held = trial()
        print(*held)
    except Refused as why:
        print(why)
        sys.exit(1)
    finally:
        for one in STOPS:
            signal.signal(one, signal.SIG_IGN)
        clear()


if __name__ == "__main__":
    main()
