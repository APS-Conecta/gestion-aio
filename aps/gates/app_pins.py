# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The pin file, aps/pins.json, is the list of the apps the suite adds, and of the forks that replace a component's app;
the other components' apps come with AIO's switches. Each app has its Nextcloud id, its Spanish name and its source: own
or fork, from the App release of its APS-Conecta repo that its tag names, which our Nextcloud image carries, or store,
from Nextcloud's app store, with no tag. An optional app, which «Revisar» offers off, is marked so and has the summary
«Revisar» shows. One app is marked `ai`: «IA»'s, which its step installs. Upstream's image digests are not here: AIO's
container list holds them.
"""

import argparse
import json
import re
import sys
from pathlib import Path

PINS = "aps/pins.json"
FIELDS = ("id", "name", "source", "repo", "tag", "optional", "summary", "ai")
TAG = re.compile(r"v\d+\.\d+\.\d+")


def text(value):
    return isinstance(value, str) and value.strip() != ""


def problems(apps):
    """What is wrong with the pin file, one line each."""
    if not (isinstance(apps, list) and apps):
        return ["it is not a list of apps"]
    found, ids, repos = [], [], []
    for n, app in enumerate(apps, 1):
        if not isinstance(app, dict):
            found.append(f"app {n}: not an object")
            continue
        where = f"app {n} ({app.get('id')})"
        unknown = [field for field in app if field not in FIELDS]
        if unknown:
            found.append(f"{where}: unknown fields {unknown}")
        if not (
            isinstance(app.get("id"), str)
            and re.fullmatch(r"[a-z][a-z0-9_]*", app["id"])
        ):
            found.append(f"{where}: its id is not a Nextcloud app id")
        elif app["id"] in ids:
            found.append(f"{where}: its id is listed twice")
        ids.append(app.get("id"))
        if not text(app.get("name")):
            found.append(f"{where}: it has no Spanish name")
        source, repo, tag = app.get("source"), app.get("repo"), app.get("tag")
        if source in ("own", "fork"):
            if not (
                isinstance(repo, str)
                and re.fullmatch(r"APS-Conecta/[A-Za-z0-9._-]+", repo)
            ):
                found.append(f"{where}: an {source} app needs its APS-Conecta repo")
            elif repo in repos:
                found.append(f"{where}: its repo is listed twice")
            repos.append(repo)
            if not (isinstance(tag, str) and TAG.fullmatch(tag)):
                found.append(f"{where}: {tag!r} is not a release tag like v1.2.3")
        elif source == "store":
            if "repo" in app or "tag" in app:
                found.append(f"{where}: a store app has no repo and no tag")
        else:
            found.append(f"{where}: its source is not own, fork or store")
        if app.get("optional", True) is not True:
            found.append(f"{where}: optional is true or left out")
        if "optional" in app and not text(app.get("summary")):
            found.append(f"{where}: an optional app needs the summary «Revisar» shows")
        if "optional" not in app and "summary" in app:
            found.append(f"{where}: only an optional app has a summary")
    marked = [app.get("ai") for app in apps if isinstance(app, dict) and "ai" in app]
    if marked != [True]:
        found.append(f"ai is true for one app and left out for the others: {marked}")
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".")
    path = Path(parser.parse_args().repo, PINS)
    try:
        found = problems(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError) as error:
        found = [f"it does not read as JSON: {error}"]
    if found:
        print(f"app pins: {PINS}:\n" + "\n".join(found))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
