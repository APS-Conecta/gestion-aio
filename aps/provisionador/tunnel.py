# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The SSH tunnel recipe: how an operator on another network reaches a page that the server serves."""


def recipe(port, suffix):
    """The command to run on the operator's own computer and the localhost form of the link, for the page
    at `port`; `suffix` is the link's path and secret."""
    return (
        "Si estás en otra red, abre un túnel SSH. Ejecuta esto en tu computador (no en el servidor):\n\n"
        f"    ssh -L {port}:localhost:{port} <usuario>@<servidor>\n\n"
        "Sin cerrar esa conexión, abre en tu navegador:\n\n"
        f"    https://localhost:{port}{suffix}\n"
    )
