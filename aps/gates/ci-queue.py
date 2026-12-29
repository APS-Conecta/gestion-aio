# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The CI name service's queue (#181): GitHub keeps only one pending job per concurrency group, so a newer
waiter cancels the older one — no job may wait for the CI deployment in a shared group. The two jobs that
deploy it, the release workflow's certificate proof and the acceptance run, instead wait for the queue's
turn on the name service itself: aps/name-service/queue.sh takes the turn before the deploy and gives it
back, always, once the run's name is released. The acceptance run queues for a test build alone; a
release's claims of its cut establishments' production names keep one-at-a-time groups of their own, one for the
acceptance and its upgrade, one for each uninstall (#658) and one for the strict server (#695). The name service gives
as many turns at once as one test build has jobs that take one, so no job of a run waits for another of the same run
(#698).

It reads the workflows' jobs as written: each job's steps.
"""

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import release

WORKFLOWS = (
    ".github/workflows/aps-release.yml",
    ".github/workflows/aps-acceptance.yml",
)
QUEUE = "aps/name-service/queue.sh"
NAMES = "aps/name-service/names.mjs"
GROUP = "aps-name-service-ci"
PRODUCTION = "'aps-acceptance-production-name'"


def jobs(text):
    """Each job by its id: its steps, in order, as text."""
    found = {}
    for block in re.split(r"(?m)^(?=  [\w-]+:$)", text.split("\njobs:\n", 1)[-1]):
        head = re.match(r"  ([\w-]+):\n", block)
        if head:
            found[head[1]] = re.split(r"(?m)^      - ", block)[1:]
    return found


def turn_takers(text):
    """How many jobs of a test build use the CI name service at once: each machine of a matrix is one."""
    count = 0
    for job in release.jobs(text).values():
        machine = "uses: ./.github/workflows/aps-acceptance.yml" in job["text"]
        if job["if"] != "inputs.version != ''" and (
            machine or "deploy.sh ci" in job["text"]
        ):
            matrix = re.search(
                r"\n      matrix:\n        \w+: [^\[\n]*\[(.*?)\]", job["text"]
            )
            count += len(matrix[1].split(",")) if matrix else 1
    return count


def problems(repo):
    """What breaks the queue's rules, one line each."""
    found = []
    if not (repo / QUEUE).is_file():
        found.append(f"{QUEUE} is missing: no job can take the CI queue's turn")
    for path in sorted((repo / ".github" / "workflows").glob("*.y*ml")):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as error:
            found.append(f"{path.relative_to(repo)} cannot be read: {error}")
            continue
        if GROUP in text:
            found.append(
                f"{path.relative_to(repo)}: a job waits in the {GROUP} concurrency group; GitHub keeps one"
                " pending job per group and a newer waiter cancels the older one — the CI queue cancels no waiter,"
                " and jobs that deploy different name services never overlap in it"
            )
    takers = turn_takers((repo / WORKFLOWS[0]).read_text(encoding="utf-8"))
    names = (repo / NAMES).read_text(encoding="utf-8")
    turns = int(re.search(r"(?m)^const TURNS = (\d+)", names)[1])
    if takers > turns:
        found.append(
            f"a test build has {takers} jobs that take the CI queue's turn, and the name service gives {turns} at once"
            f" ({NAMES}, TURNS): some would wait for others of the same run"
        )
    for rel in WORKFLOWS:
        try:
            text = (repo / rel).read_text(encoding="utf-8")
        except OSError as error:
            found.append(f"{rel} cannot be read: {error}")
            continue
        for job, steps in jobs(text).items():
            deploy = [i for i, step in enumerate(steps) if "deploy.sh ci" in step]
            if not deploy:
                continue
            take = [i for i, step in enumerate(steps) if "queue.sh take" in step]
            give = [i for i, step in enumerate(steps) if "queue.sh give" in step]
            if not take:
                found.append(
                    f"{rel}: {job} deploys the CI name service without taking the CI queue's turn"
                )
            elif any(t >= d for t in take for d in deploy):
                found.append(
                    f"{rel}: {job} takes the CI queue's turn only at or after its deploy of the CI name"
                    " service: the turn comes first, so no other run's deploy replaces the one it proves"
                )
            if not give:
                found.append(f"{rel}: {job} never gives the CI queue's turn back")
            else:
                if any(d >= g for d in deploy for g in give):
                    found.append(
                        f"{rel}: {job} gives the CI queue's turn back before its use of the CI name"
                        " service ends"
                    )
                for step in (steps[i] for i in give):
                    if "always()" not in step:
                        found.append(
                            f"{rel}: {job} gives the CI queue's turn back only when it succeeded: a"
                            " cancelled or failed run must give it back too, or the queue waits for the"
                            " turn to expire"
                        )
                if rel.endswith("aps-acceptance.yml"):
                    for step in (steps[i] for i in take + give):
                        if "TEST_BUILD" not in step:
                            found.append(
                                f"{rel}: {job} takes or gives the CI queue's turn whatever the build: a"
                                " release claims the production name and must not queue on the CI"
                                " deployment"
                            )
        if rel.endswith("aps-acceptance.yml") and PRODUCTION not in text:
            found.append(
                f"{rel}: a release no longer waits one claim at a time on the cut establishment's"
                f" production name ({PRODUCTION})"
            )
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".")
    repo = Path(parser.parse_args().repo)
    found = problems(repo)
    if found:
        print("ci queue:\n" + "\n".join(found))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
