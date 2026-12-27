# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
FROM alpine:3.22
RUN apk add --no-cache haproxy nftables iptables iproute2 python3 openssl && install -d -o 33 -g 33 /entrance
COPY haproxy.cfg entrance.nft entrance.py /
CMD ["python3", "-u", "/entrance.py"]
