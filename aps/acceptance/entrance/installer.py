#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The one command beside another program (#691), on the machine that run.sh made: whether the installer goes on or refuses
each server, by its own trial of the Entrance. A refusal gives its reason and leaves the machine as it was; where the
installer goes on, it is told to stop as the suite's download begins, which leaves the machine as it was too, without
Docker if the installer brought it. Meanwhile a visitor asks the machine's Nginx without pause and gets what they got
before. Last, behind a `ufw` that opens 443 to one address, the install reaches the wizard's link."""

import os
import sys
import time
from pathlib import Path
from typing import NamedTuple

sys.path[:0] = [str(Path(__file__).resolve().parent)]  # run.sh starts it with -I
os.environ["CADDY"] = ""  # points.py's stand-in for the suite, which is not here
import points
from points import FIRST, NAME, NGINX, SECOND, fail, got, root, unpaused, until

TRIAL = "aps-conecta-entrance-trial"
DOWNLOAD = "Descargando el contenedor maestro"
AS_IT_WAS = "El servidor quedó como estaba."
SHARES = "Este servidor ya usa los puertos 80 y 443 con {0}. La suite los comparte y {0} sigue igual."
FIREWALL = (
    "No se puede instalar aquí: el firewall de este servidor descarta las visitas"
)
# what the machine has, without counts and times. Docker's own rules outlive it until a reboot (#690)
LOOK = """{ if command -v docker; then nft list ruleset | sed -E 's/ packets [0-9]+ bytes [0-9]+//'
else nft list table inet hand; nft list tables; nft list ruleset | grep aps-entrance || true; fi
for side in ingress egress; do tc filter show dev lo $side; done
tc qdisc show dev lo; ip rule; ip -6 rule; ip route show table all; ip -6 route show table all | sed -E 's/ expires [^ ]+//'
ss -Hltnup | grep -v 'dhclient\\|:68 ' | sed -E 's/,fd=[0-9]+//g; s/ +$//' | sort
if command -v docker; then
  docker ps --all --format '{{.ID}} {{.Names}} {{.State}}'; docker image ls --digests --format '{{.Repository}} {{.Tag}} {{.Digest}}'
  docker network ls; docker volume ls
fi
ls -A /opt /etc/systemd/system /etc/apt/* /usr/local/sbin /var/lib; dpkg-query -W -f '${Package} ${Status}\\n'
for port in https http; do curl -sk --max-time 6 $port://192.168.77.10/ || true; echo " by $port"; done; } 2>&1"""
HAND = """nft -f - <<'RULES'
table inet hand {{
  chain input {{
    type filter hook input priority filter; policy drop;
    ct state established,related accept
    iifname "lo" accept
    tcp dport 22 accept
    {}
  }}
}}
RULES"""
NO_HAND = "nft delete table inet hand"
VPN = """ip tuntap add dev tun9 mode tun
ip address add 10.9.0.1/24 dev tun9
ip link set tun9 up
ip route add 192.0.2.0/24 dev tun9"""  # the way out, for whoever asks the kernel for this server's address
NO_VPN = "ip link del tun9"
UNTIL = "timeout 30 sh -c 'until {}; do sleep 0.2; done'"
# in the place of the machine's own Nginx. Its web server starts, and Docker's bridge gets its routes and loses them, after
# the command has ended
CONTAINER = f"""systemctl stop nginx
{points.CONTAINER}
{UNTIL.format("curl -sk --max-time 2 https://192.168.77.10/ > /dev/null")}
{UNTIL.format('[ "$(ip -6 route show table local | grep -cE "^local fe80.* dev (docker0|veth)")" = 2 ]')}"""
NO_CONTAINER = f"""{points.WEB}; systemctl start nginx
{UNTIL.format("ip route show dev docker0 | grep -q linkdown")}"""
# as a firewall that writes marks of its own over everybody's: the answers do not find their way
MARKS = """nft -f - <<'RULES'
table inet hand {
  chain output { type route hook output priority mangle; ct direction reply meta mark set 0; }
}
RULES"""
KILLED = f"""for _ in $(seq 600); do
  if nft list table inet aps_entrance > /dev/null 2>&1; then docker kill {TRIAL}; exit; fi; sleep 0.1
done; exit 1"""


