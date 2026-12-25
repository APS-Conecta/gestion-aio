<!--
  - SPDX-FileCopyrightText: 2026 APS Conecta
  - SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 6. The Suite AI serves a Model of the release's list, fitted to each server

Accepted, 2026-12-12 (spec #228, ticket #235). Supersedes [ADR 0001](0001-the-suite-ai-runs-ollama-in-the-suite-with-one-pinned-model.md) and
[ADR 0002](0002-the-suite-ai-s-model-is-gemma4-e2b.md); amends [ADR 0005](0005-our-apps-reach-the-model-only-through-nextclouds-ai-layer.md).

## Context

ADR 0001 and ADR 0002 left the suite with one Model, `gemma4:e2b`, on every server: hardware decided only whether the
engine ran and whether speech ran, so a server with a large GPU still ran the smallest model, and after install nothing
let an admin pick another. Spec #228 merged the engine and the app into one «IA» item (ticket #233) and ruled that the
release carries a Model list the wizard fits to each server. The Model's accuracy and speed stay unmeasured (the owner's
ruling of 2026-11-10, ADR 0002): the list is built from each Model's published requirements.

## Decision

- The Model list is a release file (`aps/provisionador/model.json`), a list of Models: Gemma 4 E2B, Gemma 4 E4B,
  Qwen 3.5 9B and Gemma 4 12B, each with its name, tag, digest, download size, memory need — from its published
  requirements, never our own measuring — where it runs (CPU and GPU, or GPU only) and its connector settings, such as
  thinking off. All four are Apache-2.0. The single-Model pin is gone.
- The pins gate (`aps/gates/pins.py`) checks every Model on the list against Ollama's registry: a tag that moved off its
  pinned digest, or that the registry no longer serves, fails the gate naming the Model, before a release ships.
- «Revisar» lists the Models the fit rule allows, each with its download size, and preselects one: the biggest a
  dedicated GPU's memory holds, and E2B where there is no such GPU or it holds none. The Operator can pick another
  fitting one; the step pulls the chosen Model, checks its digest and writes its connector settings.
- «Revisar» marks an AMD GPU «sin probar»: Ollama's ROCm image has not been tried on one (#237).
- The fit rule budgets speech first: speech runs on servers with 14 GiB or more, under its own cap, and a Model fits
  when the suite's floor, that cap and the Model's need fit in the server's memory. Speech is kept whenever memory
  allows it, even if that rules out a bigger Model. CPU-only servers are offered E2B and E4B only.
- The disk check (`aps/provisionador/disks.py`) adds the chosen Model's download and the engine images to the program
  floor, so the install does not fail halfway for lack of space.
- On a dedicated NVIDIA or AMD GPU a Model also fits when its need fits in the GPU's memory, on a server that reaches
  «IA»'s minimum, and the biggest the GPU holds is preselected (#237). NVIDIA's memory is what its driver reports. AMD's
  is the kernel's `mem_info_vram_total`, read only for a card whose video memory the kernel names a chip maker of, which
  it does for no integrated GPU, and only where `/dev/kfd` is there for ROCm and the pinned ROCm image carries the
  card's target. Integrated graphics, AMD's and Intel's, count as the CPU: such a server is offered what a CPU-only one
  is, and its engine gets no render device.
- On a dedicated AMD GPU Ollama runs its ROCm image, pinned by digest at the version of the standard image, from a
  second community-container definition, «ollama-rocm», with `/dev/kfd` and `/dev/dri`. Both definitions carry one
  container name and one volume, so when the «IA» step finds a GPU that asks for the other definition, the switch removes
  the engine that ran and starts the other with the downloaded Models in place. The pins gate covers both images.
- Qwen 3.5 9B and Gemma 4 12B are listed for GPU servers with no automated check and no label (the owner's ruling).

## Considered Options

- Mirroring the Models in our own registry: rejected. Each install pulls from Ollama's registry by tag and keeps the
  Model only at its pinned digest; a moved tag is refused (#235, the spec's out-of-scope ruling).
- Measuring each Model's accuracy or speed before listing it: rejected, the ruling of 2026-11-10 stands (ADR 0002):
  the bar no longer chooses the Model, and a Model's published requirements are all the list needs.

## Consequences

- Ollama in the suite, the digest pin and the refusal of a moved tag (ADR 0001) stay; "one pinned Model" and "the Model
  is gemma4:e2b" (ADR 0002) go: the release may serve several Models, one chosen per server.
- ADR 0005 gains one exception: «IA»'s admin page manages Models on the engine — pulling a new one, switching and
  deleting — while generation still reaches the Model only through Nextcloud's AI layer.
- Adding a Model costs no benchmark run: its published requirements land in the list, the pins gate watches its tag,
  and the fit rule offers it wherever the server holds it.
- The wizard's disk check, its speech rule and the engine's memory cap now answer the Model list's needs, so a server
  that reaches «IA»'s minimum always leaves the preselected Model its room.
