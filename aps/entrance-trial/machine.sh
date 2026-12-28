#!/bin/bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# What is done on the trial's virtual machine, as root. Never on a server.
set -euo pipefail
T=/srv/trial
[ -d "$T" ] || { mkdir -p "$T/www"; }
card() { ip -o -4 route show default | head -n 1 | sed 's/.* dev \([^ ]*\).*/\1/'; }
packages() { # <package>...
  if command -v apt-get > /dev/null; then
    export DEBIAN_FRONTEND=noninteractive
    apt-get -qq -o DPkg::Lock::Timeout=300 update && apt-get -qq -o DPkg::Lock::Timeout=300 install -y "$@"
  else dnf -q -y install "$@"; fi > /dev/null
}
certificates() {
  for name in suite other; do
    [ -f "$T/$name.crt" ] || openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 30 -subj "/CN=$name.test" \
      -addext "subjectAltName=DNS:$name.test" -keyout "$T/$name.key" -out "$T/$name.crt" 2> /dev/null
  done
  chmod 644 "$T"/*.key
  [ -f "$T/www/big" ] || truncate -s 1G "$T/www/big"
  [ -f "$T/www/slow" ] || head -c 60M /dev/urandom > "$T/www/slow"
}
site() { # [h3]: the other program's Nginx site
  cat << NGINX
server {
  listen 80 default_server; listen [::]:80 default_server;
  listen 443 ssl default_server; listen [::]:443 ssl default_server; listen 444 ssl default_server;
  ${1:+listen 443 quic reuseport default_server; listen [::]:443 quic reuseport default_server; http3 on;}
  ssl_certificate $T/other.crt; ssl_certificate_key $T/other.key;
  access_log $T/other.log;
  root $T/www;
  location = /slow { limit_rate 2m; }
  location = /big { }
  location / { default_type text/plain; ${1:+add_header Alt-Svc 'h3=":443"; ma=60';} return 200 "other \$remote_addr"; }
}
NGINX
}
case "$1" in
  docker) # <theirs | debian>: Docker as the installer adds it, or as the system ships it
    case "$2" in
      debian) packages docker.io ;;
      theirs)
        # shellcheck source=/dev/null
        . /etc/os-release
        if command -v apt-get > /dev/null; then
          packages curl ca-certificates
          install -m 0755 -d /etc/apt/keyrings
          curl -fsSL -o /etc/apt/keyrings/docker.asc "https://download.docker.com/linux/$ID/gpg"
          printf 'Types: deb\nURIs: https://download.docker.com/linux/%s\nSuites: %s\nComponents: stable\nSigned-By: /etc/apt/keyrings/docker.asc\n' \
            "$ID" "$VERSION_CODENAME" > /etc/apt/sources.list.d/docker.sources
        else
          curl -fsSL -o /etc/yum.repos.d/docker-ce.repo https://download.docker.com/linux/centos/docker-ce.repo
        fi
        packages docker-ce docker-ce-cli containerd.io ;;
    esac
    systemctl enable --now docker > /dev/null 2>&1
    echo "Docker $(docker version --format '{{.Server.Version}}')" ;;
  other-host) # an ordinary Nginx, the system's own
    certificates
    packages nginx
    rm -f /etc/nginx/sites-enabled/default
    if [ -f /etc/redhat-release ]; then
      chcon -R -t httpd_sys_rw_content_t "$T" # SELinux stays on: Nginx reads and logs in the trial's own folder
      sed -i '/^    server {/,/^    }/d' /etc/nginx/nginx.conf
    fi
    site > /etc/nginx/conf.d/other.conf
    [ ! -f /etc/redhat-release ] || sed -i 's/ listen 444 .*//' /etc/nginx/conf.d/other.conf # SELinux gives Nginx no 444
    touch "$T/other.log"; chmod 666 "$T/other.log"
    [ ! -f /etc/redhat-release ] || { chcon -t httpd_sys_rw_content_t "$T/other.log"; echo "SELinux: $(getenforce)"; }
    systemctl enable nginx > /dev/null 2>&1; systemctl restart nginx; nginx -v ;;
  other-h3-host) # nginx.org's Nginx, with HTTP/3
    certificates
    packages curl gnupg ca-certificates
    curl -fsSL https://nginx.org/keys/nginx_signing.key | gpg --dearmor > /usr/share/keyrings/nginx.gpg
    # shellcheck source=/dev/null
    . /etc/os-release
    echo "deb [signed-by=/usr/share/keyrings/nginx.gpg] https://nginx.org/packages/mainline/$ID $VERSION_CODENAME nginx" > /etc/apt/sources.list.d/nginx.list
    packages nginx
    rm -f /etc/nginx/conf.d/default.conf
    site h3 > /etc/nginx/conf.d/other.conf
    touch "$T/other.log"; chmod 666 "$T/other.log"
    systemctl enable nginx > /dev/null 2>&1; systemctl restart nginx; nginx -v ;;
  other-container) # Nginx published by Docker, with HTTP/3
    certificates
    systemctl disable --now nginx > /dev/null 2>&1 || true
    site h3 > "$T/container.conf"
    docker rm -f other > /dev/null 2>&1 || true
    docker run -d --name other --restart always -p 80:80 -p 443:443 -p 443:443/udp -v "$T:$T" \
      -v "$T/container.conf:/etc/nginx/conf.d/default.conf:ro" nginx:1.29-alpine > /dev/null ;;
  suite) # <image of Caddy>: the suite's stand-in, on the socket the Entrance knows
    certificates
    cat > "$T/Caddyfile" << 'CADDY'
{
  auto_https off
  admin off
  servers {
    protocols h1 h2
    listener_wrappers {
      proxy_protocol {
        timeout 5s
        fallback_policy skip
      }
      tls
    }
  }
}
https://suite.test:443 {
  bind 0.0.0.0 unix//entrance/suite.sock|0222
  tls /srv/trial/suite.crt /srv/trial/suite.key
  root * /srv/trial/www
  handle /big {
    file_server
  }
  handle {
    respond "suite {client_ip}"
  }
}
CADDY
    docker rm -f suite > /dev/null 2>&1 || true
    docker network inspect nextcloud-aio > /dev/null 2>&1 \
      || docker network create --opt com.docker.network.bridge.name=aps-suite nextcloud-aio > /dev/null
    docker run -d --name suite --restart always --network nextcloud-aio --network-alias suite.test -v entrance:/entrance -v "$T:$T:ro" --entrypoint caddy "$2" run --config "$T/Caddyfile" > /dev/null ;;
  entrance) # <image> <container's name> [<docker's flags>...]
    docker run -d --name "$3" --restart always --network host --cap-add NET_ADMIN --cap-add NET_RAW -e NC_DOMAIN=suite.test \
      -v entrance:/entrance "${@:4}" "$2" > /dev/null ;;
  left) # <the image of the Entrance, whose nft it uses>: what the Entrance left on the machine
    { docker run --rm --network host --cap-add NET_ADMIN --entrypoint nft "$2" list ruleset | grep -i -E 'aps_entrance|aps-entrance|2443[0-9]'
      docker run --rm --network host --cap-add NET_ADMIN --entrypoint sh "$2" -c 'tc qdisc show dev lo; tc filter show dev lo egress'; ip rule; ip -6 rule; ip route show table all; ip -6 route show table all
      ss -Hltn; iptables -S; ip6tables -S; } 2> /dev/null | grep -E 'aps.entrance|0x415|4150|2443[0-9]|clsact|mirred' || true ;;
  firewall) # <ufw | ufw-open | firewalld | nftables | off>: SSH allowed, and with everything else blocked but what the name says
    case "$2" in
      ufw | ufw-open)
        command -v ufw > /dev/null || packages ufw
        ufw --force reset > /dev/null; ufw allow 22/tcp > /dev/null
        [ "$2" = ufw ] || { ufw allow 80/tcp; ufw allow 443; } > /dev/null
        ufw --force enable > /dev/null; ufw status verbose | head -n 4 ;;
      firewalld)
        command -v firewall-cmd > /dev/null || packages firewalld
        systemctl enable --now firewalld > /dev/null 2>&1
        systemctl restart docker # Docker puts its networks in a zone of firewalld's own when it starts
        firewall-cmd -q --permanent --add-service=http --add-service=https; firewall-cmd -q --reload
        firewall-cmd --version; firewall-cmd --list-all | grep -E 'services|target' ;;
      nftables) # one table of the machine's own, as written by hand: what other programs use is allowed, by its number
        command -v nft > /dev/null || packages nftables
        nft -f - << 'NFT'
table inet machine {
  chain input {
    type filter hook input priority filter; policy drop;
    ct state established,related accept
    iif "lo" accept
    meta l4proto { icmp, ipv6-icmp } accept
    tcp dport { 22, 80, 443 } accept
    udp dport 443 accept
  }
}
NFT
        echo "nftables by hand: input drops all but 22, 80 and 443" ;;
      off)
        if command -v ufw > /dev/null; then ufw --force disable > /dev/null; fi
        nft delete table inet machine 2> /dev/null || true ;;
    esac ;;
  *) echo "unknown: $1" >&2; exit 2 ;;
esac
