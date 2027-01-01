#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# A release's test on a real graphics card (#771), on GitHub's machine that has one: installs the published version
# straight on it with the one command, as a centre does, once the driver and toolkit it comes with are out for the
# wizard to install (take_out.py), then asks «IA» about a document with the whole card and with 8 GB of it (asks.py).
# What it finds is in $RUNNER_TEMP/graphics-card.txt too, for say.py.
# A release's own name service asks for APS's token, which this machine never gets: once installed, the server takes a
# test build's, which claims a centre's name with none, and Let's Encrypt's staging service, as run.sh's own_services
# does. The name is released at the end with the server's own credential.
# It installs programs and changes the system: a disposable machine of GitHub Actions alone.
# Usage: run.sh <version>
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../../.."

[[ $# -eq 1 && "$1" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "usage: $0 vX.Y.Z" >&2; exit 2; }
[ "${GITHUB_ACTIONS:-}" = true ] || { echo "it runs on a disposable machine of GitHub Actions alone" >&2; exit 2; }

ROOM=48 # GB: the suite's 30, the engine, the Models and their images
INSTALLED=/opt/aps-conecta/gestion
said="$RUNNER_TEMP/graphics-card.txt" work="$RUNNER_TEMP/suite"
mkdir -p "$work/evidence"
say() { printf '%s\n' "$*" | tee -a "$said"; }

stage="start"
ended() {
  local rc=$?
  [ "$rc" -eq 0 ] || {
    say "failed: $stage"
    sudo docker ps --all --format '{{.Names}} {{.Status}}' || true
    sudo docker logs --tail 80 nextcloud-aio-ollama 2>&1 || true
    sudo journalctl --unit aps-provisionador --no-pager --lines 40 || true
  }
  if sudo test -f /var/lib/aps-conecta/name-service.json; then
    sudo env PYTHONPATH="$INSTALLED/provisionador" python3 -c \
      "import suite; print('released', suite.Suite('$INSTALLED/services.json').free())" || true
  fi
  exit "$rc"
}
trap ended EXIT

stage="the disk of the machine"
df -h
root="$(sudo docker info --format '{{.DockerRootDir}}' 2> /dev/null || echo /var/lib)"
free="$(df --output=avail --block-size=GB "$root" | tail -n 1 | tr -dc 0-9)"
say "$free GB free in $root"
[ "$free" -ge "$ROOM" ] || { say "the suite and its Models need $ROOM GB"; exit 1; }

stage="the graphics card of the machine"
say "$(nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader)"
sudo docker info --format '{{.ServerVersion}} {{range $name, $_ := .Runtimes}}{{$name}} {{end}}' | tee "$work/docker"
grep -qw nvidia "$work/docker" || { say "Docker has no nvidia runtime"; exit 1; }

stage="the tools of the test"
git rev-parse HEAD
sudo apt-get -qq -o DPkg::Lock::Timeout=300 update
sudo apt-get -qq -o DPkg::Lock::Timeout=300 install -y python3-venv bind9-dnsutils libnss3-tools jq > /dev/null
python3 -m venv "$RUNNER_TEMP/browser"
"$RUNNER_TEMP/browser/bin/pip" install --quiet playwright==1.64.1
"$RUNNER_TEMP/browser/bin/playwright" install --with-deps chromium > /dev/null
export PATH="$RUNNER_TEMP/browser/bin:$PATH"

stage="taking out the card's driver and toolkit"
sudo env RUNNER_TEMP="$RUNNER_TEMP" python3 -B aps/acceptance/graphics-card/take_out.py "$work/taken"
TAKEN="$(sudo cat "$work/taken")"
export TAKEN

# What the acceptance run's checks take from their run (aps/acceptance/run.sh), with this machine as the server.
# The operator is root here: under this machine's umask only root reads what the one command installs.
cat > "$work/machine" << 'MACHINE'
#!/usr/bin/env bash
exec sudo bash -c "$1"
MACHINE
chmod +x "$work/machine"
TEST_PASSWORD="$(openssl rand -hex 16)"
echo "::add-mask::$TEST_PASSWORD"
ADDRESS="$(ip -4 -json route get 192.0.2.1 | jq -r '.[0].prefsrc')"
export TEST_PASSWORD ADDRESS MACHINE="$work/machine" CONSOLE="$work/console" EVIDENCE="$work/evidence" JOB=acceptance
export TAG=v0.0.0-ci.0 # whose name service and certificates the server takes below
export BACKUP_SSH_HOST='' BACKUP_SSH_USER='' BACKUP_SSH_FOLDER='' # no backup on another computer here
export COMMAND="curl -fsSL https://github.com/APS-Conecta/gestion-aio/releases/download/$1/install.sh | sudo bash"

stage="the one command"
aps/acceptance/one-command.sh "$CONSOLE"
say "$(sudo cat "$INSTALLED/VERSION") is installed"

stage="the test build's name service"
image="example.org/none@sha256:$(printf '0%.0s' {1..64})" # nothing of the bundle but its services is used
aps/release/package.sh "$TAG" "$image" "$image" "$image" "$image" "$image" "$image" "$image" "$image" "$image" "$work/bundle"
sudo tar -xzf "$work/bundle/gestion-aio-$TAG.tar.gz" -C "$INSTALLED" services.json trusted-cacerts
sudo bash "$INSTALLED/bootstrap/mastercontainer.sh" keep
sudo systemctl restart aps-provisionador
aps/acceptance/one-command.sh "$CONSOLE" "sudo python3 $INSTALLED/provisionador/provisionador.py link"

stage="«Dirección»"
python3 aps/acceptance/checks/15-wizard.py

stage="the questions to «IA»"
python3 aps/acceptance/graphics-card/asks.py
