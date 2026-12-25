# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Whether the pull request that moves the app pins may merge at the head the nightly job pushed. It reads on standard
input what `gh pr view --json headRefOid,statusCheckRollup` lists, and prints one line:

- `green`: every check ended green, and among them is each job that checks a test build (the release gate's TEST_CHECKS)
  and each job of aps-gates.yml. The clean-machine jobs register minutes after the quick ones, so the listed checks are
  never taken for the whole set.
- `red: <checks>`: a check failed or was cancelled, or a needed one was skipped.
- `wait`: neither yet, or GitHub still lists the branch's earlier head.

Usage: green.py <head sha>
"""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "aps/gates"))
import release


def needed():
    """What the name of each needed check starts with: its job's name, up to a matrix value. A called workflow's checks
    add their own job's name."""
    workflows = ROOT / release.WORKFLOWS
    build = release.jobs((workflows / release.RELEASE).read_text(encoding="utf-8"))
    gates = release.jobs((workflows / "aps-gates.yml").read_text(encoding="utf-8"))
    jobs = [build[check] for check in release.TEST_CHECKS] + list(gates.values())
    return tuple(re.search(r"(?m)^    name: ([^$\n]+)", job["text"])[1] for job in jobs)


def verdict(head, listed):
    if listed["headRefOid"] != head:
        return "wait"
    names = needed()
    checks = listed["statusCheckRollup"]
    # a list, for a workflow that ran twice lists its checks twice
    ended = [(c["name"], c["conclusion"]) for c in checks if c["status"] == "COMPLETED"]
    red = [
        name
        for name, conclusion in ended
        if conclusion != "SUCCESS"
        and (conclusion not in ("SKIPPED", "NEUTRAL") or name.startswith(names))
    ]
    if red:
        return f"red: {', '.join(red)}"
    if len(ended) < len(checks) or not all(
        any(check.startswith(name) for check, _ in ended) for name in names
    ):
        return "wait"
    return "green"


if __name__ == "__main__":
    print(verdict(sys.argv[1], json.load(sys.stdin)))
