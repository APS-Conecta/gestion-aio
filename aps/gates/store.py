# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Store gate: the store never offers the id of an own or fork app above the release the pin file pins, for the
Nextcloud version the release's thin image runs.

An own or fork app moves only with an APS's signed App release: the suite app's nightly job updates the store's apps
and leaves ours alone (aps/suite/lib/BackgroundJob/UpdateStoreApps.php), but AIO's Nextcloud entrypoint runs `occ
app:update --all` when it moves Nextcloud to a newer version, and Nextcloud replaces any app whose id the store
offers above the version installed, wherever that copy came from. So this gate asks the app store for the id of
each app the pin file (aps/pins.json) pins — reading a release by the platform's lower bound alone, no nightly,
no pre-release; the PHP version spec and the release channel are deliberately ignored, erring toward alarm — and
fails while the store's newest stands above the pinned release, naming both: release the app above it before
an update of Nextcloud installs the store's copy. It runs on every PR and nightly (aps-gates.yml), for upstream can
publish at any time.
"""

import argparse
import http.client
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

MANIFEST = "aps/provisionador/apps.json"
IMAGE = "aps/images/nextcloud/Dockerfile"
APPS = "https://apps.nextcloud.com/api/v1/apps.json"
PINS = "aps/pins.json"
IA = {"APS-Conecta/ia": "ia"}  # «IA»'s app is not in the manifest: its id is named here
SHIPS = re.compile(r"(?m)^ENV NEXTCLOUD_VERSION=(\S+)$")


class Unanswered(Exception):
    """A service the gate asks gave no list; the message names it."""


def ask(url, service):
    """What `service` serves at the URL; a failure names the service, which «did not answer» when it refused or dropped
    the request: aps/release/retry-refused.sh asks again on those words."""
    request = urllib.request.Request(url, headers={"User-Agent": "aps-conecta-gestion"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.read()
    except (OSError, http.client.HTTPException) as error:
        final = (
            isinstance(error, urllib.error.HTTPError)
            and error.code < 500
            and error.code != 429
        )
        said = "answered" if final else "did not answer"
        raise Unanswered(f"{service} {said}: {error}") from error


def numbers(version):
    """A version as the numbers it is written with, which order them: 34.0.5 is (34, 0, 5)."""
    return tuple(int(number) for number in re.findall(r"\d+", version))


def nextcloud_version(repo):
    """The Nextcloud version the release's thin image ships, as its Dockerfile names it."""
    found = SHIPS.search((repo / IMAGE).read_text(encoding="utf-8"))
    if not found:
        raise ValueError(f"{IMAGE} names no Nextcloud version")
    return found[1]


def admits(release, version):
    """Whether the store's release counts for the Nextcloud `version`: the platform's lower bound alone — the
    upper one Nextcloud ignores — and no nightly, no pre-release (a version with a «-»)."""
    floor = re.search(r">=\s*([\d.]+)", release.get("rawPlatformVersionSpec") or "")
    return (
        not release.get("isNightly")
        and "-" not in release["version"]
        and (floor is None or numbers(version) >= numbers(floor[1]))
    )


def offered(store, app_id, version):
    """The store's newest version of the app id that admits the Nextcloud `version`, or None when it has none."""
    releases = next((app["releases"] for app in store if app["id"] == app_id), [])
    return max(
        (release["version"] for release in releases if admits(release, version)),
        key=numbers,
        default=None,
    )


def problems(repo, apps_url):
    """One line per pinned app whose id the store offers, for the release's Nextcloud version, above its pin."""
    manifest = json.loads((repo / MANIFEST).read_text(encoding="utf-8"))
    ids = {app["repo"]: app["id"] for app in manifest if "repo" in app} | IA
    pins = json.loads((repo / PINS).read_text(encoding="utf-8"))
    version = nextcloud_version(repo)
    store = json.loads(ask(apps_url, "the app store"))
    found = []
    for pinned, tag in pins.items():
        above = offered(store, ids[pinned], version)
        if above is not None and numbers(above) > numbers(tag):
            found.append(
                f"{ids[pinned]}: the store offers {above} for Nextcloud {version}, above {pinned}'s pinned "
                f"release {tag}; release the app above the store first"
            )
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".")
    parser.add_argument(
        "--apps-url", default=APPS, help="where the app store's list is asked"
    )
    args = parser.parse_args()
    try:
        found = problems(Path(args.repo), args.apps_url)
    except Unanswered as outage:
        print(f"ERROR: {outage}", file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError) as error:
        found = [f"an input of the gate does not read: {error!r}"]
    if found:
        print("store:\n" + "\n".join(found))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
