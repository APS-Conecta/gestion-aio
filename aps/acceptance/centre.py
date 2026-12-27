# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The register's centre each job of a test build's run claims a CI name for. The run's id and attempt move the pick, so
each run claims others, and the run's jobs stand a tenth of the list apart, so they claim different names and may
run at once. Should two runs meet at one centre, the name service refuses the second claim: a name has one holder.
Run as `centre.py <job>`, it prints the job's code for the run of $GITHUB_RUN_ID and $GITHUB_RUN_ATTEMPT."""

import os
import sys
from pathlib import Path

# A test build's jobs that claim a name, and uninstall-again, the name of uninstall-ubuntu's second installation.
# restore-older installs an older release first, whose own 15-wizard picks the centre, about half the list on: the place
# restore-older has here, so a new job goes before it and the next one after it.
JOBS = (
    "certificate",
    "acceptance",
    "nights",
    "disks",
    "uninstall-ubuntu",
    "restore-older",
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


if __name__ == "__main__":
    APS = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(APS / "provisionador"))
    import deis

    print(of_this_run(deis.Register(deis.newest(APS / "deis")), sys.argv[1]))
