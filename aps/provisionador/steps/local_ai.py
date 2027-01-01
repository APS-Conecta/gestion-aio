# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«IA», the suite's AI: an optional step, off by default, that the operator turns on or off on «Revisar»
whenever the wizard is open, once «Instalar» was pressed too. One choice carries every piece: the engine, the Model,
the Speech model when the server's memory allows it, the reader, the connector and the «IA» app, which the step installs
after the connector — an own app the pin file marks as «IA»'s, for the step alone owns it, as it owns the engine: no
state shows the app installed while the choice is off.

On, our «ollama» community container (community-containers/ollama) runs beside Nextcloud through AIO's
community-container switch, as Caddy does, with the dedicated GPU the suite port found: an NVIDIA one through the NVIDIA
Container Toolkit, an AMD or Intel one through the DRI devices, otherwise, integrated graphics too, the CPU. One image
serves them all, and Ollama decides whether it can use the GPU: the step asks it once the Model is loaded, and the log
at «Listo» says where the Model runs. Ollama answers one request at a time (its
definition says so) with the Model's context, 8192 tokens, which its definition sets, under a memory cap: what the
server's memory — the least of the container's own cgroup limit, /proc/meminfo and the physical pages, so a limited
container, an LXD box among them, reads its own limit and not its host's — leaves beside the suite's own floor and the
Speech model's cap when the memory rule runs it, on a server that reaches the minimum server, 12 GiB of memory on
x86_64 with AVX2, which the step refuses below naming the minimum. The Model is one of the release's Model list in
model.json, fitted to this server: the operator's pick of the ones «Revisar» offers — the fit rule's, which budgets
speech first — or the preselected one, E4B where an NVIDIA card holds it and E2B elsewhere; one that only a GPU runs
gives way when Ollama does not use the GPU. It is pulled by its tag and kept only at its pinned digest.

What Nextcloud holds is the Suite app's own step, 0021-ia (aps/suite/lib/LocalAi.php): the settings of Nextcloud's
OpenAI-compatible connector (integration_openai, a store app outside the pin file, which the suite app installs
when «IA» is on as «Instalar» is pressed, and this step when it is turned on later), the model the engine answers with,
which the suite builds from the Model with as many threads as the CPUs the suite may run on, whether the server can still
run the Model in use, and the «IA» contract (CONTEXT.md). This step hands the choice over to it, `choice`, once the
engine runs, the Model is there, with its download in the log, and both apps are on.

A graphics card takes the Model, then the embedding model, then the Speech model, each only where it fits whole beside
the earlier ones, by the published figures; what does not runs on the processor.

The Speech model runs beside Ollama the same way, through our «speech» community container
(community-containers/speech), on a server with at least 14 GiB of memory, under its own memory cap, which the engine's
budget counts beside the suite's floor, so Spanish speech turns into text on the server. Below it the step skips the
container — the AI still works — and says why in the install summary.

The reader, which turns a file into passages for «Buscar en documentos», runs beside them wherever «IA» does, through
our «reader» community container (community-containers/reader): two containers, which leave with it. The fit rule counts
their 1 GiB for every Model but the one in use, which no update changes; so the engine's cap, which a Model must fit
under, does not.

The embedding model, which makes «Buscar en documentos»'s vectors and is never offered as a Model, runs in the same
engine where the card or the server's memory has room for it beside all of that: `embeds` decides it once the Model is
settled, so it changes neither the Models offered nor the one chosen. The engine then keeps both loaded, each answering
one request at a time, under the same cap, whose room `embeds` counted, and «IA»'s app config says where to ask it, and
whether on the processor.
Without room, or while its download fails, the engine keeps one Model loaded, the install summary says so, and «IA»
searches by words alone.

At each boot `use_card` gives a graphics card that is new to the server, or another one than before, to the engine and
the Speech model, as the step does, and `fit_model` hands the server over again, for one that lost its card or gained
memory since. The Model in use stays, and the Suite app's step tells the administrators when the card holds the one
«Revisar» would mark and that is larger.

