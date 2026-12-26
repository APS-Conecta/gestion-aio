# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«IA», the suite's AI: an optional step, off by default, that the operator turns on or off on «Revisar»
whenever the wizard is open, once «Instalar» was pressed too. One choice carries every piece: the engine, the Model,
the Speech model when the server's memory allows it, the reader, the connector and the «IA» app, which the step installs
after the connector — an own app the Suite manifest no longer lists, for the step alone owns it, as it owns the engine:
no state shows the app installed while the choice is off.

On, our «ollama» community container (community-containers/ollama) runs beside Nextcloud through AIO's
community-container switch, as Caddy does, with the dedicated GPU the suite port found: an NVIDIA one through the NVIDIA
Container Toolkit, an AMD or Intel one through the DRI devices, otherwise, integrated graphics too, the CPU. One image
serves them all, and Ollama decides whether it can use the GPU: the step asks it once the Model is loaded, and the log
at «Listo» says where the Model runs. Ollama answers one request at a time (its
definition says so) with the Model's context, 8192 tokens, which its definition sets, under a memory cap: what the
server's memory — the least of the container's own cgroup limit, /proc/meminfo and the physical pages, so a limited
container, an LXD box among them, reads its own limit and not its host's — leaves beside the suite's own floor and the
Speech model's cap when the memory rule runs it, on a server that reaches the minimum server, 12 GiB of memory on
x86_64 with AVX2, which the step refuses below naming the minimum; the bootstrap's own 6 GiB floor stays the least for
the rest of the suite. The Model is one of the release's Model list in model.json, fitted to this server: the
operator's pick of the ones «Revisar» offers — the fit rule's, which budgets speech first — or the preselected one,
E2B on every server, for APS Conecta has run no Model on a graphics card; one that only a GPU runs gives way when Ollama
does not use the GPU. It is pulled by its tag and kept only at its pinned digest, and the suite builds from it, under a
tag of the server alone, the model the engine answers with: as many threads as the CPUs the suite may run on, which the
engine's runner uses only when the model says so — it counts every CPU it can see otherwise, and no limit on its
container changes what it counts. Nextcloud's OpenAI-compatible connector
(integration_openai, a store app outside the Suite manifest, which the suite app installs when «IA» is on as «Instalar» is
pressed, and this step when it is turned on later) points at
Ollama with that model and its chat endpoint on, a 900 s request timeout and max_tokens of 1000, so «IA»'s chunk size is
predictable, and the Model's own connector settings, such as its thinking off, which would spend its tokens before it
answers: the suite then has a
text-generation provider, and Estadística's nota appears. Then «IA», the suite's app that works the Model, installs,
and the establishment's Cargo list, the suite's Cargo groups' ids, is written into its app config, as ia#12's contract,
and kept in step on a rerun.

At every run «IA»'s app config also gets the «IA» contract (CONTEXT.md), and the connector's Model, which an admin may
choose on «IA»'s page, is kept while the server can run it, also once the Model list no longer carries it: the contract
then says so. When the server cannot, the preselected one takes its place once it answers, and the old one goes.

The Speech model runs beside Ollama the same way, through our «speech» community container
(community-containers/speech), on a server with at least 14 GiB of memory, under its own memory cap, which the engine's
budget counts beside the suite's floor: the connector gains the speech address
(integration_openai's `stt_url`, its audio-to-text provider's own) and the model's name, so Spanish speech turns into
text on the server. Below it the step skips the container — the AI still works — and says why in the install summary.
An Upgrade applies the same rule, for the step runs again as at the install.

The reader, which turns a file into passages for «Buscar en documentos», runs beside them wherever «IA» does, through
our «reader» community container (community-containers/reader): two containers, whose address goes into «IA»'s app
config, and which leave with it. The fit rule counts their 1 GiB for every Model but the one in use, which no update
changes; so the engine's cap, which a Model must fit under, does not.

The embedding model, which makes «Buscar en documentos»'s vectors and is never offered as a Model, runs in the same
engine where its memory fits beside all of that: `embeds` decides it once the Model is settled, so it changes neither
the Models offered nor the one chosen. The engine then keeps both loaded, each answering one request at a time, under
the same cap, whose room `embeds` counted, and «IA»'s app config says where to ask it.
Without room, or while its download fails, the engine keeps one Model loaded, the install summary says so, and «IA»
searches by words alone.

An upgrade of a server the previous release left with the AI on, below the minimum server «IA» needs (the spec's
Limits table), keeps the engine exactly as the previous release ran it and installs no app beside it (the owner's
ruling of 2026-11-19): the step's run below the minimum stays the previous release's, and the app, which arrives with
the release that carries it, belongs after the connector in the not-below path alone. The summary «Revisar» shows under
the choice, and the install's log, say why, naming the minimum. At or above the minimum the upgrade installs the app
under the choice the wizard's state already holds — the row the operator ticked is the record, and every installed app
stays a default or a chosen one.

At each boot `fit_model` applies the same rule to the Model in use, for a server that lost its graphics card between two
runs of the step: the preselected Model takes the place of one that only the card could hold.

