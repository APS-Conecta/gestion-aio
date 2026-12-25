#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# The CI queue (#181): the jobs that use the name service's one CI deployment — the release workflow's
# certificate proof and the acceptance run — take a queue turn from the name service itself and give it
# back when their use ends, instead of waiting in a GitHub concurrency group, which keeps only one pending
# job and lets a newer waiter cancel the older one. A turn nobody gives back expires after the minutes its
# taker asked for, so a run that dies holding it blocks the queue only that long. A deployment from before
# the queue answers no such endpoint: `take` then runs without the turn, as the group did before, until one
# such deployment is replaced.
# What the turn protects (#434): each job deploys its commit's service on the deployment (deploy.sh ci), so two runs
# with different services at once would test each other's. `take` names the service by what deploy.sh builds it from,
# aps/name-service/, the register in aps/deis/ and aps/provisionador/deis.py: runs with the same one hold up to the
# name service's TURNS at once, each claiming a name of its own, and a run with another waits until no turn is held.
# Turns go in the order they were asked for, so the wait can take hours (#435): a job of its own waits, in rounds that end
# before GitHub's limit cancels them, and takes a short turn that the job that uses it, the same holder, takes anew.
# Usage: queue.sh take <name> <minutes> | queue.sh give <name>
# The holder is <name>-<run id>-<run attempt>; CLOUDFLARE_API_TOKEN (from the environment) authenticates both.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
usage() { echo "usage: $0 <take|give> <name> [minutes]" >&2; exit 2; }
[ "$#" -ge 2 ] || usage
[ -n "${CLOUDFLARE_API_TOKEN:-}" ] \
  || { echo "::error::CLOUDFLARE_API_TOKEN is missing, so the CI queue was not reached."; exit 1; }
url=https://gestion-nombres-ci.apsconecta.workers.dev
holder="$2-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
answer="$(mktemp)"
trap 'rm -f "$answer"' EXIT
post() { # <path> <json>: the HTTP status; the answer's body waits in $answer
  printf 'Authorization: Bearer %s\n' "$CLOUDFLARE_API_TOKEN" \
    | curl -sS --max-time 30 --retry 3 -o "$answer" -w '%{http_code}' -H @- -H 'Content-Type: application/json' \
      -X POST "$url$1" --data "$2"
}
case "$1" in
  take)
    [ "$#" -eq 3 ] && [[ "$3" =~ ^[1-9][0-9]*$ ]] || usage
    service="$(git rev-parse HEAD:aps/name-service HEAD:aps/deis HEAD:aps/provisionador/deis.py | sha256sum | cut -d ' ' -f 1)"
    turn="\"holder\":\"$holder\",\"minutes\":$3"
    while :; do
      code="$(post /queue "{$turn,\"service\":\"$service\"}")" || code=000
      # a deployment from before the shared turns refuses the key: ask for its only turn, as then
      [ "$code" != 400 ] || code="$(post /queue "{$turn}")" || code=000
      case "$code" in
        200)
          echo "this run holds a CI queue turn, for the name service ${service:0:12}"
          exit 0 ;;
        404) # a deployment from before the queue, or without it: run without the turn, as then
          echo "::warning::the CI name service answers no queue; running without its turn"
          exit 0 ;;
        409)
          held="$(jq -r '.holder // "an unknown run"' "$answer" 2> /dev/null || echo 'an unknown run')"
          expires="$(jq -r '.until // 0' "$answer" 2> /dev/null || echo 0)"
          echo "this run waits for its CI queue turn behind $held (whose turn or place ends at $(date -u --date="@$((expires / 1000))" '+%H:%M' 2> /dev/null || echo '?') UTC)"
          ;;
        *)
          echo "::error::the CI name service answered $code: $(cat "$answer")"
          exit 1 ;;
      esac
      sleep 60
    done
    ;;
  give)
    [ "$#" -eq 2 ] || usage
    code="$(post /unqueue "{\"holder\":\"$holder\"}")" || code=000
    case "$code" in
      200 | 404) exit 0 ;; # 404: the turn is not ours — given back, or expired and taken
      *)
        echo "::error::the CI queue's turn was not given back: $(cat "$answer")"
        exit 1 ;;
    esac
    ;;
  *) usage ;;
esac
