# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«IA local», the suite's AI: an optional step, off by default, that the operator turns on or off on «Revisar»
whenever the wizard is open, once «Instalar» was pressed too.

On, our «ollama» community container (community-containers/ollama) runs beside Nextcloud through AIO's
community-container switch, as Caddy does, with the GPU the suite port found: an NVIDIA one through the NVIDIA Container
Toolkit, an AMD or Intel one through the DRI devices, otherwise the CPU. Ollama answers one request at a time (its
definition says so) with the Model's context, 8192 tokens, which its definition sets, under a memory cap: what the
server's memory — the least of the container's own cgroup limit, /proc/meminfo and the physical pages, so a limited
container, an LXD box among them, reads its own limit and not its host's — leaves beside the suite's own floor and the
Speech model's cap when the memory rule runs it, on a server that reaches the minimum server, 12 GiB of memory on
x86_64 with AVX2, which the step refuses below naming the minimum; the bootstrap's own 6 GiB floor stays the least for
the rest of the suite. The model, the release's pin in model.json, is pulled by its tag and kept only at its pinned
digest, and the suite builds from it, under a tag of the server alone, the model the engine answers with: as many
threads as the CPUs the suite may run on, which the engine's runner uses only when the model says so — it counts every
CPU it can see otherwise, and no limit on its container changes what it counts. Nextcloud's OpenAI-compatible connector
(integration_openai, a store app outside the Suite manifest, which the step gets through `apps.ensure`) points at
Ollama with that model and its chat endpoint on, a 900 s request timeout and max_tokens of 1000, so «IA»'s chunk size is
predictable, and the Model's thinking off, which would spend its tokens before it answers: the suite then has a
text-generation provider, and Estadística's nota appears. «IA»
(aps/provisionador/apps.json), the suite's app that works the Model, installs after the connector, and the
establishment's Cargo list, the suite's Cargo groups' ids, is written into its app config, as ia#12's contract, and
kept in step on a rerun.

The Speech model runs beside Ollama the same way, through our «speech» community container
(community-containers/speech), on a server with at least 14 GiB of memory, under its own memory cap, which the engine's
budget counts beside the suite's floor: the connector gains the speech address
(integration_openai's `stt_url`, its audio-to-text provider's own) and the model's name, so Spanish speech turns into
text on the server. Below it the step skips the container — the AI still works — and says why in the install summary.
An Upgrade applies the same rule, for the step runs again as at the install.

