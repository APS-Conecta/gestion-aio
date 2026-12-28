# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«sudo aps-conecta» as a person runs it on the machine: the checks type its answers and read what it says. And what a check
does to the machine around it: its internet cut, its power cut, a disk connected."""

import contextlib
import json
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

COMMAND = "sudo aps-conecta"
DISCO = f"{COMMAND} disco"
MASTER = "nextcloud-aio-mastercontainer"
PAGE = (
    "aps-conecta-page"  # the container «sudo aps-conecta abrir» opens AIO's page from
)

# The runner is the VM's router and DNS (run.sh): dropping what it forwards and its DNS cuts the server's internet and
# leaves the shared network the checks use.
CUT = (
    ["FORWARD", "-i", "aps0", "-j", "DROP"],
    ["INPUT", "-i", "aps0", "-p", "udp", "--dport", "53", "-j", "DROP"],
)
BOOT_ID = "/proc/sys/kernel/random/boot_id"  # new at every boot
DISK_SIZE = 20 * 10**9  # bytes of each disk connected, sparse on the runner
SEEN_WITHIN = 60  # seconds for the machine to list a disk just connected
BACK = 15 * 60  # seconds the machine, then the suite, may take to answer again


@contextlib.contextmanager
def internet_cut():
    for rule in CUT:
        subprocess.run(["sudo", "iptables", "-I", *rule], check=True)
    try:
        if run("curl --max-time 10 -sS https://ghcr.io/v2/")[0] == 0:
            sys.exit("the server still reaches the internet")
        yield
    finally:
        for rule in CUT:
            subprocess.run(["sudo", "iptables", "-D", *rule], check=True)


def tell_qemu(*commands):
    """Each (command, arguments) in order, over the VM's control socket."""
    host, port = os.environ["QMP"].split(":")
    with (
        socket.create_connection((host, int(port)), timeout=30) as control,
        control.makefile("rw") as qmp,
    ):
        for command, arguments in (("qmp_capabilities", {}), *commands):
            qmp.write(json.dumps({"execute": command, "arguments": arguments}) + "\n")
            qmp.flush()
            answer = {}
            while not {"return", "error"} & answer.keys():  # greeting, events
                answer = json.loads(qmp.readline())
            if "error" in answer:
                sys.exit(f"QEMU refused {command}: {answer['error']}")


def connect(serial):
    """A blank disk with that serial number connected to the running machine: its name there."""
    image = Path(os.environ["RUNNER_TEMP"], f"{serial}.img")
    with image.open("wb") as disk:
        disk.truncate(DISK_SIZE)
    file = {"driver": "file", "filename": str(image)}
    drive = {"driver": "raw", "node-name": serial, "file": file}
    device = {"driver": "virtio-blk-pci", "drive": serial, "serial": serial}
    tell_qemu(("blockdev-add", drive), ("device_add", device))
    deadline = time.monotonic() + SEEN_WITHIN
    while time.monotonic() < deadline:
        for line in run("lsblk --nodeps --noheadings --output NAME,SERIAL")[
            1
        ].splitlines():
            if line.split()[1:] == [serial]:
                return line.split()[0]
        time.sleep(2)
    sys.exit(f"the machine does not list the disk {serial}")


def boot_id():
    return run(f"cat {BOOT_ID}")[1].strip()


def rebooted(before):
    """Whether the machine runs a new boot, not the one `before`, and its Docker, if it has one, answers."""
    code, out = run(
        f"cat {BOOT_ID} && {{ ! command -v docker > /dev/null || sudo docker info > /dev/null; }}"
    )
    return code == 0 and out.strip() != before


def reboot():
    """The machine rebooted, and its Docker, if it has one, answers."""
    before = boot_id()
    run("sudo systemctl reboot")
    until(lambda: rebooted(before), "The machine, rebooted, with Docker,")


def power_cut():
    """The machine loses its power, with what it had not written yet, and starts again; its Docker, if it has one,
    answers."""
    before = boot_id()
    tell_qemu(("system_reset", {}))
    until(lambda: rebooted(before), "The machine, after its power cut, with Docker,")


def until(answers, what):
    deadline = time.monotonic() + BACK
    while not answers():
        if time.monotonic() > deadline:
            sys.exit(
                f"{what} did not come back within {BACK // 60} minutes of the reboot"
            )
        time.sleep(10)


def until_back():
    """Waits until the suite answers after AIO's nightly job, before the next check asks for it."""
    code, out = run(
        f"timeout 600 sh -c 'until echo n | {COMMAND} > /dev/null; do sleep 10; done'"
    )
    if code:
        sys.exit(f"the suite does not answer 10 minutes after the nightly job: {out}")


def copies(folder):
    """Every file of the backup's copies in the folder on the machine, with its checksum."""
    code, found = run(f"sudo find {folder}/borg -type f -exec sha256sum {{}} + | sort")
    if code or not found or "sha256sum:" in found or "find:" in found:
        sys.exit(f"the copies in {folder} cannot be read")
    return found


def run(command, answer=""):
    """The exit code and the output of one command line on the machine."""
    r = subprocess.run(
        [os.environ["MACHINE"], command],
        input=answer,
        capture_output=True,
        text=True,
        check=False,
    )
    return r.returncode, r.stdout + r.stderr


def expect(code, out, wanted, *said):
    print(out)
    if code != wanted or any(s not in out for s in said):
        sys.exit(f"exit {code}, not {wanted}, or missing from the output: {said}")


@contextlib.contextmanager
def nextcloud_updating():
    """A process of Nextcloud's container that is named as the log of its own update, ten minutes at most."""
    inside = "sudo docker exec {} nextcloud-aio-nextcloud {}"
    code, out = run(
        inside.format(
            "--detach", "timeout 600 tail -f /dev/null /var/www/html/data/update.log"
        )
    )
    expect(code, out, 0)
    try:
        yield
    finally:
        run(inside.format("", "pkill -f /data/update.log"))


def redacted(text):
    """`text` with a placeholder in place of what each link in it holds after its host: the secret of «abrir»."""
    return re.sub(r"(https://[^/\s]+/)\S+", r"\1<secret>", text)


def open_page():
    """The links «sudo aps-conecta abrir» prints, by their host, whole; what it said is printed without their secret."""
    code, out = run(f"{COMMAND} abrir")
    links = [urlsplit(link) for link in re.findall(r"https://\S+", out)]
    said = "La página de AIO está abierta por 30 minutos."
    expect(code, redacted(out), 0, said)
    return {link.hostname: link for link in links}


def visit(page, link):
    """Opens one of those links in a browser's page. The browser's error names the address, so a failure is told
    without the secret."""
    try:
        page.goto(urlunsplit(link))
    except Exception as error:  # noqa: BLE001 its message carries the link
        raise SystemExit(f"the link did not open: {redacted(str(error))}") from None


def enter(page, link, passphrase):
    """Opens one of those links and signs in to AIO's page with the passphrase."""
    visit(page, link)
    page.fill("#master-password", passphrase)
    page.click("input[type=submit]")
    page.wait_for_url("**/containers", timeout=60_000)
    page.wait_for_selector("h1")


def answers_at(port):
    """Whether anything on the machine takes a connection from the runner at `port`."""
    try:
        socket.create_connection((os.environ["ADDRESS"], port), timeout=10).close()
    except OSError:
        return False
    return True
