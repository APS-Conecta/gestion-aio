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
python3 -I aps/gates/conformance.py
python3 -I aps/gates/deis_codes.py
python3 -I aps/gates/manifest.py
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
python3 -I -B -m unittest discover -s aps/provisionador
python3 -I -B -m unittest discover -s aps/images/address
python3 -I -B -m unittest discover -s aps/acceptance
python3 -I -B -m unittest discover -s aps/command
python3 -I -B -m unittest discover -s aps/uninstall
node --test aps/name-service/names.test.mjs aps/images/caddy/maintenance.test.mjs
echo "gates: green"
