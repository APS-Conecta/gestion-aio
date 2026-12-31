# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The components: AIO's optional containers the suite runs, on through AIO's own switches; every other one is off,
HaRP among them, as no app the suite adds is an ExApp and HaRP reaches the Docker socket. Talk recording is one of them
on a server that passes the recording threshold, with no choice for the operator. After «Listo» an administrator turns
the others on and off in «Administración de la suite»: AIO's switches hold it."""

NAME = "Componentes"
NEEDS = ()
# By AIO's switch, with the name «Revisar» and the progress show.
COMPONENTS = {
    "talk": "Talk",
    "eurooffice": "Euro-Office",
    "imaginary": "Imaginary",
    "clamav": "ClamAV (antivirus)",
    "fulltextsearch": "Búsqueda de texto completo",
}
# The apps that need a component, by its switch: they are off while it is.
APPS = {
    "eurooffice": ("eurooffice",),
    "fulltextsearch": (
        "fulltextsearch",
        "fulltextsearch_elasticsearch",
        "files_fulltextsearch",
    ),
}
RECORDING = "talk-recording"  # AIO's switch for Talk's recording server
# The suite's own memory in GiB, every component on: its measured peak, 4.50 GiB (aps/bootstrap/install.sh), and the
# 640 MiB ceiling of the place search. The installer's minimum is higher, by the owner's decision (#778).
SUITE_MEMORY_GIB = 6
# The least a server needs to record Talk calls: the bootstrap's floor of cores (aps/bootstrap/install.sh; the Recording
# tests hold this to it) and the suite's own memory, plus one recording, which takes about 200% CPU and a 2 GiB browser
# (nextcloud/nextcloud-talk-recording, docs/installation.md, «Hardware requirements»). Memory in GiB, rounded as the
# bootstrap rounds it.
RECORDING_THRESHOLD = {"cpus": 4, "memory_gib": SUITE_MEMORY_GIB + 2}


def chosen(hardware):
    """The components to turn on for a server with this hardware, by AIO's switch, with the name «Revisar» shows:
    recording too if the server passes the threshold."""
    if all(hardware[key] >= least for key, least in RECORDING_THRESHOLD.items()):
        return {**COMPONENTS, RECORDING: "Grabador de Talk"}
    return COMPONENTS


def named(container):
    """A container's name as the operator reads it: a component's from «Revisar», every other one AIO's."""
    return COMPONENTS.get(
        container["id"].removeprefix("nextcloud-aio-"), container["name"]
    )


def off(context):
    """The components an administrator turned off on the server whose copy this one holds: those AIO has off."""
    if not context.restored:
        return set()
    return COMPONENTS.keys() - context.suite.components()


def apps_off(context):
    """The apps that stay off with their component."""
    return {app for component in off(context) for app in APPS.get(component, ())}


def run(context):
    context.suite.switch(chosen(context.suite.hardware()).keys() - off(context))
