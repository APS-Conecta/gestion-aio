#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the Entrance does behind firewalls, beside a WireGuard card and under load (docs/adr/0010-*), on the machine that
run.sh made. Each point asks as a visitor, of the machine's Nginx (neighbour.py) without the Entrance and then with it,
and starts from the same machine: the Entrance up, Nginx on 443 and 80, no firewall and no WireGuard card. A point that
fails is named, with what the kernel and the Entrance say at that moment, and the next one goes on."""

import collections
import concurrent.futures
import contextlib
import ipaddress
import itertools
import json
import os
import re
import resource
import subprocess
import sys
import time
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]  # run.sh starts it with -I
from neighbour import ADDRESS, NAME, Download, Unpaused, answer, asked, connected

import command

ENTRANCE, NGINX = os.environ["ENTRANCE"], os.environ["NGINX"]
RUNS, BEFORE = "nextcloud-aio-entrance", "aps-conecta-entrance-before"  # as the suite's
APS = Path(__file__).resolve().parents[2]
MASTERCONTAINER = APS.parent / "Containers/mastercontainer"
SUITE = "suite.test"
FIRST, SECOND = "192.168.77.1", "192.168.77.2"  # two visitors by the network
MACHINE6, FIRST6 = "fd77::10", "fd77::1"
VPN, BY_VPN = "10.77.0.1", "10.77.0.2"  # the machine and a visitor, by WireGuard
KEYS = Path.home() / "wireguard"
MOST = 3  # seconds that the Entrance may add to the other program's longest silence
PAUSE = 1  # seconds without an answer on a port the Entrance never has: the machine's
MANY = 2000
IN_IMAGE = "docker run --rm -i --network host --cap-add NET_ADMIN --entrypoint sh"
CARD = "card=$(ip -4 route show default | sed -n '1s/.* dev \\([^ ]*\\).*/\\1/p')\n"
DOCKERS = (
    "iptables {} DOCKER-USER -i wg0 -j DROP"  # ufw does not judge what Docker publishes
)
WEB = "docker rm -f otro 2> /dev/null || true"
CONTAINER = (
    "docker run -d --name otro -p 80:80 -p 443:443 -v /srv:/srv:ro "
    f"-v /etc/nginx/conf.d/otro.conf:/etc/nginx/conf.d/default.conf:ro {NGINX}"
)
PROGRAMS = {  # who takes 443 and 80: how it comes, and how it goes
    "Nginx": ("systemctl start nginx", "systemctl stop nginx"),
    "Nginx published by Docker without userland-proxy": (CONTAINER, WEB),
}


ASKING = []


class Failed(Exception):
    pass


def state():
    """What the kernel and the Entrance say, for whoever reads the failure."""
    print(
        command.run(
            "sudo bash -s",
            f"""echo "The machine's rules, filters, routes and ports:"
{IN_IMAGE} {ENTRANCE} <<'ASKED'
nft list ruleset; tc -s filter show dev lo egress; ip rule; ip -6 rule; ip route show table all; ip -6 route show table all
ASKED
ss -Hltnp; docker ps --all; echo "The Entrance said:"; docker logs --tail 80 {RUNS} 2>&1""",
        )[1]
    )


def fail(what, *told):
    """Ends the point, with the state of the machine as the failure left it."""
    print(f"{what}: {' '.join(map(str, told))}")
    state()
    raise Failed(what)


def root(script):
    """What the machine prints for those lines, run by root."""
    code, out = command.run("sudo bash -s", f"set -e\n{CARD}{script}")
    if code:
        fail(f"the machine ended with {code} for", script, out)
    return out.strip()


def until(true, what, seconds=30):
    began = time.monotonic()
    while not true():
        if time.monotonic() - began > seconds:
            fail(f"after {seconds} s, not yet", what)
        time.sleep(0.2)
    print(f"{what}, after {time.monotonic() - began:.1f} s")


def unpaused(ask, right, every=0.1):
    """A visitor who asks until the point ends, or until it is told to stop."""
    ASKING.append(Unpaused(ask, right, every))
    return ASKING[-1]


def answered(count, *visitors):
    what = f"each visitor has {count} answers"
    until(lambda: all(len(v.answers) >= count for v in visitors), what)


def is_suite(answer):
    return answer.startswith("suite ")


def is_other(answer):
    return answer.startswith("otro ")


def got(names, timeout=8, **by):
    """What a visitor gets for each name on each port, asked at once. Who gets no answer waits as long as each firewall
    takes, so all that is told of them is that they got none."""
    each = list(itertools.product(names, (443, 80)))
    with concurrent.futures.ThreadPoolExecutor(len(each)) as pool:
        answers = pool.map(lambda one: asked(*one, timeout=timeout, **by), each)
    return {
        one: "nothing" if answer.startswith("nothing") else answer
        for one, answer in zip(each, answers)
    }


def by_network():
    """What visitors by the network get, over IPv4 and IPv6."""
    ways = ((ADDRESS, FIRST), (MACHINE6, FIRST6))
    return [got([NAME], server=server, source=source) for server, source in ways]


def logs():
    return root(f"docker logs {RUNS} 2>&1")


def run(image):
    """The Entrance of that image, as AIO makes it."""
    return (
        f"docker run -d --name {RUNS} --restart unless-stopped --network host --cap-add NET_ADMIN --cap-add NET_RAW "
        f"-e NC_DOMAIN={SUITE} -v entrance:/entrance {image}"
    )


def entrance_up():
    root(f"""[ "$(docker ps --quiet --filter name='^{RUNS}$')" ] || docker start {RUNS} 2> /dev/null \
  || {run(ENTRANCE)}""")
    until(lambda: is_suite(asked(SUITE, timeout=2)), "the suite answers")


@contextlib.contextmanager
def without_the_entrance():
    root(f"docker stop -t 30 {RUNS}")
    yield
    entrance_up()


def ufw(*rules):
    """ufw anew, with SSH, WireGuard's own port and those rules open."""
    opened = ("allow 22/tcp", "allow 51820/udp", *rules)
    lines = "\n".join(f"ufw {rule}" for rule in opened)
    root(f"{{ ufw --force reset\n{lines}\nufw --force enable\n}} > /dev/null")