Off, the connector and the app are disabled — the app keeps its data — and the engine's and the Speech model's
containers stop and leave AIO's list; Ollama's volume, with the model, stays. A Suite release pins Ollama's image (its
definition's image_tag) and every Model of its list by digest, and only a release moves them: AIO's nightly job
restarts the container on the same image, and nothing pulls the model again once Ollama holds it at its digest.
"""

import contextlib
import json
import time
from pathlib import Path

import apps
import teams
from suite import (
    IA_READER,
    IA_READER_PARSER,
    IA_READER_URL,
    OLLAMA,
    OLLAMA_URL,
    SPEECH,
    SPEECH_URL,
    Unreachable,
    delegated,
    threaded,
)

from steps import DIFFERS, configure, differences, until

NAME = "IA"
NEEDS = ("start", "suite_steps")  # the jefaturas' group administers «IA»
LISTED = json.loads(
    (Path(__file__).resolve().parents[1] / "model.json").read_text(encoding="utf-8")
)
MODELS = [
    model for model in LISTED if not model.get("embedding")
]  # the release's Model list, each entry: its name, tag, digest, download size, memory need — from its published
# requirements — where it runs, CPU and GPU or GPU only, and its connector settings
(EMBEDDING,) = (
    model for model in LISTED if model.get("embedding")
)  # the embedding model, which no one picks: it writes nothing
APP = "integration_openai"  # Nextcloud's OpenAI-compatible connector, a store app


EMBEDDINGS = "embeddings"  # «IA»'s app config key: where it asks for vectors
SERVED = {"url": OLLAMA_URL, "model": EMBEDDING["model"]}  # what the key holds then


def entry(tag):
    """The Model of the list by its tag; None when the list carries none such."""
    return next((model for model in MODELS if model["model"] == tag), None)


E2B = entry(
    "gemma4:e2b"
)  # the Model v1.1.0 pinned, which its keep path below the minimum serves, and the
# smallest, whose answers arrive in time on a CPU: «Revisar» preselects it on every server
CONNECTOR = {
    "id": APP,
    "name": "Conector de la IA",
    "source": "store",
}  # as the Suite manifest would list it
IA = "ia"  # «IA», the suite's app that works the Model, which this step installs and owns
IA_APP = {
    "id": IA,
    "name": "IA",
    "source": "own",
    "repo": "APS-Conecta/ia",
}  # as the Suite manifest would list it, for the app left the manifest for this step
CARGOS = (
    "cargos"  # «IA»'s app config key: the establishment's Cargo list, ia#12's contract
)
ESCRIBA_TEAMS = "escriba_teams"  # «IA»'s app config keys: the shared destinations, ia#160's contract
ESCRIBA_MANAGERS = "escriba_managers"
ADMINISTRATION = "OCA\\Ia\\Settings\\Admin"  # «IA»'s administration class, which the jefaturas' group is delegated
SPEECH_MODEL = "parakeet"  # the Speech model's name, as the connector sends it; the image takes any name (one model)
# The least a server needs for the Model, #162's limits table ("Minimum server"), Nextcloud's local-model figures. The
# bootstrap's own floor (aps/bootstrap/install.sh, MIN_MEMORY_GIB; the «IA» tests hold this to it) stays the least
# for the rest of the suite, and the Model's memory cap stays the server's memory less it.
MINIMUM = {"memory_gib": 12, "x86_64": True, "avx2": True}
# The least a server needs to run the Speech model beside the suite and the Model (spec APS-Conecta/ia#53: 1.3 GiB of
# memory for it); the acceptance VM sizes itself to this floor (aps/acceptance/run.sh).
SPEECH_MEMORY_GIB = 14
# The Speech model's container's own memory cap, in GiB, which the budget counts beside the suite's floor: the
# model's 1.3 GiB (ia#53) beside its runtime, which the image's own test holds it to (aps/images/speech/test_speech.py).
SPEECH_CAP_GIB = 2
# The memory caps of the reader's two containers together, in GiB, which community-containers/reader sets (the «IA»
# tests hold this to it).
READER_CAP_GIB = 1
# The suite's own memory in GiB beside the AI: the bootstrap's floor (aps/bootstrap/install.sh, MIN_MEMORY_GIB; the
# «IA» tests hold this to it), the suite's peak with every component on.
SUITE_MEMORY_GIB = 6
# The engine's own room on the system disk, in GB, the floors' 25% counted: Ollama's image (its pinned digest's
# layers, about 4 GB) and two of ours, the Speech model's (about 1.5 GB) and the reader's (about 0.4 GB). The chosen
# Model's download adds to it, from the list, beside the program floor the disk check counts.
ENGINE_GB = 7.5
# The minimum server «IA» needs, the spec's Limits table (Nextcloud's local-model figures): 12 GiB of memory, a
# 64-bit x86 processor with AVX2. The app — the piece of «IA» the manifest once offered — belongs to the release that
# carries it; this step's upgrade path below stays the previous release's.
MINIMUM_SERVER_GIB = 12
READS = dict.fromkeys(
    (IA_READER, IA_READER_PARSER), "running"
)  # both, or it reads nothing
WAIT = 2 * 60  # seconds Ollama may take to answer once its container started
# What «Revisar» says the server offers the model, by the vendor of the GPU the suite port found.
FOUND = {
    "nvidia": "El servidor tiene una GPU NVIDIA con su NVIDIA Container Toolkit: «IA» intentará usarla y, si no puede, "
    "usará el procesador.",
    "amd": "El servidor tiene una GPU AMD (sin probar): «IA» intentará usarla y, si no puede, usará el procesador.",
    "intel": "El servidor tiene una GPU Intel (sin probar): «IA» intentará usarla y, si no puede, usará el procesador.",
    "nvidia-unready": "El servidor tiene una GPU NVIDIA, pero le falta su controlador o el NVIDIA Container Toolkit: "
    "sin eso, «IA» puede quedar en el procesador y responder más lento.",
    None: "El servidor no tiene ninguna GPU que «IA» pueda usar: usará el procesador y responderá más lento.",
}

# What «Revisar» says of each Model but E2B on a server with a card, until a real card has run it (#538).
UNTESTED = "APS Conecta no lo ha probado en una tarjeta gráfica."

TOO_SMALL = (
    "El servidor no alcanza el mínimo de «IA», {} GiB de memoria y un procesador x86_64 con AVX2."
).format(MINIMUM["memory_gib"])
BELOW_MINIMUM = (
    TOO_SMALL
    + " Desactívala en «Revisar», o amplía el servidor y presiona «Reintentar»."
)
BELOW = (
    "El servidor tiene {} GiB de memoria y «IA» necesita al menos {} GiB: la actualización mantiene el motor tal "
    "como la versión anterior lo dejó y no instala la aplicación «IA»."
)
NO_SPEECH = (
    "«IA»: el modelo de voz no se instala: el servidor tiene {} GiB de memoria y se requieren al menos "
    "{} GiB. Amplía la memoria del servidor y presiona «Reintentar» para instalarlo."
)
SPEECH_YES = "El modelo de voz se instalará."
SPEECH_NO = "El modelo de voz no se instalará: el servidor tiene {} GiB de memoria y se requieren al menos {} GiB."
NO_VECTORS = (
    "«IA»: «Buscar en documentos» busca solo por palabras: no hay memoria suficiente para el modelo que busca por "
    "significado."
)
VECTORS_FAILED = (
    "«IA»: «Buscar en documentos» busca solo por palabras: no se pudo obtener el modelo {}, que busca por "
    "significado. La próxima actualización lo intentará de nuevo."
)
SILENT = "«IA» no responde. Presiona «Reintentar» en unos minutos; si vuelve a ocurrir, contacta a APS Conecta."
PULLING = "«IA»: se descarga el modelo {}; puede tardar varios minutos."
GIVEN_WAY = "«IA»: este servidor ya no puede usar el modelo {}: pasa a usar {}."
PULLED = "«IA»: descarga del modelo {}: {} %."
PULL_RETRY = "«IA»: la descarga del modelo {} se cortó; se reintenta."
SWITCH_RETRY = "«IA»: la descarga de su contenedor se cortó; se reintenta."
PULL_TRIES = 5  # attempts at a model's download before the step fails
PULL_PAUSE = 30  # seconds between two attempts
PULL_STEP = 10  # percent between two lines of the download's progress
MOVED = (
    "El modelo {} que publica Ollama ya no es el que fija esta versión de APS Conecta Gestión, y «IA» no "
    "lo usa. Contacta a APS Conecta."
)
STOPPED = (
    "El contenedor de «IA» no está en ejecución. Presiona «Reintentar»; si vuelve a ocurrir, contacta a APS "
    "Conecta."
)
MISSING = (
    "Ollama ya no tiene el modelo {} en la versión que fija APS Conecta Gestión. Presiona «Reintentar»; si "
    "vuelve a ocurrir, contacta a APS Conecta."
)
UNBUILT = (
    "Ollama ya no tiene el modelo {} con el número de procesadores de este servidor. Presiona «Reintentar»; si "
    "vuelve a ocurrir, contacta a APS Conecta."
)
STILL_ON = (
    "«IA» sigue activa aunque se desactivó en «Revisar». Presiona «Reintentar»; si vuelve a ocurrir, contacta a "
    "APS Conecta."
)
DISABLED = (
    "El conector de «IA» no está activado en Nextcloud. Presiona «Reintentar»; si vuelve a ocurrir, contacta a "
    "APS Conecta."
)
SPEECH_STOPPED = (
    "El contenedor del modelo de voz no está en ejecución. Presiona «Reintentar»; si vuelve a ocurrir, "
    "contacta a APS Conecta."
)
SPEECH_STILL_ON = (
    "El modelo de voz sigue instalado aunque el servidor tiene {} GiB de memoria y se requieren al "
    "menos {} GiB. Presiona «Reintentar»; si vuelve a ocurrir, contacta a APS Conecta."
)
READER_STOPPED = (
    "El lector de documentos de «IA» no está en ejecución. Presiona «Reintentar»; si vuelve a ocurrir, "
    "contacta a APS Conecta."
)
IA_DISABLED = (
    "La aplicación «IA» no está activada en Nextcloud. Presiona «Reintentar»; si vuelve a ocurrir, "
    "contacta a APS Conecta."
)
UNDELEGATED = "Las jefaturas no pueden administrar «IA». Presiona «Reintentar»; si vuelve a ocurrir, contacta a APS Conecta."
READY = "«IA»: el modelo {} y el modelo de voz quedaron listos."
READY_WITHOUT_SPEECH = "«IA»: el modelo {} quedó listo; el modelo de voz no corre."
# Where the Model runs, by how much of it Ollama has on the GPU; None when it does not say.
PLACES = {
    "all": "«IA»: el modelo corre en la tarjeta gráfica.",
    "part": "«IA»: el modelo corre en parte en la tarjeta gráfica y en parte en el procesador.",
    "none": "«IA»: el modelo corre en el procesador.",
    None: "«IA»: no se pudo comprobar si el modelo corre en la tarjeta gráfica o en el procesador.",
}
UNUSED_GPU = "«IA»: el modelo {} necesita la tarjeta gráfica y el motor no logra usarla: queda el modelo {}."
# What follows it for a Model of the list alone: «IA» offers no other.
USE_THE_GPU = " Para usar el primero, actualiza el controlador de la tarjeta y elígelo en la administración de «IA»."
# What the administrators are told at a boot whose server cannot run the Model in use, and what follows it when the one
# that takes its place is still to be downloaded.
REFITTED = "«IA» cambia de modelo"
REFITTED_WHY = (
    "El servidor no encuentra una tarjeta gráfica que «IA» pueda usar, y el modelo {} la necesita. «IA» pasa a usar {}, "
    "que corre en el procesador. Si la tarjeta vuelve, puedes elegir otro modelo en la administración de «IA»."
)
TO_DOWNLOAD = (
    " Primero debe descargar el modelo nuevo de internet ({} GB). Hasta entonces «IA» puede responder muy lento o no "
    "responder."
)


def model_settings(model):
    """The connector settings of the Model's own: thinking off, or it spends max_tokens before it answers."""
    return (
        {}
        if model["thinking"]
        else {"llm_extra_params": '{"reasoning_effort": "none"}'}
    )


