# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The build that a clean machine of aps-release.yml installs before the one under test, in $GITHUB_OUTPUT.
`earlier.py previous`: the one that a release updates, «Latest».
`earlier.py older`: the one whose backup a test build restores, the release before «Latest».
Neither can be a release without the Entrance, whose server and whose backup every later one refuses. The first release
with it is both, and until there is one, the newest test build that passed every check is. With no such build it fails, so
the run does. It asks through `gh`, and needs the tags."""

import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from passed import github, passed

ENTRANCE = "aps/images/entrance/Dockerfile"
DAYS = 90  # with no such build no run can pass, so a time of red builds must not leave none


def has_entrance(tag):
    files = ["git", "ls-tree", "--name-only", tag, "--", ENTRANCE]
    return bool(subprocess.check_output(files, text=True).strip())


def version(tag):
    return [int(part) for part in tag[1:].split(".")]


def releases():
    """«Latest» and each release before it, the newest first."""
    latest = version(github("releases/latest")[0]["tag_name"])
    tags = [
        release["tag_name"]
        for page in github("releases?per_page=100")
        for release in page
        if not release["draft"]
        and not release["prerelease"]
        and re.fullmatch(r"v\d+\.\d+\.\d+", release["tag_name"])
    ]
    return sorted((t for t in tags if version(t) <= latest), key=version, reverse=True)


def builds(whose):
    """Each build that may be it, the best first."""
    yield from {"previous": releases()[:1], "older": releases()[1::-1]}[whose]
    for tag, _ in passed(DAYS):
        yield tag


if __name__ == "__main__":
    found = next(filter(has_entrance, builds(sys.argv[1])), None)
    if not found:
        sys.exit(
            f"::error::no release and no test build of the last {DAYS} days that passed every check has the Entrance"
        )
    print(f"{sys.argv[1]}: {found}")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        output.write(f"{sys.argv[1]}={found}\n")
