#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Equipos» in the installed suite, from the sectors, programs and unidades the operator declared on «Equipos»
(17-install, the unidades with a standard one removed and another added): Nextcloud holds every group the wizard
declared with its name, one per cargo among them, and each group folder, the Intranet among them,
with exactly the declared groups' permissions, the Intranet's still after the check runs IntraVox's setup again, as each
IntraVox update and Nextcloud's repair run it (only a red leaves the suite changed); a ticked optional app's folder
(Unidades/Recursos Humanos) with exactly the grants the install gives it, and no such folder for an app left unticked;
each declared unidad's cargo account is enabled and in its groups — the removed standard unidad's is gone — and the
passwords file lists each. A sector's jefatura, as a staff member
who never logged in, sees «Inicio», where every login lands, with every declared team in its menu (46-folders
checks what staff do in the folders). A staff member who is no jefatura can change neither «Inicio» nor the menu, and
saves a team's page and posts an aviso in its folder, which the check deletes; the sector's jefatura can change «Inicio»,
whose file gets its own bytes again, so the next upgrade finds the page as IntraVox wrote it. «Inicio» shows a health day,
which IntraVox reads from inside the server at the public link of «Efemérides Salud»."""

import json
import sys
from pathlib import Path
from urllib.parse import quote

sys.path[:0] = [
    str(Path(__file__).resolve().parents[1]),
    str(Path(__file__).resolve().parents[2] / "provisionador"),
]
import teams
from browser import (
    HOME_APP,
    as_person,
    first_password,
    occ,
    provisionador_file,
    provisionador_state,
    suite_name,
)
from steps.passwords import FILE
from steps.people import ADMINS

from deis import fold

INTRANET_GRANTS = {teams.STAFF: teams.MANAGE, ADMINS: teams.MANAGE}


def folder_grants():
    """Each group folder's groups with their permissions, by mount point."""
    return {
        f["mountPoint"]: f.get("groups_list") or {}
        for f in json.loads(occ("groupfolders:list --output=json"))
    }


state = provisionador_state()
declared, centre_type = state.get("teams", []), state["centre"]["type"]
print("teams: " + ", ".join(team["name"] for team in declared))
if {team["kind"] for team in declared} != {"sector", "program", "unidad"}:
    sys.exit("«Equipos» did not declare a sector, a program and a unidad")
groups = {
    group: info["displayName"]
    for group, info in json.loads(occ("group:list --info --output=json")).items()
}
print(
    f"{len(teams.ROLES)} cargo groups: "
    + ", ".join(groups.get(role, f"{role} missing") for role in teams.ROLES)
)
wrong = [
    f"group {group} is {groups.get(group, 'missing')}, not «{name}»"
    for group, name in teams.groups(centre_type, declared).items()
    if groups.get(group) != name
]

wrong += [
    f"group {group} exists: no recovery group, and a Team group only per sector and unidad"
    for group in groups
    if group == "staff-recovery"
    or (group.startswith("team-") and group not in teams.groups(centre_type, declared))
]

held = folder_grants()
ticked = teams.app_folders(state.get("optional", []))
for mount, grants in {
    **teams.folders(declared),
    **ticked,
    teams.INTRANET: INTRANET_GRANTS,
}.items():
    wanted = {group: teams.bits(words) for group, words in grants.items()}
    print(f"{mount}: {held.get(mount)}")
    if held.get(mount) != wanted:
        wrong.append(f"{mount} grants {held.get(mount)}, not {wanted}")
wrong += [
    f"{mount} exists, but its app was not ticked on «Revisar»"
    for mount, _ in teams.APP_FOLDERS.values()
    if mount in held and mount not in ticked
]
occ("intravox:setup --skip-demo")
again = folder_grants().get(teams.INTRANET)
print(f"{teams.INTRANET} after IntraVox's setup ran again: {again}")
if again != held.get(teams.INTRANET):
    wrong.append(f"IntraVox's setup changed the {teams.INTRANET} grants to {again}")

passwords = provisionador_file(FILE)  # never printed
accounts = teams.cargo_accounts(declared, centre_type)
for account in accounts:
    info = json.loads(occ(f"user:info {account['user']} --output=json"))
    print(
        f"{account['user']}: {info['display_name']}, enabled {info['enabled']}, in {sorted(info['groups'])}"
    )
    if not (info["enabled"] and set(account["groups"]) <= set(info["groups"])):
        wrong.append(f"{account['user']} is not enabled in {account['groups']}")
    if not first_password(passwords, account["user"]):
        wrong.append(f"the passwords file does not list {account['user']}")