# The connector's request timeout and answer length, #162's limits table, so «IA»'s chunk size is predictable, and the
# Model's thinking off (the ticket's note of 2026-11-19: gemma4:e2b thinks by default and spends max_tokens before it
# answers), as the connector's llm_extra_params carries it into every chat request, with or without the Speech model.
def settings(model, speech):
    """What occ config:import sets on the connector: Ollama's chat endpoint and the model the suite built from
    the chosen Model's pin, with this server's CPUs as its thread count, tuned for long documents, the Model's own
    connector settings, and the Speech model's
    address and name when `speech`, the memory rule, switched it on."""
    app = {
        "url": OLLAMA_URL + "v1",
        "default_completion_model_id": threaded(model["model"]),
        "chat_endpoint_enabled": "1",
        "request_timeout": "900",
        "max_tokens": "1000",
    }
    app |= model_settings(model)
    if speech:
        app |= {"stt_url": SPEECH_URL + "v1", "default_stt_model_id": SPEECH_MODEL}
    return {"apps": {APP: app}}


# What v1.1.0 left the connector with — the chat endpoint and the model, none of the tuning the release that carries
# «IA» brings — which an upgrade below the minimum keeps it at, as the owner's ruling keeps the engine as v1.1.0 ran
# it: the app belongs to the not-below path alone. The model it names is E2B, v1.1.0's pin, still the list's first.
KEPT = {
    "apps": {
        APP: {
            "url": OLLAMA_URL + "v1",
            "default_completion_model_id": E2B["model"],
            "chat_endpoint_enabled": "1",
        }
    }
}


