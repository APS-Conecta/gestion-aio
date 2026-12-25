# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Merge upstream AIO's newest patch tag in our major into the checked-out branch.

Reads the keep-list's `# base:` header for the tag we follow, and takes upstream's newest release tag when it has the
same AIO major and the same Nextcloud major (the `NEXTCLOUD_VERSION` of Containers/nextcloud/Dockerfile): a new major
of either is never taken. Upstream publishes its official images only under the channel tag `latest`, which holds
the newest release's images, so no older tag is taken. The merge moves the official images' digests in
php/containers.json and in the base of each thin image of ours (aps/images/), and the header moves to the new tag. A merge that conflicts is aborted and leaves the branch as
it was.

It prints `key=value` lines for the workflow's output file: `tag=<tag>` when the branch took a tag, and
`conflicting_tag=<tag>` and `conflicts=<files>` (comma separated) when the merge of that tag conflicts. It prints nothing when no tag is newer.
"""

import argparse
import json
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

KEEP_LIST = "aps/keep-list.txt"
UPSTREAM = "https://github.com/nextcloud/all-in-one.git"
TAG = re.compile(r"refs/tags/v(\d+)\.(\d+)\.(\d+)$")
NEXTCLOUD = re.compile(r"(?m)^ENV NEXTCLOUD_VERSION=(\d+)\.")
NEXTCLOUD_DOCKERFILE = "Containers/nextcloud/Dockerfile"
IMAGE_LINE = re.compile(r'^      "image": "([^"]+)"')
CONTAINERS = "php/containers.json"
THIN_IMAGES = "aps/images/*/Dockerfile"  # our images built on an official one
BASE = re.compile(r"(?m)^FROM ([^\s:@]+)(?::[^\s@]+)?@sha256:[0-9a-f]{64}")
REGISTRY = "https://ghcr.io"
CHANNEL = "latest"  # the tag upstream's containers.json resolves for its images
OURS = "ghcr.io/aps-conecta/"  # our images: each release builds and pins them
MANIFESTS = (
    "application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, "
    "application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json"
)


def git(repo, *args, check=True):
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=check, capture_output=True, text=True
    )


def version(tag):
    return tuple(int(n) for n in tag.lstrip("v").split("."))


def nextcloud_major(repo, tag):
    return NEXTCLOUD.search(git(repo, "show", f"{tag}:{NEXTCLOUD_DOCKERFILE}").stdout)[
        1
    ]


def digest(registry, image, tag=CHANNEL):
    """The sha256 digest the registry serves for `image:tag`, asked anonymously."""
    name = image.split("/", 1)[1]
    scope = urllib.parse.quote(f"repository:{name}:pull")
    with urllib.request.urlopen(f"{registry}/token?scope={scope}", timeout=60) as r:
        token = json.load(r)["token"]
    request = urllib.request.Request(
        f"{registry}/v2/{name}/manifests/{tag}",
        method="HEAD",
        headers={"Authorization": f"Bearer {token}", "Accept": MANIFESTS},
    )
    with urllib.request.urlopen(request, timeout=60) as r:
        return r.headers["Docker-Content-Digest"]


def official(repo, tag):
    """The services of upstream's container list at `tag` that are not our own images."""
    listed = json.loads(git(repo, "show", f"{tag}:{CONTAINERS}").stdout)
    return [s for s in listed["aio_services_v1"] if not s["image"].startswith(OURS)]


def newest(repo, upstream):
    """Upstream's newest release tag of all majors."""
    refs = git(repo, "ls-remote", "--tags", upstream, "refs/tags/v*").stdout
    found = [
        tuple(int(n) for n in m.groups())
        for line in refs.splitlines()
        if (m := TAG.search(line.split("\t")[1]))
    ]
    return "v" + ".".join(map(str, max(found))) if found else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".")
    parser.add_argument("--upstream", default=UPSTREAM)
    parser.add_argument("--registry", default=REGISTRY)
    args = parser.parse_args()
    keep_list = Path(args.repo) / KEEP_LIST
    header = re.search(r"(?m)^# base: (\S+) (.*) (\S+)$", keep_list.read_text())
    base_tag = header[3]
    git(
        args.repo,
        "fetch",
        "--quiet",
        "--no-tags",
        args.upstream,
        "refs/tags/v*:refs/tags/v*",
    )
    tag = newest(args.repo, args.upstream)
    if not tag or version(tag) <= version(base_tag):
        return 0
    if version(tag)[0] != version(base_tag)[0] or nextcloud_major(
        args.repo, tag
    ) != nextcloud_major(args.repo, base_tag):
        print(f"newer major {tag} not taken", file=sys.stderr)
        return 0
    # asked before the merge, so a registry that does not answer leaves the branch as it was
    digests = {
        s["image"]: digest(args.registry, s["image"]) for s in official(args.repo, tag)
    }
    merged = git(args.repo, "merge", "--no-ff", "--no-edit", tag, check=False)
    if merged.returncode:
        files = git(args.repo, "diff", "--name-only", "--diff-filter=U").stdout.split()
        # a merge git refused to start has none to abort
        git(args.repo, "merge", "--abort", check=False)
        print(f"conflicting_tag={tag}")
        print("conflicts=" + ",".join(files or ["(not a file conflict)"]))
        return 0
    containers = Path(args.repo) / CONTAINERS
    lines = containers.read_text().splitlines(keepends=True)
    tag_line = None
    for i, line in enumerate(lines):
        if line.startswith('      "image_tag": '):
            tag_line = i
        elif (m := IMAGE_LINE.match(line)) and m[1] in digests:
            # a service lists its image_tag before its image
            lines[tag_line] = f'      "image_tag": "{digests[m[1]]}",\n'
    containers.write_text("".join(lines))
    for dockerfile in Path(args.repo).glob(THIN_IMAGES):
        dockerfile.write_text(
            BASE.sub(
                lambda m: f"FROM {m[1]}@{digests[m[1]]}" if m[1] in digests else m[0],
                dockerfile.read_text(),
            )
        )
    sha = git(args.repo, "rev-parse", f"{tag}^{{commit}}").stdout.strip()
    keep_list.write_text(
        keep_list.read_text().replace(header[0], f"# base: {sha} {header[2]} {tag}")
    )
    git(args.repo, "commit", "--quiet", "-am", f"chore(release): follow upstream {tag}")
    print(f"tag={tag}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
