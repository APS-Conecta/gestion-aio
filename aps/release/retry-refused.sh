#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# Runs <command>. When it fails because a registry, the app store or another service refused or dropped a request (429,
# 5xx, a cut connection) or lost a blob it had accepted, runs it again: three tries at most. The waits are minutes long
# because such a refusal lasts minutes, whatever its retry-after says (#487). Any other failure is final at once. The
# reason is read from the lines of the command's stderr that start with a letter: buildx puts a build step's own output
# behind the step's number or its seconds, and says of a RUN that failed that it «did not complete successfully». Beside
# buildx's words it knows Docker's for a pull, cosign's (its «read on closed response body» is a refusal of the
# certificate or timestamp service that it could not read) and the «did not answer» of our own scripts
# (ask_again.py, build-image.sh).
# Usage: retry-refused.sh <command> [<argument>…]
set -euo pipefail
[ "$#" -gt 0 ] || { echo "usage: $0 <command> [<argument>…]" >&2; exit 2; }
refused='unexpected (http )?status.*: (429|5[0-9][0-9])|failed to do request|did not answer'
refused+='|connection (reset|refused)|broken pipe|unexpected eof|i/o timeout|tls handshake timeout'
refused+='|stream error: stream id|server sent goaway|client connection lost'
refused+='|unexpected status code (429|5[0-9][0-9])|toomanyrequests|retry-after: |: eof$'
refused+='|giving up after [0-9]+ attempt|read on closed response body|blob unknown to registry'
errors="$(mktemp)"
trap 'rm -f "$errors"' EXIT
try=1
for wait in 120 300 ""; do
  status=0
  { "$@" 2>&1 >&3 3>&- | tee "$errors" >&2 || status=${PIPESTATUS[0]}; } 3>&1
  [ "$status" -ne 0 ] || exit 0
  why="$(grep '^[A-Za-z]' "$errors" | grep -v 'did not complete successfully' | grep -iE "$refused" | sed -n 1p || true)"
  [ -n "$why" ] || exit "$status"
  [ -n "$wait" ] || break
  try=$((try + 1))
  echo "::warning::refused or dropped; try $try of 3 in $wait s: $why" >&2
  sleep "$wait"
done
echo "::error::refused or dropped $try times: $why" >&2
exit "$status"