Off, the connector and the app are disabled — the app keeps its data — and the engine's and the Speech model's
containers stop and leave AIO's list; Ollama's volume, with the model, stays. A Suite release pins Ollama's image (its
definition's image_tag) and every Model of its list by digest, and only a release moves them: AIO's nightly job
restarts the container on the same image, and nothing pulls the model again once Ollama holds it at its digest.
"""

import json
import math
import sys
import time
import traceback
from pathlib import Path
from types import SimpleNamespace

import apps
import teams
from suite import (
    IA_READER,
    IA_READER_PARSER,
    OLLAMA,
    OLLAMA_URL,
    SPEECH,
    Unreachable,
    delegated,
    threaded,
)

from steps import DIFFERS, differences, until
from steps.components import SUITE_MEMORY_GIB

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


E2B = entry("gemma4:e2b")  # the smallest, whose answers arrive in time on a CPU
E4B = entry("gemma4:e4b")  # the recommended one, right more often than E2B (ADR 0006)
CONNECTOR = {
    "id": APP,
    "name": "Conector de la IA",
    "source": "store",
}  # as the pin file would list it
IA = apps.IA[
    "id"
]  # the suite's app that works the Model, which this step installs and owns
STEP = "0021-ia"  # the Suite app's step that sets the connector and «IA»'s contract
STEP_WAIT = (
    6 * 60 * 60
)  # seconds it may take: it downloads a Model that takes another's place
ADMINISTRATION = "OCA\\Ia\\Settings\\Admin"  # «IA»'s administration class, which the jefaturas' group is delegated
SPEECH_MODEL = "parakeet"  # the Speech model's name, as the Suite app's step has the connector send it; the image takes any
# The least a server needs for the Model, #162's limits table ("Minimum server"), Nextcloud's local-model figures. The
# Model's memory cap is the server's memory less the suite's own, SUITE_MEMORY_GIB.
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
# The engine's own room on the system disk, in GB, the floors' 25% counted: Ollama's image (its pinned digest's
# layers, about 4 GB) and two of ours, the Speech model's (about 1.5 GB) and the reader's (about 0.4 GB). The chosen
# Model's download adds to it, from the list, beside the program floor the disk check counts.
ENGINE_GB = 7.5
# The minimum server «IA» needs, the spec's Limits table (Nextcloud's local-model figures): 12 GiB of memory, a
# 64-bit x86 processor with AVX2.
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

# What «Revisar» says of a Model on a server with a card, until a real one has run it (`untested`, #538).
UNTESTED = "APS Conecta no lo ha probado en una tarjeta gráfica."

TOO_SMALL = (
    "El servidor no alcanza el mínimo de «IA», {} GiB de memoria y un procesador x86_64 con AVX2."
).format(MINIMUM["memory_gib"])
BELOW_MINIMUM = (
    TOO_SMALL
    + " Desactívala en «Revisar», o amplía el servidor y presiona «Reintentar»."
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
NO_CARD = (
    "«IA» sigue en el procesador: no pudo usar la tarjeta gráfica nueva del servidor. Lo intentará de nuevo cuando el "
    "servidor se reinicie."
)
UNREAD_CARD = "No se pudo leer la memoria de la tarjeta gráfica del servidor."
SILENT_CARD = "El motor de «IA» no responde con la tarjeta gráfica."
REFUSED_CARD = "Docker no inicia el contenedor de «IA» con la tarjeta gráfica."
BACK_RETRY = "«IA»: aún no vuelve al procesador; se reintenta."
UNUSED_GPU = "«IA»: el modelo {} necesita la tarjeta gráfica y el motor no logra usarla: queda el modelo {}."
USE_THE_GPU = " Para usar el primero, actualiza el controlador de la tarjeta y elígelo en la administración de «IA»."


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
    """Whether the embedding model has room beside a Model that needs `need` GiB: on the `gpu` the engine uses, where
    it holds both whole, or on the processor, in the server's memory beside the suite, speech, the reader and the Model,
    which takes none there while the GPU holds it."""
    both = need + EMBEDDING["memory_gib"]
    beside = EMBEDDING["memory_gib"] if gpu_holds(gpu, need) else both
    return gpu_holds(gpu, both) or room_for(hardware, None, beside)


def speech_device(gpu, need):
    """Where the Speech model runs, as its image takes it (aps/images/speech): "cpu" where the `gpu` the engine uses
    does not hold it whole beside a Model that needs `need` GiB and the embedding model; otherwise "auto", the card when
    it works."""
    whole = need + EMBEDDING["memory_gib"] + SPEECH_CAP_GIB
    return "auto" if gpu is None or gpu_holds(gpu, whole) else "cpu"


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


def preselected(hardware, gpu):
    """The Model «IA» installs when nobody picked one: E4B where an NVIDIA card that the engine is given holds it, on a
    server that reaches the minimum; E2B otherwise."""
    on_card = vendor(gpu) == "nvidia" and gpu_holds(gpu, E4B["memory_gib"])
    return E4B if on_card and fits(hardware) else E2B


def untested(gpu, model):
    """Whether «Revisar» says of the Model that no real card has run it: not of E2B on any card, nor of E4B on an NVIDIA
    one, which has."""
    tested = (E2B, E4B) if vendor(gpu) in ("nvidia", "nvidia-unready") else (E2B,)
    return gpu is not None and model not in tested


def chosen(hardware, gpu, pick, used=None):
    """The Model picked — by its tag: the operator's on «Revisar», or the one the connector holds — while the fit rule
    still allows it; the preselected one otherwise, or E2B with one in use, `used`, for the Suite app's step has E2B
    take its place."""
    return next(
        (model for model in fitting(hardware, gpu, used) if model["model"] == pick),
        E2B if used else preselected(hardware, gpu),
    )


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


def place(suite, tag):
    """Where the Model runs, as Ollama says once it is loaded, by PLACES' keys: no answer stops nothing."""
    try:
        suite.answer(threaded(tag))
        return suite.on_gpu(threaded(tag))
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


