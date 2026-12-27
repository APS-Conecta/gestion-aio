# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The test build that already passed every check of the checked-out tree, for the nightly run of aps-release.yml, which
then tests nothing (#698): its tag, as `tag` in $GITHUB_OUTPUT. A merge group's squashes make commits of their own, so
the trees are compared; the tree a run tested is that of the commit its pre-release has, a pull request's merge preview.
A run counts when its job `every-check`, which waits for each check, passed in the last DAYS days. On any doubt, no answer
from GitHub included, there is no tag, and the nightly run tests. It asks through `gh`."""

import json
import os
import subprocess
from datetime import datetime, timedelta, timezone

DAYS = 7
EVERY = "Every check of a test build passed"  # the name of the job every-check
BUILD = "v0.0.0-ci."


def github(path):
    """GitHub's answer, as the list of its pages."""
    asked = ["gh", "api", "--paginate", "--slurp"]
    asked.append(f"repos/{os.environ['GITHUB_REPOSITORY']}/{path}")
    return json.loads(subprocess.check_output(asked, text=True, timeout=120))


def passed(tree):
    """The tag and the address of the newest run that passed on `tree`, or None."""
    since = datetime.now(timezone.utc) - timedelta(days=DAYS)
    tags = {
        ref["ref"].removeprefix("refs/tags/")
        for page in github(f"git/matching-refs/tags/{BUILD}")
        for ref in page
    }
    runs = f"actions/workflows/aps-release.yml/runs?status=success&created=%3E%3D{since:%Y-%m-%d}&per_page=100"
    for run in (run for page in github(runs) for run in page["workflow_runs"]):
        tag = f"{BUILD}{run['run_number']}"
        if (
            run["conclusion"] == "success"
            and datetime.fromisoformat(run["created_at"]) > since
            and tag in tags
            and github(f"commits/{tag}")[0]["commit"]["tree"]["sha"] == tree
            and any(
                (job["name"], job["conclusion"]) == (EVERY, "success")
                for page in github(f"actions/runs/{run['id']}/jobs?per_page=100")
                for job in page["jobs"]
            )
        ):
            return tag, run["html_url"]
    return None


if __name__ == "__main__":
    git = ["git", "rev-parse", "HEAD^{tree}"]
    tree = subprocess.check_output(git, text=True).strip()
    try:
        found = passed(tree)
    except (
        subprocess.SubprocessError,
        OSError,
        ValueError,
        LookupError,
        TypeError,
    ) as e:
        print(f"GitHub did not say which runs passed: {e!r}")
        found = None
    if found:
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            output.write(f"tag={found[0]}\n")
        print(
            f"::notice::{found[1]} ({found[0]}) passed every check of the tree {tree}"
        )
    else:
        print(
            f"no run of the last {DAYS} days passed on the tree {tree}: this run tests"
        )
