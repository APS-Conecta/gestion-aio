# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Store gate: the store never offers the id of an own or fork app above the release the pin file pins, for the
Nextcloud version the release's thin image runs.

An own or fork app moves only with an APS's signed App release: the Provisionador's nightly update-apps asks
Nextcloud to update the manifest's store apps alone (issue #152, the ruling of #200), but AIO's Nextcloud
entrypoint still runs `occ app:update --all` on Saturdays, and Nextcloud replaces any app whose id the store
offers above the version installed, wherever that copy came from. So this gate asks the app store for the id of
each app the pin file (aps/pins.json) pins — reading a release by the platform's lower bound alone, no nightly,
no pre-release; the PHP version spec and the release channel are deliberately ignored, erring toward alarm — and
fails while the store's newest stands above the pinned release, naming both: release the app above it before
any Saturday update installs the store's copy. It runs on every PR and nightly (aps-gates.yml), for upstream can
publish at any time.
"""

import argparse
import http.client
import json
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

MANIFEST = "aps/provisionador/apps.json"
IMAGE = "aps/images/nextcloud/Dockerfile"
APPS = "https://apps.nextcloud.com/api/v1/apps.json"
REGISTRY = "https://ghcr.io"
PINS = "aps/pins.json"
IA = {"APS-Conecta/ia": "ia"}  # «IA»'s app is not in the manifest: its id is named here
FROM = re.compile(r"(?m)^FROM\s+(\S+)")
MANIFESTS = (
    "application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, "
    "application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json"
)


class Unanswered(Exception):
    """A service the gate asks did not answer; the message names it."""


class Unpinned(Exception):
    """An image a repo file names is not pinned by digest; the message names that file."""


def ask(url, service, headers=None, method="GET"):
    """What `service` serves at the URL, and the URL it ended at; a failure to answer names the service."""
    request = urllib.request.Request(
        url,
        method=method,
        headers={"User-Agent": "aps-conecta-gestion", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.geturl(), response.read()
    except (OSError, http.client.HTTPException) as error:
        raise Unanswered(f"{service} did not answer: {error}") from error


def numbers(version):
    """A version as the numbers it is written with, which order them: 34.0.5 is (34, 0, 5)."""
    return tuple(int(number) for number in re.findall(r"\d+", version))


def nextcloud_version(repo, registry):
    """The Nextcloud version the release's thin image runs: its base image's own NEXTCLOUD_VERSION, read from the
    image's config in the registry without pulling the image."""
    text = (repo / IMAGE).read_text(encoding="utf-8")
    found = FROM.search(text)
    if not found or "@" not in found[1]:
        raise Unpinned(f"{IMAGE}: its base image is not pinned by digest")
    name, digest = found[1].split("@", 1)
    # the image's name: past the registry's host, past the tag
    name = name.split("/", 1)[1].rsplit(":", 1)[0]
    # the registry's own name, as its token endpoint asks for it
    service = urllib.parse.urlparse(registry).hostname
    token = json.loads(
        ask(
            f"{registry}/token?scope=repository:{name}:pull&service={service}",
            "the image registry",
        )[1]
    )["token"]
    auth = {"Authorization": f"Bearer {token}"}
    manifest = json.loads(
        ask(
            f"{registry}/v2/{name}/manifests/{digest}",
            "the image registry",
            {**auth, "Accept": MANIFESTS},
        )[1]
    )
    if "manifests" in manifest:  # a list of images: the amd64 one
        digest = next(
            entry["digest"]
            for entry in manifest["manifests"]
            if entry.get("platform", {}).get("architecture") == "amd64"
        )
        manifest = json.loads(
            ask(
                f"{registry}/v2/{name}/manifests/{digest}",
                "the image registry",
                {**auth, "Accept": MANIFESTS},
            )[1]
        )
    env = json.loads(
        ask(
            f"{registry}/v2/{name}/blobs/{manifest['config']['digest']}",
            "the image registry",
            auth,
        )[1]
    )["config"]["Env"]
    line = next((line for line in env if line.startswith("NEXTCLOUD_VERSION=")), None)
    if line is None:
        raise Unanswered(f"{IMAGE}: its base image names no Nextcloud version")
    return line.split("=", 1)[1]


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


def problems(repo, apps_url, registry):
    """One line per pinned app whose id the store offers, for the release's Nextcloud version, above its pin."""
    manifest = json.loads((repo / MANIFEST).read_text(encoding="utf-8"))
    ids = {app["repo"]: app["id"] for app in manifest if "repo" in app} | IA
    pins = json.loads((repo / PINS).read_text(encoding="utf-8"))
    version = nextcloud_version(repo, registry)
    store = json.loads(ask(apps_url, "the app store")[1])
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
    parser.add_argument(
        "--registry",
        default=REGISTRY,
        help="the image registry the base image lives in",
    )
    args = parser.parse_args()
    try:
        found = problems(Path(args.repo), args.apps_url, args.registry)
    except Unpinned as unpinned:
        print(f"store: {unpinned}")
        return 2
    except Unanswered as outage:
        found = [str(outage)]
    except (OSError, ValueError, KeyError, TypeError) as error:
        found = [f"the store's answer does not read: {error!r}"]
    if found:
        print("store:\n" + "\n".join(found))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
