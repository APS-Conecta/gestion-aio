# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The SSH tunnel recipe: how an operator on another network reaches a page that the server serves. Its text
is in tunnel.txt, which the repair command reads too (aps/command/aps-conecta.sh)."""

from pathlib import Path

TEXT = Path(__file__).with_name("tunnel.txt")


def recipe(port, suffix):
    """The command to run on the operator's own computer and the localhost form of the link, for the page
    at `port`; `suffix` is the link's path and secret."""
    return TEXT.read_text(encoding="utf-8").format(port=port, suffix=suffix)