PACKAGES = "docker-ce docker-ce-cli containerd.io docker-ce-rootless-extras docker-buildx-plugin docker-compose-plugin"
NO_DOCKER = f"""export DEBIAN_FRONTEND=noninteractive
apt-get -qq purge -y {PACKAGES} > /dev/null
rm -rf /var/lib/docker /var/lib/containerd /etc/docker /opt/containerd
mv /etc/apt/sources.list.d/docker.list /etc/apt/keyrings/docker.asc /root
ip link del docker0"""
DOCKER_AGAIN = """mv /root/docker.list /etc/apt/sources.list.d; mv /root/docker.asc /etc/apt/keyrings
apt-get -qq update; DEBIAN_FRONTEND=noninteractive apt-get -qq install -y docker-ce"""


class Server(NamedTuple):
    has: str
    told: str  # what the installer says; empty when it names no other program
    comes: str = ""
    goes: str = ":"
    meanwhile: str = ""
    # seconds a visitor may be without an answer: each question may take its 3
    silent: float = points.MOST + 3


SERVERS = (
    Server(
        "a kernel that does not turn visitors back in",
        "No se puede instalar aquí: el sistema de este servidor no permite",
        """echo 'install act_mirred /bin/false' > /etc/modprobe.d/trial.conf
if lsmod | grep '^act_mirred '; then exit 1; fi""",
        "rm /etc/modprobe.d/trial.conf",
    ),
    Server("Nginx alone", SHARES.format("Nginx")),
    Server(
        "a rule of its own where iptables puts the Entrance's",
        SHARES.format("Nginx"),
        "iptables -A INPUT -p tcp --dport 3306 -j DROP",
        # the chain goes too, so that the next server starts without it
        "iptables -D INPUT -p tcp --dport 3306 -j DROP; iptables -X INPUT",
    ),
    Server(
        "a kernel where the answers do not come back",
        "No se puede instalar aquí: la puerta de entrada de la suite no respondió en la prueba",
        MARKS,
        NO_HAND,
        silent=12,
    ),
    Server("a firewall that drops all but SSH", FIREWALL, HAND.format(""), NO_HAND),
    Server(
        "one that accepts Docker's bridges too",
        FIREWALL,
        HAND.format('iifname "docker0" accept\n    iifname "br-*" accept'),
        NO_HAND,
    ),
    Server(
        "one that opens 443 and 80 alone",
        FIREWALL,
        HAND.format("tcp dport { 443, 80 } accept"),
        NO_HAND,
    ),
    Server(
        "a way out by a VPN, beside Nginx",
        "No se puede instalar aquí: otro programa usa el puerto 80 y el 443, y por la conexión de red",
        VPN,
        NO_VPN,
    ),
    Server(
        "a way out by a VPN, with both ports free",
        "",
        f"{VPN}\nsystemctl stop nginx",
        f"{NO_VPN}; systemctl start nginx",
    ),
    Server(
        "a web server that Docker publishes",
        SHARES.format("otro"),
        CONTAINER,
        NO_CONTAINER,
    ),
    Server(
        "a trial that is killed",
        "No se puede instalar aquí: la prueba de la puerta de entrada de la suite no terminó.",
        meanwhile=KILLED,
    ),
    Server(
        "a server without Docker, which goes again with its packages",
        FIREWALL,
        f"{NO_DOCKER}\n{HAND.format('')}",
        f"{NO_HAND}; {DOCKER_AGAIN}",
    ),
)


def said():
    return root("cat /root/said")


def runs():
    return root("kill -0 -- -$(cat /root/running) 2> /dev/null && echo yes || true")


def install(meanwhile=""):
    """What the one command says, told to stop once the suite's download begins."""
    command = os.environ["COMMAND"].replace("sudo ", "")
    root(f"""cat > /root/one-command <<'COMMAND'
{command}
COMMAND
setsid bash /root/one-command > /root/said 2>&1 < /dev/null &
echo $! > /root/running""")
    if meanwhile:
        root(meanwhile)
    until(lambda: DOWNLOAD in said() or not runs(), "the installer decided", 300)
    if DOWNLOAD in said():
        root("kill -TERM -- -$(cat /root/running)")
        until(lambda: AS_IT_WAS in said() or not runs(), "it undid all", 120)
    until(lambda: not runs(), "it ended")
    print(said())
    return said()


