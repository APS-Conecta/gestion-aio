# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The suite's front, kept up while the rest is stopped, tells the staff that the suite was closed
(aps/images/caddy/maintenance.html). A process of the uninstall holds that state inside the front, in the memory of its
container: it goes when the uninstall lets it go or ends, however it ends, and with any restart of the container or the
server, so a suite that is open again never has it. Nothing that fails here stops the uninstall."""

import contextlib
import select
import subprocess

import machine
import suite

CONTAINER = "nextcloud-aio-caddy"
SECONDS = 30  # what the front may take to answer
# A front of a release without that page has no such link (aps/images/caddy/Dockerfile).
HOLD = """state=/maintenance/aps-closed.json
[ -L "$state" ] || exit 0
trap 'rm -f "$(readlink "$state")"' EXIT
echo '{"state":"closed"}' > "$state" && echo held && cat > /dev/null"""


def tell(work):
    """Whether the front has the state, which `work.front` then holds until its input is closed."""
    work.front = subprocess.Popen(
        [*suite.exec_prefix(CONTAINER, True), "sh", "-c", HOLD],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    answers, _, _ = select.select([work.front.stdout], [], [], SECONDS)
    if answers and work.front.stdout.readline().strip() == "held":
        return True
    work.front.kill()
    let_go(work)
    return False


def let_go(work):
    holder, work.front = work.front, None
    if holder:
        try:
            holder.communicate(timeout=SECONDS)
        except subprocess.TimeoutExpired:
            holder.kill()  # with its input closed, the state goes once Docker answers


def stay(work):
    """The front again, with its state, when AIO's backup stopped it: it does when the front's image has a newer one."""
    if not work.front:
        return
    with contextlib.suppress(suite.Unreachable):
        if CONTAINER in machine.listed("ps", "--format", "{{.Names}}"):
            return
        let_go(work)
        work.undo(machine.docker, "start", CONTAINER)
        machine.docker("start", CONTAINER)
        tell(work)