# A standard unidad the operator removed has neither its account (46-folders: no folder).
held_users = json.loads(occ("user:list --info --limit=0 --output=json")) or {}
declared_units = {fold(team["name"]) for team in declared if team["kind"] == "unidad"}
for removed in teams.declare(
    [], [], [unit for unit in teams.UNITS if fold(unit) not in declared_units]
):
    if held_users.get(teams.unit_position(removed)[0]):
        wrong.append(f"the removed unidad {removed['name']} kept its account")

API = f"index.php/apps/{HOME_APP}/api"
jefe = next(
    account["user"]
    for account in accounts
    if "role-jefe-sector-mais" in account["groups"]
)


def ask(user, method, path, change=None):
    """The status and body the suite answers `user` at `path`, to a change when `change`, in bytes, is given."""
    return as_person(
        user,
        first_password(passwords, user),
        method,
        f"https://{suite_name()}/{path}",
        change,
        {"Content-Type": "application/json"} if change else None,
    )


def intranet(path):
    """What IntraVox answers the jefatura at `path` of its API."""
    status, body = ask(jefe, "GET", f"{API}/{path}")
    if status != 200:
        sys.exit(f"IntraVox answers {jefe} HTTP {status} at {path}")
    return json.loads(body)


def titles(items):
    """Every title of the menu, at any depth."""
    return [
        title
        for item in items
        for title in (item["title"], *titles(item.get("children") or []))
    ]


home = intranet("pages/page-inicio")["title"]
menu = titles(intranet("navigation")["navigation"]["items"])
print(f"{jefe} opens «{home}», with the menu: {', '.join(menu)}")
wrong += [
    f"the menu of «Inicio» lacks {team['name']}"
    for team in declared
    if team["name"] not in menu
]
[efemerides] = [
    widget["externalIcsUrls"]
    for row in intranet("pages/page-inicio")["layout"]["rows"]
    for widget in row["widgets"]
    if widget["type"] == "calendar"
]
asked = quote(json.dumps(efemerides))
health_days = intranet(f"calendar/events?externalIcsUrls={asked}")["events"]
print(f"«Inicio» shows these health days: {[day['summary'] for day in health_days]}")
if not health_days:
    wrong.append("«Inicio» shows no health day of the next 30 days")

person = next(
    user
    for user, info in held_users.items()
    if teams.STAFF in info["groups"]
    and not {teams.JEFATURAS, ADMINS} & set(info["groups"])
    and first_password(passwords, user)
)
team = declared[0]["name"]
team_page = next(
    page["uniqueId"]
    for page in intranet("pages")
    if page["title"] == team and page["uniqueId"].startswith("page-equipo-")
)
aviso = {"id": "aviso-de-prueba", "title": "Aviso de prueba", "layout": {"columns": 1, "rows": []}}  # fmt: skip
asked = {
    "«Inicio»": ("PUT", "pages/page-inicio", intranet("pages/page-inicio"), 403),
    "the menu": ("POST", "navigation", intranet("navigation")["navigation"], 403),
    f"{team}'s page": ("PUT", f"pages/{team_page}", intranet(f"pages/{team_page}"), 200),
    f"{team}'s aviso": ("POST", "pages", {**aviso, "parentPath": f"es/Avisos/{team}"}, 201),
}  # fmt: skip
for what, (method, path, change, expected) in asked.items():
    status, body = ask(person, method, f"{API}/{path}", json.dumps(change).encode())
    print(f"{person} changes {what}: HTTP {status}")
    if status != expected:
        wrong.append(f"{person} changing {what} was answered {status}, not {expected}")
    elif status == 201:
        page = json.loads(body)["uniqueId"]
        if (deleted := ask(person, "DELETE", f"{API}/pages/{page}")[0]) != 200:
            wrong.append(f"{person} deleting the aviso was answered {deleted}, not 200")
home_file = f"remote.php/dav/files/{jefe}/{quote(teams.INTRANET)}/es/inicio/inicio.json"
status, content = ask(jefe, "GET", home_file)
if status == 200:
    status, _ = ask(jefe, "PUT", home_file, content)
print(f"{jefe} changes «Inicio»: HTTP {status}")
if status != 204:
    wrong.append(f"{jefe} changing «Inicio» was answered {status}, not 204")
if occ("config:system:get defaultapp").strip() != HOME_APP:
    wrong.append(f"logins do not land on {HOME_APP}")
if wrong:
    sys.exit("\n".join(wrong))
print(
    f"the groups with their names, the {len(teams.ROLES)} cargos' among them, the group folders with their "
    f"permissions, {', '.join(ticked) or 'no optional app folder'}, and the {len(accounts)} cargo accounts are what "
    f"«Equipos» and «Revisar» declared; {jefe} sees «Inicio» with them in its menu and can change it, and {person} only "
    "the teams' pages and avisos"
)