def open_to(card):
    return [f"allow in on {card} to any port {port} proto tcp" for port in (443, 80)]


def tunnel():
    """Both ends' keys, and the visitor's end of WireGuard, which waits for the machine's."""
    make = "umask 077; mkdir -p {0}; wg genkey > {0}/key; wg pubkey < {0}/key"
    theirs = root(make.format("/etc/wireguard"))
    ours = subprocess.check_output(["bash", "-c", make.format(KEYS)], text=True).strip()
    here = (
        f"ip link add wg0 type wireguard; wg set wg0 listen-port 51820 private-key {KEYS}/key peer {theirs} "
        f"allowed-ips 10.77.0.0/24 endpoint {ADDRESS}:51820; "
        f"ip address add {BY_VPN}/24 dev wg0; ip link set wg0 up"
    )
    subprocess.run(["sudo", "bash", "-ec", here], check=True)
    root(f"echo {ours} > /etc/wireguard/visitor")


MAIN = f"ip address add {VPN}/24 dev wg0"
OWN_TABLE = f"""ip address add {VPN}/32 dev wg0
ip route add 10.77.0.0/24 dev wg0 table 123
ip rule add to 10.77.0.0/24 lookup 123"""


def card_up(routes=MAIN):
    root(f"""ip link add wg0 type wireguard
wg set wg0 listen-port 51820 private-key /etc/wireguard/key peer "$(cat /etc/wireguard/visitor)" allowed-ips 0.0.0.0/0 \
  endpoint {FIRST}:51820 persistent-keepalive 1
ip link set wg0 up
{routes}""")


CARD_DOWN = "{ ip link del wg0; ip rule del lookup 123; } 2> /dev/null || true"


