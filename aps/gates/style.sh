#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# The style gate (rule 13 of «Estándares de código»): our own files under aps/ in one code style per language, each
# language's standard tool used as shipped. It checks, and every tool reports before the gate fails; `style.sh fix`
# writes what the tools fix. ShellCheck fixes nothing: what it finds is changed by hand. Run from anywhere inside the repo.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)/aps"
# Ruff and ShellCheck run from their images, each pinned by version and sha256.
RUFF=ghcr.io/astral-sh/ruff:0.17.6@sha256:2671e9bf3e50c24a88e731f209f9bf01c0360da6857ae36bca680b222efc3528
SHELLCHECK=koalaman/shellcheck:v0.12.0@sha256:58f379f5dc85dd049c9795f66706745f7cf9c8638f5149f4a5b87c0d42de4149
in_image() { docker run --rm --user "$(id -u):$(id -g)" -v "$(git rev-parse --show-toplevel):/repo" -w /repo/aps "$@"; }

npm ci --no-audit --no-fund --loglevel=error
composer install --no-interaction --no-progress --quiet

status=0
if [ "${1:-}" = fix ]; then
  node_modules/.bin/eslint --fix . || status=1
  vendor/bin/php-cs-fixer fix || status=1
  in_image "$RUFF" check --fix || status=1
  in_image "$RUFF" format || status=1
  exit "$status"
fi
node_modules/.bin/eslint . || status=1
vendor/bin/php-cs-fixer check --diff || status=1
in_image "$RUFF" format --check --diff || status=1
in_image "$RUFF" check || status=1
mapfile -t scripts < <(git ls-files '*.sh')
in_image "$SHELLCHECK" "${scripts[@]}" || status=1
exit "$status"