def vectors(context, hardware, gpu, need, downloads):
    """What «IA»'s `embeddings` key holds: the embedding model, once Ollama has it, where `embeds` finds it room;
    empty otherwise, and the log says why. It never fails the step: «IA» then searches by words alone. Without
    `downloads`, one that Ollama lacks stays out."""
    if not embeds(hardware, gpu, need):
        context.log(NO_VECTORS)
        return []
    if not downloads:
        there = embeddings(context.suite) or pinned(context.suite.models(), EMBEDDING)
        return SERVED if there else []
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


def handed_card(hardware, gpu):
    """The card as the choice hands it over: its vendor, and the room it has for a Model."""
    return {
        # Without its driver or toolkit the suite does not use an NVIDIA card, so «IA» hears of none.
        "gpu_vendor": "" if without_gpu(gpu) else vendor(gpu),
        "gpu_room": gpu["memory_gib"] if gpu and fits(hardware) else 0,
    }


def same_card(handed, hardware, gpu):
    """Whether the last choice, `handed`, was made with this card, by its vendor and its memory: one that could not be
    read, 0, tells nothing."""
    card = handed_card(hardware, gpu)
    before = card | (handed or {})
    rooms = {before["gpu_room"], card["gpu_room"]}
    return before["gpu_vendor"] == card["gpu_vendor"] and (
        0 in rooms or len(rooms) == 1
    )


def unread(gpu):
    """Whether this is an NVIDIA card whose driver does not say its memory, which then decides nothing."""
    return vendor(gpu) == "nvidia" and not gpu["memory_gib"]