def fresh():
    """The machine as each point finds it."""
    root(f"""{{ ufw --force disable; nft delete table inet machine; {WEB}; {CARD_DOWN}
{DOCKERS.format("-D")}
if [ -e /etc/docker/daemon.json ]; then rm /etc/docker/daemon.json; systemctl restart docker; fi
systemctl stop entrance-watch; systemctl start nginx; }} > /dev/null 2>&1 || true""")
    entrance_up()
    until(lambda: is_other(asked(NAME, timeout=2)), "Nginx answers")


def many():
    """How many of MANY open connections of one address, and of MANY questions beside them, fail."""

    def opened(_):
        try:
            return connected(NAME, timeout=30)
        except OSError as error:
            return error

    began = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(60) as pool:
        held = list(pool.map(opened, range(MANY)))
        answers = list(pool.map(lambda _: asked(NAME, timeout=30), range(MANY)))
    errors = [one for one in held if isinstance(one, OSError)]
    for one in held:
        if not isinstance(one, OSError):
            one.close()
    wrong = [answer for answer in answers if answer != f"otro {FIRST}"]
    print(
        f"{MANY} open connections and {MANY} questions of one address in {time.monotonic() - began:.0f} s: "
        f"{len(errors)} not opened, {len(wrong)} without the right answer"
    )
    return collections.Counter([*map(repr, errors), *wrong])


def many_at_once():
    """2000 open connections and 2000 questions of one address: none fails. Nginx alone is asked before the Entrance ever
    ran: for a minute after it takes or leaves the ports the kernel holds that address's own (ADR 0010)."""
    if failed := many():
        fail("of one address's connections and questions some failed", failed)


def by_the_vpn_alone():
    """A web server that ufw opens on a WireGuard card alone answers there and nowhere else, with the card's routes in
    `main` or in a table of their own, when the card appears while the Entrance runs."""
    ufw(*open_to("wg0"))
    names = (NAME, None)
    for what, routes in (("in main", MAIN), ("in a table of their own", OWN_TABLE)):

        def answers():
            return got(names, server=VPN), by_network()

        def appears():
            return is_other(asked(NAME, server=VPN, timeout=2))

        with without_the_entrance():
            card_up(routes)
            until(appears, f"Nginx alone answers by WireGuard, its routes {what}")
            before = answers()
            root(CARD_DOWN)
        if set(before[0].values()) != {f"otro {BY_VPN}"} or any(
            map(is_other, (a for way in before[1] for a in way.values()))
        ):
            fail("without the Entrance ufw does not open the VPN alone", before)
        card_up(routes)
        until(appears, "the card appeared while the Entrance runs: Nginx answers")
        visitor = unpaused(lambda: asked(NAME, server=VPN), f"otro {BY_VPN}".__eq__)
        answered(80, visitor)
        if wrong := visitor.stop().wrong():
            fail("a visitor by WireGuard got", collections.Counter(wrong))
        if (after := answers()) != before:
            fail(f"routes {what}: without the Entrance", before, "and with it", after)
        root(CARD_DOWN)


