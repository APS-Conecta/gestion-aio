# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The register's centre each job of a test build's run claims a CI name for. The run's id and attempt move the pick, so
each run claims others, and the run's jobs stand an eleventh of the list apart, so they claim different names and may
run at once. Should two runs meet at one centre, the name service refuses the second claim: a name has one holder.
Run as `centre.py <job>`, it prints the job's code for the run of $GITHUB_RUN_ID and $GITHUB_RUN_ATTEMPT."""

import json
import os
import subprocess
import sys
from pathlib import Path

APS = Path(__file__).resolve().parents[1]

# A test build's jobs that claim a name, and uninstall-again, the name of uninstall-ubuntu's second installation.
# restore-older installs an older release first, whose own 15-wizard picks the centre, about half the list on: the place
# restore-older has here, so a new job goes before it and the next one after it.
JOBS = (
    "certificate",
    "acceptance",
    "nights",
    "disks",
    "uninstall-ubuntu",
    "uninstall-restore",
    "restore-older",
    "empty-server",
    "restore",
    "uninstall",
    "uninstall-again",
    "way-back",
)


def centre(codes, job, run, attempt):
    """The job's DEIS code of the sorted `codes`."""
    apart = JOBS.index(job) * (len(codes) // len(JOBS))
    return codes[(run + attempt + apart) % len(codes)]


def of_this_run(register, job):
    """The job's DEIS code of the register's listed ones, in the workflow run the environment names."""
    run, attempt = (int(os.environ[f"GITHUB_RUN_{name}"]) for name in ("ID", "ATTEMPT"))
    return centre(sorted(r["codigo"] for r in register.listed), job, run, attempt)


def release_at_the_end(code):
    """Name the code to the workflow, whose last step releases it with each one named before it. Called before the claim,
    so a check that fails or dies after it still releases the name. Returns what takes that back once the name service
    refused the claim, which then holds nothing. What the step's output held before stays."""
    output = Path(os.environ["GITHUB_OUTPUT"])
    before = output.read_text(encoding="utf-8")
    named = [line[5:] for line in before.splitlines() if line.startswith("code=")][-1:]
    output.write_text(f"{before}code={' '.join([*named, code])}\n", encoding="utf-8")
    return lambda: output.write_text(before, encoding="utf-8")


def code_of(job):
    """The job's DEIS code of the newest register."""
    sys.path.insert(0, str(APS / "provisionador"))
    import deis

    return of_this_run(deis.Register(deis.newest(APS / "deis")), job)


def claim_again(job):
    """The name of the job's centre, which an uninstall released, claimed as any server would, without APS's token: it was
    free, and the workflow's last step has a name to release."""
    claim = subprocess.run(
        [APS / "name-service/names.sh", "ci", "claim", code_of(job)],
        capture_output=True,
        check=False,
        text=True,
    )
    answer = json.loads(claim.stdout or "{}")  # with the credential: never printed
    if claim.returncode or not answer.get("name"):
        sys.exit(
            f"the centre's name cannot be claimed again: {answer.get('error') or claim.stderr}"
        )
    print(f"{answer['name']} was free and is claimed again")


if __name__ == "__main__":
    print(code_of(sys.argv[1]))
