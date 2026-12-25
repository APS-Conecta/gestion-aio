#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# Prints the release's notes: the lines of the files in aps/novedades/ added since the previous release, one list for
# staff («Novedades») and one for administrators, or nothing when there are none. The previous release is <previous>,
# else the repository's «Latest» release; with none, every file counts.
# Usage: novedades.sh [<previous>]
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
if [ $# -gt 0 ]; then
  previous=$1
elif latest="$(gh api "repos/$GITHUB_REPOSITORY/releases/latest" --jq .tag_name 2>&1)"; then
  previous=$latest
elif [[ $latest == *"HTTP 404"* ]]; then
  previous=
else
  echo "novedades.sh: cannot read the latest release: $latest" >&2
  exit 1
fi
if [ -n "$previous" ]; then
  files="$(git diff -M100% --diff-filter=A --name-only "$previous" HEAD -- 'aps/novedades/*.txt')"
else
  files="$(git ls-files 'aps/novedades/*.txt')"
fi
for mark in "Novedades:Novedades para el personal" "Administración:Para administradores"; do
  lines="$(printf '%s\n' "$files" | xargs -r awk 1 | sed -n "s/^${mark%%:*}: /- /p")"
  [ -z "$lines" ] || printf '%s\n%s\n\n' "${mark#*:}" "$lines"
done
