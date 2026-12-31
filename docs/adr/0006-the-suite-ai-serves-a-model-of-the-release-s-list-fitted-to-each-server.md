<!--
  - SPDX-FileCopyrightText: 2026 APS Conecta
  - SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 6. The Suite AI serves a Model of the release's list, fitted to each server

Accepted, 2026-12-12 (spec #228, ticket #235). Amended 2026-12-26 (spec APS-Conecta/ia#208, ticket #375) and
2026-12-31 (spec APS-Conecta/ia#309, tickets #772, #773, #774, #775 and #776). Supersedes [ADR 0001](0001-the-suite-ai-runs-ollama-in-the-suite-with-one-pinned-model.md) and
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
- «Revisar» lists the Models the fit rule allows, each with its download size, and preselects E4B where an NVIDIA card
  holds it by that rule, as one of 8 GB or more does, and E2B elsewhere (#772). The owner decided it because E4B is right more
  often: on 24 questions about made-up actas, each with 20 passages, on a real card of 16 GB on 2026-12-30, two graders
  found E4B right in 16 with no false claim, and E2B right in 8 with 4. On a card of another brand it stays E2B until one
  has been tried. With a GPU, every Model but E2B, and but E4B on NVIDIA's, says that APS Conecta has not tested it on
  one (the owner's ruling of 2026-12-25, #538). E2B, E4B and Qwen 3.5 4B, which is not on the
  list, have run on a real card, by hand, on 2026-12-30 and 31. The Operator can pick another fitting one; the step pulls
  the chosen Model, checks its digest and writes its connector settings. Once «Instalar»
  was pressed it marks the Model in use instead, also one the list no longer carries, so a pick is always a change
  (#515). On a restored server, before «Instalar», it marks the copy's Model while this server can run it, E2B
  otherwise, with a card too, and another pick made there is the one the step writes (#570).
- An upgrade never changes the Model in use, also once the list no longer carries it: it keeps answering and «IA» asks
  the admins for another (the owner's ruling of 2026-12-24, #239). Off the list, its need is the size the engine holds,
  rounded up to GiB, which for the listed ones gives the need the list states. Only when the server cannot run it, or
  the engine no longer holds one that left the list, does E2B take its place, and the old one is
  deleted once the new one answers.
- The fit rule budgets speech first: speech runs on servers with 14 GiB or more, under its own cap, and a Model fits
  when the suite's floor, that cap, the reader's (ADR 0008) and the Model's need fit in the server's memory. The
  reader's does not count for the Model in use, so its arrival replaces none: on a server of 13 or 15 GiB, E4B stays
  where it is in use and is not offered elsewhere (#374). Speech is kept whenever memory
  allows it, even if that rules out a bigger Model. CPU-only servers are offered E2B and E4B only.
- The list also pins the embedding model, bge-m3, which makes the vectors of «Buscar en documentos» in «IA»
  (APS-Conecta/ia#209 measured it). It is marked as such and never offered: it writes nothing. It takes only what is
  left, 2 GiB, after the suite, speech, the reader and the Model in use, so it changes no Model offered, preselected or
  kept. On a CPU-only server that is 16 GiB with E2B and 18 with E4B.
- A graphics card takes the Model, then the embedding model, then speech, each only if it fits whole beside the earlier
  ones, for Ollama unloads one model there to load another that does not fit whole. What does not fit runs on the
  processor when the server's memory has room, where a Model that the card holds takes none. So with E4B a card of 8 GB
  holds the Model alone, one of 10 the embedding model too, and one of 16 all three. The figures are the published ones,
  E4B 7 GiB, bge-m3 2 and speech its cap, 2: on a real card of 16 GB, on 2026-12-30,
  `nvidia-smi` showed E4B taking 5.0 GiB, and E4B with bge-m3 5.8 GB. No card of 8 GB has run E4B yet: the first will be
  the release's own card test (#771). A card whose memory cannot be read is not known to hold any. When Ollama does not
  use the card, speech may.
- The «IA» contract says when the embedding model runs on the processor (`embeddings_device`, CONTEXT.md), for the
  engine would put it on the card. The Speech model's container is told by `SPEECH_DEVICE` (ADR 0004), which only the
  step sets: an Upgrade, which runs no wizard, moves no model.
- Where it runs, the engine keeps two models loaded, or each question would push the Model out of memory; elsewhere,
  one. The engine's cap is the same either way: all that the suite's floor and speech leave, which there holds both.
  The step decides on the embedding model once the Model is settled, and downloads it last, while the Model already
  answers. Without room, or when the download fails or its tag moved, the step stays green, the install log says so and
  «IA» searches by words.
- An administrator who switches to a larger Model on «IA»'s page may leave the embedding model without its room. The
  suite learns of it at the step's next run, which then moves the embedding model and speech to the processor or, without
  room there, takes the embedding model out of use: the Model comes first.
  Until then the engine stays under its cap, and Ollama unloads one of the two when a load runs out of memory, so
  answers can be slower and a question may be searched by words alone. At a boot that finds no usable GPU, `fit-model`
  applies the same rule at once.
- The Model in use stays loaded, on every server, with or without a card, so a question does not wait for that. The
  engine lets go of no model by itself (`OLLAMA_KEEP_ALIVE`), and every run of the Suite app's step loads the Model in
  use, as its questions ask for it. The step runs each time Nextcloud's container starts, by the engine's definition
  (`nextcloud_exec_commands`): with the server, and after each backup and update, when AIO makes both containers again.
  A load that fails stops no start: Nextcloud's cron runs the step again from ten minutes later on, as it does when the
  engine does not answer. An engine that starts alone, as after a crash, loads the Model with its next question.
- A Model that is deleted is let go of first, for the engine keeps a deleted one loaded.
- The disk check (`aps/provisionador/disks.py`) adds the chosen Model's download, the embedding model's where it may run
  and the engine images to the program floor, so the install does not fail halfway for lack of space.
- On a dedicated GPU a Model also fits when its need fits in the GPU's memory, on a server that reaches «IA»'s minimum
  (#237). NVIDIA's memory is what its driver reports and AMD's what the kernel does; for Intel's the kernel has no
  figure (read at Linux 6.12 and 6.17). A GPU whose memory cannot be read is used all the same, with the Models of a
  CPU-only server.
- One engine image serves every server, the pinned standard one, and Ollama decides whether it can use the GPU (the
  owner's ruling of 2026-12-25, #237): NVIDIA's through the NVIDIA Container Toolkit, the other brands' through Vulkan on
  the render devices. The suite keeps no list of cards. It tells a dedicated GPU from integrated graphics, which Ollama
  leaves out and which count as the CPU, by what the kernel says of them: an integrated AMD GPU has a sensor on the
  voltage it shares with the processor, and an integrated Intel one has a PCI address of its own.
- What a server really does is read, not assumed: the step loads the Model, asks Ollama how much of it is in the GPU's
  memory and says so in the log at «Listo». A GPU that Ollama cannot use never stops «IA»: a Model fitted to the GPU
  alone that Ollama leaves on the processor, or that does not answer, gives way to the Model in use when the processor
  can run it, also off the list (#515), and otherwise to E2B, and the log says why. «Revisar» marks AMD and
  Intel «sin probar» until a real card has run it.
- Of an NVIDIA card that lacks its driver or its toolkit, «Revisar» says what is missing and, before «Instalar», offers
  to install it (#775). Accepted, the wizard takes the driver from the system's repositories, in its server variant
  without a desktop, and the toolkit from NVIDIA's, whose key comes with the release; where another driver holds the
  card it asks for a restart of the server, and goes on after it. Refused or never answered, nothing changes, and
  «Instalar» waits for no restart: «IA» uses the processor. A failure takes back what was added and the log says why.
  With Secure Boot on it explains the steps and installs nothing. It makes no offer where the driver would be older than
  550, the oldest the engine works with: Debian 12 and earlier. It comes before «Instalar» so that the Model is chosen
  with the card in sight, for a Model in use never changes by itself. Docker restarts for it only when the driver
  answers without a restart of the server; the offer names the other programs' containers that stop meanwhile, and those
  that ran run after it.
- A server that loses its card does not wait for an upgrade: at each boot the unit `aps-model.service` runs the installed
  Provisionador's `fit-model`, which hands the server as it is to the Suite app's step, and that step applies its rule to
  the Model in use (#516). E2B takes the place of one that
  only the card could hold once it is there and answers, trying again until there is internet to download it, and the
  administrators get one notification. The old Model stays in Ollama until the step runs again, twenty
  minutes later or more, so a run that already asked it gets its answer.
- A card that is added, changed or comes back is used from the server's next start (#776). `fit-model` compares the card
  it finds with the one the engine's container was made with, and with the vendor and the memory of the last choice handed
  over. While they agree, as at nearly every start, nothing restarts. Otherwise it makes the engine's container
  and speech's again by the step's own code, and the contract follows. The Model in use stays and nothing is downloaded:
  the embedding model comes with the card only if Ollama has it.
  - An AMD or Intel card also needs its render devices in AIO's own container, which is made again when it lacks them,
    on the image it runs, for the installed bundle may be older. The one before is set aside until the engine works
    with the card, or, when another task takes the suite or the power goes in between, until the next try or start finds
    the new one up.
  - Whatever fails, a power cut included, leaves the suite on the processor as it was, and the journal says why. It is
    tried once at each start.
  - What restarts has the suite for itself: it waits while the night, the repair command, AIO's page, the installer or
    the start without a lost card has it, and for a night that was cut short to end. An AIO container just made is no boot
    for `lost-card.sh`, so the two do not undo each other.
  - Nextcloud's own container gets the card in the next night, when AIO makes it again.
- When «Revisar» would mark a larger Model with that card than the one in use, and the engine uses the card, each
  administrator gets one notification that leads to «Modelo», once for each card and Model. It goes away once another
  Model is in use. A card that was there at the last start tells nothing, for whoever chose E2B had it in sight.
- Qwen 3.5 9B and Gemma 4 12B are listed for GPU servers with no automated check (the owner's ruling).

## Considered Options

- Mirroring the Models in our own registry: rejected. Each install pulls from Ollama's registry by tag and keeps the
  Model only at its pinned digest; a moved tag is refused (#235, the spec's out-of-scope ruling).
- Measuring each Model's accuracy or speed before listing it: rejected, the ruling of 2026-11-10 stands (ADR 0002):
  the bar no longer chooses the Model, and a Model's published requirements are all the list needs.
- Ollama's ROCm image for AMD cards beside the standard one: rejected (#237). It adds a second engine, a list of AMD
  chips kept by hand and one more device the server must have. It can come back if a centre with an AMD card measures
  that Vulkan is too slow.

## Consequences

- Ollama in the suite, the digest pin and the refusal of a moved tag (ADR 0001) stay; "one pinned Model" and "the Model
  is gemma4:e2b" (ADR 0002) go: the release may serve several Models, one chosen per server.
- ADR 0005 gains one exception: «IA»'s admin page manages Models on the engine — pulling a new one, switching and
  deleting — while generation still reaches the Model only through Nextcloud's AI layer.
- ADR 0005 gains a second one: «IA» asks the engine for vectors, for which Nextcloud 34's AI layer has no task.
- Adding a Model costs no benchmark run: its published requirements land in the list, the pins gate watches its tag,
  and the fit rule offers it wherever the server holds it.
- The wizard's disk check, its speech rule and the engine's memory cap now answer the Model list's needs, so a server
  that reaches «IA»'s minimum always leaves E2B its room in its own memory.
