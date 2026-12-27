# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What both parts of the trial do on the machine."""

import subprocess
import sys
import time
from pathlib import Path

from visitors import V4, machine, result


def until(true, seconds):
    end = time.time() + seconds
    while not true():
        if time.time() > end:
            return False
        time.sleep(0.2)
    return True


def h3(when):
    done = subprocess.run([sys.executable, str(Path(__file__).with_name("h3.py")), V4, "other.test"], capture_output=True, text=True)
    return result("other " in done.stdout, f"HTTP/3 of the other program, {when}", (done.stdout or done.stderr)[-200:].strip())


def reboot():
    boot = machine("cat /proc/sys/kernel/random/boot_id")
    machine("sudo systemctl reboot", check=False)
    until(lambda: machine("cat /proc/sys/kernel/random/boot_id", check=False) not in ("", boot), 240)
    machine("card=$(ip -o -4 route show default | head -n 1 | sed 's/.* dev \\([^ ]*\\).*/\\1/'); sudo ip -6 address add fd77::10/64 dev $card nodad; sudo ip address add 192.168.77.11/24 dev $card", check=False)
