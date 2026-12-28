#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The acceptance's own 97-entrance.py, whole, on a machine with a small stand-in for the suite: its containers' names, its
answer on /status.php and its count of wrong passwords. With `acceptance`, Nginx is there first and asked all along
(neighbour.py), and the Entrance cannot start at first, as 17-install.py hinders it. With `empty-server`, Nginx arrives
in the check itself.
Usage: checks.py <acceptance | empty-server>"""

import json
import os
import runpy
import signal
import subprocess
import sys
import time
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
os.environ["MACHINE"] = f"{os.environ['RUNNER_TEMP']}/acceptance/machine"
os.environ["ADDRESS"] = "192.168.77.10"
share = os.environ["SHARE"] = sys.argv[1]
acceptance = HERE.parent / "acceptance"
sys.path[:0] = [str(acceptance)]
import neighbour

import command

ENTRANCE, CADDY = os.environ["ENTRANCE"], os.environ["CADDY"]
SUITE = "suite.test"


def machine(line, stdin=""):
    code, out = command.run(line, stdin)
    if code:
        sys.exit(f"on the machine, {line!r} failed:\n{out}")
    return out


calls = []


def occ(line):
    who = line.split()[-1]
    calls.append(who)
    return json.dumps({"attempts": calls.count(who) if who == "192.168.77.2" else 0})


browser = types.ModuleType("browser")
browser.machine, browser.occ, browser.suite_name = machine, occ, lambda: SUITE
sys.modules["browser"] = browser

CADDYFILE = """{
  auto_https off
  admin off
  servers {
    protocols h1 h2
    listener_wrappers {
      proxy_protocol {
        timeout 5s
        fallback_policy skip
      }
      tls
    }
  }
}
https://suite.test:443 {
  bind 0.0.0.0 unix//entrance/suite.sock|0222
  tls /srv/trial/suite.crt /srv/trial/suite.key
  respond `{"installed":true}`
}
"""
UNIT = """[Unit]
After=docker.service
[Service]
ExecStart=/bin/bash /srv/entrance-watch.sh
Restart=always
[Install]
WantedBy=multi-user.target
"""
machine("sudo tee /srv/machine.sh > /dev/null", (HERE / "machine.sh").read_text())
print(machine("sudo bash /srv/machine.sh docker theirs"))
machine("sudo mkdir -p /srv/trial && sudo tee /srv/trial/Caddyfile > /dev/null", CADDYFILE)
machine(
    "cd /srv/trial && sudo openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 30 -subj /CN=suite.test "
    "-keyout suite.key -out suite.crt 2> /dev/null && sudo chmod 644 suite.key"
)
machine("sudo tee /srv/entrance-watch.sh > /dev/null", (HERE / "entrance-watch.sh").read_text())
machine("sudo tee /etc/systemd/system/entrance-watch.service > /dev/null", UNIT)
idle = "--restart unless-stopped --network nextcloud-aio --entrypoint sh curlimages/curl:8.17.0 -c 'while sleep 3600; do :; done' > /dev/null"
machine(
    "sudo docker network create --opt com.docker.network.bridge.name=aps-suite nextcloud-aio > /dev/null && "
    f"sudo docker run -d --name nextcloud-aio-caddy --restart unless-stopped --network nextcloud-aio --network-alias {SUITE} "
    f"-v entrance:/entrance -v /srv/trial:/srv/trial:ro --entrypoint caddy {CADDY} run --config /srv/trial/Caddyfile > /dev/null && "
    f"sudo docker run -d --name nextcloud-aio-nextcloud {idle} && sudo docker run -d --name nextcloud-aio-mastercontainer {idle}"
)
RUN = (
    "sudo docker run -d --name nextcloud-aio-entrance --restart unless-stopped --network host --cap-add NET_ADMIN "
    f"--cap-add NET_RAW -e NC_DOMAIN={SUITE} -v entrance:/entrance {ENTRANCE} > /dev/null"
)
STATE = "sudo docker inspect -f '{{.State.Running}} {{.State.Restarting}} {{.State.Health.Status}}' nextcloud-aio-entrance"
HINDRANCE = "/etc/modprobe.d/acceptance-entrance.conf"


def suite():
    return neighbour.asked(SUITE, path="/status.php")


def hindered():
    assert "act_mirred" not in machine("cat /proc/modules")
    machine(f"echo 'install act_mirred /bin/false' | sudo tee {HINDRANCE} > /dev/null")
    machine(RUN)
    began, states = time.time(), {}
    while time.time() - began < 150:
        state = machine(STATE).strip()
        states[state] = states.get(state, 0) + 1
        time.sleep(0.2)
    print("RESULT the states of a hindered Entrance:", states)
    log = machine("sudo docker logs --tail 6 nextcloud-aio-entrance 2>&1")
    print(log)
    got = [neighbour.asked(neighbour.NAME, port) for port in (443, 80)]
    print("RESULT the web server meanwhile:", got, "and the suite's name:", suite())
    assert "does not turn packets back in" in log
    assert not [s for s in states if s.endswith("false healthy") or s.startswith("false")]
    assert set(got) == {f"otro {neighbour.VISITOR}"}
    machine(f"sudo rm {HINDRANCE}")
    began = time.time()
    while machine(STATE).strip() != "true false healthy":
        assert time.time() - began < 120
        time.sleep(0.5)
    print(f"RESULT healthy {time.time() - began:.0f} s after the hindrance went; the suite: {suite()}")
    assert "installed" in suite()


asker = None
if share == "acceptance":
    ask = [sys.executable, "-I", str(acceptance / "neighbour.py")]
    subprocess.run([*ask, "install"], check=True)
    asker = subprocess.Popen([*ask, "ask", "/tmp/web-server.json"])
    hindered()
else:
    machine(RUN)
machine("sudo systemctl daemon-reload && sudo systemctl enable --now entrance-watch")
while "installed" not in suite():
    time.sleep(1)
code = 0
try:
    runpy.run_path(str(acceptance / "checks/97-entrance.py"), run_name="__main__")
except SystemExit as ended:
    code = ended.code
    print("RESULT 97-entrance.py ended with", code)
print("RESULT 97-entrance.py ended", "red" if code else "green", flush=True)
if asker:
    asker.send_signal(signal.SIGTERM)
    code = asker.wait() or code
sys.exit(bool(code))
