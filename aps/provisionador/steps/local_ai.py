# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«IA local», the suite's AI: an optional step, off by default, that the operator turns on or off on «Revisar»
whenever the wizard is open, once «Instalar» was pressed too.

On, our «ollama» community container (community-containers/ollama) runs beside Nextcloud through AIO's
community-container switch, as Caddy does, with the GPU the suite port found: an NVIDIA one through the NVIDIA Container
Toolkit, an AMD or Intel one through the DRI devices, otherwise the CPU. Ollama answers one request at a time (its
definition says so) under a memory cap: what the server's memory leaves beside the suite's own floor. The model, the
release's pin in model.json, is pulled by its tag and kept only at its pinned digest, and Nextcloud's OpenAI-compatible
connector (integration_openai, a store app outside the Suite manifest, which the step gets through `apps.ensure`)
points at Ollama with that model and its chat endpoint on: the suite then has a text-generation provider, and
Estadística's nota appears.

The Speech model runs beside Ollama the same way, through our «speech» community container
(community-containers/speech), on a server with at least 14 GiB of memory: the connector gains the speech address
(integration_openai's `stt_url`, its audio-to-text provider's own) and the model's name, so Spanish speech turns into
text on the server. Below it the step skips the container — the AI still works — and says why in the install summary.
An Upgrade applies the same rule, for the step runs again as at the install.

Off, the connector is disabled, so there is no provider, and the container stops and leaves AIO's list; its volume, with
the model, stays. A Suite release pins Ollama's image (its definition's image_tag) and the model by digest, and only a
release moves them: AIO's nightly job restarts the container on the same image, and nothing pulls the model again once
Ollama holds it at its digest.
"""

import json
from pathlib import Path

from steps import apps, configure, differences, until
from suite import OLLAMA, OLLAMA_URL, SPEECH, SPEECH_URL, Unreachable

NAME = "IA local"
NEEDS = ("start",)
MODEL = json.loads((Path(__file__).resolve().parents[1] / "model.json").read_text(encoding="utf-8"))  # tag, digest
APP = "integration_openai"  # Nextcloud's OpenAI-compatible connector, a store app
CONNECTOR = {"id": APP, "name": "Conector de la IA local", "source": "store"}  # as the Suite manifest would list it
SPEECH_MODEL = "parakeet"  # the Speech model's name, as the connector sends it; the image takes any name (one model)
# The least a server needs to run the Speech model beside the suite and the Model (spec APS-Conecta/ia#53: 1.3 GiB of
# memory for it); the acceptance VM sizes itself to this floor (aps/acceptance/run.sh).
SPEECH_MEMORY_GIB = 14
# The suite's own memory in GiB beside the AI: the bootstrap's floor (aps/bootstrap/install.sh, MIN_MEMORY_GIB; the
# «IA local» tests hold this to it), the suite's peak with every component on.
SUITE_MEMORY_GIB = 6
WAIT = 2 * 60  # seconds Ollama may take to answer once its container started
# What «Revisar» says the server offers the model, by the GPU the suite port found.
FOUND = {"nvidia": "El servidor tiene una GPU NVIDIA con su NVIDIA Container Toolkit: la IA local la usará.",
         "dri": "El servidor tiene una GPU AMD o Intel: la IA local la usará.",
         None: "El servidor no tiene ninguna GPU que la IA local pueda usar: usará el procesador y responderá más "
               "lento."}

NO_MEMORY = ("El servidor tiene {} GiB de memoria y APS Conecta Gestión usa {} GiB: no queda memoria para la IA local. "
             "Desactívela en «Revisar», o amplíe la memoria del servidor y presione «Reintentar».")
NO_SPEECH = ("«IA local»: el modelo de voz no se instala: el servidor tiene {} GiB de memoria y se requieren al menos "
             "{} GiB. Amplíe la memoria del servidor y presione «Reintentar» para instalarlo.")
SILENT = "La IA local no responde. Presione «Reintentar» en unos minutos; si vuelve a ocurrir, contacte a APS Conecta."
PULLING = "«IA local»: se descarga el modelo {}; puede tardar varios minutos."
MOVED = ("El modelo {} que publica Ollama ya no es el que fija esta versión de APS Conecta Gestión, y la IA local no "
         "lo usa. Contacte a APS Conecta.")
STOPPED = ("El contenedor de la IA local no está en ejecución. Presione «Reintentar»; si vuelve a ocurrir, contacte a "
           "APS Conecta.")
MISSING = ("Ollama ya no tiene el modelo {} en la versión que fija APS Conecta Gestión. Presione «Reintentar»; si "
           "vuelve a ocurrir, contacte a APS Conecta.")
STILL_ON = ("La IA local sigue activa aunque se desactivó en «Revisar». Presione «Reintentar»; si vuelve a ocurrir, "
            "contacte a APS Conecta.")
DISABLED = ("El conector de la IA local no está activado en Nextcloud. Presione «Reintentar»; si vuelve a ocurrir, "
            "contacte a APS Conecta.")
SPEECH_STOPPED = ("El contenedor del modelo de voz no está en ejecución. Presione «Reintentar»; si vuelve a ocurrir, "
                  "contacte a APS Conecta.")
SPEECH_STILL_ON = ("El modelo de voz sigue instalado aunque el servidor tiene {} GiB de memoria y se requieren al "
                   "menos {} GiB. Presione «Reintentar»; si vuelve a ocurrir, contacte a APS Conecta.")


def settings(speech):
    """What occ config:import sets on the connector: Ollama's chat endpoint and the release's model, and the Speech
    model's address and name when `speech`, the memory rule, switched it on."""
    app = {"url": OLLAMA_URL + "v1", "default_completion_model_id": MODEL["model"], "chat_endpoint_enabled": "1"}
    if speech:
        app |= {"stt_url": SPEECH_URL + "v1", "default_stt_model_id": SPEECH_MODEL}
    return {"apps": {APP: app}}


