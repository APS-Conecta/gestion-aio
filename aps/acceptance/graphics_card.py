# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the release's test on a real graphics card (graphics-card/, #771) decides: what its log says of an answer,
whether the Model that answered is whole on the card, and how a bigger card is held to one of 8 GB: for all that uses
it, with the rest taken, and for the suite's own reading. Pure, so the gates unit-test it without a card."""

import re

MIB = 2**20
HELD = 8188  # MiB: what NVIDIA's driver reports of a card of 8 GB


def answered(statements):
    """What the log says of an answer: its shape, never the Model's text."""
    characters = sum(len(each["text"]) for each in statements)
    return f"«IA» answered: {len(statements)} statements, {characters} characters"


def placement(loaded, model, log, weights):
    """What to say of `model`, which answered, and whether all of it is on the card: the engine's list of loaded models
    (/api/ps) gives it one size, there and in all, and the engine's log says that the last load of its file, `weights`,
    put every layer there. The list alone does not tell: of a Model that comes with a smaller one that drafts for it, as
    Gemma 4 does, Ollama 0.40 takes the smaller one's layers for the Model's, and 10 of 36 layers there counted as all."""
    found = next((each for each in loaded if each["name"] == model), None)
    if not found:
        return f"{model} answered, but the engine does not have it loaded", False
    loads = [
        load
        for load in log.split('msg="starting llama-server"')[1:]
        if weights in load.partition("\n")[0]
    ]
    layers = re.findall(r"offloaded (\d+)/(\d+) layers to GPU", "".join(loads[-1:]))
    whole = (
        found["size_vram"] == found["size"]
        and bool(layers)
        and all(there == every for there, every in layers)
    )
    counted = " and ".join("/".join(each) for each in layers) or "no"
    return (
        f"{model} answered, {'' if whole else 'NOT '}all of it on the card ({counted} layers)",
        whole,
    )


def beyond(total):
    """The bytes of a card of `total` MiB that one of 8 GB does not have."""
    return (total - HELD) * MIB


# Takes the bytes it is told of the first NVIDIA card, says so and keeps them until its input ends.
HOLD = """
import ctypes, sys
cuda = ctypes.CDLL("libcuda.so.1")
device, context, memory = ctypes.c_int(), ctypes.c_void_p(), ctypes.c_uint64()
for call, *given in (
    (cuda.cuInit, 0),
    (cuda.cuDeviceGet, ctypes.byref(device), 0),
    (cuda.cuDevicePrimaryCtxRetain, ctypes.byref(context), device),
    (cuda.cuCtxSetCurrent, context),
    (cuda.cuMemAlloc_v2, ctypes.byref(memory), ctypes.c_size_t(int(sys.argv[1]))),
):
    if error := call(*given):
        sys.exit(f"{call.__name__} answered {error}")
print("held", flush=True)
sys.stdin.read()
"""


def stand_in(real):
    """The text of an nvidia-smi that says 8 GB wherever `real` says the card's memory."""
    return f"""#!/usr/bin/env bash
# The release's test on a graphics card holds the suite's reading of it to 8 GB (aps/acceptance/graphics_card.py).
set -euo pipefail
total="$({real} --query-gpu=memory.total --format=csv,noheader,nounits | head -n 1)"
{real} "$@" | sed "s/\\\\b$total\\\\b/{HELD}/g"
"""
