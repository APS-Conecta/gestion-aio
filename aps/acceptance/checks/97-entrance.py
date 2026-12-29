#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The suite and another program share 443 and 80 by the name asked for (docs/adr/0010-*): the machine's web server
(neighbour.py) answers as if the suite were not there, with each visitor's own address, and the suite at its name. Asked
from the network over IPv4 and IPv6, without a name, without encrypting, from the machine and from one of its containers;
on a connection opened before the Entrance came; while Docker restarts; while the Entrance crashes and freezes, which it
comes back from by itself; with Caddy stopped; and behind `ufw`, which judges the
web server's visitors one by one and hides it when it lets only SSH through, but not one that Docker publishes.
Wrong passwords slow down only the address they come from. An Entrance that is taken away leaves nothing in the kernel.
«Administración de la suite» names the web server, and tells
the administrator once of a crash and of a freeze, and of no stop that was asked for. On the machine that started with nothing on
those ports the web server arrives here, and both answer after a reboot. So they do on the machine whose `ufw` lets only
SSH through from before the install, where a container has those ports."""

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]
import neighbour
from browser import (
    aio_config,
    chromium,
    entrance_told,
    machine,
    occ,
    signed_in,
    suite_name,
)
from neighbour import ADDRESS, NAME, Unpaused, answer, asked, connected

from command import reboot

SUITE = suite_name()
STOPPED = re.compile(
    r"La puerta de entrada de la suite dejó de funcionar el \d+ de \w+ de \d{4} a las? \d+:\d\d y volvió (al|a la|a los|a las) .+\."
)
ENTRANCE, CADDY = "nextcloud-aio-entrance", "nextcloud-aio-caddy"
FIRST, SECOND = "192.168.77.1", "192.168.77.2"  # two visitors
MACHINE6, FIRST6 = "fd77::10", "fd77::1"
BESIDE = os.environ.get("BESIDE", "Nginx")  # run.sh's beside_another_program
PUBLISHED = BESIDE == "otro"
SHARES = f"Este servidor comparte sus puertos con {BESIDE}."
CARD = "$(ip -4 route show default | sed -n '1s/.* dev \\([^ ]*\\).*/\\1/p')"
KERNEL = (  # all that the Entrance writes on the machine
    "sudo iptables-save | grep aps-entrance; sudo ip6tables-save | grep aps-entrance; ip rule; ip -6 rule; "
    "ip route show table 16720; ip -6 route show table 16720; "
    "sudo tc filter show dev lo egress; sudo nft list tables | grep aps_entrance"
)


def suite(**more):
    return asked(SUITE, path="/status.php", **more)


def is_suite(answer):
    return '"installed":true' in answer


def is_other(answer):
    return answer.startswith("otro ")


def fail(what, *told):
    logs = machine(f"sudo docker logs --tail 60 {ENTRANCE} 2>&1 || true")
    sys.exit(f"{what}: {' '.join(map(str, told))}\nThe Entrance said:\n{logs}")


def until(answers, what, seconds=60):
    began = time.time()
    while not answers():
        if time.time() - began > seconds:
            fail(f"after {seconds} s, not yet: {what}")
        time.sleep(0.5)
    print(f"{what}, after {time.time() - began:.1f} s")


def both():
    return is_suite(suite()) and is_other(asked(NAME)) and is_other(asked(NAME, 80))


def healthy():
    """Whether the Entrance is as before: Docker calls one that was paused unhealthy until it asks it again, and
    entrance-watch.sh starts such a one anew, in the middle of the next fault."""
    state = f"sudo docker inspect --format '{{{{.State.Health.Status}}}}' {ENTRANCE}"
    return machine(state).strip() == "healthy"


def told(shares, stopped, when):
    """The administrator is told that: who shares the ports, and whether of a failure."""
    got = entrance_told()
    if got[0] != shares or bool(got[1] and STOPPED.fullmatch(got[1])) != stopped or (got[1] and not stopped):  # fmt: skip
        fail(f"{when} the administrator is told", got)
    print(f"{when} the administrator is told: {got}")


def runner(command):
    subprocess.run(["sudo", "bash", "-c", command], check=True)


if os.environ.get("SHARE") == "empty-server":
    if not is_suite(suite()) or is_other(asked(NAME)):
        fail("with nothing else on 443 the suite does not answer alone")
    if (got := asked(SUITE, 80)) != f"moved https://{SUITE}/":
        fail("with nothing else on 80 the suite's name does not lead to it", got)
    told(None, False, "with nothing else on those ports")
    neighbour.install()
    reboot()
    until(both, "a web server added after the install and the suite both answer", 600)
    machine(  # as each night
        "sudo docker exec nextcloud-aio-mastercontainer bash -c 'source /release-before.sh && note_others'"
    )
    told(SHARES, False, "after a web server and a restart of the server")

if os.environ.get("SHARE") == "strict-server":
    reboot()
    until(both, "after a reboot the container and the suite both answer", 600)
    if "Status: active" not in (got := machine("sudo ufw status")):
        fail("the firewall is not up after the reboot", got)

runner(
    "ip address replace 192.168.77.2/24 dev aps0; ip address replace fd77::1/64 dev aps0 nodad"
)
machine(f"sudo ip address replace {MACHINE6}/64 dev {CARD} nodad")
until(lambda: is_suite(suite(server=MACHINE6)), "the suite answers over IPv6")

# Each name, for each visitor
for server, source in ((ADDRESS, FIRST), (ADDRESS, SECOND), (MACHINE6, FIRST6)):
    seen = {"server": server, "source": source}
    if not is_suite(got := suite(**seen)):
        fail(f"{source} asked for the suite", got)
    for name, port in ((NAME, 443), (None, 443), (NAME, 80)):
        if (got := asked(name, port, **seen)) != f"otro {source}":
            fail(f"{source} asked for {name} on {port}", got)
    if (got := asked(SUITE, 80, **seen)) != f"moved https://{SUITE}/":
        fail(f"{source} asked for the suite on 80", got)
# One who does not encrypt gets the web server's own refusal, as on 444, where the Entrance never is
got, refused = (asked(NAME, port, plain=True) for port in (443, 444))
if got != refused or "400" not in got:
    fail("who does not encrypt gets on 443 and on 444", got, refused)
log = machine("sudo cat /var/log/nginx/otro.log")
if missing := [a for a in (FIRST, SECOND, FIRST6) if f"{a} " not in log]:
    fail("the web server's log lacks its visitors", missing)
ASK = (
    f"curl -sk --max-time 10 --resolve {SUITE}:443:{ADDRESS} https://{SUITE}/status.php; "
    f"curl -sk --max-time 10 --resolve {NAME}:443:{ADDRESS} https://{NAME}/"
)
CONTAINER = "sudo docker run --rm --entrypoint sh $(sudo docker inspect -f '{{.Image}}' nextcloud-aio-mastercontainer)"
for place, command in (
    ("the machine", ASK),
    ("a container", f"{CONTAINER} -c '{ASK}'"),
):
    got = machine(command)
    if not is_suite(got) or f"otro {ADDRESS}" not in got:
        fail(f"{place} asked for both", got)
inside = machine(
    f"sudo docker exec nextcloud-aio-nextcloud curl -sk --max-time 10 https://{SUITE}/status.php"
)
if not is_suite(inside):
    fail("the suite's containers do not reach it by its name", inside)
print("each name reaches its program, which sees the visitor's own address")


# Nextcloud sees who types a wrong password
def attempts():
    return {
        who: json.loads(occ(f"security:bruteforce:attempts --output=json {who}"))[
            "attempts"
        ]
        for who in (FIRST, SECOND, ADDRESS)
    }


before = attempts()
for _ in range(3):
    subprocess.run(
        ["curl", "-sk", "-o", "/dev/null", "--interface", SECOND]
        + ["--resolve", f"{SUITE}:443:{ADDRESS}", "--user", "nadie:no-es-esta"]
        + ["-H", "OCS-APIRequest: true", f"https://{SUITE}/ocs/v2.php/cloud/user"],
        check=True,
    )
counted = attempts()
new = {who: counted[who] - before[who] for who in counted}
if not new[SECOND] or new[FIRST] or new[ADDRESS]:
    fail("wrong passwords of one address count for", new)
print(f"wrong passwords of {SECOND} count for it alone: {new}")

entrance_told()  # what came before
told(SHARES, False, "at the next visit")
# The web server is out of reach for 3 seconds at most, and the suite comes back by itself
for what, command, most in (
    ("the Entrance killed", "sudo pkill -KILL -f /opt/entrance/[e]ntrance.py", 3),
    ("the Entrance frozen", f"sudo docker pause {ENTRANCE}", 3),
    ("HAProxy frozen", "sudo pkill -STOP -x haproxy", 3),
    ("Docker restarted", "sudo systemctl restart docker", 3),
    ("the filters on lo removed", "sudo tc qdisc del dev lo clsact", 3),
):
    until(healthy, f"before {what}: the Entrance is healthy")
    programs = {
        port: Unpaused(lambda port=port: asked(NAME, port), is_other)
        for port in (443, 80, 444)
    }
    time.sleep(1)
    since = time.time()
    machine(command)
    until(lambda: is_suite(suite()), f"{what}: the suite answers", 180)
    time.sleep(3)
    machines = programs[444]  # its own pauses: the Entrance never is there
    longest = {port: programs[port].longest(since, machines) for port in (443, 80)}
    own = machines.longest(since)
    for program in programs.values():
        program.stop()
    print(
        f"{what}: the web server was out of reach at most, in seconds: {longest}; the machine's own pause: {own}"
    )
    if max(longest.values()) > most:
        fail(f"{what}: too long", longest)
    until(both, f"{what}: both answer")
    if what == "the Entrance killed":
        told(SHARES, True, "after a crash")
        told(SHARES, False, "at the next visit")
    if what == "Docker restarted":  # HAProxy's freeze before it, on the page itself
        with chromium() as browser:
            page = signed_in(
                browser,
                f"https://{SUITE}",
                "admin",
                aio_config()["secrets"]["NEXTCLOUD_PASSWORD"],
            )
            page.goto(f"https://{SUITE}/settings/admin/aps_suite")
            page.get_by_text(STOPPED).wait_for()
            page.get_by_text(SHARES, exact=True).wait_for()
        told(SHARES, False, "after Docker's restart, at the next visit")

# Caddy stopped: the suite's name is never the other program's
machine(f"sudo docker stop {CADDY}")
got = [suite() for _ in range(10)]
if any(map(is_other, got)):
    fail("with Caddy stopped the suite's name shows the web server's page", got)
machine(f"sudo docker start {CADDY}")
until(both, "Caddy back: both answer")

# The machine's own firewall judges the web server's visitors, and hides nothing of the suite
machine(
    "sudo DEBIAN_FRONTEND=noninteractive apt-get -qq install -y ufw > /dev/null "
    "&& sudo ufw allow 22/tcp > /dev/null && sudo ufw --force enable"
)


def judged(rule, passed, ports=(443, 80)):
    """After the rule, the web server answers those visitors on those ports and nobody else; the suite, everybody."""
    if rule:
        machine(f"sudo ufw {rule}")
    # ufw does not judge what Docker publishes, with the Entrance as without it
    if PUBLISHED:
        passed, ports = (FIRST, SECOND, FIRST6), (443, 80)
    wrong = []
    for source, server in ((FIRST, ADDRESS), (SECOND, ADDRESS), (FIRST6, MACHINE6)):
        seen = {"source": source, "server": server, "timeout": 8}
        for name, port in ((NAME, 443), (None, 443), (NAME, 80)):
            got = asked(name, port, **seen)
            if is_other(got) != (source in passed and port in ports):
                wrong.append((source, name, port, got))
        if not is_suite(got := suite(**seen)):
            wrong.append((source, "the suite", got))
    if wrong:
        fail(f"ufw {rule or 'with SSH alone'}", wrong)
    print(
        f"ufw {rule or 'with SSH alone'}: the web server answers {passed or 'nobody'}"
    )


judged("", ())
if not is_other(machine(f"curl -sk --max-time 8 https://{ADDRESS}/")):
    fail("the machine itself does not reach its web server behind ufw")
judged("allow 443/tcp", (FIRST, SECOND, FIRST6), (443,))
judged("delete allow 443/tcp", ())
judged(f"allow from {SECOND} to any port 443 proto tcp", (SECOND,), (443,))
judged("allow 443/tcp", (FIRST, SECOND, FIRST6), (443,))
judged("delete allow 443/tcp", (SECOND,), (443,))
machine(f"sudo ufw delete allow from {SECOND} to any port 443 proto tcp")
if not PUBLISHED:
    machine("sudo tc qdisc del dev lo clsact")
    if is_other(got := asked(NAME, timeout=8)):
        fail("without the filters on lo a visitor gets through the firewall", got)
    until(lambda: is_suite(suite()), "and the suite answers")
judged("", ())
machine("sudo ufw --force disable")
until(both, "without the firewall both answer")

# Debian's own nft works beside the Entrance's table; and one that is taken away leaves nothing
machine("sudo nft list ruleset > /dev/null")
machine(f"sudo docker stop {ENTRANCE}")
left = machine(KERNEL + "; true")
if any(word in left for word in ("aps", "16720", "4150", "4151")):
    fail("a stopped Entrance left on the machine", left)
if not is_other(got := asked(NAME)) or not is_other(asked(NAME, 80)):
    fail("without the Entrance the web server does not answer", got)
# Whoever was connected before it came goes on with the web server
began = time.time()
opened = {port: connected(NAME, port) for port in (443, 80)}
machine(f"sudo docker start {ENTRANCE}")
until(both, "started again: both answer")
if (passed := time.time() - began) > 60:
    fail(f"Nginx closes a silent connection after 60 s, and {passed:.0f} passed")
try:
    got = {port: answer(connection, NAME) for port, connection in opened.items()}
except OSError as error:
    fail("a connection opened before the Entrance came was cut", error)
if set(got.values()) != {f"otro {FIRST}"}:
    fail("connections opened before the Entrance came", got)
print("connections opened before the Entrance came go on with the web server")
told(SHARES, False, "after a stop and a start")
