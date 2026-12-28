# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
FROM alpine:3.22
# nft of Alpine 3.20 (1.0.9): Debian 12's own nft (1.0.6) crashes on every use beside a set that 1.1.3 wrote
RUN apk add --no-cache haproxy iptables iproute2 python3 openssl \
    && apk add --no-cache --repository https://dl-cdn.alpinelinux.org/alpine/v3.20/main 'nftables<1.1' && install -d -o 33 -g 33 /entrance
COPY haproxy.cfg entrance.nft entrance.py /
CMD ["python3", "-u", "/entrance.py"]