def held(suite):
    """The models Ollama holds, each tag's digest; None while it does not answer."""
    try:
        return suite.models()
    except Unreachable:
        return None


def pinned(models):
    return (models or {}).get(MODEL["model"]) == MODEL["digest"]


def ollama(suite):
    """Ollama's container as AIO lists it, or None when AIO does not run it."""
    return next((c for c in suite.containers() if c["id"] == OLLAMA), None)


def speech(suite):
    """The Speech model's container as AIO lists it, or None when AIO does not run it."""
    return next((c for c in suite.containers() if c["id"] == SPEECH), None)


def speech_on(memory_gib):
    """Whether the memory rule runs the Speech model: a server with this much memory, in GiB, can afford it beside
    the suite and the Model."""
    return memory_gib >= SPEECH_MEMORY_GIB


def on(suite):
    """Whether any part of the AI is on: the connector, Ollama's container or the Speech model's."""
    return APP in apps.enabled(suite) or ollama(suite) is not None or speech(suite) is not None


def run(context):
    suite = context.suite
    if not context.ai:
        if APP in apps.enabled(suite):
            suite.occ("app:disable", APP)
        if ollama(suite) is not None:
            suite.switch_ollama(None)
        if speech(suite) is not None:
            suite.switch_speech(False)
        return []
    memory = suite.hardware()["memory_gib"]
    if memory <= SUITE_MEMORY_GIB:
        return [NO_MEMORY.format(memory, SUITE_MEMORY_GIB)]
    wanted = speech_on(memory)
    if not wanted:  # the AI still works: the skip is no failure, and the install summary says why
        context.log(NO_SPEECH.format(memory, SPEECH_MEMORY_GIB))
    suite.switch_ollama({"gpu": suite.gpu(), "memory_gib": memory - SUITE_MEMORY_GIB})
    suite.switch_speech(wanted)
    models = until(lambda: held(suite), lambda found: found is not None, WAIT)
    if models is None:
        return [SILENT]
    if not pinned(models):
        context.log(PULLING.format(MODEL["model"]))
        # Ollama pulls by tag alone (it refuses a digest): once it re-tags the model, a fresh install pulls another
        # digest and stops here, MOVED, until a release moves the pin.
        suite.pull(MODEL["model"])
        if not pinned(suite.models()):
            return [MOVED.format(MODEL["model"])]
    if failed := apps.ensure(context, CONNECTOR):
        return failed
    return configure(suite, settings(wanted))


def check(context):
    suite = context.suite
    if not context.ai:
        return [STILL_ON] if on(suite) else []
    if (ollama(suite) or {}).get("state") != "running":
        return [STOPPED]
    if not pinned(held(suite)):
        return [MISSING.format(MODEL["model"])]
    if APP not in apps.enabled(suite):
        return [DISABLED]
    memory = suite.hardware()["memory_gib"]
    if speech_on(memory):
        if (speech(suite) or {}).get("state") != "running":
            return [SPEECH_STOPPED]
    elif speech(suite) is not None:
        return [SPEECH_STILL_ON.format(memory, SPEECH_MEMORY_GIB)]
    return differences(suite, settings(speech_on(memory)))
