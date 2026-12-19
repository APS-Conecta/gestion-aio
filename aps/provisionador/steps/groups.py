# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The groups: the staff-wide group, the four categories and the roles every establishment shares, by the ids and names
teams.py gives them."""

import json

import teams

NAME = "Grupos y equipos"
NEEDS = ("start",)
MISSING = "Nextcloud no tiene estos grupos, o los tiene con otro nombre: {}. Presiona «Reintentar»; si vuelve a ocurrir, contacta a APS Conecta."


def held(suite):
    """Each group's display name and members, by the group's id."""
    return json.loads(suite.occ("group:list", "--info", "--output=json")) or {}


def members(suite):
    """Each group's members, by the group's id."""
    return {group: info["users"] for group, info in held(suite).items()}


def run(context):
    found = held(context.suite)
    for group, name in teams.groups(context.centre["type"]).items():
        if group not in found:
            context.suite.occ("group:add", f"--display-name={name}", group)
        elif found[group]["displayName"] != name:
            context.suite.group_name(group, name)
    return check(context)


def check(context):
    found = held(context.suite)
    missing = [
        name
        for group, name in teams.groups(context.centre["type"]).items()
        if found.get(group, {}).get("displayName") != name
    ]
    return [MISSING.format(", ".join(missing))] if missing else []
