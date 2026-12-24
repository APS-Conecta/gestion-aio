# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Moves each app of the pin file to its newest App release that the app key vouches for and that admits the image's
Nextcloud major, which is the major the suite app (aps/suite) declares. A release is vouched for as aps/release/apps.py
proves it at the build. An app with no such newer release keeps its pin; the file is rewritten only when a pin moves.

GITHUB_API, when set, replaces https://api.github.com as the place releases are listed (GITHUB_TOKEN, when set, signs
the requests); APPS_BASE replaces https://github.com as the place they are downloaded from, as for apps.py.

Usage: move.py <pins file> <app key> <suite info.xml>
Prints one line per moved pin.
"""

import io
import json
import os
import re
import sys
import tarfile
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import apps

TAG = re.compile(r"v(\d+)\.(\d+)\.(\d+)")


def number(tag):
    """The tag's three numbers, to order releases."""
    return tuple(map(int, TAG.fullmatch(tag).groups()))


def releases(repo):
    """The repo's newest 30 published, not pre-release tags like v1.2.3, newest first."""
    request = urllib.request.Request(
        f"{os.environ.get('GITHUB_API', 'https://api.github.com')}/repos/{repo}/releases"
    )
    if os.environ.get("GITHUB_TOKEN"):
        request.add_header("Authorization", f"Bearer {os.environ['GITHUB_TOKEN']}")
    with urllib.request.urlopen(request) as response:
        listed = json.load(response)
    tags = [
        release["tag_name"]
        for release in listed
        if not (release["draft"] or release["prerelease"])
        and TAG.fullmatch(release["tag_name"])
    ]
    return sorted(tags, key=number, reverse=True)


def admits(tarball, major):
    """Whether the app in the tarball declares a Nextcloud range that holds the major."""
    with tarfile.open(fileobj=io.BytesIO(tarball), mode="r:gz") as tar:
        info = next(
            ET.parse(tar.extractfile(member)).getroot()
            for member in tar.getmembers()
            if re.fullmatch(r"[^/]+/appinfo/info\.xml", member.name)
        )
    nextcloud = info.find("dependencies/nextcloud")
    low = int(nextcloud.get("min-version", "0").split(".")[0])
    high = int(nextcloud.get("max-version", "9999").split(".")[0])
    return low <= major <= high


def newer(key, repo, pinned, major):
    """The newest release above the pin that is proven and admits the major, else the pin."""
    for tag in releases(repo):
        if number(tag) <= number(pinned):
            break
        try:
            if admits(apps.proven(key, repo, tag), major):
                return tag
        except (apps.Refused, OSError):
            continue
    return pinned


def main(pins, key, suite):
    key = Path(key).read_text(encoding="ascii")
    major = int(
        ET.parse(suite).getroot().find("dependencies/nextcloud").get("max-version")
    )
    path = Path(pins)
    current = json.loads(path.read_text(encoding="utf-8"))
    moved = {repo: newer(key, repo, tag, major) for repo, tag in current.items()}
    for repo, tag in moved.items():
        if tag != current[repo]:
            print(f"{repo}: {current[repo]} -> {tag}")
    if moved != current:
        path.write_text(json.dumps(moved, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
