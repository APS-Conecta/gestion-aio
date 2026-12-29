#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# The static gates, the wizard-API, acceptance-helper, repair-command and maintenance-page unit tests and the
# name-service API tests, exactly as CI runs them on every PR and nightly (aps-gates.yml), which defines the triggers.
# Run from anywhere inside the repo.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
python3 -I -B aps/gates/test_gates.py
python3 -I -B aps/gates/test_components.py
python3 -I -B aps/gates/test_failed_install.py
python3 -I -B aps/gates/test_entrance_trial.py
python3 -I aps/gates/conformance.py
python3 -I aps/gates/deis_codes.py
python3 -I aps/gates/app_pins.py
python3 -I aps/gates/brand.py
python3 -I aps/gates/novedades.py
python3 -I aps/gates/release.py
python3 -I aps/gates/ci-queue.py
python3 -I aps/gates/test-establishments.py
python3 -I aps/gates/tunnel-recipe.py
python3 -I aps/gates/maintenance_window.py
aps/release/retry-refused.sh python3 -I aps/gates/pins.py
aps/release/retry-refused.sh python3 -I aps/gates/store.py
aps/gates/style.sh
python3 -I aps/provisionador/deis.py slugs > /dev/null
# shellcheck disable=SC2016 # the inner shell's: the parts run side by side, and what each one says is shown whole
printf '%s\n' {aps/provisionador,aps/images/address,aps/images/entrance,aps/acceptance,aps/command,aps/uninstall}\ {0..3}\ 4 | xargs -L 1 -P "$(nproc)" \
  bash -c 'said="$(python3 -I -B aps/gates/part.py "$@" 2>&1)" || red=1; printf "%s\n" "$*" "$said"; exit "${red:-0}"' part
node --test aps/name-service/names.test.mjs aps/images/caddy/maintenance.test.mjs
echo "gates: green"
