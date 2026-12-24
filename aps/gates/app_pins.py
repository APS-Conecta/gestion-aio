# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The app pin file, aps/pins.json, names the App release tag of each own and fork app that our Nextcloud image
carries: every own and fork app of the Suite manifest and «IA»'s app, each once, by its repo, with a release tag.
Upstream's image digests are not here: AIO's container list holds them.
"""

import argparse
import json
import re
import sys
from pathlib import Path

MANIFEST = "aps/provisionador/apps.json"
PINS = "aps/pins.json"
IA = "APS-Conecta/ia"  # «IA»'s app is not in the manifest: its step owns it
TAG = re.compile(r"v\d+\.\d+\.\d+")


def problems(pins, manifest):
    """What is wrong with the pin file, one line each."""
    if not isinstance(pins, dict):
        return ["it is not an object of repo and tag"]
    wanted = {app["repo"] for app in manifest if app["source"] != "store"} | {IA}
    found = [f"{repo}: it has no pin" for repo in sorted(wanted - pins.keys())]
    found += [
        f"{repo}: it is not an own or fork app" for repo in sorted(pins.keys() - wanted)
    ]
    found += [
        f"{repo}: {tag!r} is not a release tag like v1.2.3"
        for repo, tag in pins.items()
        if not (isinstance(tag, str) and TAG.fullmatch(tag))
    ]
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".")
    root = Path(parser.parse_args().repo)
    try:
        found = problems(
            json.loads((root / PINS).read_text(encoding="utf-8")),
            json.loads((root / MANIFEST).read_text(encoding="utf-8")),
        )
    except (OSError, ValueError) as error:
        found = [f"it does not read as JSON: {error}"]
    if found:
        print(f"app pins: {PINS}:\n" + "\n".join(found))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
