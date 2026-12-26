#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# Succeeds while AIO's automatic updates are on. Nextcloud's start asks it before it updates the store's apps, so a
# restart while an administrator has the updates paused, or while AIO does not answer, keeps every app as it is. The
# token goes to curl on its input, not in its arguments, which every process of the container can read.
set -euo pipefail
curl --silent --fail --max-time 10 --header @- http://nextcloud-aio-mastercontainer:8081/api/aps/settings \
  <<< "X-APS-Token: $AIO_TOKEN" | grep '"automatic_updates":true' > /dev/null
