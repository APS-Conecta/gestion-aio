# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Recovery sheet: the one page «Listo» asks the operator to download, with the suite's address, where the nightly
backup goes, the key that opens it and the port the calls use. It holds no account and no other secret. The fields are named as
«Almacenamiento» names them, so that a person copies them to a restore."""

import re
from html import escape, unescape
from types import SimpleNamespace

import ports
from steps.storage import backup_disk, disk_name

FILE = "hoja-de-recuperacion.html"
PAGE = """<!DOCTYPE html>
<html lang="es-CL">
<head>
<meta charset="utf-8">
<title>Hoja de recuperación</title>
<style>
@page {{ margin: 2cm; }}
body {{ font-family: sans-serif; max-width: 40em; margin: 2em auto; padding: 0 1em; }}
dt {{ font-weight: bold; margin-top: 1em; }}
dd {{ margin: 0.25em 0 0; font-family: monospace; font-size: 1.2em; overflow-wrap: anywhere; }}
</style>
</head>
<body>
<h1>Hoja de recuperación · APS Conecta Gestión</h1>
<p>Sirve para recuperar las copias de seguridad si se pierde el servidor: imprímela o guárdala en un lugar seguro,
aparte del servidor.</p>
<dl>
{}
</dl>
</body>
</html>
"""


def fields(sheet):
    """What a sheet names, as a person reads it: {term: value}."""
    return {
        term: unescape(value)
        for term, value in re.findall(r"<dt>(.*?)</dt>\n<dd>(.*?)</dd>", sheet)
    }


def text(name, choice, suite):
    """The sheet's HTML for the suite at `name`, whose backup goes where `choice`, «Almacenamiento»'s, says. A backup
    disk that is gone since «Listo» is not named, and its folder still is, as AIO holds it."""
    context = SimpleNamespace(suite=suite, backups=choice)
    ssh = (choice or {}).get("ssh")
    if ssh:
        place = [
            ("Nombre o dirección", ssh["host"]),
            ("Puerto", ssh["port"]),
            ("Usuario", ssh["user"]),
            ("Carpeta", ssh["folder"]),
        ]
    else:
        try:
            disk = backup_disk(context)
        except LookupError:
            disk = None
        place = [("Disco", disk_name(disk))] if disk else []
        place.append(("Carpeta", suite.backup_settings()[0]))
    fields = [
        ("Dirección de la suite", f"https://{name}"),
        *place,
        ("Clave de las copias", suite.secrets()["backup_password"]),
    ]
    if calls := ports.stored().get("calls"):
        fields.append(("Puerto de las videollamadas", f"{calls} (TCP y UDP)"))
    return PAGE.format(
        "\n".join(
            f"<dt>{term}</dt>\n<dd>{escape(str(value))}</dd>" for term, value in fields
        )
    )
