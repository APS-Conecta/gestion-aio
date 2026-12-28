#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# A fresh virtual machine with its own kernel on a network it shares with the runner, which has two visitors' addresses
# in IPv4 and in IPv6. Usage: vm.sh <debian-12 | debian-13 | ubuntu-24.04 | almalinux-9> <GiB of memory>
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" = true && -c /dev/kvm ]] || { echo "$0 runs on a disposable GitHub runner with KVM only" >&2; exit 2; }
work="$RUNNER_TEMP/acceptance"
mkdir -p "$work/evidence"
case "$1" in
  debian-12) url=https://cloud.debian.org/images/cloud/bookworm/latest file=debian-12-genericcloud-amd64.qcow2 sums=SHA512SUMS tool=sha512sum ;;
  debian-13) url=https://cloud.debian.org/images/cloud/trixie/latest file=debian-13-genericcloud-amd64.qcow2 sums=SHA512SUMS tool=sha512sum ;;
  ubuntu-24.04) url=https://cloud-images.ubuntu.com/noble/current file=noble-server-cloudimg-amd64.img sums=SHA256SUMS tool=sha256sum ;;
  almalinux-9) url=https://repo.almalinux.org/almalinux/9/cloud/x86_64/images file=AlmaLinux-9-GenericCloud-latest.x86_64.qcow2 sums=CHECKSUM tool=sha256sum ;;
  *) exit 2 ;;
esac
curl -fsSL --retry 5 --retry-all-errors -o "$work/$file" "$url/$file"
(cd "$work" && curl -fsSL --retry 5 --retry-all-errors "$url/$sums" | grep -E "[ *]$file\$" | "$tool" --check --quiet)
sudo ip tuntap add dev aps0 mode tap
sudo ip address add 192.168.77.1/24 dev aps0
sudo ip address add 192.168.77.2/24 dev aps0
for n in 1 2; do sudo ip -6 address add "fd77::$n/64" dev aps0 nodad; done
sudo ip link set aps0 up
sudo ip tuntap add dev aps1 mode tap # a second network, for a visitor who comes by another card
sudo ip address add 192.168.78.1/24 dev aps1
sudo ip link set aps1 up
sudo sysctl -qw net.ipv4.ip_forward=1
sudo iptables -t nat -A POSTROUTING -s 192.168.77.0/24 ! -o aps0 -j MASQUERADE
sudo iptables -I FORWARD -i aps0 -j ACCEPT
sudo iptables -I FORWARD -o aps0 -j ACCEPT
sudo dnsmasq --interface=aps0 --except-interface=lo --bind-interfaces --dhcp-range=192.168.77.10,192.168.77.10,12h \
  --address=/acme-v02.api.letsencrypt.org/
ssh-keygen -q -t ed25519 -N '' -C trial -f "$work/key"
cat > "$work/user-data" << DATA
#cloud-config
users:
  - name: trial
    sudo: ALL=(ALL) NOPASSWD:ALL
    shell: /bin/bash
    ssh_authorized_keys: ["$(cat "$work/key.pub")"]
DATA
printf 'instance-id: trial\nlocal-hostname: gestion\n' > "$work/meta-data"
cloud-localds "$work/seed.img" "$work/user-data" "$work/meta-data"
qemu-img create -q -f qcow2 -F qcow2 -b "$work/$file" "$work/disk.qcow2" 60G
truncate -s 80G "$work/data.img"
mkfs.ext4 -q -F -L datos -E lazy_itable_init=1,lazy_journal_init=1 "$work/data.img"
cat > "$work/ssh_config" << SSH
Host machine
  HostName 192.168.77.10
  User trial
  IdentityFile $work/key
  UserKnownHostsFile /dev/null
  StrictHostKeyChecking no
  BatchMode yes
  ConnectTimeout 10
  ServerAliveInterval 30
  LogLevel ERROR
SSH
printf '#!/bin/sh\nexec ssh -F "%s" machine "$@"\n' "$work/ssh_config" > "$work/machine"
chmod +x "$work/machine"
: > "$work/evidence/serial.log"
sudo qemu-system-x86_64 -accel kvm -cpu host -smp 4 -m "$2G" \
  -drive "file=$work/disk.qcow2,if=virtio,format=qcow2" -drive "file=$work/seed.img,if=virtio,format=raw" \
  -drive "file=$work/data.img,if=virtio,format=raw" \
  -netdev tap,id=lan,ifname=aps0,script=no,downscript=no -device virtio-net-pci,netdev=lan,mac=52:54:00:12:34:56 \
  -netdev tap,id=lan2,ifname=aps1,script=no,downscript=no -device virtio-net-pci,netdev=lan2,mac=52:54:00:12:34:57 \
  -qmp tcp:127.0.0.1:4444,server=on,wait=off -display none -serial "file:$work/evidence/serial.log" -daemonize
for _ in $(seq 60); do "$work/machine" true 2> /dev/null && break; sleep 5; done
"$work/machine" 'sudo cloud-init status --wait' > /dev/null || true
"$work/machine" 'card=$(ip -o -4 route show default | sed "s/.* dev \([^ ]*\).*/\1/"); echo "$card" > /tmp/card
  sudo ip -6 address add fd77::10/64 dev "$card" nodad; sudo ip address add 192.168.77.11/24 dev "$card"
  . /etc/os-release; echo "$PRETTY_NAME, kernel $(uname -r), $(nproc) cores"'