def nobody_on_the_ports():
    """With nothing else on 443 and 80 the suite, and nothing but it, answers a visitor by WireGuard. A web server that
    takes them is that visitor's alone where the firewall opens the card, and where it closes it they never read it."""
    names = (SUITE, NAME, None)
    root("systemctl stop nginx")
    ufw(*open_to("$card"))
    card_up()

    def suite_by_vpn():
        return is_suite(asked(SUITE, server=VPN, timeout=2))

    until(suite_by_vpn, "nobody on the ports: the suite answers by WireGuard")
    if (moved := asked(SUITE, 80, VPN)) != f"moved https://{SUITE}/":
        fail("on 80 the suite's name does not lead to it", moved)
    for name, port in itertools.product((NAME, None, "entrance.invalid"), (443, 80)):
        closed = asked(name, port, VPN)
        if not closed.startswith("nothing") or "Timeout" in closed:
            fail(f"{name} on {port}, which nobody holds, is not closed", closed)

    for program, (comes, goes) in PROGRAMS.items():
        if "Docker" in program:
            root("""echo '{"userland-proxy": false}' > /etc/docker/daemon.json
systemctl restart docker""")
            root(DOCKERS.format("-I"))
            until(suite_by_vpn, "Docker restarted: the suite answers by WireGuard")
        closed_to_vpn(program, comes, goes, names, suite_by_vpn)

    ufw(*open_to("$card"), *open_to("wg0"))
    comes, goes = PROGRAMS["Nginx"]
    with without_the_entrance():
        root(comes)
        before = got(names, server=VPN)
        root(goes)
    if set(before.values()) != {f"otro {BY_VPN}"}:
        fail("Nginx alone does not answer by WireGuard", before)
    until(suite_by_vpn, "nobody on the ports: the suite answers by WireGuard")
    root(comes)
    if (after := got(names, server=VPN)) != before:
        fail("Nginx took the ports: a visitor by WireGuard got", after, "not", before)


def closed_to_vpn(program, comes, goes, names, suite_by_vpn):
    """The program takes 443 and 80 three times, open on the network card and closed on the WireGuard one, while a
    visitor by WireGuard asks for each name without pause."""

    def answers():
        return got([NAME], source=FIRST), got(names, 4, server=VPN)

    def right(answers):
        network, vpn = answers
        return all(map(is_other, network.values())) and {*vpn.values()} == {"nothing"}

    def network_reads_it():
        return all(is_other(asked(NAME, port, timeout=2)) for port in (443, 80))

    with without_the_entrance():
        root(comes)
        until(network_reads_it, f"{program} alone answers by the network")
        if not right(before := answers()):
            fail(f"{program} alone is not closed to WireGuard", before)
        root(goes)
    until(suite_by_vpn, "the suite answers by WireGuard")
    visitors = {
        (name, port): unpaused(
            lambda name=name, port=port: asked(name, port, VPN, timeout=4),
            lambda answer: not is_other(answer),
            every=0.05,
        )
        for name, port in itertools.product((SUITE, NAME), (443, 80))
    }
    for _ in range(3):
        root(comes)
        until(network_reads_it, f"{program} came and answers by the network")
        if not right(now := answers()):
            fail(f"{program} on the ports, closed to WireGuard", now)
        root(goes)
        until(suite_by_vpn, f"{program} went: the suite answers by WireGuard")
    for visitor in visitors.values():
        visitor.stop()
    count = sum(len(visitor.answers) for visitor in visitors.values())
    read = {
        one: collections.Counter(visitor.wrong()) for one, visitor in visitors.items()
    }
    if any(read.values()):
        fail(f"{program}, closed to WireGuard, was read by its visitor", read)
    reached = sum(is_suite(a) for *_, a in visitors[SUITE, 443].answers)
    if not reached:
        fail("the visitor by WireGuard never got the suite between the rounds")
    print(f"{program}: none of {count} answers by WireGuard is its own")


def link_local():
    """A visitor from an IPv6 link-local address gets the web server's own answer."""
    there = root(
        "ip -6 -o address show dev $card scope link | sed -n '1s/.*inet6 \\([^/]*\\).*/\\1/p'"
    )
    ipaddress.IPv6Address(there)
    with without_the_entrance():
        before = got((NAME, SUITE), server=f"{there}%aps0")
    after = got((NAME, SUITE), server=f"{there}%aps0")
    if before != after or not all(a.startswith("otro fe80:") for a in after.values()):
        fail("a link-local visitor got", after, "and without the Entrance", before)


BY_HAND = """nft -f - << 'NFT'
flush ruleset
table inet machine {
  chain input {
    type filter hook input priority filter; policy %s
  }
}
NFT"""


