<!--
  - SPDX-FileCopyrightText: 2026 APS Conecta
  - SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 4. Speech-to-text runs Parakeet in a small container of our own

Accepted, 2026-12-01 (spec APS-Conecta/ia#53, ticket #175); engine and model changed 2026-12-25 (tickets #491
and #505).

«Escriba Virtual» needs Spanish speech-to-text that keeps up live on any suite machine, CPU only, without crowding the
Model. We run Parakeet Ultra (8-bit, transcribe.cpp), NVIDIA's Parakeet TDT 0.6B v3 as Moondream trained it further, as
the Speech model in our own small image (`aps/images/speech`), pinned by digest like «IA local»'s Ollama, with its
threads capped (`threads()` in `aps/images/speech/speech.py`: half the cores, 1 to 4) and one request at a time
(`main()` serves through a single-threaded `HTTPServer`), and reach it only through Nextcloud's AI layer:
integration_openai's separate speech address (`stt_url`), language `es`, while text stays on Ollama.

On 40 Chilean Spanish utterances cut into live-sized pieces (2026-11-29, v3 on sherpa-onnx) it made the fewest errors (5
per 100 words), kept punctuation, wrote nothing on silence, and cost the least CPU (about 0.2 CPU-seconds per second of
audio on 2 threads) in 1.3 GB of memory.

## The engine

transcribe.cpp replaces sherpa-onnx because it can also use a graphics card of any brand (ticket #360 adds that; the
processor stays the default) and every part of it has a licence that lets the suite publish it. One engine and one model
file serve both. On the processor, with Chilean Spanish and v3, against sherpa-onnx (2026-12-25, ticket #484):

- It makes fewer word errors: 3.4 against 5.1 per 100 words in live-sized pieces, and 4.5 against 5.0 on the 40
  utterances above.
- It takes about 40 % more processor time, and is still about 6 times faster than real time on 2 threads.
- Both engines lose whole sentences, with no error, in some clips of 30 s or more, and transcribe.cpp writes English
  words in some clips of 28 s or more. So `parts()` in `aps/images/speech/speech.py` cuts audio of more than 20 s at its
  quietest point, into parts of 19 s at most. Cut so (ticket #491), 52 clips of 30 s lost no sentence and held no English
  word; of 32 clips of 60 s none lost a sentence, but one speaker's still held English words, in parts of 13 s.

transcribe.cpp has one main maintainer. The second choice is NVIDIA's own NeMo-Speech.cpp: the same kind of engine, for
the same model.

## The model

Parakeet Ultra replaces v3 because v3 can write English in place of the Spanish that was said: «Voy a hacer ejercicio
con mi amiga Verónica» came back as «I'm sorry with my amiga Veronica». The fault is in v3's weights: at 16 bits it
writes the same English, and it takes no language. Ultra has the same size, licence and interface. Both on
transcribe.cpp, on the processor, with 669 clips of the same public Chilean Spanish recordings (2026-12-25, ticket #505):

- Ultra wrote the clip above in Spanish, and in 40 variants of its two failing parts (shifted, shortened, louder,
  quieter, with noise) no English; v3 wrote English in 11 of them.
- It made 714 word errors in 20,160 words against 756, lost no sentence, and wrote nothing on silence.
- It takes the same processor time (0.30 seconds per second of audio) and the same memory.

## Considered Options

- Ollama + gemma4:e2b: nothing new to run and nearly as accurate, but 13–18× the CPU and 6.3 GB, so live text falls
  far behind on CPU, and meetings would queue with every other AI request.
- whisper.cpp + Whisper small: more errors (8.5), invents text on silence without a voice filter, and the official image
  needs AVX2.
- stt_whisper2: needs AppAPI and HaRP, which the suite keeps off; it takes every core and has no language setting.
- Vosk: no punctuation or capitals.
- NVIDIA's Nemotron Labs Unified ASR 0.6B, told that the language is Spanish: more errors than v3 (4.5 against 3.6 per
  100 words in live-sized pieces), one lost sentence, and still some English words.

## Consequences

- The model's CC-BY-4.0 licence asks for credit to NVIDIA and Moondream in the suite's documentation; the image carries the
  licence and the credit in `/usr/share/doc/parakeet/MODEL-LICENSE`.
