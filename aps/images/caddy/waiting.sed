# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# From /Caddyfile, with its maintenance page, the site waiting.sh serves: with the certificate it names and no issuer,
# so it asks no service for one, and without the placeholder upstream's /start.sh fills in later. It answers with the
# page alone, never with the suite: /start.sh has not set the suite's address filter yet.
s|^    reverse_proxy .*|    error 502|
/trusted_proxies placeholder/d
/issuer acme {/,/}/d
s|^    tls {$|    tls {$CERTIFICATE}.crt {$CERTIFICATE}.key {|