def dropped():
    """A firewall written by hand while both answer, which drops all but what it names: Nginx answers, the Entrance's
    tries get rarer, and the suite is back once the rules open."""
    since = len(logs())
    visitors = [
        unpaused(
            lambda source=source: asked(NAME, source=source, timeout=20),
            f"otro {source}".__eq__,
            every=0.5,
        )
        for source in (FIRST, SECOND)
    ]
    answered(6, *visitors)
    rules = """drop;
    ct state established,related accept
    iif "lo" accept
    meta l4proto { icmp, ipv6-icmp } accept
    tcp dport { 22, 80, 443 } accept"""
    root(BY_HAND.replace("flush ruleset\n", "") % rules)

    def waits():
        return re.findall(r"let 443 and 80 go, for (\d+) min", logs()[since:])

    until(lambda: len(waits()) > 1, "the Entrance let go twice", 120)
    for visitor in visitors:
        visitor.stop()
        slowest = max(done - began for began, done, _ in visitor.answers)
        print(f"{len(visitor.answers)} questions, the slowest in {slowest:.1f} s")
        if wrong := visitor.wrong():
            fail("a visitor of Nginx got", collections.Counter(wrong))
    if waits() != ["1", "10"]:
        fail("the Entrance let go for these minutes", waits())
    root(BY_HAND % "accept;")
    until(lambda: is_suite(asked(SUITE, timeout=2)), "rules open: the suite is back")
    root("nft delete table inet machine; systemctl restart docker")  # its rules went


def own_containers():
    """With ufw that allows only SSH, a container of the suite reaches the web server no more than without the Entrance,
    and the suite by its name still answers."""

    def container(name, port, where=""):
        scheme = "https" if port == 443 else "http"
        there = f"--resolve {name}:{port}:{where}" if where else ""
        return root(
            f"docker run --rm --network nextcloud-aio --entrypoint curl {NGINX} -sk --max-time 4 {there} "
            f"{scheme}://{name}/ || echo nothing"
        )

    def asks():
        return {port: container(NAME, port, ADDRESS) for port in (443, 80)}

    ufw()
    with without_the_entrance():
        before = asks()
    if (after := asks()) != before or set(before.values()) != {"nothing"}:
        fail("a container of the suite got", after, "and without the Entrance", before)
    if not is_suite(answer := container(SUITE, 443)):
        fail("a container of the suite does not reach it by its name", answer)
    root("ufw --force disable")
    if not all(map(is_other, (opened := asks()).values())):
        fail("without a firewall the container does not reach Nginx", opened)


def older_version():
    """An older version killed, which left a filter with the right card and another network: the new one writes its own."""

    def filters(script):
        return root(f"{IN_IMAGE} {ENTRANCE} -s $card << 'LINES'\n{script}\nLINES")

    ours, others = "c0a84d00/ffffff00", "0a630000/ffffff00"  # 192.168.77.0, 10.99.0.0
    show = "tc filter show dev lo egress"
    root(f"docker rm -f {RUNS}")  # killed: it takes nothing away
    left = filters(f"""place=$({show} | grep -B 3 {ours} | sed -n 's/.*pref \\([0-9]*\\) .*/\\1/p' | tail -n 1)
tc filter del dev lo egress pref $place
tc filter add dev lo egress pref $place protocol ip u32 match mark 0x4151 0xffffffff \
  match ip src 10.99.0.0/24 action mirred ingress redirect dev $1
{show}""")
    if ours in left or others not in left:
        fail("the older version's filter is not the one to try", left)
    entrance_up()
    now = filters(show)
    if ours not in now or others in now:
        fail("the new version left the older one's networks", now)
    answers = got([NAME], source=FIRST)
    if set(answers.values()) != {f"otro {FIRST}"}:
        fail("Nginx's visitor got", answers)


def version(tag, *changes):
    """An image of the Entrance with those changes."""
    changed = " ".join(f"--change '{change}'" for change in changes)
    root(f"""docker create --name made {ENTRANCE}
docker commit {changed} made entrance:{tag}
docker rm made""")
    return f"entrance:{tag}"