def offer(handed, hardware, gpu):
    """The Model that «Revisar» would mark with a card that is new to the server, for the Suite app's step to tell the
    administrators when it is larger than the one in use; while the card stays, what the last choice had."""
    if without_gpu(gpu):
        return ""
    if same_card(handed, hardware, gpu):
        return (handed or {}).get("offer", "")
    return preselected(hardware, gpu)["model"]


def choice(suite, gpu, model, vectors, offer):
    """What the Suite app's step takes (aps/suite/lib/LocalAi.php): the tag of the Model picked, "" to leave the one in
    use, and what this server gives «IA» with the `gpu` its engine has; `vectors`, whether the engine keeps the
    embedding model loaded, and `offer`."""
    hardware = suite.hardware()
    speech = speech_on(hardware["memory_gib"])
    room = hardware["memory_gib"] - SUITE_MEMORY_GIB - (SPEECH_CAP_GIB if speech else 0)
    return {
        "model": model,
        "cpus": hardware["cpus"],
        # The reader's arrival never replaces the Model in use.
        "room": room - READER_CAP_GIB,
        "room_in_use": room,
        "speech": speech,
        "embeddings": bool(vectors),
        "offer": offer,
    } | handed_card(hardware, gpu)


def hand_over(suite, chosen):
    """The choice into the Suite app's configuration, "" with «IA» off."""
    text = json.dumps(chosen, ensure_ascii=False) if chosen else ""
    suite.occ("config:app:set", "aps_suite", "ia", f"--value={text}")


def set_up(suite, gpu, declared, model="", vectors=False, offer=""):
    """The choice of this moment, with the teams `declared`, and the Suite app's step that applies it."""
    hand_over(
        suite,
        choice(suite, gpu, model, vectors, offer)
        | {
            "escriba_teams": teams.escriba_teams(declared),
            "escriba_managers": [role for _, _, role in teams.POSITIONS],
        },
    )
    suite.occ("aps_suite:steps", STEP, timeout=STEP_WAIT)


def containers(context, hardware, gpu, need):
    """The engine's container and the Speech model's, made for the `gpu` and a Model that needs `need` GiB; the settings
    of the first and the device of the second."""
    suite = context.suite
    speech = speech_on(hardware["memory_gib"])
    # As the last run left it, so a rerun that changes nothing starts the engine once.
    engine = {
        "gpu": vendor(gpu),
        "memory_gib": hardware["memory_gib"]
        - SUITE_MEMORY_GIB
        - (SPEECH_CAP_GIB if speech else 0),
        "loaded": loaded(embeddings(suite)),
    }
    start(context, engine)
    # Before the Model loads, so that speech leaves it the card.
    device = speech_device(gpu, need)
    suite.switch_speech(
        {"memory_gib": SPEECH_CAP_GIB, "device": device} if speech else None
    )
    return engine, device


