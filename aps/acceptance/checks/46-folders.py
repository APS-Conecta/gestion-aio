#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What staff do in the group folders the install made (45-equipos checks their grants), over WebDAV at the suite's
name with the first password the passwords file lists for each: a person the spreadsheet loaded (17-install) who holds
no directorate cargo and is in no group that writes in REM writes and deletes a file in a sector's, a program's, each
declared unidad's and the Intranet's folder, and
finds neither Dirección nor Subdirección in their files, nor Recursos Humanos when «Recursos Humanos» was ticked on
«Revisar»; the Secretario/a de Dirección sees Dirección and Subdirección alone of them and writes and deletes a file in
each. With «Recursos Humanos» ticked, a staff member occ gives the Recursos Humanos cargo, with the run's test password,
sees Recursos Humanos, but neither Dirección nor Subdirección, and writes and deletes a file in it. With «Estadística»
ticked, the person the spreadsheet loaded sees the folder REM and cannot write in it, and SOME's jefatura and
the Director/a write and delete a file in it. The passwords are masked in the log, never printed."""

import json
import sys
import unicodedata
from pathlib import Path
from urllib.parse import quote, unquote
from xml.etree import ElementTree

sys.path[:0] = [
    str(Path(__file__).resolve().parents[1]),
    str(Path(__file__).resolve().parents[2] / "provisionador"),
]
import teams
from browser import (
    as_person,
    first_password,
    occ,
    provisionador_file,
    provisionador_state,
    suite_name,
)
from browser import person as new_account
from steps.passwords import FILE

NOTE = "Prueba de carpetas.txt"
SECRETARY = "role-secretario-direccion"
HR_OFFICER = (
    "rrhh-prueba",
    "Prueba Encargada Personal",
    "role-recursos-humanos",
)  # username, name and cargo group

state = provisionador_state()
declared = state.get("teams", [])
suite = f"https://{suite_name()}"
passwords = provisionador_file(FILE)  # never printed
members = json.loads(occ("group:list --output=json"))
cargo = {
    account["user"]
    for account in teams.cargo_accounts(declared, state["centre"]["type"])
}
directorate = {user for role in teams.DIRECTORATE for user in members.get(role, ())}
rem, grants = teams.APP_FOLDERS["estadistica"]  # Estadística's folder, outside Unidades
rem_writers = {
    user
    for group, words in grants.items()
    if "write" in words
    for user in members.get(group, ())
}
staff = [
    user
    for user in sorted(
        set(members.get(teams.STAFF, ())) - directorate - cargo - rem_writers
    )
    if first_password(passwords, user)
]
secretaries = sorted(set(members.get(SECRETARY, ())) - cargo)
shared = [
    next((team["folder"] for team in declared if team["kind"] == kind), None)
    for kind in ("sector", "program")
]
unit_names = [
    team["name"] for team in declared if team["kind"] == "unidad"
]  # the unidades the operator declared, a standard one removed and another added (17-install)
# The units of the ticked optional apps' folders: Recursos Humanos when «Recursos Humanos» was ticked.
ticked = teams.app_folders(state.get("optional", []))
apps = [
    mount.removeprefix("Unidades/") for mount in ticked if mount.startswith("Unidades/")
]
restricted = {*teams.PRIVATE, *apps}  # the units only their cargos see
made = {}  # the password of each account this check makes, by username
if not (staff and secretaries and all(shared)):
    sys.exit(
        "the install loaded no staff member with a first password outside the directorate and the groups that write in "
        f"{rem}, no Secretario/a de Dirección or no sector and program"
    )


def url(user, path):
    return f"{suite}/remote.php/dav/files/{user}/{quote(path)}"


def password(user):
    return (
        made.get(user)
        or first_password(passwords, user)
        or sys.exit(f"the passwords file does not list {user}")
    )


def writes(user, folder):
    """Whether `user` stores a file in `folder` and deletes it again."""
    stored = as_person(
        user, password(user), "PUT", url(user, f"{folder}/{NOTE}"), user.encode()
    )[0]
    deleted = as_person(user, password(user), "DELETE", url(user, f"{folder}/{NOTE}"))[
        0
    ]
    print(f"{user} in {folder}: PUT {stored}, DELETE {deleted}")
    return stored in (201, 204) and deleted == 204


def units(user):
    """The folders `user` sees in Unidades, once they opened their files as «Archivos» does: Nextcloud makes the folder
    that holds the unit folders in their files then."""
    for path in ("", "Unidades/"):
        status, body = as_person(
            user, password(user), "PROPFIND", url(user, path), headers={"Depth": "1"}
        )
        if status != 207:
            sys.exit(f"{user} does not list {path or 'their files'}: HTTP {status}")
    paths = [
        unquote(href.text).rstrip("/")
        for href in ElementTree.fromstring(body).iter("{DAV:}href")
    ]
    seen = {unicodedata.normalize("NFC", path.rsplit("/", 1)[-1]) for path in paths[1:]}
    print(f"{user} sees in Unidades: {sorted(seen)}")
    return seen


wrong = []
person, secretary = staff[0], secretaries[0]
wrong += [
    f"{person} does not write in {folder}"
    for folder in (
        *shared,
        *(f"Unidades/{unit}" for unit in unit_names),
        teams.INTRANET,
    )
    if not writes(person, folder)
]
seen = units(person)
if seen & restricted or seen != set(unit_names):
    wrong.append(f"{person} does not see exactly the declared unidades in Unidades")
if units(secretary) & restricted != set(teams.PRIVATE):
    wrong.append(
        f"{secretary} does not see exactly {', '.join(teams.PRIVATE)} of {', '.join(sorted(restricted))}"
    )
wrong += [
    f"{secretary} does not write in Unidades/{unit}"
    for unit in teams.PRIVATE
    if not writes(secretary, f"Unidades/{unit}")
]
if apps:
    officer, name, group = HR_OFFICER
    made[officer] = new_account(officer, name, group, teams.STAFF)
    if units(officer) & restricted != set(apps):
        wrong.append(
            f"{officer} does not see exactly {', '.join(apps)} of {', '.join(sorted(restricted))}"
        )
    wrong += [
        f"{officer} does not write in Unidades/{unit}"
        for unit in apps
        if not writes(officer, f"Unidades/{unit}")
    ]
if rem in ticked:
    propfind = as_person(
        person,
        password(person),
        "PROPFIND",
        url(person, rem),
        headers={"Depth": "0"},
    )[0]
    if propfind != 207:
        wrong.append(f"{person} does not see {rem}: HTTP {propfind}")
    put = as_person(
        person, password(person), "PUT", url(person, f"{rem}/{NOTE}"), person.encode()
    )[0]
    if put != 403:
        wrong.append(f"{person} storing a file in {rem} was answered {put}, not 403")
    wrong += [
        f"{jefatura} does not write in {rem}"
        for jefatura in ("jefe.some", "director")
        if not writes(jefatura, rem)
    ]
    print(f"{person} in {rem}: PROPFIND {propfind}, PUT {put}")
if wrong:
    sys.exit("\n".join(wrong))
print(
    f"{person} writes in a sector, a program, the declared unidades and the {teams.INTRANET} and does not see "
    f"{' or '.join(sorted(restricted))}; {secretary} sees and writes in "
    f"{' and '.join(teams.PRIVATE)} alone of them"
    + (
        f"; {HR_OFFICER[0]} sees and writes in {', '.join(apps)} alone of them"
        if apps
        else ""
    )
)