def takes_over(image):
    """Whether that version takes the place of the one that runs, as AIO's start has it do."""
    script = (MASTERCONTAINER / "entrance-change.sh").read_text(encoding="utf-8")
    code, out = command.run("sudo bash -s aside", script)
    if code:
        fail("the one that runs is not set aside", out)
    root(run(image))
    return command.run("sudo bash -s settle", script)[0] == 0


def runs(name=RUNS):
    """Which container has that name, since when it runs, and whether Docker starts it again; nothing for none."""
    told = "{{.Id}} {{.State.StartedAt}} {{.HostConfig.RestartPolicy.Name}}"
    return root(f"docker inspect --format '{told}' {name} 2> /dev/null || true").split()


def held():
    """How many of each thing the Entrance has in the kernel."""
    return root(f"""{IN_IMAGE} {ENTRANCE} << 'ASKED'
nft list tables | grep -c aps_entrance; nft list table inet aps_entrance 2> /dev/null | grep -c 'set alive_'
iptables -S | grep -c aps-entrance; ip6tables -S | grep -c aps-entrance
ip rule | grep -c fwmark; ip -6 rule | grep -c fwmark; tc filter show dev lo egress | wc -l
ip route show table 16720 2> /dev/null | wc -l; ip -6 route show table 16720 2> /dev/null | wc -l
tc qdisc show dev lo | grep -c clsact
true
ASKED""").split()


def heard():
    """What the administrators hear of the Entrance, as the mastercontainer reads it."""
    return json.loads(
        root(f"docker cp {RUNS}:/entrance/state.json - | tar -xO") or "{}"
    )


BROKEN = (
    "echo nonsense >> /opt/entrance/entrance.nft; exec python3 -u /opt/entrance/entrance.py",
    "sleep infinity",
)


def new_version():
    """A new version takes the ports from the one that runs. It cuts no visitor who asks without pause, no long download
    and no open page; once these end, one Entrance is left with one set of rules. A version whose rules the kernel
    refuses, and one that stands still, never have the ports."""
    watch = (MASTERCONTAINER / "entrance-watch.sh").read_text(encoding="utf-8")
    command.run("sudo tee /root/entrance-watch.sh > /dev/null", watch)
    root(
        "systemd-run --quiet --collect --unit entrance-watch bash /root/entrance-watch.sh"
    )
    new = version("new", "LABEL version=new")
    rules, old, before = held(), runs(), heard()
    visitors = [
        *(
            unpaused(lambda port=port: asked(NAME, port), f"otro {FIRST}".__eq__)
            for port in (443, 80)
        ),
        unpaused(lambda: asked(SUITE), is_suite),
    ]
    download, page = Download(), connected(SUITE, timeout=30)
    answered(10, *visitors)
    if not takes_over(new):
        fail("the new version does not take over")
    if runs(BEFORE) != [*old[:2], "no"]:
        fail("the version before did not wait for its open connections")
    if not is_suite(got := answer(page, SUITE)):
        fail("a page that was open while the version changed got", got)
    page.close()
    if not download.whole():
        fail("the download that was open while the version changed was cut")
    until(lambda: not runs(BEFORE), "the version before ended and went")
    if (now := held()) != rules:
        fail("the kernel holds", now, "and before the change", rules)
    old = runs()
    for n, start in enumerate(BROKEN):
        broken = version(f"broken{n}", f'ENTRYPOINT ["sh", "-c", "{start}"]')
        if takes_over(broken) or runs() != old or runs(BEFORE):
            fail("a version that does not work stays:", start)
        until(lambda: held() == rules, "the kernel holds the same")
    if (now := heard()) != before:
        fail("the administrators hear of the changes", now, "and before", before)
    for visitor in visitors:
        if wrong := visitor.stop().wrong():
            fail("while the version changed a visitor got", collections.Counter(wrong))
    print(f"{sum(len(v.answers) for v in visitors)} answers, and all are right")


