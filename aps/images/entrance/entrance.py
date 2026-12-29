# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Entrance («Puerta de entrada», docs/adr/0010-*): it shares 443 and 80 of this server by the name asked for. It runs
HAProxy, writes the kernel's rules that bring visitors to it, and holds 443 and 80 only while a real greeting through
itself is answered. The other program's visitors come back in through their own network card, where the server's firewall
judges them, so only visitors of a card it can turn them back into are brought at all. Anyone else finds the suite, and
nothing but it, on a port that nobody holds.

A new instance takes over from the one that runs by replacing the rules in one step. The old one finds its set gone, takes
no more visitors and ends with its last open connection. The rules it writes in the server's kernel live in memory, are
put back when something drops them, and go when the Entrance is told to stop. Two notes stay in its volume: `held`, which
a stop that was asked for takes away, and `state.json`, which the administrators hear of."""

import contextlib
import ipaddress
import json
import math
import os
import re
import resource
import signal
import socket
import ssl
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).parent
RUN = Path("/run")
BEAT = RUN / "entrance.beat"  # touched by the loop; the image's health check reads it
# how many seconds a stop waits for the other program's open connections: the uninstall writes it (aps/uninstall/machine.py)
WAIT = RUN / "entrance.wait"
KEPT = Path("/entrance")  # the volume, which outlives this container
# touched while the ports are held: which start of the server it is, and the first private port of whoever holds them
HELD = KEPT / "held"
# what the administrators hear of the Entrance, read by the mastercontainer (php/src/Controller/ApsSuiteController.php)
STATE = KEPT / "state.json"
BOOT = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="utf-8").strip()
UNHEARD = 5  # seconds without the ports that a failed greeting or a busy server may cost, and nobody hears of
SUITE = "aps-suite"  # the bridge of Docker's network nextcloud-aio (DockerActionManager.php)
PERIOD, CHECK, LEASE = 0.3, 0.8, 2500  # seconds, seconds, milliseconds
FAILS = 2  # failed greetings in a row that let the ports go
HEAL = 5  # seconds without a good greeting after which HAProxy starts anew
DRAIN = 8  # seconds the open connections get when the Entrance is told to stop: Docker gives it 10
# and once a new version took over: an open page keeps its connection for days, and connects again by itself
LAST = 12 * 3600
LOST = 2  # visitors brought and none arrived: a firewall of the server drops them
TRIES = (
    60,
    600,
    3600,
)  # seconds until the next try then, for each one makes the first visitors wait
OURS, INSIDE, REPLY = (
    "0x4151",
    "0x4152",
    "0x4150",
)  # marks: opened in a visitor's name, for a caller inside this server, and the answers to both
TABLE = str(int(REPLY, 16))  # the routing table that keeps those answers here
PLACES = (
    41510,
    42510,
)  # where our filters on lo begin: a new list takes the one not in use
ROOM = 1000  # filters each has room for
# HAProxy's private ports. UNHELD: for whoever cannot be handed back, on a port that nobody holds
PORTS = ("TLS", "WEB", "TLS_INSIDE", "WEB_INSIDE", "TLS_UNHELD", "WEB_UNHELD")
FAMILIES = {"ip": ("ip", "ipv4", "0.0.0.0/0"), "ipv6": ("ip6", "ipv6", "::/0")}


def say(*words):
    print(time.strftime("%T"), *words, flush=True)


def run(*command, text=None):
    return subprocess.run(
        command, input=text, capture_output=True, text=True, check=False
    )


def ok(*command, text=None):
    return run(*command, text=text).returncode == 0


def listed(*command):
    return json.loads(run("ip", "-j", *command).stdout or "[]")


def bridges(links):
    """The bridges that no network card is part of, Docker's and the like: who calls from them is inside this server."""

    def kind(link):
        return link.get("linkinfo", {}).get("info_kind")

    outward = {
        link.get("master") for link in links if kind(link) not in ("veth", "tun")
    }
    return sorted(
        link["ifname"]
        for link in links
        if kind(link) == "bridge" and link["ifname"] not in {SUITE, *outward}
    )