def tried(_, told, comes, goes, meanwhile, longest):
    root(comes)
    try:
        before, visitor = root(LOOK), got([NAME], timeout=3)
        print("a visitor gets", visitor)
        began = time.time()
        asking = [
            unpaused(lambda p=port: got_one(p), lambda a, w=answer: a == w)
            for (_, port), answer in visitor.items()
        ]
        text = install(meanwhile)
        if told not in text if told else "Este servidor ya usa" in text:
            fail("the installer did not say", told)
        if (DOWNLOAD in text) != ("No se puede instalar aquí" not in text):
            fail("it went on after a refusal, or neither")
        if text.rstrip().splitlines()[-1] != AS_IT_WAS:
            fail("its last line does not say that the server is as it was")
        for one in asking:
            one.stop()
            silent = one.longest(began)
            print(
                f"{len(one.answers)} answers, {len(one.wrong())} of them others, {silent:.1f} s at most without one"
            )
            if silent > longest:
                fail(
                    "the visitor was left without the answer of before", one.wrong()[:5]
                )
        after = root(LOOK)
        if after != before:
            fail("the machine is not as it was", different(before, after))
    finally:
        root(f"{{ {goes}; }} > /dev/null")


def got_one(port):
    answer = points.asked(NAME, port, timeout=3)
    return "nothing" if answer.startswith("nothing") else answer


def different(before, after):
    was, now = before.splitlines(), after.splitlines()
    return "\n".join(
        [""]
        + [f"- {line}" for line in was if line not in now]
        + [f"+ {line}" for line in now if line not in was]
    )


def one_address_open():
    """The firewall's rules stay, and Nginx answers that address all the time and no other. What a stopped container asks for
    stays its own."""
    root(f"docker create --name apagado -p 8081:80 {NGINX}")
    root(f"""ufw allow 22/tcp
ufw allow from {FIRST} to any port 443 proto tcp
ufw --force enable""")
    rules = "cat /etc/ufw/*.rules; iptables-save | grep ufw | sed 's/\\[.*//'"
    before, began = root(rules), time.time()
    allowed = unpaused(lambda: got_one(443), points.is_other)
    other = unpaused(
        lambda: points.asked(NAME, source=SECOND, timeout=3),
        lambda answer: answer.startswith("nothing"),
    )
    points.answered(5, allowed, other)
    code, out = points.command.run(os.environ["COMMAND"])
    print(
        "\n".join(x for x in out.splitlines() if "https://" not in x and "█" not in x)
    )
    if code or SHARES.format("Nginx") not in out.partition(DOWNLOAD)[0]:
        fail("the install did not go on", code)
    silent = allowed.stop().longest(began)
    other.stop()
    print(f"{len(allowed.answers)} answers, {silent:.1f} s at most without one")
    if silent > points.MOST or other.wrong():
        fail("not the web server's answers of before", other.wrong()[:5])
    if root(rules) != before:
        fail("not the firewall's rules of before", different(before, root(rules)))
    print(root("cat /var/lib/aps-conecta/ports"))
    root("grep -qx page=8082 /var/lib/aps-conecta/ports; docker start apagado")


def main():
    root(f"docker pull --quiet {NGINX}")
    failed = []
    for each in (*SERVERS, None):
        name = each[0] if each else "ufw that opens 443 to one address"
        print(f"::group::{name}")
        try:
            tried(*each) if each else one_address_open()
            print(f"::endgroup::\npassed: {name}")
        except points.Failed as error:
            failed.append(name)
            print(
                f"::endgroup::\n::error title=The installer failed on::{name}: {error}"
            )
        while points.ASKING:
            points.ASKING.pop().stop()
    if failed:
        sys.exit(f"failed: {', '.join(failed)}")


if __name__ == "__main__":
    main()
