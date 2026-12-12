# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pins gate: every image the suite runs, but our own, and every Model «IA» may pull are pinned by digest.

An image_tag in php/containers.json and in each community container the keep-list declares (the ones the suite switches
on) is a sha256 digest, but for our own images, which each release builds and pins in its bundle's images.lock. The
Models, aps/provisionador/model.json, are the release's list: each entry names its tag and its digest, never a bare tag,
and the gate asks Ollama's registry what digest each tag serves now, so a tag that moved off its pin fails before a
release ships it. So only a Suite release moves them: AIO's nightly job pulls the same digests, and Ollama keeps the
model it holds.
"""

import argparse
import http.client
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

KEEP_LIST = "aps/keep-list.txt"
MODEL = "aps/provisionador/model.json"
OURS = "ghcr.io/aps-conecta/"  # our images: each release builds them and pins them in images.lock
REGISTRY = "https://registry.ollama.ai"
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
TAG = re.compile(r"[a-z0-9][a-z0-9._-]*(/[a-z0-9][a-z0-9._-]*)?:[a-z0-9._-]+")
MANIFESTS = (
    "application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, "
    "application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json"
)
SERVED = "ollama-content-digest"  # the header Ollama's registry answers a tag's manifest with


def definitions(repo):
    """php/containers.json and the community containers' definitions the keep-list declares."""
    listed = [
        line.split()[0]
        for line in (repo / KEEP_LIST).read_text(encoding="utf-8").splitlines()
        if line.startswith("community-containers/")
    ]
    found = [repo / "php/containers.json"]
    for path in listed:
        found += (
            sorted((repo / path).glob("*.json"))
            if path.endswith("/")
            else [repo / path]
        )
    return found


def moved(registry, tag, digest):
    """Why the registry's answer to this Model's tag is not its pin: another digest, or no answer at all."""
    name, version = tag.rsplit(":", 1)
    repository = name if "/" in name else f"library/{name}"
    request = urllib.request.Request(
        f"{registry}/v2/{repository}/manifests/{version}",
        method="HEAD",
        headers={"User-Agent": "aps-conecta-gestion", "Accept": MANIFESTS},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            served = response.headers.get(SERVED)
    except urllib.error.HTTPError as error:
        return (
            f"{MODEL}: {tag}: Ollama's registry no longer serves it (HTTP {error.code})"
        )
    except (OSError, http.client.HTTPException) as error:
        return f"{MODEL}: {tag}: Ollama's registry did not answer: {error}"
    if served is None:
        return f"{MODEL}: {tag}: Ollama's registry answers no digest, and the release pins {digest}"
    if not served.startswith("sha256:"):
        served = f"sha256:{served}"
    if served != digest:
        return f"{MODEL}: {tag} moved: Ollama's registry serves {served}, the release pins {digest}"
    return None


def problems(repo, registry):
    """What breaks the rules, one line each."""
    found = []
    for path in definitions(repo):
        for service in json.loads(path.read_text(encoding="utf-8"))["aio_services_v1"]:
            image, tag = service["image"], service["image_tag"]
            if not (image.startswith(OURS) or DIGEST.fullmatch(tag)):
                found.append(
                    f"{path.relative_to(repo)}: {service['container_name']} runs {image}:{tag}, not pinned "
                    "by digest"
                )
    models = json.loads((repo / MODEL).read_text(encoding="utf-8"))
    if not isinstance(models, list):
        return found + [f"{MODEL}: it does not carry the Model list"]
    for model in models:
        tag, digest = str(model.get("model")), str(model.get("digest"))
        if not (TAG.fullmatch(tag) and DIGEST.fullmatch(digest)):
            found.append(
                f"{MODEL}: {model.get('model')} is not pinned by its tag and digest"
            )
            continue
        found += [answer for answer in [moved(registry, tag, digest)] if answer]
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".")
    parser.add_argument(
        "--registry", default=REGISTRY, help="where Ollama's registry is asked"
    )
    args = parser.parse_args()
    repo = Path(args.repo)
    try:
        found = problems(repo, args.registry)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        found = [f"the pins do not read: {error!r}"]
    if found:
        print("pins:\n" + "\n".join(found))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
