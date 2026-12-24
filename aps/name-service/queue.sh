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
# What the one turn protected (#434): each job deploys its commit's service on the deployment (deploy.sh ci,
# bundling aps/name-service/ and the register aps/deis/), so two runs at once would test each other's service.
# A run whose commit differs from main in those files (or cannot be told) takes the only turn; the
# others, sent as `shared`, deploy what main has and hold the name service's TURNS at once, each claiming a name of its own.
# Usage: queue.sh take <name> <minutes> | queue.sh give <name>
# The holder is <name>-<run id>-<run attempt>; CLOUDFLARE_API_TOKEN (from the environment) authenticates both,
# and GH_TOKEN lists the files the run's commit changes against main.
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
    shared="$(gh api "repos/$GITHUB_REPOSITORY/compare/main...$GITHUB_SHA" --jq \
      '(.files | length) < 300 and all(.files[].filename; (startswith("aps/name-service/") or startswith("aps/deis/") or . == "aps/provisionador/deis.py") | not)' \
      2> /dev/null)" || shared=false
    [ "$shared" = true ] || shared=false
    # a turn without "shared" is the only one, which a deployment from before shared turns takes as it is
    extra=; [ "$shared" = false ] || extra=',"shared":true'
    while :; do
      code="$(post /queue "{\"holder\":\"$holder\",\"minutes\":$3$extra}")" || code=000
      case "$code" in
        200) exit 0 ;;
        404) # a deployment from before the queue, or without it: run without the turn, as then
          echo "::warning::the CI name service answers no queue; running without its turn"
          exit 0 ;;
        400) # a deployment from before shared turns refuses the key: ask for the only turn, as then
          [ -n "$extra" ] || { echo "::error::the CI name service answered 400: $(cat "$answer")"; exit 1; }
          extra=
          continue ;;
        409)
          held="$(jq -r '.holder // "an unknown run"' "$answer" 2> /dev/null || echo 'an unknown run')"
          expires="$(jq -r '.until // 0' "$answer" 2> /dev/null || echo 0)"
          echo "no CI queue turn is free for this run ($held's ends first); waiting (it expires at $(date -u --date="@$((expires / 1000))" '+%H:%M' 2> /dev/null || echo '?') UTC)"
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
