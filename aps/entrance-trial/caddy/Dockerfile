# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
ARG BASE
FROM ${BASE}
USER root
COPY entrance.sed /tmp/
RUN set -eux; install -d -o 33 -g 33 /entrance; \
    for f in /Caddyfile /waiting.Caddyfile; do sed -i -f /tmp/entrance.sed "$f"; grep -c 'entrance/suite.sock' "$f"; done; \
    rm /tmp/entrance.sed; \
    sed 's/trusted_proxies placeholder/trusted_proxies static 172.18.0.0\/16/' /Caddyfile > /tmp/c; \
    NC_DOMAIN=suite.example APACHE_PORT=11000 caddy adapt --config /tmp/c --pretty; rm /tmp/c; \
    NC_DOMAIN=suite.example APACHE_PORT=11000 CERTIFICATE=/certificate caddy adapt --config /waiting.Caddyfile > /dev/null
USER www-data
