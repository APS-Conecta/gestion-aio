# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A release's two certificate-issuing jobs each claim a row of the register's cut establishments (#218): one
Let's Encrypt certificate per job per cut, five per exact name per 168 hours, and the cut rows are the release's
jobs' alone, so a cut's retries never share a name's budget with a sandbox's run or with each other. The
from-scratch acceptance claims the current register's second cut row; the upgrade path installs the previous
release first, whose own wizard resolves only rows its register knows, so it claims the first cut row of the
previous release's register — falling back, while every released register predates the cut rows, to that
register's first test row, the one its own claim step would take.

The gate holds the register to the two cut rows a release's jobs claim one each of, to a pool of test
establishments (#212, the dev sandbox's among them) that no cut's job ever claims, and the claim step to
claiming the cut rows alone, holding them to the two at run time, and resolving the previous release's register
on the upgrade path.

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
CLAIMS_CUTS = "aps/provisionador/deis.py cuts"
NEVER_THE_POOL = "deis.py tests"
RUNTIME_POOL = '[ "${#codes[@]}" -ge 2 ]'
FROM_SCRATCH_SECOND = re.compile(r"(?m)^\s*index=1\b")
UPGRADE_FIRST = re.compile(r"(?m)^\s*index=0\b")
UPGRADE_RESOLVES = 'git show "$PREVIOUS":aps/deis/establecimientos-corte.csv'
UPGRADE_FALLBACK = 'git show "$PREVIOUS":aps/deis/establecimientos-prueba.csv'


def jobs(text):
    """Each job by its id: its steps, in order, as text."""
    found = {}
    for block in re.split(r"(?m)^(?=  [\w-]+:$)", text.split("\njobs:\n", 1)[-1]):
        head = re.match(r"  ([\w-]+):\n", block)
        if head:
            found[head[1]] = re.split(r"(?m)^      - ", block)[1:]
    return found


def table(repo, command):
    """The register's `command` table by code, and deis.py's output when it cannot build the table."""
    r = subprocess.run(
        [sys.executable, "-I", str(repo / DEIS), command, str(repo / REGISTER)],
        capture_output=True,
        check=False,
        text=True,
    )
    return r, json.loads(r.stdout) if r.returncode == 0 else None


def problems(repo):
    """What breaks the rules, one line each."""
    found = []
    run, cuts = table(repo, "cuts")
    if cuts is None:
        found.append(
            f"the register's cut table cannot be built: {(run.stderr or run.stdout).strip()}"
        )
    elif len(cuts) < 2:
        found.append(
            f"the register's cut establishments are {len(cuts)}, fewer than the two a"
            " release's jobs claim one each of"
        )
    run, tests = table(repo, "tests")
    if tests is None:
        found.append(
            f"the register's test table cannot be built: {(run.stderr or run.stdout).strip()}"
        )
    elif len(tests) < 1:
        found.append(
            "the register's test establishments are 0: the dev sandbox's pool is empty"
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
                f"{WORKFLOW}: {job} claims an establishment's name whatever the run: a release's"
                " upgrade path and its from-scratch acceptance would spend their two certificates on"
                " one name"
            )
        elif CLAIMS_CUTS not in step:
            found.append(
                f"{WORKFLOW}: {job} claims no cut establishments: a release's jobs claim the"
                " register's cut rows alone"
            )
        elif NEVER_THE_POOL in step:
            found.append(
                f"{WORKFLOW}: {job} claims the test pool: a cut never claims a sandbox's row"
            )
        elif RUNTIME_POOL not in step:
            found.append(
                f"{WORKFLOW}: {job} no longer holds the register to the two cut rows a release's"
                " jobs need at run time"
            )
        elif not FROM_SCRATCH_SECOND.search(step):
            found.append(
                f"{WORKFLOW}: {job} no longer claims the second cut establishment on the"
                " from-scratch acceptance"
            )
        elif (
            UPGRADE_RESOLVES not in step
            or UPGRADE_FALLBACK not in step
            or not UPGRADE_FIRST.search(step)
        ):
            found.append(
                f"{WORKFLOW}: {job} no longer resolves the previous release's register on the"
                " upgrade path: it claims the first cut row of the previous release's register,"
                " falling back to that register's first test row while every released register"
                " predates the cut rows"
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
