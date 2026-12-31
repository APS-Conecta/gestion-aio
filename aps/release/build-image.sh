#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# Builds one of our images from the checked-out tree for the <platforms> (linux/amd64 when none are given) and pushes
# it by digest, with the vendor label AIO's own image prune reads (Containers/mastercontainer/cron.sh); publishes it
# under <tag> only if it carries the release <commit> as its revision and is signed (keyless, by the calling workflow's
# identity: cosign needs the job's id-token: write). Prints <image>@<digest>.
# BUILD_FLAGS, when set, adds its words to the docker buildx build command (a build argument, a named context).
# A request the registry refuses or drops is tried again (retry-refused.sh), and so is a push whose digest it does not
# serve; a build or a signature that fails is not.
# Usage: build-image.sh <image> <dockerfile> <context> <tag> <commit> [<platforms>]
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
[ "$#" -eq 5 ] || [ "$#" -eq 6 ] || { echo "usage: $0 <image> <dockerfile> <context> <tag> <commit> [<platforms>]" >&2; exit 2; }
image=$1 dockerfile=$2 context=$3 tag=$4 commit=$5 platforms=${6:-linux/amd64}
[ "$(git rev-parse HEAD)" = "$commit" ] || { echo "::error::checkout is $(git rev-parse HEAD), not $commit" >&2; exit 1; }
metadata="$(mktemp)"
read -ra extra <<< "${BUILD_FLAGS:-}"
# ghcr.io can answer for a digest it holds now with 200 and now with 404, so one good answer says nothing of the next
# (#789): what ends with «not found» is asked for again, for a minute.
served() {
  local said status
  for _ in {1..12}; do
    status=0
    said="$("$@" 2>&1)" || status=$?
    [[ $said == *": not found" ]] || break
    sleep 5
  done
  echo "$said"
  return "$status"
}
export -f served
# A digest that is not served in that minute is pushed again. What the read says is indented, so that a refusal, which
# had its own three tries there, starts no other push.
# shellcheck disable=SC2016 # the inner shell's variables
digest="$(aps/release/retry-refused.sh bash -euo pipefail -c '
  image=$1 commit=$2 metadata=$3
  "${@:4}" >&2
  digest="$(jq -r ".\"containerimage.digest\"" "$metadata")"
  status=0
  said="$(served aps/release/revision.sh "$image@$digest" "$commit" | sed "s/^/ /")" || status=$?
  echo "$said" >&2
  [[ $said != *": not found" ]] || echo "the registry did not answer with $image@$digest after its push" >&2
  [ "$status" -ne 0 ] || echo "$digest"
  exit "$status"' push "$image" "$commit" "$metadata" \
  docker buildx build --platform "$platforms" --file "$dockerfile" \
  --label "org.opencontainers.image.revision=$(git rev-parse HEAD)" \
  --label "org.opencontainers.image.vendor=Nextcloud" \
  --label "org.opencontainers.image.source=https://github.com/APS-Conecta/gestion-aio" \
  --label "org.opencontainers.image.version=$tag" \
  --output "type=image,name=$image,push-by-digest=true,name-canonical=true,push=true" \
  "${extra[@]}" --metadata-file "$metadata" "$context")"
# cosign adds a signature each time it signs, so a try signs only an image without one (cosign verify ends with 10): the
# try before may have signed it and lost the answer.
# shellcheck disable=SC2016 # the inner shell's variables
aps/release/retry-refused.sh bash -c '
  said="$(cosign verify --certificate-oidc-issuer https://token.actions.githubusercontent.com \
    --certificate-identity-regexp "^https://github.com/$GITHUB_REPOSITORY/" "$1" 2>&1 > /dev/null)" && exit
  [ $? -eq 10 ] || { echo "$said" >&2; exit 1; }
  cosign sign --yes "$1"' sign "$image@$digest" >&2
# shellcheck disable=SC2016 # the inner shell's arguments
aps/release/retry-refused.sh bash -c 'served "$@" >&2' tag \
  docker buildx imagetools create --tag "$image:$tag" "$image@$digest"
echo "$image@$digest"