def ours_there(*folders):
    """Those folders of aps/ in /root/aps of the machine."""
    subprocess.run(
        f"tar -c -C '{APS}' {' '.join(folders)} | \"$MACHINE\" 'sudo mkdir -p /root/aps && sudo tar -x -C /root/aps'",
        shell=True, check=True,
    )  # fmt: skip


def told():
    """The administrators hear of a crash and of a freeze, and of no planned stop nor restart of Docker, whether a card
    hands no visitor back, and who else has the ports, asked on the machine while the Entrance holds them."""

    def suite():
        return is_suite(asked(SUITE, timeout=2))

    before = heard()
    for planned in (f"docker restart {RUNS}", "systemctl restart docker"):
        root(planned)
        until(suite, f"{planned}: the suite answers")
        if (now := heard()) != before:
            fail(f"the administrators hear of {planned}", now, "and before", before)

    for what, script, least in (
        ("a crash", "pkill -KILL -f /opt/entrance/[e]ntrance.py", 1),
        ("a freeze", f"docker pause {RUNS}; sleep 8; docker unpause {RUNS}", 7),
    ):
        since, before = time.time(), heard()
        root(script)
        until(lambda before=before: heard() != before, f"{what} is heard of")
        at, seconds = heard()["stopped"]
        if abs(at - since) > 5 or not least <= seconds <= 20:
            fail(f"{what} at {since:.0f} is told as", at, seconds)

    card_up()
    until(
        lambda: heard()["apart"] == "some", "a visitor by WireGuard is not handed back"
    )
    root(CARD_DOWN)
    until(lambda: not heard()["apart"], "without that card nobody is left apart")

    ours_there("provisionador", "bootstrap")
    ask = "python3 -I -B /root/aps/provisionador/others.py"
    comes, goes = PROGRAMS["Nginx"]
    for script, names in (
        ("", ["443 Nginx", "80 Nginx"]),
        (goes, []),
        (CONTAINER, ["443 otro", "80 otro"]),
        (f"{WEB}\n{comes}", ["443 Nginx", "80 Nginx"]),
    ):
        root(script)
        until(
            lambda names=names: root(ask).splitlines() == names,
            f"the machine says who has the ports: {names}",
        )


def pauses(right, since, end):
    """The stretches between the right answers, which came at those moments."""
    return list(itertools.pairwise([since, *sorted(right), end]))


def added(held, free, since, end):
    """The longest that the Entrance's port went without a right answer, less the time that the machine paused meanwhile:
    a port that the Entrance never has got none then either."""
    machine = [(a, b) for a, b in pauses(free, since, end) if b - a >= PAUSE]
    return max(
        b - a - sum(max(0, min(b, d) - max(a, c)) for c, d in machine)
        for a, b in pauses(held, since, end)
    )


def busy():
    """Four times more work than processors for a minute: what the Entrance adds to the web server's longest time without
    an answer stays under 3 seconds."""
    ports = {
        port: unpaused(lambda port=port: asked(NAME, port), f"otro {FIRST}".__eq__)
        for port in (443, 444)
    }
    answered(6, *ports.values())
    said, since = len(logs()), time.time()
    root("""for _ in $(seq $((4 * $(nproc)))); do timeout 60 sh -c 'while :; do :; done' & done
timeout 60 dd if=/dev/zero of=/var/tmp/fill bs=1M count=8000 oflag=direct 2> /dev/null || true
wait; rm -f /var/tmp/fill""")
    end = time.time()
    right = {
        port: [d for _, d, a in p.stop().answers if p.right(a) and since < d < end]
        for port, p in ports.items()
    }
    longest = {p: max(b - a for a, b in pauses(right[p], since, end)) for p in right}
    ours = added(right[443], right[444], since, end)
    said = logs()[said:]
    print(
        f"{end - since:.0f} s with four times more work than processors: the longest without an answer was "
        f"{longest[443]:.1f} s on 443 and {longest[444]:.1f} s on 444, which the Entrance never has; it adds "
        f"{ours:.1f} s; {said.count('failed greeting')} failed greetings, let go {said.count('let 443')} times"
    )
    if ours >= MOST:
        fail(f"the Entrance adds {MOST} s or more", f"{ours:.1f} s")


