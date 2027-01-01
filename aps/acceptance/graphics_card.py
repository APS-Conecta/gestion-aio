# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the release's test on a real graphics card (graphics-card/, #771) decides: what its log says of an answer,
whether the Model in use is whole on the card, which Models may be loaded after a change of it, whether the machine's
driver goes before the wizard installs one, and how a bigger card is held to one of 8 GB: for all that uses it, with the
rest taken, and for the suite's own reading. But for `say` it is pure, so the gates unit-test it without a card."""

import os
import re
from pathlib import Path

MIB = 2**20
HELD = 8188  # MiB: what NVIDIA's driver reports of a card of 8 GB


def say(line):
    """What the release's job repeats (say.py), and the log."""
    print(line, flush=True)
    with Path(os.environ["RUNNER_TEMP"], "graphics-card.txt").open("a") as said:
        said.write(f"{line}\n")


def told(source, secure_boot, nouveau, offered, refused):
    """The four facts of the card's machine, in one line: where its driver came from, Secure Boot, the free driver and
    the driver that the wizard would take from the repositories, or why none."""
    built = "built" if nouveau["built"] else "not built"
    blacklisted = "blacklisted" if nouveau["blacklisted"] else "not blacklisted"
    return "; ".join(
        (
            f"the driver came from {source or 'nobody knows where'}",
            f"Secure Boot is {'on' if secure_boot else 'off'}",
            f"nouveau is {built} for this kernel and {blacklisted}",
            f"the repositories have {' '.join(offered) or f'no driver: {refused}'}",
        )
    )


def stays(source, secure_boot, nouveau, offered, refused):
    """Why the machine's driver stays, by those facts; None when the wizard can install one in its place without a
    restart."""
    if not source:
        return "nothing tells where it came from"
    if secure_boot:
        return "Secure Boot is on"
    if nouveau["built"] and not nouveau["blacklisted"]:
        return "nouveau would take the card"
    if not offered:
        return f"the repositories have none for this card and kernel: {refused}"
    return None


def alone(loaded, model, vectors):
    """What to say of the Models the engine has loaded after the change to `model`, and whether it is there with no other
    than `vectors`, which makes the vectors."""
    names = {each["name"] for each in loaded}
    told = " and ".join(sorted(names, key=lambda name: name != model)) or "nothing"
    return f"the engine has loaded {told}", model in names and names <= {model, vectors}


def answered(statements):
    """What the log says of an answer: its shape, never the Model's text."""
    characters = sum(len(each["text"]) for each in statements)
    return f"«IA» answered: {len(statements)} statements, {characters} characters"


def placement(loaded, model, log, weights):
    """What to say of `model`, the one in use, and whether all of it is on the card: the engine's list of loaded models
    (/api/ps) gives it one size, there and in all, and the engine's log says that the last load of its file, `weights`,
    put every layer there. The list alone does not tell: of a Model that comes with a smaller one that drafts for it, as
    Gemma 4 does, Ollama 0.40 takes the smaller one's layers for the Model's, and 10 of 36 layers there counted as all."""
    found = next((each for each in loaded if each["name"] == model), None)
    if not found:
        return f"{model} is in use, but the engine does not have it loaded", False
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
        f"{model} is loaded, {'' if whole else 'NOT '}all of it on the card ({counted} layers)",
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