def ways(links, routes, inside):
    """Through which network card the visitors of each network come, as (protocol, network, card), the narrowest network
    first. No card where a visitor cannot be handed back: only one that carries Ethernet frames takes them, not a VPN's."""
    cards = {link["ifname"] for link in links if link.get("link_type") == "ether"}
    cards.discard(SUITE)
    found = {}
    for protocol, told in routes.items():
        for route in told:
            anyone = FAMILIES[protocol][2]
            network = ipaddress.ip_network(route["dst"].replace("default", anyone))
            card = route.get("dev") or route.get("nexthops", [{}])[0].get("dev")
            if card and card not in inside and not network.is_link_local:
                # of two routes to one network the server uses the first; a visitor by the other card is left alone
                found.setdefault((protocol, network), card if card in cards else None)
    return sorted(
        ((*where, card) for where, card in found.items()),
        key=lambda way: (way[0], -way[1].prefixlen, way[1]),
    )[:ROOM]


def apart(links, found):
    """Whether there is a card that hands no visitor back, a VPN's or a direct PPP line, whose visitors find another
    program that has the ports: `some` when others can be brought, `all` when nobody can."""
    if not any(
        link.get("link_type") not in ("ether", "loopback") and "UP" in link["flags"]
        for link in links
    ):
        return ""
    return "some" if any(card for *_, card in found) else "all"


def visitors(found):
    """What the table's chain of that name says, in the filters' order: a visitor who comes by the card that their
    network's filter gives is brought, and nobody else."""
    rules = [
        "ip6 saddr fe80::/10 return",  # that address does not say which network
        "ip saddr @stopped4 return",
        "ip6 saddr @stopped6 return",
    ]
    for protocol, network, card in found:
        word, name, _ = FAMILIES[protocol]
        whose = (
            f"{word} saddr {network}" if network.prefixlen else f"meta nfproto {name}"
        )
        if card:
            rules.append(f'{whose} iifname "{card}" goto bring')
        rules.append(f"{whose} return")
    return rules


def filters(found, place):
    """tc's lines for the same list: what is opened in a visitor's name comes back in through that visitor's card."""
    return "".join(
        f"filter add dev lo egress pref {place + n} protocol {protocol} u32 match mark {OURS} 0xffffffff "
        f"match {FAMILIES[protocol][0]} src {network} action mirred ingress redirect dev {card}\n"
        for n, (protocol, network, card) in enumerate(found)
        if card
    )


def free_ports(count):
    """Ports that nobody on this server holds, on any address."""
    family, everywhere = (
        (socket.AF_INET6, "::") if IPV6 else (socket.AF_INET, "0.0.0.0")
    )
    held, port = [], 24430
    while len(held) < count:
        s = socket.socket(family)
        try:
            s.bind((everywhere, port))
            held.append(s)
        except OSError:
            s.close()
        port += 1
    ports = [s.getsockname()[1] for s in held]
    for s in held:
        s.close()
    return ports


def hello():
    """The first message of an encrypted connection to the Entrance's own name."""
    sent = ssl.MemoryBIO()
    context = ssl.create_default_context()
    try:
        context.wrap_bio(
            ssl.MemoryBIO(), sent, server_hostname="entrance.invalid"
        ).do_handshake()
    except ssl.SSLWantReadError:
        return sent.read()


IPV6 = Path("/proc/net/if_inet6").exists()
HELLO = hello()
QUESTION = b"GET / HTTP/1.1\r\nHost: entrance.invalid\r\n\r\n"


