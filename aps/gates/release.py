# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The release workflow publishes only what passed. It creates every release as a pre-release kept from «Latest», and
a job makes a release «Latest» only once every check of that candidate passed: the clean-machine acceptance run, its
upgrade from the previous release, the install on the strict server, the uninstall's runs, the one command on a fresh
runner, the host checks, the
Entrance's small machines, the Speech model and reader images' checks on amd64 and arm64, and the place search image's. The restores onto a new server run on test builds alone, so
they are none of them. A release is also tried on a real graphics card (`graphics-card`, #771), which costs money: that
job is for a release alone, no other job of any workflow reaches the card, and it starts the card's run and waits for its answer, with a limit. No check of a release can be skipped: each check, and each job it needs, has an `if` that holds
on a release's dispatch. So a red run leaves nothing that the one command (releases/latest/download/install.sh) installs. That job also waits for
each job that attaches files to the release (`gh release upload`), so «Latest» carries them all, and it moves the
mastercontainer's `stable` channel, which AIO's nightly job moves each server to. No other job moves `stable`. Only the
nightly run moves `ci`, to a build whose every check passed, each waited for by its job `every-check`: `move-ci` to its own
build; or, on a night that tests nothing because a build of the same tree passed in the last days (`already-passed`,
aps/gates/passed.py, #698), `move-ci-passed` to that build, unless `ci` names a newer one, where it stays. No other run can
test nothing. The rule on the channels covers every file of
.github/workflows/. A newer run of main cancels an older one, so the older cannot end last and move `ci` back. No
step reads an image a background step builds before the job waited for it. Each
image is signed (keyless, by the workflow's
identity) before it is tagged: the builder signs the digest it pushed, the job that runs it can sign, and no step
pushes an image around it.

It reads the workflows' jobs as written: each job's `needs`, its `if` and its lines, without the comments.
"""

import argparse
import re
import sys
from pathlib import Path

WORKFLOWS = ".github/workflows"
BUILDER = (
    Path(__file__).parents[1] / "release" / "build-image.sh"
)  # pushes, signs and tags each image
RELEASE = "aps-release.yml"  # the workflow that publishes; every other file may move no channel
CHECKS = (
    "acceptance",
    "acceptance-strict",
    "acceptance-uninstall",
    "acceptance-upgrade",
    "bootstrap",
    "entrance",
    "graphics-card",
    "host-checks",
    "speech",
    "reader",
    "places",
)  # the jobs that check the candidate
HOLDS = {
    "",
    "inputs.version != ''",
    "needs.already-passed.outputs.tag == ''",  # a tag the nightly run alone can have
    "github.event_name != 'pull_request' || startsWith(github.head_ref, 'group/')",
}  # the `if`s that hold on a release's dispatch
STATUS = re.compile(
    r"\b(always|failure|cancelled)\s*\("
)  # each lets a job run after a needed job failed
NIGHT_ALONE = "\n      tag: ${{ github.event_name == 'schedule' && steps.passed.outputs.tag || '' }}\n"
TEST_CHECKS = (
    "acceptance",
    "acceptance-strict",
    "acceptance-restore",
    "acceptance-restore-older",
    "acceptance-uninstall",
    "bootstrap",
    "certificate",
    "entrance",
    "host-checks",
    "speech",
    "reader",
    "places",
)  # the jobs that check a test build
NEWEST = (
    "\nconcurrency:\n"
    "  group: aps-release-${{ inputs.version != '' && 'version' || github.head_ref || github.ref }}\n"
    "  cancel-in-progress: ${{ inputs.version == '' }}\n"
)  # two test builds of main share a group, where the newer cancels the older
PUBLISHES = {
    "--latest",
    "--latest=true",
    "--prerelease=false",
}  # `gh release edit` flags that can make it «Latest»
MOVES = re.compile(
    r"(?:imagetools create|docker (?:tag|push))\b[^\n]*:(stable|ci)(?![\w.-])"
)  # a command that points an image tag at an image: the channel it names
SIGNS = "cosign sign --yes"
TAGS = "imagetools create --tag"
PUSHES = re.compile(
    r"docker push\b|docker buildx build\b|push=true"
)  # a push the builder does not own
MOVERS = {
    "stable": {(RELEASE, "publish")},
    "ci": {(RELEASE, "move-ci"), (RELEASE, "move-ci-passed")},
}  # each channel: the (workflow file, job) pairs that may move it
CARD = re.compile(
    r"\brelease-gpu\b|graphics-card/"
)  # the card's repository, or what asks it
COMMENT = re.compile(
    r"""('[^'\n]*'|"(?:\\.|[^"\\\n])*")|[ \t]*(?<!\S)#.*"""
)  # a quoted string, kept, or a comment, in YAML and in shell alike
# shortcut: a quote closes on its own line; match across lines once a string over several lines has a comment after it


def read(path):
    """The file's text without its comments: what only a comment names is not there."""
    return COMMENT.sub(lambda m: m[1] or "", path.read_text(encoding="utf-8"))


def value(block, key):
    """The value of a job's `key` on one line, with the lines it goes on to; "" when the job has none."""
    found = re.search(rf"(?m)^    {key}:(.*(?:\s*\n {{6,}}\S.*)*)", block)
    return " ".join(found[1].split()) if found else ""


def jobs(text):
    """Each job by its id: the jobs it needs, its `if` ("" when it has none) and its lines."""
    found = {}
    for block in re.split(r"(?m)^(?=  [\w-]+:$)", text.split("\njobs:\n", 1)[-1]):
        head = re.match(r"  ([\w-]+):\n", block)
        if head:
            found[head[1]] = {
                "needs": re.findall(r"\w[\w-]*", value(block, "needs")),
                "if": value(block, "if"),
                "text": block,
            }
    return found


def needed(every, names):
    """The jobs of `names`, and each job they need, however far."""
    found, rest = set(), list(names)
    while rest:
        name = rest.pop()
        if name in every and name not in found:
            found.add(name)
            rest += every[name]["needs"]
    return found


def commands(text, verb):
    """Each `gh release <verb>` command line, with its continuation lines, as its words."""
    return [
        c.split()
        for c in re.findall(rf"gh release {verb}\b(?:[^\n]*\\\n)*[^\n]*", text)
    ]


def signing(builder, text):
    """What keeps one of our images from being signed before it is tagged, one line each."""
    found = []
    if not (
        SIGNS in builder
        and TAGS in builder
        and builder.index(SIGNS) < builder.index(TAGS)
    ):
        found.append("build-image.sh does not sign an image before it tags it")
    for name, job in jobs(text).items():
        if "build-image.sh" in job["text"]:
            if "id-token: write" not in job["text"]:
                found.append(f"{name} builds our images without id-token: write")
            if "sigstore/cosign-installer@" not in job["text"]:
                found.append(f"{name} builds our images without installing cosign")
    if PUSHES.search(text):
        found.append("a step pushes an image without build-image.sh")
    return found


def card(file, text):
    """What lets a run other than a release's reach the graphics card, or a release pass without its answer."""
    found = [
        f"{file} {name} reaches the graphics card, which graphics-card alone may"
        for name, job in jobs(text).items()
        if CARD.search(job["text"]) and (file, name) != (RELEASE, "graphics-card")
    ]
    if file != RELEASE:
        return found
    job = jobs(text).get("graphics-card", {"if": "", "text": ""})
    if job["if"] != "inputs.version != ''":
        found.append(f"graphics-card is not for a release alone: if: {job['if']}")
    if "graphics-card/release.sh start\n" not in job["text"]:
        found.append("graphics-card does not start the card's run")
    if "graphics-card/release.sh wait\n" not in job["text"]:
        found.append("graphics-card does not wait for the card's answer")
    if not value(job["text"], "timeout-minutes"):
        found.append("graphics-card waits for the card without a limit")
    return found


def problems(text):
    """What breaks the rules, one line each."""
    found = [
        f"{' '.join(c[:4])}: a release is not created as a pre-release kept from «Latest»"
        for c in commands(text, "create")
        if not {"--prerelease", "--latest=false"} <= set(c)
    ]
    steps = re.split(r"(?m)^(?= {6}- )", text)
    found += [
        f"{i} is read before the background step that builds it ended"
        for n, step in enumerate(steps)
        if re.search(r"(?m)^ {6}[- ] background: true$", step)
        for i in re.findall(r"(?m)^ {6}[- ] id: (\S+)$", step)
        for gap in re.split(rf"\n {{6}}- wait(?:-all:|: {i})\n", "".join(steps[n:]))[:1]
        if re.search(rf"steps\.({i}|\*)\.outputs", gap)
    ]
    every = jobs(text)
    publishing = [
        name
        for name, job in every.items()
        if any(PUBLISHES & set(c) for c in commands(job["text"], "edit"))
    ]
    if not publishing:
        found.append("no job makes a release «Latest»")
    attaching = [name for name, job in every.items() if commands(job["text"], "upload")]
    for name in publishing:
        missing = [check for check in CHECKS if check not in every[name]["needs"]]
        if missing:
            found.append(
                f"{name} makes a release «Latest» without waiting for {', '.join(missing)}"
            )
        if STATUS.search(every[name]["if"]):
            found.append(
                f"{name} makes a release «Latest» even when a check failed: if: {every[name]['if']}"
            )
        if "stable" not in MOVES.findall(every[name]["text"]):
            found.append(f"{name} makes a release «Latest» without moving stable")
        found += [
            f"{name} makes a release «Latest» before {job} attaches its files"
            for job in attaching
            if job not in every[name]["needs"]
        ]
    found += [
        f"{name} does not move ci"
        for _, name in sorted(MOVERS["ci"])
        if name not in every or "ci" not in MOVES.findall(every[name]["text"])
    ]
    if NIGHT_ALONE not in text or text.count("steps.passed.outputs.tag") != 1:
        found.append("a run other than the nightly one can test nothing")
    if NEWEST not in text:
        found.append("a newer run of main does not cancel an older one")
    nothing = {"needs": [], "if": "", "text": ""}
    whole = every.get("every-check", nothing)
    found += [
        f"every-check passes without waiting for {check}"
        for check in TEST_CHECKS
        if check not in whole["needs"]
    ]
    if STATUS.search(whole["if"]):
        found.append("every-check passes even when a check failed")
    mover = every.get("move-ci", nothing)
    if "every-check" not in mover["needs"]:
        found.append("move-ci moves the ci channel without waiting for every-check")
    if STATUS.search(mover["if"]):
        found.append("move-ci moves the ci channel even when a check failed")
    if mover["if"] != "github.event_name == 'schedule'":
        found.append("move-ci moves the ci channel outside the nightly run")
    mover = every.get("move-ci-passed", nothing)
    if (
        mover["if"] != "needs.already-passed.outputs.tag != ''"
        or "PASSED: ${{ needs.already-passed.outputs.tag }}\n" not in mover["text"]
        or '"$MASTERCONTAINER:$PASSED"\n' not in mover["text"]
    ):
        found.append("move-ci-passed moves the ci channel to a build that did not pass")
    found += [
        f"{name} can skip a check of a release: if: {every[name]['if']}"
        for name in sorted(needed(every, CHECKS))
        if every[name]["if"] not in HOLDS
    ]
    for check in CHECKS:
        if check not in every:
            found.append(f"no job {check} checks the candidate")
    found += [
        f"{check} passes even when it fails: it continues on error"
        for check in sorted({*CHECKS, *TEST_CHECKS})
        if check in every and "continue-on-error:" in every[check]["text"]
    ]
    return found


def channel_moves(file, text):
    """Each job of `file` that moves a channel it may not, one line each."""
    return [
        f"{file} {name} moves the {channel} channel: only "
        f"{', '.join(' '.join(m) for m in sorted(MOVERS[channel])) or 'no job'} may"
        for name, job in jobs(text).items()
        for channel in sorted(set(MOVES.findall(job["text"])))
        if (file, name) not in MOVERS[channel]
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workflows", default=WORKFLOWS)
    parser.add_argument("--builder", default=BUILDER, type=Path)
    args = parser.parse_args()
    directory = Path(args.workflows)
    path = directory / RELEASE
    try:
        text = read(path)
        found = problems(text) + signing(read(args.builder), text)
        for file in sorted(directory.glob("*.yml")):
            found += channel_moves(file.name, read(file)) + card(file.name, read(file))
    except OSError as error:
        found = [f"it cannot be read: {error}"]
    if found:
        print(f"release: {path}:\n" + "\n".join(found))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