def settle(context, hardware, gpu, engine, device, downloads=True, **handed):
    """The rest of «IA» around the Model in use, once the `engine` and speech, on its `device`, run: where Ollama really
    has the Model decides where speech and the embedding model run. `handed` is what the choice keeps."""
    suite = context.suite
    tag = in_use(suite)
    where = place(suite, tag)
    context.log(PLACES[where])
    used = None if where == "none" else gpu
    need = (entry(tag) or {}).get("memory_gib") or suite.model_memory(tag)
    if speech_on(hardware["memory_gib"]) and speech_device(used, need) != device:
        suite.switch_speech(
            {"memory_gib": SPEECH_CAP_GIB, "device": speech_device(used, need)}
        )
    # Last, for the Model answers while the embedding model downloads.
    served = vectors(context, hardware, used, need, downloads)
    if loaded(served) != engine["loaded"]:
        start(context, engine | {"loaded": loaded(served)})
        if until(lambda: held(suite), lambda found: found is not None, WAIT) is None:
            return [SILENT]
    if served != embeddings(suite):
        set_up(suite, gpu, context.teams, vectors=served, **handed)
    return []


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
        hand_over(suite, None)
        return []
    hardware = suite.hardware()
    if not fits(hardware):
        return [BELOW_MINIMUM]
    wanted_speech = speech_on(hardware["memory_gib"])
    if (
        not wanted_speech
    ):  # the AI still works: the skip is no failure, and the install summary says why
        context.log(NO_SPEECH.format(hardware["memory_gib"], SPEECH_MEMORY_GIB))
    gpu, before = suite.gpu(), in_use(suite)
    picked = context.repick or before is None
    wanted = None
    if picked or entry(before):
        wanted = chosen(hardware, gpu, context.model if picked else before, used=before)
    # The need of one off the list is asked of the engine below.
    need = wanted["memory_gib"] if wanted else math.inf
    engine, device = containers(context, hardware, gpu, need)
    suite.switch_reader(True)
    models = until(lambda: held(suite), lambda found: found is not None, WAIT)
    if models is None:
        return [SILENT]
    if wanted:
        # The Suite app's step downloads what is missing too, but its progress would not show in the log.
        fetch(context, wanted, models)
    if failed := apps.ensure(context, CONNECTOR, apps.IA):
        return failed
    model = wanted["model"] if picked else ""
    set_up(suite, gpu, context.teams, model, embeddings(suite))
    tag = in_use(suite)
    model = entry(tag) or {"model": tag, "name": tag}
    if picked and tag != wanted["model"]:
        context.log(UNUSED_GPU.format(wanted["name"], model["name"]) + USE_THE_GPU)
    elif not picked and tag != before:
        context.log(GIVEN_WAY.format(before, tag))
    if not delegated(suite, ADMINISTRATION, teams.JEFATURAS):  # adding it twice fails
        suite.occ("admin-delegation:add", ADMINISTRATION, teams.JEFATURAS)
    context.log(
        (READY if wanted_speech else READY_WITHOUT_SPEECH).format(tag)
    )  # the log at «Listo» names the Model, whether speech runs and where the Model does
    return settle(context, hardware, gpu, engine, device)


def check(context):
    suite = context.suite
    if not context.ai:
        return [STILL_ON] if on(suite) else []
    if (ollama(suite) or {}).get("state") != "running":
        return [STOPPED]
    if (models := held(suite)) is None:
        return [SILENT]
    hardware = suite.hardware()
    if APP not in apps.enabled(suite):
        return [DISABLED]
    memory = hardware["memory_gib"]
    if (tag := in_use(suite)) is None or threaded(tag) not in models:
        return [MISSING.format(tag)]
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
    return []


def last_choice(suite):
    """The teams the suite holds and the last choice handed over, None with neither."""
    return (
        json.loads(
            suite.occ("config:app:get", "aps_suite", key, "--default-value=null")
            or "null"
        )
        for key in ("teams", "ia")
    )


def runs(suite):
    """Whether «IA» is on, with its engine in AIO's list."""
    return ollama(suite) is not None and apps.enabled(suite) >= {APP, IA}


