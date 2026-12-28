#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The real suite installed with the one command beside an Nginx that holds 80 and 443, which is asked without pause from
before the install to the end. The suite's own acceptance checks say whether it installs, people sign in, a document
opens and a call has sound; the rest is asked here. Usage: suite.py <host | h3>, h3: the other program holds 443 UDP too"""

import json
import os
import re
import secrets
import subprocess
import sys
import time
from pathlib import Path

import visitors
from standin_tools import h3, reboot, until
from visitors import V4, V6, Unpaused, attempt, machine, other, result

HERE, REPO = Path(__file__).parent, Path(__file__).resolve().parents[2]
WORK = Path(os.environ["RUNNER_TEMP"], "acceptance")
ROOTS = REPO / "aps/acceptance/letsencrypt-staging-roots.pem"
variant = sys.argv[1]
os.environ.update(ADDRESS=V4, MACHINE=str(WORK / "machine"), CONSOLE=str(WORK / "console.txt"), DATA_LABEL="datos",
                  TEST_PASSWORD=secrets.token_urlsafe(18), BACKUP_SSH_HOST="192.168.77.1", BACKUP_SSH_USER="copias", BACKUP_SSH_FOLDER="/home/copias/aps",
                  COMMAND="curl -fsSL http://192.168.77.1:8099/install.sh | sudo env GESTION_DOWNLOAD_URL=http://192.168.77.1:8099 bash")
print(f"::add-mask::{os.environ['TEST_PASSWORD']}")
AIO = "sudo docker exec nextcloud-aio-mastercontainer cat /mnt/docker-aio-config/data/configuration.json"
masked = set()


def mask():
    """The machine's secrets stay out of the log, as aps/acceptance/run.sh does it."""
    found = []
    for command, pick in (("sudo cat /var/lib/aps-conecta/name-service.json", lambda d: [d.get("password")]),
                          (AIO, lambda d: [d.get("password"), *(v for k, v in (d.get("secrets") or {}).items() if "PASSWORD" in k or "SECRET" in k)]),
                          ("sudo cat /var/lib/aps-conecta/provisionador/first-passwords.json", lambda d: [p.get("password") for p in d.values()])):
        try:
            found += pick(json.loads(machine(command, check=False) or "{}"))
        except (ValueError, AttributeError):
            pass
    for value in {v for v in found if isinstance(v, str) and v} - masked:
        masked.add(value)
        print(f"::add-mask::{value}", flush=True)


def check(path, minutes=45):
    name = Path(path).stem
    evidence = WORK / "evidence" / name
    evidence.mkdir(parents=True, exist_ok=True)
    print(f"::group::{name}", flush=True)
    began = time.time()
    done = subprocess.run(["timeout", f"{minutes}m", str(REPO / path)], env={**os.environ, "EVIDENCE": str(evidence)}, stdin=subprocess.DEVNULL)
    mask()
    print("::endgroup::", flush=True)
    return result(done.returncode == 0, name, f"{(time.time() - began) / 60:.0f} min")


def end():
    for asked, what in ((web, "443"), (plain, "80")):
        asked.stop()
        result(not asked.bad(), f"the other program on {what}, from before the install to the end", asked.told())
        for began, answer in asked.bad()[:12]:
            print(time.strftime("%T", time.gmtime(began)), answer)
    print(machine("sudo docker logs nextcloud-aio-entrance 2>&1 | grep -v ' to ' | tail -60", check=False))
    visitors.finish(f"The real suite beside Nginx ({variant})")


def curl(*words, source=None, server=V4):
    port = 443
    return subprocess.run(["curl", "-sS", "--cacert", str(ROOTS), "--resolve", f"{NAME}:443:{'[' + server + ']' if ':' in server else server}",
                           "--resolve", f"{NAME}:4443:{V4}", *(("--interface", source) if source else ()), *words], capture_output=True, text=True)


machine("sudo tee /srv/machine.sh > /dev/null", (HERE / "machine.sh").read_text())
print(machine(f"sudo bash /srv/machine.sh other-{'h3-host' if variant == 'h3' else 'host'} 2>&1"))
result(other(attempt("other.test")), "before the install, the other program answers", attempt("other.test"))
if variant == "h3":
    h3("before the install")
