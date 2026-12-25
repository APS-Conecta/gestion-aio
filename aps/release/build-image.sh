#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# Builds one of our images from the checked-out tree for the <platforms> (linux/amd64 when none are given) and pushes
# it by digest, with the vendor label AIO's own image prune reads (Containers/mastercontainer/cron.sh); publishes it
# under <tag> only if it carries the release <commit> as its revision and is signed (keyless, by the calling workflow's
# identity: cosign needs the job's id-token: write). Prints <image>@<digest>.
# BUILD_FLAGS, when set, adds its words to the docker buildx build command (a build argument, a named context).
# A request the registry refuses or drops is tried again (retry-refused.sh); a build that fails is not.
# Usage: build-image.sh <image> <dockerfile> <context> <tag> <commit> [<platforms>]
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
[ "$#" -eq 5 ] || [ "$#" -eq 6 ] || { echo "usage: $0 <image> <dockerfile> <context> <tag> <commit> [<platforms>]" >&2; exit 2; }
image=$1 dockerfile=$2 context=$3 tag=$4 commit=$5 platforms=${6:-linux/amd64}
[ "$(git rev-parse HEAD)" = "$commit" ] || { echo "::error::checkout is $(git rev-parse HEAD), not $commit" >&2; exit 1; }
metadata="$(mktemp)"
read -ra extra <<< "${BUILD_FLAGS:-}"
aps/release/retry-refused.sh docker buildx build --platform "$platforms" --file "$dockerfile" \
  --label "org.opencontainers.image.revision=$(git rev-parse HEAD)" \
  --label "org.opencontainers.image.vendor=Nextcloud" \
  --label "org.opencontainers.image.source=https://github.com/APS-Conecta/gestion-aio" \
  --label "org.opencontainers.image.version=$tag" \
  --output "type=image,name=$image,push-by-digest=true,name-canonical=true,push=true" \
  "${extra[@]}" --metadata-file "$metadata" "$context" >&2
digest="$(jq -r '."containerimage.digest"' "$metadata")"
# ghcr.io can take a moment to serve a digest it just accepted: wait up to a minute before reading it back.
for _ in 1 2 3 4 5 6 7 8 9 10 11 12; do
  docker buildx imagetools inspect "$image@$digest" > /dev/null 2>&1 && break
  sleep 5
done
aps/release/revision.sh "$image@$digest" "$commit" >&2
cosign sign --yes "$image@$digest" >&2
aps/release/retry-refused.sh docker buildx imagetools create --tag "$image:$tag" "$image@$digest" >&2
echo "$image@$digest"
