#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# The Entrance (docs/adr/0010-*) on a small machine of its own, for a disposable GitHub runner with KVM only: behind
# firewalls, beside a VPN and under load, which the suite's clean machine (aps/acceptance/run.sh) does not try. A fresh VM
# with its own kernel, on a network it shares with the runner, gets Docker, the system's own Nginx as the other program
# (neighbour.py), and a stand-in for the suite: our Caddy, on the socket that the Entrance knows. points.py then tries
# each point. It takes no name and no turn of the CI name service. aps/gates/passed.py says which builds run it.
# With `installer`, no stand-in: installer.py runs COMMAND, the one command, with whose trial of the Entrance the
# installer goes on or refuses the server.
# Usage: ENTRANCE=<image> CADDY=<image> run.sh <debian-12 | ubuntu-24.04> points
#        ENTRANCE=<image> COMMAND=<the one command> run.sh <debian-12 | ubuntu-24.04> installer
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" = true && -c /dev/kvm ]] || { echo "$0 runs on a disposable GitHub runner with KVM only" >&2; exit 2; }
cd "$(git rev-parse --show-toplevel)"
case "${1:-}" in
  debian-12) sums=sha512sum
    image=https://cloud.debian.org/images/cloud/bookworm/20261026-2643/debian-12-genericcloud-amd64-20261026-2643.qcow2
    sum=0464b5d4ae3aa4f658468d88da83af7857b71548b30d46dcb6282770955a747fb95a983476db90d25afd0653af607224c7ebd05122ab71faa106fd712aaad652 ;;
  ubuntu-24.04) sums=sha256sum
    image=https://cloud-images.ubuntu.com/releases/noble/release-20261213/ubuntu-24.04-server-cloudimg-amd64.img
    sum=ce8aacfc51dca2628edf87901336f21d0443bb9961d8523e727f33d76c2c77e2 ;;
  *) echo "usage: $0 <debian-12 | ubuntu-24.04> <points | installer>" >&2; exit 2 ;;
esac
work="$RUNNER_TEMP/entrance"
mkdir -p "$work"
export ENTRANCE CADDY ADDRESS=192.168.77.10 MACHINE="$work/machine"
export NGINX=nginx:1.29-alpine@sha256:5616878291a2eed594aee8db4dade5878cf7edcb475e59193904b198d9b830de

aps/release/ubuntu-mirrors.sh
sudo apt-get -qq update
sudo apt-get -qq install -y qemu-system-x86 qemu-utils cloud-image-utils dnsmasq-base wireguard-tools > /dev/null
curl -fsSL --retry 5 -o "$work/system.img" "$image"
echo "$sum  $work/system.img" | "$sums" --check --quiet

# The shared network, with two visitors' addresses, and the way to the internet
sudo ip tuntap add dev aps0 mode tap
for address in 192.168.77.1/24 192.168.77.2/24; do sudo ip address add "$address" dev aps0; done
sudo ip -6 address add fd77::1/64 dev aps0 nodad
sudo ip link set aps0 up
sudo sysctl -qw net.ipv4.ip_forward=1
sudo iptables -t nat -A POSTROUTING -s 192.168.77.0/24 ! -o aps0 -j MASQUERADE
sudo iptables -I FORWARD -i aps0 -j ACCEPT
sudo iptables -I FORWARD -o aps0 -j ACCEPT
sudo dnsmasq --interface=aps0 --except-interface=lo --bind-interfaces --dhcp-range="$ADDRESS,$ADDRESS,12h"

ssh-keygen -q -t ed25519 -N '' -C entrance -f "$work/key"
printf '#cloud-config\nssh_authorized_keys:\n  - %s\n' "$(cat "$work/key.pub")" > "$work/user-data"
printf 'instance-id: entrance\nlocal-hostname: gestion\n' > "$work/meta-data"
cloud-localds "$work/seed.img" "$work/user-data" "$work/meta-data"
qemu-img create -q -f qcow2 -F qcow2 -b "$work/system.img" "$work/disk.qcow2" 40G
cat > "$work/ssh_config" << SSH
Host machine
  HostName $ADDRESS
  User ${1%-*}
  IdentityFile $work/key
  UserKnownHostsFile $work/known_hosts
  StrictHostKeyChecking accept-new
  BatchMode yes
  ConnectTimeout 10
  ServerAliveInterval 30
  LogLevel ERROR
SSH
printf '#!/bin/sh\nexec ssh -F "%s" machine "$@"\n' "$work/ssh_config" > "$MACHINE"
chmod +x "$MACHINE"
: > "$work/serial.log"
sudo qemu-system-x86_64 -accel kvm -cpu host -smp 4 -m 8G \
  -drive "file=$work/disk.qcow2,if=virtio,format=qcow2" -drive "file=$work/seed.img,if=virtio,format=raw" \
  -netdev tap,id=lan,ifname=aps0,script=no,downscript=no -device virtio-net-pci,netdev=lan \
  -display none -serial "file:$work/serial.log" -daemonize
for _ in $(seq 60); do "$MACHINE" true 2> /dev/null && break; sleep 5; done
"$MACHINE" 'sudo cloud-init status --wait' > /dev/null || { tail -n 60 "$work/serial.log"; exit 1; }

"$MACHINE" 'sudo bash -s' << 'SETUP'
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
. /etc/os-release
echo "$PRETTY_NAME, kernel $(uname -r), $(nproc) processors"
ip -6 address add fd77::10/64 dev "$(ip -4 route show default | sed -n '1s/.* dev \([^ ]*\).*/\1/p')" nodad
install -m 0755 -d /etc/apt/keyrings
curl -fsSL --retry 5 -o /etc/apt/keyrings/docker.asc "https://download.docker.com/linux/$ID/gpg"
echo "deb [signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/$ID $VERSION_CODENAME stable" \
  > /etc/apt/sources.list.d/docker.list
apt-get -qq update
apt-get -qq install -y docker-ce nftables ufw wireguard-tools > /dev/null
docker --version
mkdir /srv/suite
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 30 -subj /CN=suite.test \
  -addext subjectAltName=DNS:suite.test -keyout /srv/suite/key -out /srv/suite/pem 2> /dev/null
chmod 644 /srv/suite/key
cat > /srv/suite/Caddyfile << 'CADDY'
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
  tls /srv/suite/pem /srv/suite/key
  respond "suite {client_ip}"
}
CADDY
SETUP
python3 -I aps/acceptance/neighbour.py install
# Room for points.py's 2000 open connections, however Nginx deals them among its processes
"$MACHINE" "sudo sed -i -e 's/worker_connections.*/worker_connections 8192;/' -e '1i worker_rlimit_nofile 16384;' /etc/nginx/nginx.conf \
  && sudo systemctl restart nginx"
if [ "${2:-}" = installer ]; then exec python3 -I -u aps/acceptance/entrance/installer.py; fi
for pinned in "$ENTRANCE" "$CADDY" "$NGINX"; do
  aps/release/retry-refused.sh "$MACHINE" "sudo docker pull --quiet $pinned"
done
"$MACHINE" "sudo docker network create --opt com.docker.network.bridge.name=aps-suite nextcloud-aio \
  && sudo docker run --detach --name suite --restart always --network nextcloud-aio --network-alias suite.test \
    --volume entrance:/entrance --volume /srv/suite:/srv/suite:ro --entrypoint caddy '$CADDY' run --config /srv/suite/Caddyfile" > /dev/null
python3 -I -u aps/acceptance/entrance/points.py
