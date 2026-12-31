#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# A release's side of its test on a real graphics card (#771): the card's machine is for the private repository
# APS-Conecta/release-gpu alone, whose workflow (release-gpu.yml here) installs the candidate and writes what it found
# in that repository's contents, under results/$ID.
#   start  starts that workflow and waits for its machine
#   wait   waits for the end of its run, and repeats what it said
# Each wait has a limit, within the hour that a token of the organization's bot lives: no answer is a failure.
# Usage: VERSION=vX.Y.Z COMMIT=<sha> ID=<id> GH_TOKEN=<token> release.sh start|wait
set -euo pipefail

CARD=repos/APS-Conecta/release-gpu
START_WITHIN=3000 # seconds
END_WITHIN=3420   # seconds: the run's own limit for the test is 50 minutes
PAUSE=60

result() { # <file> <seconds>: prints that file of the run's results once it is there
  local waited
  for ((waited = 0; ; waited += PAUSE)); do
    # a refusal's body goes to the standard output too
    gh api -H 'Accept: application/vnd.github.raw+json' "$CARD/contents/results/$ID/$1" > "$RUNNER_TEMP/$1" 2> "$RUNNER_TEMP/refused" \
      && { cat "$RUNNER_TEMP/$1"; return; }
    [ "$waited" -lt "$2" ] || break
    sleep "$PAUSE"
  done
  cat "$RUNNER_TEMP/refused" >&2 # 404 while the file is not there
  return 1
}

case "${1:-}" in
  start)
    jq -n --arg version "$VERSION" --arg commit "$COMMIT" --arg id "$ID" --argjson until "$(($(date +%s) + START_WITHIN))" \
      '{event_type: "release", client_payload: {$version, $commit, $id, $until}}' | gh api "$CARD/dispatches" --input -
    started="$(result started.json "$START_WITHIN")" || {
      echo "::error::No machine with a graphics card started within $((START_WITHIN / 60)) minutes: the Actions credit of the organization's plan may be used up. The release waits until it is renewed."
      exit 1
    }
    jq -r '"The machine with the graphics card started: \(.run)"' <<< "$started"
    ;;
  wait)
    ended="$(result ended.json "$END_WITHIN")" || {
      echo "::error::The graphics card's run did not answer within $((END_WITHIN / 60)) minutes."
      exit 1
    }
    jq -r '.run, (.said | rtrimstr("\n") | split("\n")[] | "> " + .)' <<< "$ended" # a line of the run's commands nothing here
    [ "$(jq -r .outcome <<< "$ended")" = success ] || {
      echo "::error::The suite failed on the graphics card: the lines above and the run say why."
      exit 1
    }
    ;;
  *)
    echo "usage: $0 start|wait" >&2
    exit 2
    ;;
esac
