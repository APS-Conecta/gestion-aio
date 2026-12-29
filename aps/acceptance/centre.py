# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The register's centre each job of a test build's run claims a CI name for. The run's id and attempt move the pick, so
each run claims others, and the run's jobs stand a thirteenth of the list apart, so they claim different names and may
run at once. Should two runs meet at one centre, the name service refuses the second claim: a name has one holder.
A release's jobs have the cut establishments that aps-acceptance.yml claimed for them with APS's token (`claimed`).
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
    "strict-server",
    "restore-older",
    "empty-server",
    "restore",
    "uninstall",
    "uninstall-again",
    "way-back",
)


# Puts a release's claim, given on stdin, where the suite port takes it instead of claiming.
HAND_OVER = "sudo sh -c 'umask 077 && cat > /var/lib/aps-conecta/name-service.json'"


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


def claimed(job):
    """A release's claim of the job's cut establishment, with the credential: never printed."""
    claim = "claim-again.json" if job == "uninstall-again" else "claim.json"
    return Path(os.environ["RUNNER_TEMP"], "acceptance", claim).read_text("utf-8")


def ask(deployment, action, code):
    return subprocess.run(
        [APS / "name-service/names.sh", deployment, action, code],
        capture_output=True,
        check=False,
        text=True,
    )


def claim_for_the_restore(job):
    """A release's cut establishment, whose name an uninstall released, claimed anew with APS's token for the server that
    its copy is restored on: the new claim, never printed."""
    claim = ask("production", "claim", json.loads(claimed(job))["username"])
    if claim.returncode:
        sys.exit(
            f"the centre's name cannot be claimed for the restore: {claim.stdout or claim.stderr}"
        )
    return claim.stdout


def claim_again(job):
    """The name of the job's centre, which an uninstall released, claimed as any server would, without APS's token: it was
    free, and the workflow's last step has a name to release. A release's is not claimed, for the name service counts each
    claim: asked to release it, the name service answers that nobody holds it."""
    if not os.environ["TAG"].startswith("v0.0.0-ci."):
        code = json.loads(claimed(job))["username"]
        freed = ask("production", "release", code)
        if freed.returncode == 0:
            sys.exit(f"the uninstall left the name of {code} still held")
        if "holds no name" not in freed.stdout:
            sys.exit(
                f"the name service cannot tell whether {code} is free: {freed.stdout or freed.stderr}"
            )
        print(f"the name of {code} is free")
        return
    claim = ask("ci", "claim", code_of(job))
    answer = json.loads(claim.stdout or "{}")  # with the credential: never printed
    if claim.returncode or not answer.get("name"):
        sys.exit(
            f"the centre's name cannot be claimed again: {answer.get('error') or claim.stderr}"
        )
    print(f"{answer['name']} was free and is claimed again")


if __name__ == "__main__":
    print(code_of(sys.argv[1]))
