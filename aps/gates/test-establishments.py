# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A release's two certificate-issuing jobs claim different test establishments (#208): the from-scratch
acceptance and the upgrade path each spend one real Let's Encrypt certificate for the name they claim, and one
name's duplicate-certificate budget (five per 168 hours) pays for both when they share it. The upgrade path
installs the previous release first, whose own wizard resolves the register's first test establishment alone, so
it claims that one and the from-scratch acceptance the second. The gate holds the register to a pool of at
least two test establishments — further rows, the dev sandbox's among them (#212), join the pool without a
cut's jobs ever claiming them, as the claim step's indexes stay the first two of the sorted codes — and that
claim step to holding the pool at run time and selecting between the first two by the run's `previous` release.

It reads the workflow's jobs as written: each job's steps.
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

WORKFLOW = ".github/workflows/aps-acceptance.yml"
DEIS = "aps/provisionador/deis.py"
REGISTER = "aps/deis"
CLAIM = "names.sh production claim"
UPGRADE_FIRST = '[ -z "$PREVIOUS" ] || index=0'
FROM_SCRATCH_SECOND = re.compile(r"(?m)^\s*index=1\b")
RUNTIME_POOL = '[ "${#codes[@]}" -ge 2 ]'


def jobs(text):
    """Each job by its id: its steps, in order, as text."""
    found = {}
    for block in re.split(r"(?m)^(?=  [\w-]+:$)", text.split("\njobs:\n", 1)[-1]):
        head = re.match(r"  ([\w-]+):\n", block)
        if head:
            found[head[1]] = re.split(r"(?m)^      - ", block)[1:]
    return found


def tests_table(repo):
    """The register's test establishments by code, and deis.py's output when it cannot build the table."""
    r = subprocess.run(
        [sys.executable, "-I", str(repo / DEIS), "tests", str(repo / REGISTER)],
        capture_output=True,
        check=False,
        text=True,
    )
    return r, json.loads(r.stdout) if r.returncode == 0 else None


def problems(repo):
    """What breaks the rules, one line each."""
    found = []
    run, table = tests_table(repo)
    if table is None:
        found.append(
            f"the register's test table cannot be built: {(run.stderr or run.stdout).strip()}"
        )
    elif len(table) < 2:
        found.append(
            f"the register's test establishments are {len(table)}, fewer than the two a"
            " release's jobs claim one each of"
        )
    try:
        text = (repo / WORKFLOW).read_text(encoding="utf-8")
    except OSError as error:
        return found + [f"{WORKFLOW} cannot be read: {error}"]
    claims = [
        (job, step)
        for job, steps in jobs(text).items()
        for step in steps
        if CLAIM in step
    ]
    if not claims:
        found.append(
            f"{WORKFLOW}: no step claims a test establishment's production name"
        )
    for job, step in claims:
        if "PREVIOUS" not in step:
            found.append(
                f"{WORKFLOW}: {job} claims a test establishment's name whatever the run: a release's"
                " upgrade path and its from-scratch acceptance would spend their two certificates on"
                " one name"
            )
        elif RUNTIME_POOL not in step:
            found.append(
                f"{WORKFLOW}: {job} no longer holds the register to a pool of at least two test"
                " establishments at run time"
            )
        elif UPGRADE_FIRST not in step or not FROM_SCRATCH_SECOND.search(step):
            found.append(
                f"{WORKFLOW}: {job} no longer claims the register's first test establishment on the"
                " upgrade path (the one the previous release's own install resolves) and the second"
                " on the from-scratch acceptance"
            )
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".")
    repo = Path(parser.parse_args().repo).resolve()
    found = problems(repo)
    if found:
        print("test establishments:\n" + "\n".join(found))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
