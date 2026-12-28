# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# Upstream's /Caddyfile, its suite block given a socket for the Entrance beside 443, on which the suite's containers and
# suite-back.sh ask it. Caddy takes the visitor's address from the PROXY header on a Unix socket, and `skip` leaves 443
# without it.
/^https:\/\/{\$NC_DOMAIN}:443 {$/a\
    bind 0.0.0.0 unix//entrance/suite.sock|0222
s/^\( *\)# proxy-protocol-placeholder$/\1proxy_protocol {\n\1    timeout 5s\n\1    fallback_policy skip\n\1}/
s/# tls-placeholder/tls/
