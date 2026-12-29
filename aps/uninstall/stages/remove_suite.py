# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Removes the suite from Docker, all but the Entrance: its containers, its network, its volumes and its images, each by
its exact name."""

import machine

NAME = "Quitar la suite"
# Docker tells an image's tag and its digest apart: the second look finds what the first left.
KINDS = (
    ("containers", "los contenedores de la suite"),
    ("networks", "la red de la suite"),
    ("volumes", "los volúmenes de la suite"),
    ("images", "las imágenes de la suite"),
    ("images", "las imágenes de la suite"),
)


def run(work):
    # with those that one that was cut found: their containers may be gone
    work.foreign = list(dict.fromkeys([*work.foreign, *machine.foreign_images()]))
    work.remember()
    for kind, called in KINDS:
        work.remove_all(kind, called)
