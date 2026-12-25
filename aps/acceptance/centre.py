# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The register's centre each job of a test build's run claims a CI name for. The run's id and attempt move the pick, so
each run claims others, and the run's jobs stand a third of the list apart, so they claim three different names and may
run at once. Should two runs meet at one centre, the name service refuses the second claim: a name has one holder.
Run as `centre.py <job>`, it prints the job's code for the run of $GITHUB_RUN_ID and $GITHUB_RUN_ATTEMPT."""

import os
import sys
from pathlib import Path

JOBS = ("certificate", "acceptance", "restore")  # a test build's jobs that claim a name


def centre(codes, job, run, attempt):
    """The job's DEIS code of the sorted `codes`."""
    apart = JOBS.index(job) * (len(codes) // len(JOBS))
    return codes[(run + attempt + apart) % len(codes)]


def of_this_run(register, job):
    """The job's DEIS code of the register's listed ones, in the workflow run the environment names."""
    run, attempt = (int(os.environ[f"GITHUB_RUN_{name}"]) for name in ("ID", "ATTEMPT"))
    return centre(sorted(r["codigo"] for r in register.listed), job, run, attempt)


if __name__ == "__main__":
    APS = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(APS / "provisionador"))
    import deis

    print(of_this_run(deis.Register(deis.newest(APS / "deis")), sys.argv[1]))