print(machine("sudo ss -Hlntup | grep -E ':(80|443) '"))
web, plain = Unpaused("other.test", other, 0.5), Unpaused("other.test", other, 0.5, port=80)
subprocess.Popen([sys.executable, "-m", "http.server", "8099", "--bind", "192.168.77.1", "--directory", os.environ["BUNDLE"]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(1)
one = subprocess.run([str(REPO / "aps/acceptance/one-command.sh"), os.environ["CONSOLE"]])
if not result(one.returncode == 0, "the one command beside the other program"):
    end()
print(machine("sudo docker version --format '{{.Server.Version}}'; sudo docker ps --format '{{.Names}} {{.Ports}}'"))
if not check("aps/acceptance/checks/15-wizard.py"):
    end()
NAME = json.loads(machine(AIO))["domain"]
front = Unpaused(NAME, lambda answer: not other(answer), 0.5, path="/status.php")
if not check("aps/acceptance/uninstall/install.py", 60):
    print(machine("sudo docker ps -a --format '{{.Names}} {{.Status}}'; sudo docker logs --tail 30 nextcloud-aio-caddy 2>&1; sudo docker logs --tail 30 nextcloud-aio-entrance 2>&1", check=False))
    end()
print(machine("sudo docker ps --format '{{.Names}} {{.Status}} {{.Ports}}'; sudo docker exec nextcloud-aio-entrance nft list table inet aps_entrance; sudo ss -Hltnup | awk '{print $1, $5, $7}'"))
print(sorted({answer for _, _, answer in front.asked})[:12])
first = min((began for began, _, answer in front.asked if "installed" in answer), default=None)
late = [(time.strftime("%T", time.gmtime(b)), a) for b, a in front.bad() if first and b > first]
result(bool(first) and not late, "since the suite first answered, a backup with its stop included, its name never reached the other program", f"{late[:3]}" if late else f"{len(front.asked)} questions")
check("aps/acceptance/checks/25-certificate.py")
check("aps/acceptance/checks/75-office.py")
check("aps/acceptance/checks/70-talk.py")


def addresses():
    """A refused sign-in leaves the visitor's address in the audit log, and in Nextcloud's own log at debug level alone."""
    level = "sudo docker exec --user www-data nextcloud-aio-nextcloud php /var/www/html/occ config:system:set loglevel --type integer --value"
    machine(f"{level} 0")
    time.sleep(65)  # the longest that PHP keeps an old config.php
    for n, (server, source) in enumerate(((V4, "192.168.77.1"), (V4, "192.168.77.2"), (V6, "fd77::1"), (V6, "fd77::2"))):
        got = curl("-u", f"visita{n}:equivocada", "-o", "/dev/null", "-w", "%{http_code}", f"https://{NAME}/remote.php/dav/files/", source=source, server=server).stdout
        attempt("other.test", server, source)
        for log in ("nextcloud.log", "audit.log"):
            lines = machine(f"sudo docker exec nextcloud-aio-nextcloud grep 'Login failed.*visita{n}' /var/www/html/data/{log} | cut -c 1-3000", check=False).splitlines()
            seen = {found[1] for line in lines if (found := re.search(r'"remoteAddr":"([^"]*)"', line))}
            result(seen == {source}, f"Nextcloud's {log}, a visitor from {source}", f"HTTP {got}, remoteAddr {sorted(seen)} in {len(lines)} lines")
    machine(f"{level} 2")
    log = machine("sudo cut -d ' ' -f 1 /srv/trial/other.log | sort | uniq -c")
    result(all(a in log for a in ("192.168.77.1", "192.168.77.2", "fd77::1", "fd77::2")), "the other program's log", " ".join(log.split()))


def inside():
    ask = f"curl -sk --max-time 10 --resolve {NAME}:443:{{}} https://{NAME}/status.php"
    for where, command in (("the server at its own address", ask.format(V4)), ("the server at 127.0.0.1, as aps-conecta.sh and before.py ask", ask.format("127.0.0.1")),
                           ("Nextcloud's container, by its name", f"sudo docker exec nextcloud-aio-nextcloud curl -sk --max-time 10 https://{NAME}/status.php"),
                           ("the mastercontainer at Caddy, as suite-back.sh asks", f"sudo docker exec nextcloud-aio-mastercontainer curl -ks --max-time 10 --connect-to {NAME}:443:nextcloud-aio-caddy:443 https://{NAME}/status.php")):
        got = machine(command, check=False)
        result(None if "127.0.0.1" in where else "maintenance" in got, f"the suite's name asked from {where}", got[:120])
    got = curl("-o", "/dev/null", "-w", "%{http_code} %{redirect_url}", "--resolve", f"{NAME}:80:{V4}", f"http://{NAME}/algo")
    result(got.stdout == f"301 https://{NAME}/algo", "http:// goes to the secure address", got.stdout)


def closed():
    machine("sudo docker stop nextcloud-aio-caddy")
    time.sleep(3)
    got = {attempt(NAME, path="/status.php") for _ in range(20)}
    result(not any(map(other, got)), "with the suite's front stopped, its name never reaches the other program", str(got))
    machine("sudo docker start nextcloud-aio-caddy")
    result(until(lambda: "installed" in attempt(NAME, path="/status.php"), 240), "the front started again answers through the Entrance")


def one_gigabyte():
    """A staff member's file of 1 GiB up and down, through the Entrance and straight to Caddy as Docker published it."""
    caddy = machine("sudo docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' nextcloud-aio-caddy")
    machine(f"sudo iptables -t nat -I PREROUTING -p tcp --dport 4443 -j DNAT --to-destination {caddy}:443; sudo iptables -I DOCKER-USER -d {caddy} -p tcp --dport 443 -j ACCEPT")
    big, figures = WORK / "big", {}
    with open(big, "wb") as file:
        for _ in range(1024):
            file.write(os.urandom(1 << 20))
    login = WORK / "login"
    login.write_text(f'user = "prueba.oficina:{os.environ["TEST_PASSWORD"]}"\n')
    stat = lambda: [int(n) for n in machine("head -n 1 /proc/stat").split()[1:9]]
    own = lambda: int(machine("sudo cat /sys/fs/cgroup/system.slice/docker-$(sudo docker inspect -f '{{.Id}}' nextcloud-aio-entrance).scope/cpu.stat | head -n 1").split()[1]) / 1e6
    for n in range(3):
        for way, port in (("without it", 4443), ("through the Entrance", 443)):
            for direction, words in (("up", ("-T", str(big))), ("down", ())):
                before, mine = stat(), own()
                got = curl("-K", str(login), "--max-time", "900", "-o", "/dev/null", "-w", "%{http_code} %{time_total}", *words, f"https://{NAME}:{port}/remote.php/dav/files/prueba.oficina/big{port}")
                used = [b - a for a, b in zip(before, stat())]
                code, seconds = (got.stdout.split() or ["0", "0"])[:2]
                if code not in ("200", "201", "204"):
                    raise RuntimeError(f"{direction} {way}: HTTP {code} {got.stderr}")
                figures.setdefault(f"{direction}, {way}", []).append((float(seconds), (sum(used) - used[3] - used[4]) / 100, own() - mine))
    for what, runs in figures.items():
        middle = [sorted(column)[1] for column in zip(*runs)]
        result(None, f"1 GiB of a staff member, {what}", f"{middle[0]:.1f} s (each {', '.join(f'{r[0]:.1f}' for r in runs)}); processor time of the machine {middle[1]:.1f} s, of the Entrance {middle[2]:.2f} s")


def next_version():
    image = machine("sudo docker inspect -f '{{.Config.Image}}' nextcloud-aio-entrance")
    machine("sudo docker rename nextcloud-aio-entrance nextcloud-aio-entrance-old; sudo docker update --restart no nextcloud-aio-entrance-old")
    began = time.time()
    machine(f"sudo docker run -d --name nextcloud-aio-entrance --restart unless-stopped --network host --cap-add NET_ADMIN --cap-add NET_RAW -e NC_DOMAIN={NAME} -v nextcloud_aio_entrance:/entrance {image}")
    ended = until(lambda: machine("sudo docker inspect -f '{{.State.Status}}' nextcloud-aio-entrance-old") == "exited", 90)
    result(ended, "a new version of the Entrance took over from the old one", f"the old one ended after {time.time() - began:.0f} s")
    result("installed" in attempt(NAME, path="/status.php") and other(attempt("other.test")), "both names answer through the new one")
    machine("sudo docker rm -f nextcloud-aio-entrance-old")


def restarted():
    for asked in (web, plain):
        asked.over.set()
    reboot()
    back = until(lambda: "installed" in attempt(NAME, path="/status.php"), 600)
    result(back and other(attempt("other.test")), "the server restarted, with the other program first on 443: both answer")


print(machine("sudo docker logs nextcloud-aio-entrance 2>&1 | grep -v ' to ' | tail -40", check=False))
for step in (addresses, inside, closed, next_version, one_gigabyte, restarted):
    try:
        if step is next_version and variant == "h3":
            h3("beside the suite")
        step()
    except Exception as error:  # noqa: BLE001 the others still tell something
        result(False, step.__name__, f"stopped: {type(error).__name__} {error}"[:700])
front.stop()
late = [(time.strftime("%T", time.gmtime(b)), a) for b, a in front.bad() if first and b > first]
result(None, "to the end, restart included, the suite's name at the other program", f"{len(late)} of {len(front.asked)}, all from {late[0][0]} to {late[-1][0]}" if late else "none")
end()
