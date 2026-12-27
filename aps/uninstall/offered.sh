#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# offered.sh <tag>: whether the build of that tag offers the uninstall, in the one command's menu and as the word
# «desinstalar»: a test build alone, until APS-Conecta/gestion-aio#658 opens it in releases. This is the only place that
# says so: package.sh asks it for the one command it fills in, and «sudo aps-conecta» asks the copy in its own image.
set -euo pipefail
[[ "$1" == v0.0.0-ci.* ]]
