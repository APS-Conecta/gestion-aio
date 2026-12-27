# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Removes the suite from Docker: its containers, its network, its volumes and its images, each by its exact name. It
begins only with all that is kept where the report says it is."""

import machine

NAME = "Quitar la suite"
MISSING = "{} no está donde se dejó, así que no se quitó nada."
# Docker tells an image's tag and its digest apart: the second look finds what the first left.
KINDS = (
    ("containers", "los contenedores de la suite"),
    ("networks", "la red de la suite"),
    ("volumes", "los volúmenes de la suite"),
    ("images", "las imágenes de la suite"),
    ("images", "las imágenes de la suite"),
)


def run(work):
    for kept in work.things:
        if not kept["path"].exists():
            raise machine.Stop(MISSING.format(kept["path"]))
    work.foreign = machine.foreign_images()
    for kind, called in KINDS:
        work.remove_all(kind, called)
