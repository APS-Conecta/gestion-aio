# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Removes what the one command added to the server besides the suite (added.py): Docker, when nobody else uses it, with
its source, its folders and its group, what the wizard added for an NVIDIA card, unless another program's container has
the card, and each package that nothing else needs. Those the page runs on go once it ended
(packages.sh)."""

import added
import machine
import names

NAME = "Quitar lo que agregó la instalación"


def run(work):
    if not work.safe:
        raise machine.Stop(machine.UNSAFE)
    back = added.came_back(work)
    record = {k: v for k, v in (work.installed or {}).items() if k not in back}
    docker_back = not back.isdisjoint(names.DOCKER_PACKAGES)

    def why_docker_stays():
        if docker_back:
            return added.ANOTHER
        # removed by an earlier run of this step, when it had nothing left, Docker can no longer be asked
        if work.unused and "docker-ce" not in added.here(record):
            return ""
        return added.why_docker_stays(record, alone=True)

    stays = why_docker_stays()
    work.docker = stays or added.STUCK
    going = added.plan(record, not stays)
    if not stays and (stays := why_docker_stays()):  # it came while apt was asked
        work.docker = stays
        going = added.plan(record, False)
    now, work.last, work.needed = going
    work.going = (work.going or set()) | now
    work.unused = not stays
    # with a toolkit of the record that stays, or that somebody put back since, the runtime stays too
    if (
        stays
        and names.CARD_RUNTIME in record
        and names.CARD_TOOLKIT not in added.here(work.installed) - now
    ):
        work.attempt(added.RUNTIME, added.remove_runtime, record[names.CARD_RUNTIME])
    if now:
        work.say(f"Quitando {', '.join(sorted(now))}.")
        work.remember()
        work.attempt(added.PACKAGES, added.purge, now)
        if added.PACKAGES not in work.stayed:
            work.purged |= now
            work.remember()
    for thing, remove in added.card_files(record).items():
        work.attempt(thing, remove)
    if not stays and not added.here(record) & {*names.DOCKER_PACKAGES}:
        work.docker = ""
        for thing, remove in added.with_docker(record).items():
            work.attempt(thing, remove)
    work.say(f"Docker: {work.docker or added.GONE}")
