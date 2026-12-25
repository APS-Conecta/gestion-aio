<!--
  - SPDX-FileCopyrightText: 2026 APS Conecta
  - SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 8. The reader opens documents in a container without network

Accepted, 2026-12-23 (spec APS-Conecta/ia#208, ticket #372).

## Context

«Buscar en documentos» needs the text of every document in the suite, scans included, and where each passage stands. A
document is the least trusted thing the suite holds: anyone can send one, and the programs that open PDFs and images
have a long record of holes. Whatever opens it must not reach Nextcloud, the database or the internet.

## Decision

- A small image of our own, the reader (`aps/images/reader`), takes one file over HTTP and answers its passages or the
  reason it cannot be read. It comes from Buscador Documental's worker, without its database, queue and vectors.
- It runs as two containers of that image. The supervisor answers on the suite's network and never opens a file. The
  parser opens it and has no network. They share one scratch volume and nothing else, and neither holds a secret.
- The parser opens each file in a child process with limits on size, pages, pixels, cells and time, and ends it when it
  passes one. The supervisor checks the answer's size and shape as it would a stranger's.
- One file at a time, on one processor. The volume is emptied before the answer is sent, and the logs hold no text and
  no file name.
- PDFium reads and draws PDFs, and Tesseract reads scans in Spanish. This replaces Buscador's OCRmyPDF, Ghostscript,
  pikepdf and pypdf: one library opens a PDF where four did.

## Considered Options

- One container that closes the network for the child with `unshare`: Docker's default profile refuses it, and allowing
  it weakens the container more than it protects (tested for Buscador Documental's ADR 0011, 2026-10-17).
- The parsing inside Nextcloud's container: a hole in a parser would then hold everyone's files.
- Nextcloud's own text extraction for the search bar: it gives a file's text without pages, articles or sections.

## What is isolated and what is not

Tested on every release, inside the image: no network from the parser, a read-only root, no capabilities and no setuid
program that could give one, a memory cap of 1 GiB between both, and no file left. AIO drops only `NET_RAW` from a
container's bounding set and lets it swap as much again as its cap. Not isolated: both containers write to the same
volume as the same user, so a document that took the parser over could forge the answer about itself, or keep the reader
busy. The volume holds one document at a time, and after each one the parser ends every other process in its container, so nothing a document started sees the
next. One that altered the parser's own process, which runs as the same user, still could. This holds only while each
supervisor has a volume of its own.

## Consequences

- The memory cap is 1 GiB, 896 MiB of it the parser's. Measured 2026-12-23: 43 MiB on 100 pages of text, 154 MiB
  with OCR, and 228 and 280 MiB on two large photos from a phone, which are drawn smaller before they are read; one
  of 50 million pixels with transparency took 616 MiB.
- Six Chilean laws gave every one of their articles by name. On law pages turned into poor scans (tilted, blurred,
  noisy, upside down), 97 % or more of the words came out right, at 3 to 5 seconds a page. The centre's own scans are
  still to be tested (#379).
- A file over 1000 pages or 250 MiB, or one that takes over an hour, is not read, and gives its reason.
- In AIO's container definitions, an `internal_port` of `none` asks for no network (#374).
