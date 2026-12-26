<!--
  - SPDX-FileCopyrightText: 2026 APS Conecta
  - SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 5. Our apps reach the Model only through Nextcloud's AI layer

Accepted, 2026-11-18 (the «IA» plan's grill; ticket #167). Amended 2026-12-12 (spec #228, ticket #235)
and 2026-12-26 (spec APS-Conecta/ia#208, ticket #375).

«IA» and every other APS app ask the Model only through Nextcloud's TaskProcessing, which the standard OpenAI connector
(`integration_openai`) answers from «IA local» (gestion-aio ADR 0001, 0002). No app calls the model server directly. So the
backend can change in Nextcloud's AI settings without touching an app, and «IA» reuses what #90 already built. «IA» is
not a chatbot, so it needs no word-by-word answers, which NC 34's TaskProcessing can't give.

Two exceptions (amended, [ADR 0006](0006-the-suite-ai-serves-a-model-of-the-release-s-list-fitted-to-each-server.md)):

- «IA»'s admin page manages Models on the engine — pulling a new one, switching and deleting — while generation keeps
  going through TaskProcessing.
- «IA» may ask the engine for vectors, from the embedding model, for «Buscar en documentos»: Nextcloud 34's AI layer
  has no task for it. All writing keeps going through TaskProcessing.

## Considered Options

- **LM Studio** (headless llmster on the host): its terms (2026-08-23) allow internal use only and forbid distributing
  it, so the installer can't ship it. Its API tokens can only be made in the desktop app, so a headless server runs with
  no authentication. Its Docker image is a CPU-only preview, and it runs outside AIO's restart and backup. Rejected for
  the suite server. An establishment with a GPU PC may still point the connector at LM Studio's desktop app.
- **llm2** (Nextcloud's ExApp): it needs AppAPI and HaRP with Docker access, at least 12 GB of RAM, and 7–9B models.
  It "hogs all cores" and can't scale. On the demo box (2026-11-17), version 2.8.0 needed a Python shim to run.
  Rejected.
- **«IA» calling Ollama directly**: it would stream, but it would duplicate the connector's address and model settings,
  and only a chat needs streaming. Rejected.

## Consequences

- #95's path (Assistant tool calling through Context Agent, the MCP connector and auditoria) is dropped. Assistant stays
  for chat. HaRP stays off.
- No app can rely on streaming before Nextcloud 35's TaskProcessing offers it.
