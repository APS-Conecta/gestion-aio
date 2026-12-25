#!/bin/bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# Upstream's /start.sh waits for Nextcloud before it runs Caddy. While it waits, the suite's address answers with the
# maintenance page, so a front that starts on a server whose Nextcloud does not still says what to do. It uses the
# suite's own certificate; a server without one yet is still being installed.
certificate="$(find /data/caddy/certificates -path "*/$NC_DOMAIN/$NC_DOMAIN.crt" -exec ls -t {} + 2> /dev/null | head -1)"
[ -n "$certificate" ] || exit 0
CERTIFICATE="${certificate%.crt}" caddy run --config /waiting.Caddyfile &
front="$!"
while ! nc -z nextcloud-aio-nextcloud 9001; do sleep 5; done
kill "$front" && wait "$front"