An upgrade of a server v1.1.0 left with «IA local» on, below the minimum server «IA» needs (the spec's Limits table),
keeps «IA local» exactly as v1.1.0 ran it and installs no «IA» piece, so Assistant keeps its provider (the owner's
ruling of 2026-11-19): the step's run below the minimum stays v1.1.0's, and «IA»'s pieces, which arrive with the
release that carries them, belong after the connector in the not-below path alone. The summary «Revisar» shows under
the choice, and the install's log, say why, naming the minimum. At or above the minimum, the upgrade's install of
«IA» records the choice in the wizard's state — the same change «Instalar» makes of the optional apps the operator
ticked (Provisionador.post_install) — for the release the server upgraded from offered no «IA» to tick: «Revisar»
shows the app the upgrade installed ticked, so every installed app is a default or a chosen one.

Off, the connector is disabled, so there is no provider, and the container stops and leaves AIO's list; its volume, with
the model, stays, and «IA» stays as installed, the manifest's own optional app. A Suite release pins Ollama's image (its
definition's image_tag) and the model by digest, and only a release moves them: AIO's nightly job restarts the container
on the same image, and nothing pulls the model again once Ollama holds it at its digest.
"""

import json
from pathlib import Path

import teams
from suite import OLLAMA, OLLAMA_URL, SPEECH, SPEECH_URL, Unreachable, threaded

from steps import DIFFERS, apps, configure, differences, until

NAME = "IA local"
NEEDS = ("start",)
MODEL = json.loads(
    (Path(__file__).resolve().parents[1] / "model.json").read_text(encoding="utf-8")
)  # tag, digest
APP = "integration_openai"  # Nextcloud's OpenAI-compatible connector, a store app
CONNECTOR = {
    "id": APP,
    "name": "Conector de la IA local",
    "source": "store",
}  # as the Suite manifest would list it
IA = "ia"  # «IA», the suite's app that works the Model, the Suite manifest's own optional app
CARGOS = (
    "cargos"  # «IA»'s app config key: the establishment's Cargo list, ia#12's contract
)
SPEECH_MODEL = "parakeet"  # the Speech model's name, as the connector sends it; the image takes any name (one model)
# The least a server needs for the Model, #162's limits table ("Minimum server"), Nextcloud's local-model figures. The
# bootstrap's own floor (aps/bootstrap/install.sh, MIN_MEMORY_GIB; the «IA local» tests hold this to it) stays the least
# for the rest of the suite, and the Model's memory cap stays the server's memory less it.
MINIMUM = {"memory_gib": 12, "x86_64": True, "avx2": True}
# The least a server needs to run the Speech model beside the suite and the Model (spec APS-Conecta/ia#53: 1.3 GiB of
# memory for it); the acceptance VM sizes itself to this floor (aps/acceptance/run.sh).
SPEECH_MEMORY_GIB = 14
# The Speech model's container's own memory cap, in GiB, which the budget counts beside the suite's floor: the
# model's 1.3 GiB (ia#53) beside its runtime, which the image's own test holds it to (aps/images/speech/test_speech.py).
SPEECH_CAP_GIB = 2
# The suite's own memory in GiB beside the AI: the bootstrap's floor (aps/bootstrap/install.sh, MIN_MEMORY_GIB; the
# «IA local» tests hold this to it), the suite's peak with every component on.
SUITE_MEMORY_GIB = 6
# The minimum server «IA» needs, the spec's Limits table (Nextcloud's local-model figures): 12 GiB of memory, a
# 64-bit x86 processor with AVX2. «IA»'s pieces — the app after the connector, the Model's settings — arrive with the
# release that carries them; this step's upgrade path below stays at v1.1.0's «IA local».
MINIMUM_SERVER_GIB = 12
WAIT = 2 * 60  # seconds Ollama may take to answer once its container started
# What «Revisar» says the server offers the model, by the GPU the suite port found.
FOUND = {
    "nvidia": "El servidor tiene una GPU NVIDIA con su NVIDIA Container Toolkit: la IA local la usará.",
    "dri": "El servidor tiene una GPU AMD o Intel: la IA local la usará.",
    None: "El servidor no tiene ninguna GPU que la IA local pueda usar: usará el procesador y responderá más "
    "lento.",
}

BELOW_MINIMUM = (
    "El servidor no alcanza el mínimo de la IA local, {} GiB de memoria y un procesador x86_64 con AVX2. "
    "Desactívela en «Revisar», o amplíe el servidor y presione «Reintentar»."
).format(MINIMUM["memory_gib"])
BELOW = (
    "El servidor tiene {} GiB de memoria y «IA» necesita al menos {} GiB: la actualización mantiene la IA local "
    "tal como está y no instala «IA»."
)
NO_SPEECH = (
    "«IA local»: el modelo de voz no se instala: el servidor tiene {} GiB de memoria y se requieren al menos "
    "{} GiB. Amplíe la memoria del servidor y presione «Reintentar» para instalarlo."
)
SILENT = "La IA local no responde. Presione «Reintentar» en unos minutos; si vuelve a ocurrir, contacte a APS Conecta."
PULLING = "«IA local»: se descarga el modelo {}; puede tardar varios minutos."
MOVED = (
    "El modelo {} que publica Ollama ya no es el que fija esta versión de APS Conecta Gestión, y la IA local no "
    "lo usa. Contacte a APS Conecta."
)
STOPPED = (
    "El contenedor de la IA local no está en ejecución. Presione «Reintentar»; si vuelve a ocurrir, contacte a "
    "APS Conecta."
)
MISSING = (
    "Ollama ya no tiene el modelo {} en la versión que fija APS Conecta Gestión. Presione «Reintentar»; si "
    "vuelve a ocurrir, contacte a APS Conecta."
)
UNBUILT = (
    "Ollama ya no tiene el modelo {} con el número de procesadores de este servidor. Presione «Reintentar»; si "
    "vuelve a ocurrir, contacte a APS Conecta."
)
STILL_ON = (
    "La IA local sigue activa aunque se desactivó en «Revisar». Presione «Reintentar»; si vuelve a ocurrir, "
    "contacte a APS Conecta."
)
DISABLED = (
    "El conector de la IA local no está activado en Nextcloud. Presione «Reintentar»; si vuelve a ocurrir, "
    "contacte a APS Conecta."
)
SPEECH_STOPPED = (
    "El contenedor del modelo de voz no está en ejecución. Presione «Reintentar»; si vuelve a ocurrir, "
    "contacte a APS Conecta."
)
SPEECH_STILL_ON = (
    "El modelo de voz sigue instalado aunque el servidor tiene {} GiB de memoria y se requieren al "
    "menos {} GiB. Presione «Reintentar»; si vuelve a ocurrir, contacte a APS Conecta."
)
IA_DISABLED = (
    "La aplicación «IA» no está activada en Nextcloud. Presione «Reintentar»; si vuelve a ocurrir, "
    "contacte a APS Conecta."
)


# The connector's request timeout and answer length, #162's limits table, so «IA»'s chunk size is predictable, and the
# Model's thinking off (the ticket's note of 2026-11-19: gemma4:e2b thinks by default and spends max_tokens before it
# answers), as the connector's llm_extra_params carries it into every chat request, with or without the Speech model.
def settings(speech):
    """What occ config:import sets on the connector: Ollama's chat endpoint and the model the suite built from the
    release's pin, with this server's CPUs as its thread count, tuned for long documents, and the Speech model's
    address and name when `speech`, the memory rule, switched it on."""
    app = {
        "url": OLLAMA_URL + "v1",
        "default_completion_model_id": threaded(MODEL["model"]),
        "chat_endpoint_enabled": "1",
        "request_timeout": "900",
        "max_tokens": "1000",
        "llm_extra_params": '{"reasoning_effort": "none"}',
    }
    if speech:
        app |= {"stt_url": SPEECH_URL + "v1", "default_stt_model_id": SPEECH_MODEL}
    return {"apps": {APP: app}}


# What v1.1.0 left the connector with — the chat endpoint and the model, none of the tuning the release that carries
# «IA» brings — which an upgrade below the minimum keeps it at, as the owner's ruling keeps «IA local» as v1.1.0 ran
# it: «IA»'s pieces belong to the not-below path alone.
KEPT = {
    "apps": {
        APP: {
            "url": OLLAMA_URL + "v1",
            "default_completion_model_id": MODEL["model"],
            "chat_endpoint_enabled": "1",
        }
    }
}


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
    return (
        APP in apps.enabled(suite)
        or ollama(suite) is not None
        or speech(suite) is not None
    )


def fits(hardware):
    """Whether the server reaches the minimum server for the Model, as the suite port reads it."""
    return (
        hardware["memory_gib"] >= MINIMUM["memory_gib"]
        and hardware["x86_64"]
        and hardware["avx2"]
    )


def cargos():
    """The establishment's Cargo list for «IA», as ia#12's contract: the suite's Cargo groups' ids, not their names,
    which a role's display name varies by centre type."""
    return sorted(teams.ROLES)


def write_cargos(suite):
    """The Cargo list into «IA»'s app config, with the command ia#12's contract names: an array-typed key."""
    suite.occ(
        "config:app:set", IA, CARGOS, "--type=array", f"--value={json.dumps(cargos())}"
    )


def cargo_differs(suite):
    """Whether Nextcloud holds the Cargo list in «IA»'s app config, as config:list answers it, in step with the
    suite's Cargo groups."""
    held = json.loads(suite.occ("config:list"))["apps"].get(IA, {}).get(CARGOS)
    return [] if held == cargos() else [DIFFERS.format(f"{IA}.{CARGOS}")]


def run(context):
    suite = context.suite
    if not context.ai:
        if APP in apps.enabled(suite):
            suite.occ("app:disable", APP)
        if ollama(suite) is not None:
            suite.switch_ollama(None)
        if speech(suite) is not None:
            suite.switch_speech(None)
        return []
    hardware = suite.hardware()
    # The owner's ruling of 2026-11-19: an upgrade of a server v1.1.0 left with «IA local» on, between the suite's
    # own floor and the minimum server, keeps «IA local» exactly as v1.1.0 ran it — this step's own memory floor,
    # cap, pin and connector — and installs no «IA» piece, so Assistant keeps its provider; the summary the operator
    # reads says why. The step's run below the minimum therefore stays v1.1.0's, and «IA»'s pieces, which arrive with
    # the release that carries them, belong after the connector in the not-below path alone.
    if (
        context.upgrade
        and SUITE_MEMORY_GIB < hardware["memory_gib"] < MINIMUM_SERVER_GIB
    ):
        context.log(BELOW.format(hardware["memory_gib"], MINIMUM_SERVER_GIB))
        # v1.1.0's «IA local» alone: the cap, the pin and the connector at the settings v1.1.0 left, no Speech model
        # — the server is below the Model's minimum — and none of «IA»'s pieces.
        suite.switch_ollama(
            {
                "gpu": suite.gpu(),
                "memory_gib": hardware["memory_gib"] - SUITE_MEMORY_GIB,
            }
        )
        models = until(lambda: held(suite), lambda found: found is not None, WAIT)
        if models is None:
            return [SILENT]
        if not pinned(models):
            context.log(PULLING.format(MODEL["model"]))
            # Ollama pulls by tag alone (it refuses a digest): once it re-tags the model, a fresh install pulls
            # another digest and stops here, MOVED, until a release moves the pin.
            suite.pull(MODEL["model"])
            if not pinned(suite.models()):
                return [MOVED.format(MODEL["model"])]
        if failed := apps.ensure(context, CONNECTOR):
            return failed
        return configure(suite, KEPT)
    if not fits(hardware):
        return [BELOW_MINIMUM]
    wanted = speech_on(hardware["memory_gib"])
    if (
        not wanted
    ):  # the AI still works: the skip is no failure, and the install summary says why
        context.log(NO_SPEECH.format(hardware["memory_gib"], SPEECH_MEMORY_GIB))
    suite.switch_ollama(
        {
            "gpu": suite.gpu(),
            "memory_gib": hardware["memory_gib"]
            - SUITE_MEMORY_GIB
            - (SPEECH_CAP_GIB if wanted else 0),
        }
    )
    suite.switch_speech({"memory_gib": SPEECH_CAP_GIB} if wanted else None)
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
    suite.derive(MODEL["model"], hardware["cpus"])
    if failed := apps.ensure(context, CONNECTOR, IA):
        return failed
    if context.upgrade and IA not in context.optional:
        # An upgrade from a release that offered no «IA» to tick: the step's install of «IA» is the operator's
        # choice, recorded in the wizard's state as post_install records the optional apps the operator ticked, so
        # «Revisar» shows the app ticked and every installed app is a default or a chosen one.
        context.choose(IA)
    write_cargos(suite)
    return configure(suite, settings(wanted)) + cargo_differs(suite)


def check(context):
    suite = context.suite
    if not context.ai:
        return [STILL_ON] if on(suite) else []
    if (ollama(suite) or {}).get("state") != "running":
        return [STOPPED]
    models = held(suite)
    if not pinned(models):
        return [MISSING.format(MODEL["model"])]
    if APP not in apps.enabled(suite):
        return [DISABLED]
    memory = suite.hardware()["memory_gib"]
    # An upgrade below the minimum server kept «IA local» as v1.1.0 ran it: the connector as v1.1.0 left it, with
    # no «IA» piece and no Speech model to demand — and no model built from the pin, for v1.1.0 built none.
    if context.upgrade and SUITE_MEMORY_GIB < memory < MINIMUM_SERVER_GIB:
        return differences(suite, KEPT)
    if threaded(MODEL["model"]) not in (models or {}):
        return [UNBUILT.format(threaded(MODEL["model"]))]
    if not apps.installed(apps.BY_ID[IA], apps.enabled(suite), apps.read_lock(context)):
        return [IA_DISABLED]
    if speech_on(memory):
        if (speech(suite) or {}).get("state") != "running":
            return [SPEECH_STOPPED]
    elif speech(suite) is not None:
        return [SPEECH_STILL_ON.format(memory, SPEECH_MEMORY_GIB)]
    return differences(suite, settings(speech_on(memory))) + cargo_differs(suite)