class Entrance:
    def __init__(self, name):
        self.ports = dict(zip(PORTS, free_ports(len(PORTS)), strict=True))
        # an idle connection takes about 34 kB of HAProxy: at most a twentieth of the server's memory
        memory = int(Path("/proc/meminfo").read_text().split()[1])  # kB
        most = max(10_000, memory // 20 // 34)
        files = resource.getrlimit(resource.RLIMIT_NOFILE)[1]  # one takes up to three
        self.values = {
            **self.ports,
            "NAME": name,
            "SUITE": SUITE,
            "LEASE": LEASE,
            "MAXCONN": min(most, 100_000, files // 3),
        }
        self.accept = (
            *("INPUT", "-p", "tcp", "-m", "multiport"),
            *("--dports", ",".join(map(str, self.ports.values()))),
            *("-m", "conntrack", "--ctstate", "DNAT"),
            *("-m", "comment", "--comment", "aps-entrance", "-j", "ACCEPT"),
        )
        self.stop, self.end, self.last = False, math.inf, 0
        self.inside, self.wanted, self.ways, self.turned = [], None, [], None
        self.apart = None
        signal.signal(signal.SIGTERM, self.told)

    def told(self, *_):
        now = time.monotonic()
        self.stop, self.end = True, now + DRAIN
        with contextlib.suppress(OSError, ValueError):
            self.last = self.last or now + int(WAIT.read_text(encoding="utf-8"))

    def filled(self, name, **more):
        values = self.values | more
        return re.sub(
            "@(" + "|".join(values) + ")@",
            lambda found: str(values[found[1]]),
            (HERE / name).read_text(encoding="utf-8"),
        )

    # HAProxy

    def start_proxy(self):
        self.proxy = subprocess.Popen(
            ["haproxy", "-db", "-f", str(RUN / "haproxy.cfg")]
        )

    def ask(self, port, question, deadline):
        left = max(0.05, deadline - time.monotonic())
        with socket.create_connection(("127.0.0.1", port), left) as s:
            s.sendall(question)
            s.settimeout(max(0.05, deadline - time.monotonic()))
            return s.recv(64).startswith(b"HTTP/1.")

    def good(self):
        """Whether both of HAProxy's ways for visitors take a greeting to the Entrance's own answer in time."""
        deadline = time.monotonic() + CHECK
        try:
            return self.ask(self.ports["TLS"], HELLO, deadline) and self.ask(
                self.ports["WEB"], QUESTION, deadline
            )
        except OSError:
            return False

    def drain(self, seconds):
        """No new visitor; the open connections end by themselves, or when the time is over, which a stop makes shorter. The
        uninstall's stop counts it from the other program's last connection, a version before this one's too: they need the
        rules."""
        self.proxy.send_signal(signal.SIGUSR1)
        over = time.monotonic() + seconds
        while (waits := time.monotonic() < self.last and others()) or (
            self.proxy.poll() is None
        ):
            if waits:
                BEAT.touch()  # it does not stand still
                over = self.end = time.monotonic() + DRAIN
            if time.monotonic() >= min(over, self.end):
                self.proxy.kill()
                self.proxy.wait()
                break
            time.sleep(PERIOD)

    # The kernel

    def look(self):
        """The networks and cards of this server as they are, and what is ours put back where something dropped it. True
        when the table has to be told."""
        before = self.inside, self.ways
        links = listed("-d", "link")
        self.inside = bridges(links)
        routes = {
            "ip": listed("-4", "route", "show", "table", "main"),
            "ipv6": listed("-6", "route", "show", "table", "main"),
        }
        found = ways(links, routes, self.inside)
        for family in ("-4", "-6"):
            if f"fwmark {REPLY}" not in run("ip", family, "rule").stdout:
                ok("ip", family, "rule", "add", "fwmark", REPLY, "lookup", TABLE)
            local = ("local", "default", "dev", "lo", "table", TABLE)
            ok("ip", family, "route", "replace", *local)
        if found != self.wanted or self.turned != shown():
            self.turn(found)
        if self.apart != (now := apart(links, self.ways)):
            self.apart = now
            keep(apart=now)
        return before != (self.inside, self.ways)

    def turn(self, found):
        """The filters for the list `found`. They are written beside the old ones, before or after them all, and the old ones
        go widest network first, so that meanwhile each visitor's network has a filter that is right."""
        old = sorted(places(shown()))
        low, high = PLACES
        place = high if old and old[0] < high else low
        ours = range(place, place + ROOM)
        unturn(one for one in old if one in ours)  # one that was killed half way
        ok("tc", "qdisc", "add", "dev", "lo", "clsact")
        done = run("tc", "-force", "-batch", "-", text=filters(found, place))
        there = places(shown())
        unturn(one for one in reversed(old) if one not in ours)
        self.wanted, self.turned = found, shown()
        self.ways = [
            (protocol, network, card if place + n in there else None)
            for n, (protocol, network, card) in enumerate(found)
        ]
        by = [f"{network} by {card}" for _, network, card in self.ways if card]
        say("visitors come from", ", ".join(by) or "nowhere", done.stderr.strip())

    def raise_rules(self):
        names = ", ".join(f'"{bridge}"' for bridge in self.inside)
        text = self.filled(
            "entrance.nft",
            INSIDE=f"elements = {{ {names} }}" if names else "",
            VISITORS="\n".join(f"    {rule}" for rule in visitors(self.ways)),
        )
        done = run("nft", "-f", "-", text=text)
        if done.returncode:
            clear_firewall(lambda port: port == self.ports["TLS"])
            sys.exit(f"the kernel refused the rules: {done.stderr}")

    def tell_rules(self):
        """The table's own list of bridges and visitors, as `look` found them."""
        table, inside = "inet aps_entrance", f"inside_{self.ports['TLS']}"
        names = ", ".join(f'"{bridge}"' for bridge in self.inside)
        text = f"flush set {table} {inside}\nflush chain {table} visitors\n"
        if names:
            text += f"add element {table} {inside} {{ {names} }}\n"
        for rule in visitors(self.ways):
            text += f"add rule {table} visitors {rule}\n"
        ok("nft", "-f", "-", text=text)

    def renew(self):
        """443 and 80 for another LEASE; False when this instance's set is gone."""
        text = ""
        for port in (443, 80):
            one = f"element inet aps_entrance alive_{self.ports['TLS']} {{ {port}"
            text += f"add {one} timeout {LEASE}ms }}\ndelete {one} }}\nadd {one} timeout {LEASE}ms }}\n"
        return ok("nft", "-f", "-", text=text)

    def taken_over(self):
        """Whether the rules are another instance's; False when nobody's are there."""
        alive = f"alive_{self.ports['TLS']}"
        table = ("table", "inet", "aps_entrance")
        return ok("nft", "list", *table) and not ok(
            "nft", "list", "set", *table[1:], alive
        )

    def let_go(self):
        alive = f"alive_{self.ports['TLS']}"
        ok("nft", "flush", "set", "inet", "aps_entrance", alive)

    def firewall(self):
        """In memory only: what came in through 443 and 80 may reach the private ports. True when a rule was missing."""
        missing = False
        for tables in ("iptables", "ip6tables"):
            if not ok(tables, "-w", "-C", *self.accept):
                missing = ok(tables, "-w", "-I", *self.accept) or missing
        return missing


def shown():
    """The filters on lo as tc tells them, without its counts."""
    told = run("tc", "filter", "show", "dev", "lo", "egress").stdout
    return re.sub(r"\((rule hit|success)[^)]*\)", "", told)


def places(told):
    found = {int(place) for place in re.findall(r"\bpref (\d+) ", told)}
    return {place for place in found if PLACES[0] <= place < PLACES[1] + ROOM}


def unturn(which):
    for place in which:
        ok("tc", "filter", "del", "dev", "lo", "egress", "pref", str(place))


def counted(first="brought", then="arrived"):
    """How many visitors the rules brought, and how many of them no firewall of the server dropped; with `tried` and
    `through`, the same of those who came to the ports themselves while they were let go."""
    told = run("nft", "list", "counters", "table", "inet", "aps_entrance").stdout
    found = dict(re.findall(r"counter (\w+) {\s*packets (\d+)", told))
    return int(found.get(first, 0)), int(found.get(then, 0))


def clear_firewall(gone):
    """Takes out the accept rules of the instances whose first private port `gone` says is no longer theirs."""
    for tables in ("iptables", "ip6tables"):
        for line in run(tables, "-S", "INPUT").stdout.splitlines():
            first = re.search(r"--dports (\d+)", line)
            if "aps-entrance" in line and first and gone(int(first[1])):
                ok(tables, "-w", "-D", *line.split()[1:])


def others():
    """Whether an Entrance of this server has a connection open to the other program."""
    told = ("state", "connected", "exclude", "time-wait")
    ours = f"fwmark = {OURS} or fwmark = {INSIDE}"
    return bool(run("ss", "-Htn", *told, ours).stdout)


def listens(port):
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def clear():
    """Nothing of ours stays on the server."""
    ok("nft", "delete", "table", "inet", "aps_entrance")
    for family in ("-4", "-6"):
        while ok("ip", family, "rule", "del", "fwmark", REPLY, "lookup", TABLE):
            pass
        ok("ip", family, "route", "flush", "table", TABLE)
    unturn(places(shown()))
    sides = ("ingress", "egress")
    if not any(run("tc", "filter", "show", "dev", "lo", s).stdout for s in sides):
        ok("tc", "qdisc", "del", "dev", "lo", "clsact")


def addresses(which="from"):
    """Where the visitors who were brought in the last seconds came from, by the number of their protocol; with `came`,
    those who arrived."""
    sets = ("list", "set", "inet", "aps_entrance")
    return {
        number: re.findall(
            r"([\da-f.:]+) (?:timeout \S+ )?expires",
            run("nft", *sets, f"{which}{number}").stdout,
        )
        for number in (4, 6)
    }


def stop_bringing(which):
    """The firewall stops these visitors at the ports themselves too: for a while they are not brought."""
    for number, those in which.items():
        if those:
            one = f"inet aps_entrance stopped{number} {{ {', '.join(those)} }}"
            ok("nft", "-f", "-", text=f"add element {one}")


def dropped(seen, now):
    """Whether a firewall of this server seems to drop all that is brought: visitors were brought since `seen` and none
    arrived, from two addresses, or from one when nobody has arrived yet. They may be ones that it bans: how they fare at
    the ports themselves tells."""
    if now[1] != seen[1] or now[0] - seen[0] < LOST:
        return False
    time.sleep(0.05)  # one that was just brought arrives in this time
    return counted()[1] == now[1] and (
        now[1] == 0 or sum(map(len, addresses().values())) > 1
    )


def keep(**told):
    """Adds that to what the administrators hear. A disk that takes no note does not stop the Entrance."""
    try:
        state = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    with contextlib.suppress(OSError):
        new = STATE.with_suffix(".new")
        new.write_text(json.dumps(state | told), encoding="utf-8")
        new.replace(STATE)


def back(since):
    """The ports are held again, which an instance last had at that time, in seconds since 1970."""
    keep(stopped=[int(since), max(1, round(time.time() - since))])


def crashed():
    """When an instance that ended without being told to last had the ports, in seconds since 1970. None when there is
    none: one that is told to stop takes its note away, a restart of the server ends them all, and one that still runs
    hands the ports to this one."""
    try:
        boot, port = HELD.read_text(encoding="utf-8").split()
        gone = boot == BOOT and not listens(int(port))
        return HELD.stat().st_mtime if gone else None
    except (OSError, ValueError):
        return None


def main():
    since = crashed()  # before this instance has the same private ports
    entrance = Entrance(os.environ["NC_DOMAIN"])
    config = entrance.filled("haproxy.cfg")
    if not IPV6:
        config = re.sub(r"(?m)^  bind \[::\].*\n", "", config)
    (RUN / "haproxy.cfg").write_text(config, encoding="utf-8")
    entrance.start_proxy()
    while not entrance.good():
        if entrance.stop or entrance.proxy.poll() is not None:
            sys.exit("HAProxy did not start")
        time.sleep(0.1)
    entrance.look()
    if any(card for *_, card in entrance.wanted) and not any(
        card for *_, card in entrance.ways
    ):
        sys.exit("the kernel does not turn packets back in through a network card")
    entrance.firewall()
    entrance.raise_rules()
    clear_firewall(lambda port: not listens(port))
    say(f"holding 443 and 80 on {entrance.ports}; inside: {entrance.inside}")
    with contextlib.suppress(OSError):
        HELD.write_text(f"{BOOT} {entrance.ports['TLS']}", encoding="utf-8")
    if since:
        back(since)
    held, failed, tries, blocked_until, seen = True, 0, 0, 0, (0, 0)
    asked, whose = (0, 0), {}
    last_good = looked = had = time.monotonic()
    while not entrance.stop:
        BEAT.touch()
        now = time.monotonic()
        if now - looked > 1:
            looked = now
            entrance.firewall()
            if entrance.look():
                entrance.tell_rules()
        if now < blocked_until:
            if entrance.taken_over():
                break
            if ok("nft", "list", "table", "inet", "aps_entrance"):
                came = counted("tried", "through")
                if came[1] != asked[1] or came[0] - asked[0] < LOST:
                    time.sleep(PERIOD)
                    continue
                stop_bringing(whose)
                say("it stops those visitors at 443 and 80 too: not for us")
            # the firewall was written anew, and may let the visitors through
            blocked_until, tries = 0, 0
        if entrance.good():
            failed, last_good = 0, now
            if not entrance.renew():
                if entrance.taken_over():
                    break
                entrance.raise_rules()
                seen = (0, 0)
                say("the rules were gone: put back")
            if now - had > UNHEARD:
                back(time.time() - (now - had))
            had = now
            with contextlib.suppress(OSError):
                HELD.touch()
            if not held:
                held, seen = True, counted()
                say("holding 443 and 80")
        else:
            failed += 1
            say(f"failed greeting {failed}")
            if failed >= FAILS and held:
                entrance.let_go()
                held = False
                say("let 443 and 80 go")
            if entrance.proxy.poll() is not None or now - last_good > HEAL:
                entrance.proxy.kill()
                entrance.proxy.wait()
                entrance.start_proxy()
                last_good = time.monotonic()
                say("HAProxy started anew")
        if held:
            count = counted()
            if count[1] != seen[1]:
                seen, tries = count, 0
            elif dropped(seen, count):
                if entrance.firewall():  # a reload took our rule
                    seen = count
                else:
                    came = addresses("came")
                    whose = {
                        number: [one for one in those if one not in came[number]]
                        for number, those in addresses().items()
                    }
                    asked = counted("tried", "through")
                    entrance.let_go()
                    wait = TRIES[min(tries, len(TRIES) - 1)]
                    held, blocked_until, tries = False, now + wait, tries + 1
                    say(
                        "a firewall of this server drops the visitors brought here: "
                        f"let 443 and 80 go, for {wait // 60} min"
                    )
        time.sleep(PERIOD)
    if entrance.stop:
        if time.monotonic() - had <= UNHEARD and not entrance.taken_over():
            with contextlib.suppress(OSError):
                HELD.unlink()
        entrance.let_go()
        say("told to stop: let 443 and 80 go")
        entrance.drain(DRAIN)
        if not entrance.taken_over():
            clear()
    else:
        say("another instance took over: ending with the last open connection")
        entrance.drain(LAST)
    # its own rule, and that of a version that ended before it had the ports
    clear_firewall(lambda port: not listens(port))
    say("ended")


if __name__ == "__main__":
    main()
