<!--
  - SPDX-FileCopyrightText: 2026 APS Conecta
  - SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 11. Each centre searches places with its own Photon

Accepted, 2026-12-31 (spec APS-Conecta/territorio#504, ticket #779).

## Context

Staff look for streets, places and addresses of Chile on Territorio's map, and need answers while they type.
OpenStreetMap's public search service forbids that («Auto-complete search … you must not implement such a service on the
client side using the API»), and Photon's public server is only for occasional searches. What people type can be a
neighbour's name or address, so it should not leave the centre with every key.

## Decision

- **Every centre runs its own place search**, a container of the suite with an image of our own, `gestion-places`
  (`aps/images/places`), for x86_64. No centre asks another one, and we run no search server for them.
- **The program is Photon** (Apache-2.0), made for searching OpenStreetMap's data while typing. Its version is pinned by
  checksum and its own API is served as it is, on port 2322. `/status` gives the date of the data.
- **A small program of ours starts it and renews its data** (`places.py`). It holds port 2322 and joins each caller to
  Photon, which listens inside the container alone; while no Photon listens, it answers every search with 503.
- **We prepare the database, once a week, for everyone.** All of Chile takes about 2.4 GB of memory and nine minutes to
  prepare, too much for a centre, and 940 MB of disk once made. The image that serves it can also prepare it
  (`places.py prepare`). The rows come from the dump GraphHopper publishes, © OpenStreetMap contributors, ODbL.
- **The database is published in our registry under one name**, `ghcr.io/aps-conecta/gestion-places-data:latest`, always
  the newest, open to anyone (`data.py`, in `.github/workflows/aps-places.yml`). It is an image of one layer with the
  content of `/data`; its digest is its checksum, and its labels give the date of the data and its licence and credit. It
  is published only after known searches found their places in it and when it is not much smaller than the last one. A
  Photon that cannot read the databases of the one before it takes a new name, so a centre with the earlier one goes on.
- **The database lives in the container's volume and stays out of the backup.** It holds nothing of the centre and can be
  downloaded again. It does not travel in the image either: a Suite release pins its images (ADR 0007), and the data
  changes every week.
- **Each centre renews its database by itself.** The container looks for a newer one when it starts, once a night
  between 08:00 and 10:00 UTC, at an hour drawn at random, and every hour while it has none. The suite's own night,
  which stops the containers, begins at 06:00 UTC by default, so with that hour the two don't meet. It asks our registry
  with an anonymous token and sends nothing of the centre. It unpacks the database beside the one in use as it arrives,
  so the disk holds two at most, and checks the layer's digest before it uses it. Unpacked, a database takes 1.55 times
  its packed size: with less free than twice that size and 5 GB for the rest of the server it downloads nothing, the log
  says so and the next look decides again. Two open at once don't fit under the
  ceiling: it stops Photon, starts it on the newest database that opens and deletes the others. A download that fails
  changes nothing, and a database that does not open is deleted and the one before it goes on.
- **It runs without root or capabilities, on a read-only root, under a ceiling of 640 MiB**, with a Java heap of 320 MiB.
  Only its volume is written.
- **No log holds what is searched.** Photon and the OpenSearch inside it log their start and their faults, without the
  text of a request, and `places.py` logs no request. The image's test searches, makes searches fail and reads the
  container's log and the ones in the volume.

## Considered Options

- OpenStreetMap's public service, Nominatim, while typing: its rules forbid it.
- One search server of ours for all centres: what people type would leave the centre, and one fault would stop the search
  of all of them.
- Nominatim in each centre: it needs a PostgreSQL database of its own and does not search half-typed words.
- Each centre prepares its own database: a server with 8 GB cannot spare the memory.

## Consequences

- The suite takes another container, its memory ceiling and its disk.
- A place added to OpenStreetMap reaches the centres with the next week's database.
- GraphHopper's dump comes with no promise. If it stops, each centre keeps the last database it has.
