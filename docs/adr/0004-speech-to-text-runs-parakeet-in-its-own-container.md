<!--
  - SPDX-FileCopyrightText: 2026 APS Conecta
  - SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 4. Speech-to-text runs Parakeet in a small container of our own

Accepted, 2026-12-01 (spec APS-Conecta/ia#53, ticket #175).

«Escriba Virtual» needs Spanish speech-to-text that keeps up live on any suite machine, CPU only, without crowding the
Model. We run NVIDIA's Parakeet TDT 0.6B v3 (int8, sherpa-onnx) as the Speech model in our own small image
(`aps/images/speech`), pinned by digest like «IA local»'s Ollama, with its threads capped (`threads()` in
`aps/images/speech/speech.py`: half the cores, 1 to 4) and one request at a time (`main()` serves through a
single-threaded `HTTPServer`), and reach it only through Nextcloud's AI layer: integration_openai's separate speech
address (`stt_url`), language `es`, while text stays on Ollama.

On 40 Chilean Spanish utterances cut into live-sized pieces (2026-11-29) it made the fewest errors (5 per 100 words), kept
punctuation, wrote nothing on silence, and cost the least CPU (about 0.2 CPU-seconds per second of audio on 2 threads)
in 1.3 GB of memory.

## Considered Options

- Ollama + gemma4:e2b: nothing new to run and nearly as accurate, but 13–18× the CPU and 6.3 GB, so live text falls
  far behind on CPU, and meetings would queue with every other AI request.
- whisper.cpp + Whisper small: more errors (8.5), invents text on silence without a voice filter, and the official image
  needs AVX2.
- stt_whisper2: needs AppAPI and HaRP, which the suite keeps off; it takes every core and has no language setting.
- Vosk: no punctuation or capitals.

## Consequences

- The model's CC-BY-4.0 licence asks for credit to NVIDIA in the suite's documentation; the image carries the licence
  and the credit in `/usr/share/doc/parakeet/MODEL-LICENSE`.

## Amendment, 2026-12-24: the device (ticket APS-Conecta/gestion-aio#360, spec #228)

The Speech model may run on an NVIDIA GPU. `speech.py` reads `SPEECH_DEVICE` at start: `auto` (the default), `gpu` or
`cpu`; any other value stops the start. With `auto` or `gpu`, `load()` uses the GPU only when the image's sherpa-onnx
is built with CUDA, the NVIDIA driver shows a GPU, and the model loads on it and answers a warm-up; otherwise it logs
why and uses the CPU. `GET /v1/models` names the device in use. The image in `aps/images/speech` has no CUDA build, so
it runs on the CPU.