ENDS = (
    "PYTHONPATH=/root/aps/uninstall:/root/aps/provisionador python3 -B -c "
    "'import machine; machine.end_entrance()'"
)


def uninstalled():
    """The uninstall takes away the Entrance and the version before it, which is ending. Both let new visitors go to the web
    server at once, and wait for its long downloads, one through each, and not for a page of the suite. No visitor who asks
    without pause gets a wrong answer, and nothing is left in the kernel, nor of an Entrance that was killed."""
    ours_there("provisionador", "uninstall")
    visitors = [
        unpaused(lambda port=port: asked(NAME, port), f"otro {FIRST}".__eq__)
        for port in (443, 80)
    ]
    through_before = Download()
    until(lambda: through_before.taken, "a download through the version before")
    if not takes_over(version("last", "LABEL version=last")):
        fail("the new version does not take over")
    through_last, page = Download(), connected(SUITE, timeout=30)
    until(lambda: through_last.taken, "a download through the version that runs")
    root(f"docker update --restart no {RUNS}")  # as the uninstall does at its start
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        ending = pool.submit(root, ENDS)
        until(lambda: is_other(asked(SUITE, timeout=2)), "the ports are let go")
        # far more than the 8 seconds of any other stop
        answered(max(len(v.answers) for v in visitors) + 200, *visitors)
        cut = [d.error for d in (through_before, through_last) if d.error]
        if cut or ending.done():
            fail("the Entrance did not wait for the downloads", cut)
        if not through_before.whole() or ending.done():
            fail("the download through the version before was cut")
        if not through_last.whole():
            fail("the download through the version that runs was cut")
        until(ending.done, "with a page of the suite open, both ended")
        ending.result()
    page.close()
    if set(left := held()) != {"0"}:
        fail("the kernel still holds", left)
    for visitor in visitors:
        if wrong := visitor.stop().wrong():
            fail("a visitor of the web server got", collections.Counter(wrong))
    print(f"{sum(len(v.answers) for v in visitors)} answers, and all are right")
    root(f"docker rm {RUNS} {BEFORE}")

    entrance_up()
    root(f"docker kill {RUNS}")
    if set(held()) == {"0"}:
        fail("an Entrance that was killed left nothing to take away")
    root(ENDS)
    if set(left := held()) != {"0"}:
        fail("of an Entrance that was killed the kernel still holds", left)
    root(f"docker rm {RUNS}")


POINTS = (
    link_local,
    by_the_vpn_alone,
    nobody_on_the_ports,
    own_containers,
    older_version,
    new_version,
    told,
    busy,
    many_at_once,  # long after Nginx alone was asked the same
    dropped,
    uninstalled,
)


def main():
    files = resource.getrlimit(resource.RLIMIT_NOFILE)[1]
    resource.setrlimit(resource.RLIMIT_NOFILE, (files, files))
    many_at_once()  # Nginx alone, before the Entrance ever ran
    failed = []
    for point in POINTS:
        print(f"::group::{point.__name__}: {' '.join(point.__doc__.split())}")
        began = time.monotonic()
        try:
            fresh()
            point()
        except Exception as error:  # noqa: BLE001 the other points still tell something
            failed.append(point.__name__)
            if not isinstance(error, Failed):
                print(repr(error))
                state()
            print(
                f"::endgroup::\n::error title=The Entrance failed a point::{failed[-1]}: {error}"
            )
        else:
            print(
                f"::endgroup::\npassed: {point.__name__}, in {time.monotonic() - began:.0f} s"
            )
        while ASKING:
            ASKING.pop().stop()
    if failed:
        sys.exit(f"failed: {', '.join(failed)}")


if __name__ == "__main__":
    tunnel()
    main()
