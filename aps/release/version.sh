#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# The nightly candidate's version: aps/release/version.sh <«Latest» tag>, run in a clone that holds that tag.
# Prints nothing when HEAD has no commit since the tag. A feat commit gives a minor, every other commit a patch, and a
# breaking mark changes nothing: a major is never cut automatically.
set -euo pipefail
latest="${1:?usage: version.sh <the «Latest» tag>}"
[[ "$latest" =~ ^v([0-9]+)\.([0-9]+)\.([0-9]+)$ ]] || { echo "$latest is not vX.Y.Z" >&2; exit 1; }
major="${BASH_REMATCH[1]}" minor="${BASH_REMATCH[2]}" patch="${BASH_REMATCH[3]}"
subjects="$(git log --format=%s "$latest..HEAD")"
[ -n "$subjects" ] || exit 0
if grep -qE '^feat(\([^)]*\))?!?:' <<< "$subjects"; then
  echo "v$major.$((minor + 1)).0"
else
  echo "v$major.$minor.$((patch + 1))"
fi