def use_card(suite):
    """A card that is new to the server, or another one than before, goes to the engine and the Speech model, as the step
    gives it, with the Model in use; with the engine made for the card that is there, nothing restarts. An AMD or Intel
    card needs its render devices in AIO's own container first, made again only when it lacks them. Tried once at each
    start: whatever fails leaves the suite as it was, on the processor, and the journal says why. An engine that a cut or
    the last start left deleted is made first, on the processor. An Unreachable is for the caller to try again: the
    suite does not answer yet, or another task has it. It comes before the card is given: at most AIO's container was
    made again, or that engine, which the next try keeps."""
    suite.remake_aio("settle")
    if not runs(suite):
        return
    hardware = suite.hardware()
    declared, handed = last_choice(suite)
    context = SimpleNamespace(
        suite=suite,
        teams=declared,
        log=lambda text: print(text, file=sys.stderr),
    )

    def on_the_processor():
        containers(context, hardware, None, math.inf)

    if not suite.engine_made():
        with suite.turn():
            if not suite.engine_made():  # an AIO start may have made it meanwhile
                try:
                    retried(context, on_the_processor, BACK_RETRY)
                except Unreachable as failure:
                    context.log(str(failure))
                    return
    models = suite.models()  # the engine answers
    gpu, tag = suite.gpu(), in_use(suite)
    if without_gpu(gpu) or not fits(hardware):
        return
    if suite.engine_has(vendor(gpu)) and same_card(handed, hardware, gpu):
        return
    # A Model that the engine no longer holds gives way first, in fit_model.
    if tag not in models and threaded(tag or "") not in models:
        return
    if unread(gpu):
        context.log(f"{UNREAD_CARD} {NO_CARD}")
        return
    need = (entry(tag) or {}).get("memory_gib") or suite.model_memory(tag)
    remade = vendor(gpu) != "nvidia" and not suite.aio_has_devices()
    if remade:
        with suite.turn():
            try:
                suite.remake_aio("card")
            except Unreachable as failure:
                context.log(f"{failure} {NO_CARD}")
                return
    with suite.turn():
        try:
            engine, device = containers(context, hardware, gpu, need)
            if not suite.engine_has(vendor(gpu)):
                failed = [REFUSED_CARD]
            elif (
                until(lambda: held(suite), lambda found: found is not None, WAIT)
                is None
            ):
                failed = [SILENT]
            else:
                failed = settle(
                    context,
                    hardware,
                    gpu,
                    engine,
                    device,
                    downloads=False,
                    model=(handed or {}).get("model", ""),
                    offer=offer(handed, hardware, gpu),
                )
        except Unreachable as failure:
            failed = [str(failure)]
        except Exception:  # noqa: BLE001 a defect, which would have systemd try this again and again
            traceback.print_exc()
            failed = ["«IA»: error interno."]
    if not failed:
        suite.remake_aio("settle")
        return
    if failed == [SILENT]:
        failed = [SILENT_CARD]  # a boot has no «Reintentar»
    context.log(f"{failed[0]} {NO_CARD}")

    def back():
        with suite.turn():
            on_the_processor()

    try:
        if remade:
            suite.remake_aio("back")
        retried(context, back, BACK_RETRY)
    except Unreachable as failure:
        context.log(str(failure))


def fit_model(suite):
    """The server as this boot finds it, handed to the Suite app's step, which has E2B take the place
    of one that only a card the server lost could hold. Nothing changes with «IA» off. An Unreachable leaves the Model in
    use, for the caller to try again."""
    if not runs(suite):
        return
    suite.models()  # the engine answers
    hardware, gpu = suite.hardware(), suite.gpu()
    declared, handed = last_choice(suite)
    if not without_gpu(gpu) and (
        not suite.engine_has(vendor(gpu))
        or (unread(gpu) and not same_card(handed, hardware, gpu))
    ):
        gpu = None  # it could not be given to the engine, or `use_card` has still to
    set_up(
        suite,
        gpu,
        declared,
        (handed or {}).get("model", ""),  # a pick the step has still to write stays
        embeddings(suite),
        offer(handed, hardware, gpu),
    )


def finish(context):
    """The Suite app's step once more, for AIO holds the nightly backup time of the «IA» contract only after the backup
    step's finish."""
    suite = context.suite
    if not context.ai or IA not in apps.enabled(suite):
        return None
    time = suite.backup_settings()[1]
    if time is None:  # the backup step's own finish failed, and says why
        return None
    suite.occ("aps_suite:steps", STEP, timeout=STEP_WAIT)
    return differences(suite, {"apps": {IA: {"backup_time": time}}})
