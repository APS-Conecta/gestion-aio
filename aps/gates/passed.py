# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a run of aps-release.yml need not test, in $GITHUB_OUTPUT.
`tag`, for the nightly run alone, which then tests nothing (#698): the test build that already passed every check of the
checked-out tree. A merge group's squashes make commits of their own, so
the trees are compared; the tree a run tested is that of the commit its pre-release has, a pull request's merge preview.
A run counts when its job `every-check`, which waits for each check, passed in the last DAYS days. On any doubt, no answer
from GitHub included, there is no tag, and the nightly run tests. It asks through `gh`.
`entrance`: whether the small machines of aps/acceptance/entrance try the Entrance (#735), and the whole suite is
installed on the strict server of aps/acceptance/run.sh (#695). In a pull request, when it changes a file of ENTRANCE; at night, when one changed since the newest build that passed every check, or on any doubt;
in a run started by hand, a release's among them, always."""

import json
import os
import subprocess
from datetime import datetime, timedelta, timezone

DAYS = 7
EVERY = "Every check of a test build passed"  # the name of the job every-check
BUILD = "v0.0.0-ci."
# the Entrance, the installer, which tries it, their small machines, the web server and visitors that these take from the
# clean machine, what the clean machine asks them, and how one version takes over from another
ENTRANCE = (
    "aps/images/entrance",
    "aps/acceptance/entrance",
    "aps/bootstrap",
    "aps/provisionador/others.py",
    "aps/acceptance/neighbour.py",
    "aps/acceptance/checks/97-entrance.py",
    "Containers/mastercontainer/entrance-change.sh",
    "Containers/mastercontainer/entrance-watch.sh",
)


def github(path):
    """GitHub's answer, as the list of its pages."""
    asked = ["gh", "api", "--paginate", "--slurp"]
    asked.append(f"repos/{os.environ['GITHUB_REPOSITORY']}/{path}")
    return json.loads(subprocess.check_output(asked, text=True, timeout=120))


def passed(days=DAYS):
    """The tag and the address of each run of the last `days` that passed every check, the newest first."""
    since = datetime.now(timezone.utc) - timedelta(days=days)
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
            and any(
                (job["name"], job["conclusion"]) == (EVERY, "success")
                for page in github(f"actions/runs/{run['id']}/jobs?per_page=100")
                for job in page["jobs"]
            )
        ):
            yield tag, run["html_url"]


def changed(paths, since):
    """Whether the checked-out commit has `paths` otherwise than `since`; on any doubt, it has."""
    same = ["git", "diff", "--quiet", since, "HEAD", "--", *paths]
    return subprocess.run(same, check=False).returncode != 0


def tested(tree):
    """The run that passed on `tree`, or None, and the newest one that passed on any."""
    runs = list(passed())
    for run in runs:
        if github(f"commits/{run[0]}")[0]["commit"]["tree"]["sha"] == tree:
            return run, runs[0]
    return None, runs[0] if runs else None


if __name__ == "__main__":
    event = os.environ["GITHUB_EVENT_NAME"]
    found = None
    entrance = event != "pull_request" or changed(ENTRANCE, "HEAD^1")
    if event == "schedule":
        git = ["git", "rev-parse", "HEAD^{tree}"]
        tree = subprocess.check_output(git, text=True).strip()
        try:
            found, newest = tested(tree)
            entrance = not newest or changed(ENTRANCE, newest[0])
        except (
            subprocess.SubprocessError,
            OSError,
            ValueError,
            LookupError,
            TypeError,
        ) as e:
            print(f"GitHub did not say which runs passed: {e!r}")
        if found:
            print(
                f"::notice::{found[1]} ({found[0]}) passed every check of the tree {tree}"
            )
        else:
            print(
                f"no run of the last {DAYS} days passed on the tree {tree}: this run tests"
            )
    print(f"the Entrance is {'tried' if entrance else 'as it was: not tried'}")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        if found:
            output.write(f"tag={found[0]}\n")
        output.write(f"entrance={str(entrance).lower()}\n")
