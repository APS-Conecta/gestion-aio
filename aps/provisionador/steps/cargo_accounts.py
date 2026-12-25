# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The cargo accounts teams.py declares, each in its groups, with a first password the passwords file lists, and each a
group admin of the groups teams.py has it administer: the director's and subdirector's of «Todo el personal», so they
set a temporary password for any staff member, a sector's or unidad's jefatura of its own Team group alone, so the
directorate's passwords are out of their reach; no other account is a group admin, but what an upgrade keeps of the group admins
administrators made after «Listo» (`steps.kept`). An account that exists keeps its password, and an account is in the
cargo groups (teams.ROLES) of its own cargo alone. The passwords file never lists a password for an account this server
did not make, as one a copy brought back."""

import contextlib
import json

import spreadsheet
import teams
from suite import Unreachable

import steps
from steps import passwords, people

NAME = "Cuentas de cargo"
NEEDS = ("suite_steps",)
MISSING = (
    "Estas cuentas de cargo no existen o no están en sus grupos: {}. Presiona «Reintentar»; si vuelve a "
    "ocurrir, contacta a APS Conecta."
)
GROUP_ADMINS = (
    "Los administradores de grupo de estas cuentas no quedaron como los declara «Equipos» (solo las "
    "cuentas de cargo: las de director y subdirector, de «Todo el personal»; las de jefatura de sector y de "
    "unidad, solo de su equipo): {}. Presiona «Reintentar»; si vuelve a ocurrir, contacta a APS Conecta."
)
PLACED = "Hay personas del equipo directivo en un sector o unidad"
PLACED_WHY = (
    "La jefatura de un sector o unidad puede dar una contraseña temporal a las personas de su equipo, y en uno hay "
    "personas del equipo directivo: {}. Para que no pueda cambiar las suyas, quítalas de ese grupo en «Cuentas»."
)
TOLD = "directorate_told"  # in the record: the Team groups of each person the administrators were told of
KIND = "group_admins"  # in the record: the groups each cargo account was made a group admin of, by its username


def members(suite):
    """Each group's members, by the group's id."""
    held = json.loads(suite.occ("group:list", "--info", "--output=json")) or {}
    return {group: info["users"] for group, info in held.items()}


def declared_admins(context):
    """The groups each cargo account administers, by its username, as teams.py declares them."""
    return {
        account["user"]: account["administers"]
        for account in teams.cargo_accounts(context.teams, context.centre["type"])
    }


def group_admin_changes(context):
    """Each account whose group-admin groups differ from the wanted ones, by its username, with the wanted ones: every
    cargo account administers the groups teams.py declares for it, and no account administers another group but what
    an upgrade keeps (`steps.kept`)."""
    declared, held = declared_admins(context), context.suite.group_admins()
    kept = steps.kept(context, KIND, held, declared)
    wanted = {
        user: sorted({*declared.get(user, []), *kept.get(user, [])})
        for user in declared.keys() | held.keys()
    }
    return {
        user: groups
        for user, groups in sorted(wanted.items())
        if groups != sorted(held.get(user, []))
    }


def tell_placed(context, held):
    """The administrators' notification of the directorate's people whom somebody put in a sector's or unidad's Team
    group in «Cuentas», where they stay, unless the record says they were told; one Nextcloud does not take waits for
    the next run."""
    names = {group: name for name, group in spreadsheet.places(context.teams).items()}
    placed = {
        user: groups
        for role in teams.DIRECTORATE
        for user in held.get(role, ())
        if (groups := [group for group in names if user in held.get(group, ())])
    }
    told = steps.records(context).get(TOLD, {})
    if all(told.get(user) == sorted(groups) for user, groups in placed.items()):
        return
    people = [
        f"{user} ({', '.join(names[group] for group in groups)})"
        for user, groups in placed.items()
    ]
    with contextlib.suppress(Unreachable):
        context.suite.notify(PLACED, PLACED_WHY.format(", ".join(people)))
        steps.record(context, TOLD, placed, [])


def run(context):
    suite, accounts = (
        context.suite,
        teams.cargo_accounts(context.teams, context.centre["type"]),
    )
    found, listed = people.accounts(suite), passwords.accounts(context.folder)
    first = passwords.first(
        context,
        {
            account["user"]: account["name"]
            for account in accounts
            if account["user"] not in found or account["user"] in listed
        },
    )
    held = members(suite)
    for account in accounts:
        if account["user"] not in found:
            suite.add_user(account["user"], account["name"], first[account["user"]])
        for group in account["groups"]:
            if account["user"] not in held.get(group, ()):
                suite.occ("group:adduser", group, account["user"])
        for group in teams.ROLES.keys() - {*account["groups"]}:  # a cargo it lost
            if account["user"] in held.get(group, ()):
                suite.occ("group:removeuser", group, account["user"])
    for user, groups in group_admin_changes(context).items():
        suite.group_admin(user, groups)
    tell_placed(context, held)
    return steps.record(context, KIND, declared_admins(context), check(context))


def check(context):
    held = members(context.suite)
    missing = [
        account["user"]
        for account in teams.cargo_accounts(context.teams, context.centre["type"])
        if any(
            account["user"] not in held.get(group, ()) for group in account["groups"]
        )
    ]
    changes = group_admin_changes(context)
    return ([MISSING.format(", ".join(missing))] if missing else []) + (
        [GROUP_ADMINS.format(", ".join(changes))] if changes else []
    )