def retried(context, attempt, again):
    """What `attempt` returns; an Unreachable one is tried again after PULL_PAUSE seconds, PULL_TRIES attempts in all,
    with `again` in the log, and the last failure ends the step."""
    for number in range(PULL_TRIES):
        try:
            return attempt()
        except Unreachable:
            if number == PULL_TRIES - 1:
                raise
            context.log(again)
            time.sleep(PULL_PAUSE)


def download(context, model):
    """Ollama pulls the model, a line in the log at each PULL_STEP percent; a cut download is tried again."""
    tag, size = model["model"], model["download_gb"] * 10**9
    context.log(PULLING.format(tag))

    def pull():
        shown = 0

        def progress(held):
            nonlocal shown
            percent = min(100, int(held * 100 / size))
            if (bucket := percent // PULL_STEP * PULL_STEP) not in (0, shown):
                shown = bucket
                context.log(PULLED.format(tag, shown))

        return context.suite.pull(tag, progress)

    return retried(context, pull, PULL_RETRY.format(tag))


def start(context, settings):
    """«IA»'s container on: AIO pulls its image, and a pull cut short is tried again."""
    retried(context, lambda: context.suite.switch_ollama(settings), SWITCH_RETRY)


def held(suite):
    """The models Ollama holds, each tag's digest; None while it does not answer."""
    try:
        return suite.models()
    except Unreachable:
        return None


def pinned(models, model):
    """Whether Ollama holds the Model at the digest the release pins."""
    return (models or {}).get(model["model"]) == model["digest"]


def ollama(suite):
    """Ollama's container as AIO lists it, or None when AIO does not run it."""
    return next((c for c in suite.containers() if c["id"] == OLLAMA), None)


def speech(suite):
    """The Speech model's container as AIO lists it, or None when AIO does not run it."""
    return next((c for c in suite.containers() if c["id"] == SPEECH), None)


def reader(suite):
    """The state of each of the reader's containers AIO lists, by its id."""
    return {
        c["id"]: c["state"]
        for c in suite.containers()
        if c["id"] in (IA_READER, IA_READER_PARSER)
    }


def speech_on(memory_gib):
    """Whether the memory rule runs the Speech model: a server with this much memory, in GiB, can afford it beside
    the suite and the Model."""
    return memory_gib >= SPEECH_MEMORY_GIB


def on(suite):
    """Whether any part of «IA» is on: the app, the connector or one of its containers."""
    enabled = apps.enabled(suite)
    return (
        IA in enabled
        or APP in enabled
        or ollama(suite) is not None
        or speech(suite) is not None
        or bool(reader(suite))
    )


def fits(hardware):
    """Whether the server reaches the minimum server for the Model, as the suite port reads it."""
    return (
        hardware["memory_gib"] >= MINIMUM["memory_gib"]
        and hardware["x86_64"]
        and hardware["avx2"]
    )


def vendor(gpu):
    """The vendor of the GPU the suite port found, or None with none."""
    return gpu and gpu["vendor"]


def without_gpu(gpu):
    """Whether the suite gives the engine no GPU: there is none, or an NVIDIA one lacks its driver or toolkit."""
    return vendor(gpu) in (None, "nvidia-unready")


def gpu_holds(gpu, need):
    """Whether the GPU's own memory holds a Model that needs `need` GiB."""
    return gpu is not None and need <= gpu["memory_gib"]


def room_for(hardware, gpu, need, gpu_only=False, used=False):
    """Whether a Model that needs `need` GiB fits. In the server's memory, unless it is for a GPU alone, speech
    budgeted first: beside the suite's floor, the Speech model's cap, counted whenever the memory rule runs it, and
    the reader's, but for the Model in use, `used`, which the reader's arrival never replaces. Or in the GPU's memory,
    on a server that reaches the minimum, which holds the suite, speech and the reader."""
    speech = SPEECH_CAP_GIB if speech_on(hardware["memory_gib"]) else 0
    reader = 0 if used else READER_CAP_GIB
    in_memory = SUITE_MEMORY_GIB + speech + reader + need <= hardware["memory_gib"]
    return (in_memory and not gpu_only) or (fits(hardware) and gpu_holds(gpu, need))


def embeds(hardware, gpu, need):
    """Whether the embedding model has room beside a Model that needs `need` GiB: in the memory of the GPU the engine
    uses, for it unloads one model there to load another that does not fit whole, or, with no `gpu`, in the
    server's, beside the suite, speech and the reader."""
    both = need + EMBEDDING["memory_gib"]
    return gpu_holds(gpu, both) if gpu else room_for(hardware, None, both)


def fitting(hardware, gpu, used=None):
    """The Models the fit rule allows on this server, as «Revisar» offers them: those whose need, from their published
    requirements, the server's memory or the GPU's has room for. `used` is the tag of the one in use."""
    return [
        model
        for model in MODELS
        if room_for(
            hardware,
            gpu,
            model["memory_gib"],
            model["gpu_only"],
            model["model"] == used,
        )
    ]


def chosen(hardware, gpu, pick, used=None):
    """The Model picked — by its tag: the operator's on «Revisar», or the one the connector holds — while the fit rule
    still allows it; E2B, the preselected one, otherwise, which an upgrade below «IA»'s minimum keeps too (v1.1.0's
    pin)."""
    return next(
        (model for model in fitting(hardware, gpu, used) if model["model"] == pick),
        E2B,
    )


def memory_need(suite, model):
    """The memory the Model needs, in GiB; Ollama knows it for one off the list."""
    return model.get("memory_gib") or suite.model_memory(model["model"])


def embeddings(suite):
    """Where «IA» asks for vectors, as its app config holds it; empty where it searches by words alone."""
    held = json.loads(suite.occ("config:list"))["apps"].get(IA, {})
    return held.get(EMBEDDINGS) or []


def loaded(vectors):
    """How many models the engine keeps loaded: the Model, and the embedding model where it runs."""
    return 2 if vectors else 1


def in_use(suite):
    """The tag of the Model in use, as the connector holds it, without our suffix; None when it holds none."""
    connector = json.loads(suite.occ("config:list"))["apps"].get(APP, {})
    return own_tag(connector.get("default_completion_model_id"))


def own_tag(tag):
    """The Model's own tag, of the one the connector holds; None when it holds none."""
    return (tag or "").removesuffix(threaded("")) or None


def kept(suite, hardware, gpu, tag, models):
    """The Model in use, by its tag, while the server can run it, also off the Model list when it is one of `models`,
    the ones Ollama holds; the preselected one otherwise. With no `gpu`, one that the processor can run."""
    if (
        entry(tag) is None
        and tag in (models or {})
        and room_for(hardware, gpu, suite.model_memory(tag), used=True)
    ):
        # Off the Model list, no release pins it: the digest Ollama holds counts, and the connector settings it came
        # with stay, so it has none of its own to write.
        return {"model": tag, "name": tag, "digest": models[tag], "thinking": True}
    return chosen(hardware, gpu, tag, used=tag)


def served(context, hardware, models):
    """The Model the step serves, of the ones Ollama holds or may pull, and the tag the connector held, None on a fresh
    install: the held one, unless it is the first write or the operator's pick just moved on «Revisar»."""
    suite, gpu = context.suite, context.suite.gpu()
    tag = in_use(suite)
    if context.repick or tag is None:
        return chosen(hardware, gpu, context.model), tag
    return kept(suite, hardware, gpu, tag, models), tag


def place(suite, model):
    """Where the Model runs, as Ollama says once it is loaded, by PLACES' keys: no answer stops nothing."""
    try:
        suite.answer(threaded(model["model"]))
        return suite.on_gpu(threaded(model["model"]))
    except Unreachable:
        return None


def fetch(context, model, models):
    """Ollama holds the model at its pinned digest, downloaded unless `models`, the ones it holds, have it."""
    if not pinned(models, model):
        # Ollama pulls by tag alone (it refuses a digest): once it re-tags the model, a fresh install pulls another
        # digest and stops here, MOVED, until a release moves the pin.
        download(context, model)
        if not pinned(context.suite.models(), model):
            raise Unreachable(MOVED.format(model["model"]))


def ready(context, model, models, cpus):
    """The Model at its pinned digest and the one the suite builds from it, in Ollama: where that one runs. `models`
    are the ones Ollama holds."""
    suite = context.suite
    fetch(context, model, models)
    suite.derive(model["model"], cpus)
    return place(suite, model)


def vectors(context, hardware, gpu, need):
    """What «IA»'s `embeddings` key holds: the embedding model, once Ollama has it, where `embeds` finds it room;
    empty otherwise, and the log says why. It never fails the step: «IA» then searches by words alone."""
    if not embeds(hardware, gpu, need):
        context.log(NO_VECTORS)
        return []
    try:
        fetch(context, EMBEDDING, context.suite.models())
    except Unreachable:
        context.log(VECTORS_FAILED.format(EMBEDDING["model"]))
        return []
    return SERVED


def room(hardware, gpu, model):
    """The room «IA» takes on the system disk, in bytes: the chosen Model's download, the embedding model's where it
    may run, for the engine may not use the GPU, and the engine's images, which the disk check counts beside the
    program floor."""
    gb = model["download_gb"] + ENGINE_GB
    if any(embeds(hardware, card, model["memory_gib"]) for card in (gpu, None)):
        gb += EMBEDDING["download_gb"]
    return round(gb * 10**9)


def cargos():
    """The establishment's Cargo list for «IA», as ia#12's contract: the suite's Cargo groups' ids, not their names,
    which a role's display name varies by centre type."""
    return sorted(teams.ROLES)


def app_config(context, model):
    """What «IA»'s app config holds, by key: the Cargo list; as ia#160's contract, the teams offered as shared
    destinations and the cargo groups that manage Dirección and Subdirección; and the «IA» contract but its backup
    time, which `finish` writes, and its `embeddings`, which `run` writes last."""
    gpu = context.suite.gpu()
    return {
        "engine_url": OLLAMA_URL,
        "reader_url": IA_READER_URL,
        "models": [
            {key: model[key] for key in ("model", "name", "download_gb")}
            | {"settings": model_settings(model)}
            for model in fitting(context.suite.hardware(), gpu, used=model["model"])
        ],
        "preselected_model": E2B["model"],
        "off_list_model": "" if entry(model["model"]) else model["model"],
        # Without its driver or toolkit the suite does not use an NVIDIA card, so «IA» hears of none.
        "gpu_vendor": "" if without_gpu(gpu) else vendor(gpu),
        CARGOS: cargos(),
        ESCRIBA_TEAMS: teams.escriba_teams(context.teams),
        ESCRIBA_MANAGERS: [role for _, _, role in teams.POSITIONS],
    }


def write_app_config(suite, values):
    """The `values` into «IA»'s app config, by key, with the command ia#12's contract names: the lists as
    array-typed keys."""
    for key, value in values.items():
        kind = "string" if isinstance(value, str) else "array"
        text = value if kind == "string" else json.dumps(value)
        suite.occ("config:app:set", IA, key, f"--type={kind}", f"--value={text}")


def app_config_differs(context, model):
    """Whether Nextcloud holds each key in «IA»'s app config, as config:list answers it, in step with the suite."""
    held = json.loads(context.suite.occ("config:list"))["apps"].get(IA, {})
    return [
        DIFFERS.format(f"{IA}.{key}")
        for key, value in app_config(context, model).items()
        if held.get(key) != value
    ]


def run(context):
    suite = context.suite
    if not context.ai:
        enabled = apps.enabled(suite)
        for app in (APP, IA):  # the app keeps its data: only its enable goes
            if app in enabled:
                suite.occ("app:disable", app)
        if ollama(suite) is not None:
            suite.switch_ollama(None)
        if speech(suite) is not None:
            suite.switch_speech(None)
        if reader(suite):
            suite.switch_reader(False)
        return []
    hardware = suite.hardware()
    # The owner's ruling of 2026-11-19: an upgrade of a server the previous release left with the AI on, between
    # the suite's own floor and the minimum server, keeps the engine exactly as the previous release ran it — this
    # step's own memory floor, cap, pin and connector — and installs no app beside it; the summary the operator
    # reads says why. The step's run below the minimum therefore stays the previous release's, and the app, which
    # arrives with the release that carries it, belongs after the connector in the not-below path alone.
    if (
        context.upgrade
        and SUITE_MEMORY_GIB < hardware["memory_gib"] < MINIMUM_SERVER_GIB
    ):
        context.log(BELOW.format(hardware["memory_gib"], MINIMUM_SERVER_GIB))
        # The previous release's engine alone: the cap, the pin and the connector at the settings that release left,
        # no Speech model — the server is below the Model's minimum — and no app.
        start(
            context,
            {
                "gpu": vendor(suite.gpu()),
                "memory_gib": hardware["memory_gib"] - SUITE_MEMORY_GIB,
                "loaded": loaded([]),
            },
        )
        models = until(lambda: held(suite), lambda found: found is not None, WAIT)
        if models is None:
            return [SILENT]
        if not pinned(models, E2B):
            # Ollama pulls by tag alone (it refuses a digest): once it re-tags the model, a fresh install pulls
            # another digest and stops here, MOVED, until a release moves the pin.
            download(context, E2B)
            if not pinned(suite.models(), E2B):
                return [MOVED.format(E2B["model"])]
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
    # As the last run left it, so a rerun that changes nothing starts the engine once.
    engine = {
        "gpu": vendor(suite.gpu()),
        "memory_gib": hardware["memory_gib"]
        - SUITE_MEMORY_GIB
        - (SPEECH_CAP_GIB if wanted else 0),
        "loaded": loaded(embeddings(suite)),
    }
    start(context, engine)
    suite.switch_speech({"memory_gib": SPEECH_CAP_GIB} if wanted else None)
    suite.switch_reader(True)
    models = until(lambda: held(suite), lambda found: found is not None, WAIT)
    if models is None:
        return [SILENT]
    model, before = served(context, hardware, models)
    where = ready(context, model, models, hardware["cpus"])
    if where is None:  # one lost answer is no proof that the GPU is not used
        where = place(suite, model)
    if where not in ("all", "part") and not room_for(
        hardware,
        None,
        memory_need(suite, model),
        model.get("gpu_only", False),
        used=model["model"] == before,
    ):
        # Fitted to a GPU that Ollama does not use, so a server without one serves its own: the Model it had, or E2B.
        fallback = kept(suite, hardware, None, before, models)
        context.log(
            UNUSED_GPU.format(model["name"], fallback["name"])
            + (USE_THE_GPU if entry(model["model"]) else "")
        )
        if model["model"] != before:  # its room on the disk is the other's
            for tag in (threaded(model["model"]), model["model"]):
                suite.remove_model(tag)
        model, models, context.repick = fallback, suite.models(), False
        where = ready(context, model, models, hardware["cpus"])
    gives_way = before not in (None, model["model"]) and not context.repick
    if gives_way:  # the old Model answers until the new one does
        suite.answer(threaded(model["model"]))
        context.log(GIVEN_WAY.format(before, model["model"]))
    if failed := apps.ensure(context, CONNECTOR, IA_APP):
        return failed
    write_app_config(suite, app_config(context, model))
    if not delegated(suite, ADMINISTRATION, teams.JEFATURAS):  # adding it twice fails
        suite.occ("admin-delegation:add", ADMINISTRATION, teams.JEFATURAS)
    context.log(
        (READY if wanted else READY_WITHOUT_SPEECH).format(model["model"])
    )  # the log at «Listo» names the Model, whether speech runs and where the Model does
    context.log(PLACES[where])
    left = configure(suite, settings(model, wanted)) + app_config_differs(
        context, model
    )
    if not left and not context.repick:
        # The old Model, or one an earlier run could not remove, known by the tag the suite built from it.
        for tag in sorted(models):
            old = tag.removesuffix(threaded(""))
            if old != model["model"] and (old == before or threaded(old) in models):
                suite.remove_model(tag)
    # Last, for the Model answers while the embedding model downloads.
    gpu = None if where == "none" else suite.gpu()
    served_vectors = vectors(context, hardware, gpu, memory_need(suite, model))
    if loaded(served_vectors) != engine["loaded"]:
        start(context, engine | {"loaded": loaded(served_vectors)})
        if until(lambda: held(suite), lambda found: found is not None, WAIT) is None:
            return [SILENT]
    write_app_config(suite, {EMBEDDINGS: served_vectors})
    return left


def check(context):
    suite = context.suite
    if not context.ai:
        return [STILL_ON] if on(suite) else []
    if (ollama(suite) or {}).get("state") != "running":
        return [STOPPED]
    if (models := held(suite)) is None:
        return [SILENT]
    hardware = suite.hardware()
    model, _ = served(context, hardware, models)
    if not pinned(models, model):
        return [MISSING.format(model["model"])]
    if APP not in apps.enabled(suite):
        return [DISABLED]
    memory = hardware["memory_gib"]
    # An upgrade below the minimum server kept the engine as the previous release ran it: the connector as that
    # release left it, with no app and no Speech model to demand — and no model built from the pin, for that release
    # built none.
    if context.upgrade and SUITE_MEMORY_GIB < memory < MINIMUM_SERVER_GIB:
        return differences(suite, KEPT)
    if threaded(model["model"]) not in (models or {}):
        return [UNBUILT.format(threaded(model["model"]))]
    if IA not in apps.enabled(suite):
        return [IA_DISABLED]
    if not delegated(suite, ADMINISTRATION, teams.JEFATURAS):
        return [UNDELEGATED]
    if speech_on(memory):
        if (speech(suite) or {}).get("state") != "running":
            return [SPEECH_STOPPED]
    elif speech(suite) is not None:
        return [SPEECH_STILL_ON.format(memory, SPEECH_MEMORY_GIB)]
    if reader(suite) != READS:
        return [READER_STOPPED]
    # Empty is no fault: the server has no room for it, or its download failed.
    if (asked := embeddings(suite)) and not (
        asked == SERVED and pinned(models, EMBEDDING)
    ):
        return [DIFFERS.format(f"{IA}.{EMBEDDINGS}")]
    return differences(suite, settings(model, speech_on(memory))) + app_config_differs(
        context, model
    )


def tell(context, tag, model):
    """The administrators' notification that `model` takes the place of the Model in use, unless one was sent."""
    if context.told:
        return
    why = REFITTED_WHY.format((entry(tag) or {"name": tag})["name"], model["name"])
    if not pinned(context.suite.models(), model):
        why += TO_DOWNLOAD.format(model["download_gb"])
    context.log(why)
    with contextlib.suppress(Unreachable):  # its notifications may be off
        context.suite.notify(REFITTED, why)
        context.told = True


def fit_model(context):
    """The Model in use, at the server's boot, by the step's own rule: one that only a card the server lost could hold
    gives way to the preselected one, once that one is there and answers. The administrators are told once, before a
    download that may wait for the internet, or after the change when Nextcloud did not take that notification;
    `context.told` remembers it. The old Model stays in Ollama, so what a run already asked of it is answered; the step
    removes it at its next run. A server whose memory does not hold the embedding model beside the Model once the
    card is gone has «IA» search by words alone. Nothing changes with «IA» off or while the connector points elsewhere.
    An Unreachable leaves the old Model in use, for the caller to try again."""
    suite = context.suite
    here = {"apps": {APP: {"url": OLLAMA_URL + "v1"}}}
    if ollama(suite) is None or differences(suite, here):
        return
    models, hardware, tag = suite.models(), suite.hardware(), in_use(suite)
    gpu = suite.gpu()
    model = kept(suite, hardware, gpu, tag, models)
    if (
        without_gpu(gpu)
        and embeddings(suite)
        and not embeds(hardware, None, memory_need(suite, model))
    ):
        write_app_config(suite, {EMBEDDINGS: []})
    if tag in (None, model["model"]):
        return
    tell(context, tag, model)
    ready(context, model, models, hardware["cpus"])
    suite.answer(threaded(model["model"]))
    # The download has no time limit: a connector an administrator changed meanwhile stays as they left it.
    if differences(suite, here) or in_use(suite) != tag:
        return
    used = {"default_completion_model_id": threaded(model["model"])}
    suite.occ(
        "config:import",
        stdin=json.dumps({"apps": {APP: used | model_settings(model)}}),
    )
    tell(context, tag, model)  # Nextcloud may have been down before the download


def finish(context):
    """AIO's nightly backup time into the «IA» contract: AIO holds it only after the backup step's finish."""
    suite = context.suite
    if not context.ai or IA not in apps.enabled(suite):
        return None
    time = suite.backup_settings()[1]
    if time is None:  # the backup step's own finish failed, and says why
        return None
    suite.occ("config:app:set", IA, "backup_time", "--type=string", f"--value={time}")
    return differences(suite, {"apps": {IA: {"backup_time": time}}})
