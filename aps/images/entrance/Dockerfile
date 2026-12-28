# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# The Entrance (docs/adr/0010-*): HAProxy, and entrance.py, which writes the kernel's rules and holds 443 and 80 with them.
FROM alpine:3.22@sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f
# nft is Alpine 3.20's, 1.0.9: Debian 12's own nft crashes on every use beside a set that 1.1.3 or newer wrote.
# /entrance is Caddy's (33) to write its socket in, whichever of the two the volume is first mounted on.
RUN apk add --no-cache haproxy iptables iproute2 python3 \
    && apk add --no-cache --repository https://dl-cdn.alpinelinux.org/alpine/v3.20/main 'nftables<1.1' \
    && install -d -o 33 -g 33 /entrance
COPY entrance.py entrance.nft haproxy.cfg /opt/entrance/
# Unhealthy when its loop stands still; with it frozen, the mastercontainer starts it anew (entrance-watch.sh).
HEALTHCHECK --interval=10s --timeout=5s --start-period=20s --retries=3 \
    CMD [ "$(($(date +%s) - $(stat -c %Y /run/entrance.beat)))" -lt 15 ]
ENTRYPOINT ["python3", "-u", "/opt/entrance/entrance.py"]
