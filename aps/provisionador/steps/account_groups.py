# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Cuentas de servicio» holds the service accounts the server has, and «Cargos» the cargo accounts, each group exactly
those (teams.py). It runs after «IA», whose app makes its accounts, and after the calendar «Efemérides Salud», whose
step makes its owner."""

import teams

from steps import people
from steps.cargo_accounts import members

NAME = "Cuentas de servicio y de cargo"
NEEDS = ("cargo_accounts", "local_ai", "efemerides")
WRONG = (
    "Estos grupos no tienen exactamente sus cuentas: {}. Presiona «Reintentar»; si vuelve a ocurrir, contacta a "
    "APS Conecta."
)


def wanted(context):
    """The accounts each of the two groups holds, by the group's id."""
    return {
        teams.CARGO_ACCOUNTS: {
            account["user"]
            for account in teams.cargo_accounts(context.teams, context.centre["type"])
        },
        teams.SERVICE_ACCOUNTS: people.accounts(context.suite).keys()
        & set(teams.SERVICE_USERS),
    }


def run(context):
    held = members(context.suite)
    for group, users in wanted(context).items():
        for user in sorted(users - set(held[group])):
            context.suite.occ("group:adduser", group, user)
        for user in sorted(set(held[group]) - users):
            context.suite.occ("group:removeuser", group, user)
    return check(context)


def check(context):
    held, names = members(context.suite), teams.groups(context.centre["type"])
    wrong = [
        names[group]
        for group, users in wanted(context).items()
        if set(held.get(group, ())) != users
    ]
    return [WRONG.format(", ".join(wrong))] if wrong else []
