#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# The clean-machine acceptance run (Seam 1), for a disposable GitHub runner with KVM only: boot a fresh
# Debian 12 VM, or for one uninstall and `strict-server` an Ubuntu 26.04 one, on a network it shares with the runner, as a
# laptop shares the clinic's; run the one command in it as an operator would; then run every check in aps/acceptance/checks/ in name order, but the two 18-*.
# After them, the server goes back from a release that fails (#422): seed.py leaves the data that must come back; the
# mastercontainer starts again under the run-only channel UPGRADE_CHANNEL, which first names the candidate's own digest;
# the channel moves to a release made here from the candidate, whose Nextcloud never starts and whose Entrance is another
# version, and night.sh installs it, which cuts no visitor of the web server's (neighbour.py, during);
# 18-go-back has the repair command go back from it to the candidate, with its power cut on the way, and after one more
# night 18-upgrade finds that release left out and the administrator without a notification of a healthy night (#334).
# That night brings nothing new, and the Entrance goes on in the same container.
# With SHARE, the machine runs one share of the checks, and a test build has a machine for each share at once (#591, #698),
# as aps-release.yml's matrix names them: `way-back`, the way back above; `nights` and `disks`, the long checks that stop
# the suite, change its disks or reboot it (SHARES below); `acceptance`, every other check, a new one too. A check that
# reads what another left is on that one's machine. Each of them, and a release's one machine, has a web server on 443 and
# 80 from before the one command (neighbour.py), asked without pause until the last check. `empty-server` starts with
# nothing on them, runs every check of a release's one machine, and gets its web server in the last (97-entrance).
# `strict-server` (#695) is the hard one, on Ubuntu: `ufw` lets only SSH in, and a container has 443 and 80 before the one
# command. It goes to «Listo» (uninstall/install.py), restarts and is asked 97-entrance's questions, and nothing more.
# aps/gates/passed.py says which builds have it; a release has one too, with a cut establishment of its own.
# A new share of the checks takes a line in SHARES, its name in the matrix, a centre
# (centre.py's JOBS), its job's name in queue.sh and a turn (names.mjs's TURNS): the static gates fail without any of them.
# `strict-server` has a case in share_of and a job of its own in aps-release.yml instead of the first two.
#
# With a <previous-release> argument, the run is the upgrade through AIO's own night (#321): the previous release
# is installed first, driven by its own wizard-driving checks (15-wizard and 17-install) from a worktree at
# its tag — they were green when it shipped, and what this tree's copy of them expects belongs to the release
# under test —; seed.py leaves the data the night must keep; the previous release's mastercontainer is recreated, by
# this tree's mastercontainer.sh, under the run-only channel UPGRADE_CHANNEL, which first names the previous release's own
# master digest in the registry; the channel moves to the candidate's master digest; night.sh runs AIO's nightly job,
# twice with a backup destination that cannot be written, after which check 18-upgrade finds the images unchanged and,
# with updates on, the notice that the update was held back; the destination repaired, a night with the candidate marked
# as failed on the server makes its backup and updates nothing (#421); the channel moves, the candidate's one
# command begins the job at once and check 18-upgrade finds the server on the candidate's images with its data, and the previous release remembered with
# its images (#420); 21-store-apps, 93-server-setting and 94-nextcloud then run on it, and after one more night
# 18-upgrade finds the candidate remembered, the previous release's images gone and no notification of the night (#334).
# Those are that run's last checks. While no release has the Entrance, a release's run starts from a test build
# (aps/gates/earlier.py), whose server becomes one that a release before it installed: as_a_release says how.
# Either way the machine starts clean.
#
# With `restore` instead, the run is a restore from a backup onto a new server (#246), a test build's alone: a
# release's would take another production certificate. The first server is installed to «Listo» on a test centre with
# the staff's files on the second disk and the backup on the runner (15-wizard, then restore/back-up.py, which stores a
# staff member's file and has AIO back up). A fresh VM then takes its place, the one command runs, and over-ssh.py restores
# the copy in the wizard from the runner over SSH, as far as «Dirección». Another fresh VM takes its place, the one command
# runs, and only the restore's other checks run, from aps/acceptance/restore/ too: open-copies.py opens the first server's
# copies from a disk in the wizard and leaves the server as it was; restore-copy.py restores the copy in the wizard onto
# the second disk, once cut and repeated, and «Dirección» takes the first server's name back; restored.py walks the wizard
# to «Listo», whose «Instalar» starts the restored suite, finds the file back and backs up to the same copies. The VMs have
# one MAC address, and the DHCP server ignores the client identifier each VM's new machine-id makes, so each takes the
# first's lease.
#
# `restore <older-release>` restores a copy that release made (#430), or an earlier test build while no release has the
# Entrance. The first server is that release's: its one
# command, then this build's test services in place of the production ones it ships, for a test build takes no
# production name or certificate, then its own 15-wizard and restore/back-up.py from a worktree at its tag.
# restore/older.py adds a staff member's data in the apps and has that release's AIO back up again. No server restores
# over SSH, which the restore of this build's copy proves. Once the copy is restored, the server's mastercontainer is
# recreated under the run-only channel UPGRADE_CHANNEL, which names this build's, and night.sh runs AIO's nightly job:
# restore/next-night.py finds its backup, every app at this build's version and the older server's data, and
# 94-nextcloud this build's Nextcloud.
#
# With `uninstall <debian | ubuntu>` instead, the run removes the suite from a machine of that system. On Debian
# the server has another program (#645): another-program.py, from aps/acceptance/uninstall/, puts Docker and another
# program's container, volume, network and image on it. A web server has 443 and 80 (neighbour.py), asked without pause
# until the end, and a visitor's long download is open when the Entrance leaves (#696). On Ubuntu the machine has nothing, and the one command brings Docker (#650). server.py notes all that is on the machine; on
# Ubuntu failed-install.py then has the one command fail, which leaves the machine as it was (#690); after the
# one command, install.py walks the wizard to «Listo», the staff's files on the second disk and the backup on the
# system's, saves a staff member's file and has AIO back up; cancel.py cancels an uninstall whose last backup cannot be
# written (#647); remove.py removes the suite on the uninstall's page, compares the machine with the notes and opens
# what was kept: on Ubuntu Docker goes too, with the packages that came with it (#651);
# again.py runs the one command once more, the wizard starts from nothing, and the centre's name, which
# the uninstall released, is claimed again, or found free for a release (centre.py). On Ubuntu 15-wizard and install.py then take that second installation to
# «Listo» too, under another centre's name, for a test build's again.py has the first one again: the workflow releases each name still held.
# closed.py runs remove.py and reads meanwhile what the suite's address says to the staff (#655).
# `uninstall restore` is the Debian one, but for its end: restore_kept.py, in again.py's place, restores what was kept (#657),
# with the staff member's first password in RESTORE_PASSWORD and the certificate that certificate.py kept.
# earlier-disk.py leaves old copies on a disk before Debian's uninstall, not the restore's, and Ubuntu's second one;
# kept-after-reboot.py finds what Debian's kept after a reboot, and delete-all.py deletes all on Ubuntu, the copies on the
# runner too (#648), with a power cut half way (#653). broken-database.py removes the suite that restore_kept.py
# restored, once its database does not start (#653).
# That other program has the usual ports of the suite's pages and calls: on Debian, 70-talk makes a call
# and taken-ports.py finds each on a port of its own, which a night and a reboot keep; 70-talk then calls again (#685).
#
# A check is an executable file aps/acceptance/checks/<NN>-<name>.<sh|py>; NN orders it. It runs on the
# runner, from the repo root, with:
#   TAG       the pre-release under test: a test build (v0.0.0-ci.*) or a release's candidate
#   COMMAND   the one command, as the manual prints it
#   CONSOLE   a file holding what the first run of COMMAND printed, one-time link included; it stays out of
#             the evidence, and one-command.sh runs COMMAND again with the link's secret masked
#   MACHINE   runs one shell command line on the VM as the operator, whose sudo needs no password; like
#             ssh, it passes stdin through: "$MACHINE" "sudo docker ps"
#   ADDRESS   the VM's address on the shared network, where the runner's browser reaches it
#   EVIDENCE  an empty directory for the check's own files, such as screenshots
#   TEST_PASSWORD  the password of each staff account a check makes for itself, masked in the log already
#   DATA_LABEL     the label of the VM's second disk: ext4, not mounted, with more free space than the system disk
#   BACKUP_SSH_HOST, BACKUP_SSH_USER, BACKUP_SSH_FOLDER
#                  another computer for the backup: the runner, at the shared network's address, with Borg and that user,
#                  whose folder does not exist yet; the check that chooses it adds AIO's key to its authorized_keys
#   QMP            the VM's QEMU control socket, host:port on the runner, through which 94-disk connects more disks
#   KEPT           on the upgrade path only, a JSON file of where the previous release keeps the suite's data
#                  (browser.py's layout), as it stood before the upgrade: 18-upgrade finds it unchanged after the night
#   JOB       the workflow's job (a share, restore, restore-older, uninstall, uninstall-ubuntu,
#             uninstall-restore), which names its centre (centre.py); uninstall-again for the second
#             installation on Ubuntu
#   RESTORE_ENCRYPTION, RESTORE_PASSWORD, RESTORE_STAFF, RESTORE_STAFF_PASSWORD
#                  on the restore path only, for the later servers' checks: the first server's backup encryption
#                  password, the first password of the person whose file comes back, who is the centre's first
#                  administrator, and a staff member who administers nothing, with theirs; held in run.sh alone
#   MACHINE_BEFORE on the uninstall path only: server.py's JSON of what was on the machine before the suite
#   UPGRADE_CHANNEL, SEEDED, IMAGES_BEFORE
#                  for the two 18-* only: the run-only channel (the workflow names it, and deletes it at the end),
#                  seed.py's JSON of what must be there afterwards, and the image each container ran before AIO's nights
#                  or, for 18-go-back, before the night of the release that fails
#   APPS_BEFORE    for 18-go-back only: the suite's apps and their versions before that night
#   CANDIDATE_LOCK, PREVIOUS
#                  on the upgrade path only: the candidate's images.lock and the previous release; for the last night of a
#                  clean machine, PREVIOUS is the candidate, which the server went back to
#   NIGHT_AFTER    set on the upgrade path's last check, after the good night that follows the upgrade
#   FAILED_MARK    set after the nights with the channel's release marked as failed, and for 18-go-back, which finds it
#                  marked: that release's digest
#   HELD_IMAGES, UPDATES_PAUSED
#                  for 18-upgrade after the nights that update nothing only: IMAGES_BEFORE, and, on those without a backup,
#                  line 2 of AIO's backup time file, empty while updates are on
# A check never prints a secret, not even to mask it: run.sh masks the ones it knows before the checks run.
# python3 has Playwright with Chromium (aps-acceptance.yml installs it); browser.py is the one way to open it.
# Exit 0 passes. A failing check is named in the log, its EVIDENCE gets every container's log and the
# Provisionador's journal (the name's credential, AIO's passphrase, its secrets and the first passwords blanked out) and
# the disk usage, and the workflow attaches it to the run. In a test build, the check that has the wizard claim a CI
# name writes its DEIS code as code= to $GITHUB_OUTPUT first, takes it back when the claim is refused, and the workflow
# releases what is left; a release's workflow claims
# a cut establishment's production name before run.sh, the wizard takes that claim, and the workflow releases it, unless
# the uninstall did. CLOUDFLARE_API_TOKEN, APS's, is there for a release's uninstall alone (centre.py).
# A test build gets a staging certificate and the checks trust the staging roots alone (browser.py); a release's
# candidate gets a real one, which the system's real roots alone verify.
# The VM has the Model's minimum server (#162's limits table: 12 GiB of memory on x86_64 with AVX2), the most any
# part of the suite asks of a server and above the bootstrap's own floor (aps/bootstrap/install.sh,
# MIN_MEMORY_GIB), for its checks need «IA» on (17-install ticks it): a green run proves the one command
# installs a server that runs every part of the suite, and the wizard's step refuses «IA» below it.
# hardware.sh samples its hardware use from the one
# command to the last check; the workflow attaches the peaks, whatever the outcome.
# Usage: run.sh <tag> [<previous-release> | restore [<older-release>] | uninstall <debian | ubuntu | restore>]
set -euo pipefail
usage="usage: $0 <tag> [<previous-release> | restore [<older-release>] | uninstall <debian | ubuntu | restore>]"
previous="${2:-}" restore="" older="" uninstall=""
if [ "$previous" = restore ]; then previous="" restore=yes older="${3:-}"; fi
if [ "$previous" = uninstall ]; then previous="" uninstall="${3:-none}"; fi
[[ -n "${1:-}" && "$uninstall" =~ ^(|debian|ubuntu|restore)$ ]] || { echo "$usage" >&2; exit 2; }
for release in "$1" "$previous" "$older"; do
  [[ -z "$release" || "$release" =~ ^v[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.]+)?$ ]] || { echo "$usage" >&2; exit 2; }
done
[[ -z "$restore" || "$1" == v0.0.0-ci.* ]] \
  || { echo "the restore run is a test build's alone: a release's would take another production certificate" >&2; exit 2; }
[[ "${GITHUB_ACTIONS:-}" = true && -c /dev/kvm ]] || { echo "$0 runs on a disposable GitHub runner with KVM only" >&2; exit 2; }
cd "$(git rev-parse --show-toplevel)"
work="$RUNNER_TEMP/acceptance"
mkdir -p "$work/evidence" "$work/hardware"
export TAG="$1" ADDRESS=192.168.77.10 MACHINE="$work/machine" CONSOLE="$work/console.txt" DATA_LABEL=datos \
  QMP=127.0.0.1:4444
export COMMAND="curl -fsSL https://github.com/$GITHUB_REPOSITORY/releases/download/$TAG/install.sh | sudo bash"
declare -A SHARES=( # the checks of each machine but `acceptance`, whose own are the rest
  [nights]='92-maintenance|93-command'
  [disks]='92-components|93-open-page|93-uninstall|94-disk|94-place-backups|95-reboot|96-lost-card'
  [way-back]='18-go-back|18-upgrade'
)
share_of() { # <share | "">: that share's checks, after the install's own, or all; the 18-* need a night that updates
  local others
  others="$(IFS='|'; echo "${SHARES[*]}")"
  printf '%s\n' aps/acceptance/checks/* | grep -v /18- | case "$1" in
    '') cat ;;
    empty-server) cat ;;
    strict-server) grep -E '/(10|15|97)-' | sed '/\/15-/a aps/acceptance/uninstall/install.py' ;;
    acceptance) grep -vE "/($others)\." ;;
    *) grep -E "/1[057]-|/(${SHARES[$1]:?no machine has the share $1})\." ;;
  esac
}
asker=""
beside_another_program() { # the web server that has 443 and 80 before the suite comes, and who asks for it all along
  local comes=install
  export BESIDE=Nginx # for the checks of what the installer and the wizard say
  [ "${SHARE:-}" != strict-server ] || BESIDE=otro comes=publish
  stage="put a web server on the machine"
  python3 -I aps/acceptance/neighbour.py "$comes"
  python3 -I aps/acceptance/neighbour.py ask "$work/evidence/web-server.json" &
  asker=$!
}
other_program_answered() { # fails when the web server missed an answer
  [ -n "$asker" ] || return 0
  stage="the machine's web server answered as if the suite were not there"
  kill "$asker"
  wait "$asker"
}
wizard_over_ssh() { # the firewall keeps the wizard's page from the network, so the runner's browser goes through SSH to it, at
  # the address of its link
  local page
  stage="reach the wizard's page behind the machine's firewall"
  page="$("$MACHINE" "sudo sed -n 's/^page=//p' /var/lib/aps-conecta/ports")"
  if timeout 5 bash -c ": < /dev/tcp/$ADDRESS/$page" 2> /dev/null; then
    echo "the machine's firewall lets the network reach the port $page" >&2
    return 1
  fi
  ssh -F "$work/ssh_config" -fN -o ExitOnForwardFailure=yes -L "$page:$ADDRESS:$page" machine > /dev/null 2>&1
  sudo iptables -t nat -A OUTPUT -d "$ADDRESS" -p tcp --dport "$page" -j REDIRECT
}
the_command() { echo "curl -fsSL https://github.com/$GITHUB_REPOSITORY/releases/download/$1/install.sh | sudo bash"; }
one_command() { # <tag>: the one command of that release, as the manual prints it
  COMMAND="$(the_command "$1")"
  export COMMAND
  echo "$COMMAND"
  aps/acceptance/one-command.sh "$CONSOLE"
}
[ -n "$restore$uninstall" ] || export UPGRADE_CHANNEL="${UPGRADE_CHANNEL:?the workflow names the run-only channel}" \
  SEEDED="$work/seeded.json" IMAGES_BEFORE="$work/images-before.json"
release_tree() { # <release>: its tree in a worktree at $work/previous, whose checks test what that release shipped
  git fetch --quiet --depth 1 origin "refs/tags/$1:refs/tags/$1"
  git worktree add --quiet --detach "$work/previous" "$1"
}
bundle() { # the bundle of the pre-release under test
  curl -fsSL --retry 5 "https://github.com/$GITHUB_REPOSITORY/releases/download/$TAG/gestion-aio-$TAG.tar.gz"
}
master=ghcr.io/aps-conecta/gestion-mastercontainer
installed_master() { "$MACHINE" "grep -m 1 '^$master@sha256:' /opt/aps-conecta/gestion/images.lock"; } # the bundle's
channel_names() { # <master@digest>: the run-only channel names that image under a manifest of its own, so deleting the
  # channel deletes no release's image
  docker buildx imagetools create --annotation "index:org.opencontainers.image.description=run-only channel $UPGRADE_CHANNEL" \
    --tag "$master:$UPGRADE_CHANNEL" "$1"
}
set_updates() { # <"" | automaticUpdatesAreNotEnabled>: line 2 of AIO's backup time file, on or paused
  "$MACHINE" "sudo docker exec nextcloud-aio-mastercontainer sh -c 'f=/mnt/docker-aio-config/data/daily_backup_time \
    && sed \"2s/.*/$1/\" \$f > /tmp/time && cat /tmp/time > \$f'"
}
TEST_PASSWORD="$(head -c 18 /dev/urandom | base64 | tr '+/' '-_')"
printf '::add-mask::%s\n' "$TEST_PASSWORD"
export TEST_PASSWORD

own_services() { # an earlier build's server takes the name service and the certificate authority of the release under test
  local files=(services.json)
  [[ "$TAG" != v0.0.0-ci.* ]] || files+=(trusted-cacerts)
  "$MACHINE" 'sudo rm -rf /opt/aps-conecta/gestion/trusted-cacerts'
  bundle | "$MACHINE" "sudo tar -xzC /opt/aps-conecta/gestion ${files[*]} \
    && sudo bash /opt/aps-conecta/gestion/bootstrap/mastercontainer.sh keep && sudo systemctl restart aps-provisionador"
  aps/acceptance/one-command.sh "$CONSOLE" 'sudo python3 /opt/aps-conecta/gestion/provisionador/provisionador.py link'
}
pushed() { # pushes the run-only channel's image, built here, and prints its digest
  docker push "$master:$UPGRADE_CHANNEL" | grep -oE 'sha256:[0-9a-f]{64}' | tail -n 1
}
as_a_release() { # <version>: the test build's server runs its own images as the release of that version, older than any,
  # for the one command takes no server from a test build to a release
  local built digest
  built="$(installed_master)"
  docker build --quiet --provenance=false --tag "$master:$UPGRADE_CHANNEL" - << DOCKERFILE
FROM $built
LABEL org.opencontainers.image.version=$1
DOCKERFILE
  digest="$(pushed)"
  "$MACHINE" "cd /opt/aps-conecta/gestion && echo $1 | sudo tee VERSION > /dev/null \
    && sudo sed -i 's|^$master@sha256:.*|$master@${digest:?the image was not pushed}|' images.lock"
  own_services
  "$MACHINE" "sudo docker image rm --force \$(sudo docker image inspect -f '{{.Id}}' $built)" # as if never installed
}

password="" passphrase="" masked=() sampling="" within=25 RESTORE_ENCRYPTION="" RESTORE_PASSWORD=""
RESTORE_STAFF=pedro.munoz RESTORE_STAFF_PASSWORD="" # among the PEOPLE of browser.py
aio_config='sudo docker exec nextcloud-aio-mastercontainer cat /mnt/docker-aio-config/data/configuration.json'
secret() { # <variable> <command> [<jq filter>]: the secret the filter (.password by default) finds in the JSON the
  # command prints on the machine, masked in the log once found
  [ -z "${!1}" ] || return 0
  printf -v "$1" '%s' "$("$MACHINE" "$2" 2> /dev/null | jq -r "${3:-.password} // empty" 2> /dev/null || true)"
  [ -z "${!1}" ] || printf '\n::add-mask::%s\n' "${!1}"
}
each() { # <command> <jq filter>: each value the filter finds in the JSON the command prints on the machine, masked in
  # the log once found
  local found
  while IFS= read -r found; do
    [[ -z "$found" || " ${masked[*]} " == *" $found "* ]] && continue
    masked+=("$found")
    printf '\n::add-mask::%s\n' "$found"
  done < <("$MACHINE" "$1" 2> /dev/null | jq -r "$2" 2> /dev/null || true)
}
mask_secrets() { # once «Dirección» claimed the name: its credential, AIO's passphrase and, once AIO made them, its
  # passwords and secrets (the administrator's first password among them), each on a line of its own; then each first
  # password the install recorded so far
  secret password 'sudo cat /var/lib/aps-conecta/name-service.json'
  secret passphrase "$aio_config"
  each "$aio_config" '.secrets // {} | to_entries[] | select(.key | test("PASSWORD|SECRET")) | .value | strings'
  each 'sudo cat /var/lib/aps-conecta/provisionador/first-passwords.json' '.[].password // empty'
}
collect() { # <dir>: every container's log and the Provisionador's journal, without the secrets mask_secrets finds,
  # and the disk usage
  local name
  mkdir -p "$1"
  df -h > "$1/runner-disk.txt"
  "$MACHINE" 'df -h; sudo docker system df; sudo docker ps --all' > "$1/machine.txt" 2>&1 || true
  mask_secrets
  for name in $("$MACHINE" "sudo docker ps --all --format '{{.Names}}'" 2> /dev/null || true); do
    blanked "sudo docker logs --timestamps $name" > "$1/$name.log"
  done
  blanked 'sudo journalctl --unit aps-provisionador --no-pager' > "$1/aps-provisionador.log"
  blanked 'sudo journalctl --unit aps-model --no-pager' > "$1/aps-model.log"
  blanked 'sudo journalctl --unit aps-uninstall --no-pager' > "$1/aps-uninstall.log"
}
blanked() { # <command>: what it printed on the machine, without the secrets mask_secrets finds
  local log found
  log="$("$MACHINE" "$1" 2>&1 || true)"
  [ -z "$password" ] || log="${log//"$password"/[credential]}"
  [ -z "$passphrase" ] || log="${log//"$passphrase"/[passphrase]}"
  for found in "${masked[@]}"; do log="${log//"$found"/[secret]}"; done
  printf '%s\n' "$log"
}
check() { # <check file> [<tag>]: one check, named for its evidence, with the release it tests (a check of the
          # previous release runs under that release's tag); a failure is collected and remembered. A check stops
          # after $within minutes: 17-install and 18-upgrade wait up to 20 minutes for «Listo», on `acceptance` after a
          # first «Instalar» that fails within 35 (17-install's hindered), 92-maintenance runs two
          # nights whose suite does not come back at once, and each of the restore's checks may wait on an install, a
          # backup or two restores.
  local name rc=0
  name="$(basename "${1%.*}")"
  export EVIDENCE="$work/evidence/$name"
  [ ! -e "$EVIDENCE" ] || EVIDENCE+="-again" # a check that a run repeats
  echo "$(date +%s) $name" >> "$work/hardware/stages.txt"
  mkdir -p "$EVIDENCE"
  echo "::group::$name"
  TAG="${2:-$TAG}" timeout "${within}m" "$1" < /dev/null || rc=$?
  if [ "$rc" -eq 0 ]; then
    mask_secrets
    echo "::endgroup::"
    echo "passed: $name"
  else
    echo "::endgroup::"
    echo "::error title=Acceptance check failed::$name"
    collect "$EVIDENCE"
    failed+=("$name")
  fi
}
follow_channel() { # <the digest the server runs>: the run-only channel names it, and the server's mastercontainer starts
  # again under that channel, as a server installed from a release that follows `stable` does
  docker buildx imagetools create --tag "$master:$UPGRADE_CHANNEL" "$1"
  "$MACHINE" 'sudo tee /opt/aps-conecta/gestion/bootstrap/channel.sh > /dev/null' < aps/bootstrap/mastercontainer.sh
  "$MACHINE" "sudo bash /opt/aps-conecta/gestion/bootstrap/channel.sh keep $UPGRADE_CHANNEL \
    && sudo rm /opt/aps-conecta/gestion/bootstrap/channel.sh"
}
on_exit() { # a failure outside the checks names its stage and collects the same evidence
  local rc=$?
  [ -z "$sampling" ] || aps/acceptance/hardware.sh report "$work/hardware" \
    || echo "::warning title=No hardware peaks::hardware.sh report failed; samples.txt holds what was sampled"
  [ "$rc" -eq 0 ] || [ -z "$stage" ] || { echo "::error title=Acceptance run failed::$stage"; collect "$work/evidence/run"; }
}
# The machine's system: its cloud image, whose first user has the system's name, and the sum its publisher gives of it.
if [[ "$uninstall" = ubuntu || "${SHARE:-}" = strict-server ]]; then # the newest long-term release, which Docker has packages for (install.sh's docker_repo)
  system="Ubuntu 26.04" sums=sha256sum
  image=https://cloud-images.ubuntu.com/releases/resolute/release-20261212/ubuntu-26.04-server-cloudimg-amd64.img
  sum=3deac6366b7ab3a2f0c60e96292362ec707ea245c8a5d3cbdff02f5afaa6f1c0
else
  system="Debian 12" sums=sha512sum
  image=https://cloud.debian.org/images/cloud/bookworm/20261026-2643/debian-12-genericcloud-amd64-20261026-2643.qcow2
  sum=0464b5d4ae3aa4f658468d88da83af7857b71548b30d46dcb6282770955a747fb95a983476db90d25afd0653af607224c7ebd05122ab71faa106fd712aaad652
fi
os="${system,,}" # as /etc/os-release has its ID and VERSION_ID
stage="boot a fresh $system VM"
trap on_exit EXIT

curl -fsSL --retry 5 -o "$work/system.qcow2" "$image"
echo "$sum  $work/system.qcow2" | "$sums" --check --quiet

# The shared network: a tap device, DHCP and DNS from dnsmasq, NAT to the internet. For a test build its DNS has no
# answer for Let's Encrypt's production service: the suite gets its certificate from the staging one; a release's
# candidate gets a real one (checks/25-certificate.py).
blocked=()
[[ "$TAG" != v0.0.0-ci.* ]] || blocked=(--address=/acme-v02.api.letsencrypt.org/)
sudo ip tuntap add dev aps0 mode tap
sudo ip address add 192.168.77.1/24 dev aps0
sudo ip link set aps0 up
sudo sysctl -qw net.ipv4.ip_forward=1
sudo iptables -t nat -A POSTROUTING -s 192.168.77.0/24 ! -o aps0 -j MASQUERADE
sudo iptables -I FORWARD -i aps0 -j ACCEPT
sudo iptables -I FORWARD -o aps0 -j ACCEPT
sudo dnsmasq --interface=aps0 --except-interface=lo --bind-interfaces --dhcp-range="$ADDRESS,$ADDRESS,12h" \
  --dhcp-ignore-clid "${blocked[@]}"

# The backup's other computer, as an establishment's or a Borg hosting service's: SSH and Borg on the runner, a user
# with no password to log in with but a key, and a home where AIO's first backup makes the repository.
export BACKUP_SSH_HOST=192.168.77.1 BACKUP_SSH_USER=copias BACKUP_SSH_FOLDER=/home/copias/aps-conecta
sudo useradd --create-home --shell /bin/bash --password '*' "$BACKUP_SSH_USER"
sudo -u "$BACKUP_SSH_USER" install -d -m 700 "/home/$BACKUP_SSH_USER/.ssh"
sudo systemctl start ssh

ssh-keygen -q -t ed25519 -N '' -C acceptance -f "$work/key"
printf '#cloud-config\nssh_authorized_keys:\n  - %s\n' "$(cat "$work/key.pub")" > "$work/user-data"
printf 'instance-id: gestion-acceptance\nlocal-hostname: gestion\n' > "$work/meta-data"
cloud-localds "$work/seed.img" "$work/user-data" "$work/meta-data"
cat > "$work/ssh_config" << SSH
Host machine
  HostName $ADDRESS
  User ${os% *}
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

boot() { # <serial log>: a fresh VM at $ADDRESS, from a new system disk on the cloud image and a new second
  # disk, its serial console logged to that file of the evidence
  rm -f "$work/disk.qcow2" "$work/data.img" "$work/known_hosts"
  qemu-img create -q -f qcow2 -F qcow2 -b "$work/system.qcow2" "$work/disk.qcow2" 60G
  # A server's second disk, as many establishments have one: «Almacenamiento» offers it and puts the staff's files on it,
  # for it has the most free space. Sparse, and its inode tables and journal left for the guest to zero when it mounts it.
  truncate -s 80G "$work/data.img"
  mkfs.ext4 -q -F -L "$DATA_LABEL" -E lazy_itable_init=1,lazy_journal_init=1 "$work/data.img"
  : > "$work/evidence/$1" # the runner's own file, so the evidence upload can read it
  sudo qemu-system-x86_64 -accel kvm -cpu host -smp 4 -m 12G \
    -drive "file=$work/disk.qcow2,if=virtio,format=qcow2" -drive "file=$work/seed.img,if=virtio,format=raw" \
    -drive "file=$work/data.img,if=virtio,format=raw" \
    -netdev tap,id=lan,ifname=aps0,script=no,downscript=no -device virtio-net-pci,netdev=lan,mac=52:54:00:12:34:56 \
    -qmp "tcp:$QMP,server=on,wait=off" -display none -serial "file:$work/evidence/$1" -pidfile "$work/vm.pid" -daemonize
  for _ in $(seq 60); do "$MACHINE" true 2> /dev/null && break; sleep 5; done
  "$MACHINE" 'sudo cloud-init status --wait' > /dev/null
  # shellcheck disable=SC2016 # expands on the VM
  "$MACHINE" '. /etc/os-release; echo "$PRETTY_NAME, $(uname -m)"; [ "$ID $VERSION_ID" = "'"$os"'" ]'
}
new_secrets() { # another installation has secrets of its own; the old one's stay masked
  local found
  for found in "$password" "$passphrase"; do [ -z "$found" ] || masked+=("$found"); done
  password="" passphrase=""
}
replace() { # <serial log>: the VM stops and a fresh one takes its address
  local vm
  vm="$(sudo cat "$work/vm.pid")"
  sudo kill "$vm"
  while sudo kill -0 "$vm" 2> /dev/null; do sleep 1; done
  new_secrets
  boot "$1"
}
boot serial.log

if [ -n "$uninstall" ]; then
  within=60
  [ "$uninstall" != debian ] || beside_another_program
  if [ "$uninstall" != ubuntu ]; then
    stage="put another program on the machine"
    aps/acceptance/uninstall/another-program.py
  fi
  stage="note what is on the machine"
  export MACHINE_BEFORE="$work/machine-before.json"
  PYTHONPATH=aps/acceptance/uninstall python3 -c 'import json, server; print(json.dumps(server.look(), indent=1))' \
    | tee "$MACHINE_BEFORE"
  if [ "$uninstall" = ubuntu ]; then
    stage="an install that fails leaves the machine as it was"
    aps/acceptance/uninstall/failed-install.py "$(the_command "$TAG")"
  fi
  stage="the one command"
  one_command "$TAG"
  stage=""
  failed=()
  case "$uninstall" in
    debian) checks=(aps/acceptance/uninstall/install.py aps/acceptance/checks/70-talk.py aps/acceptance/uninstall/taken-ports.py
      aps/acceptance/checks/70-talk.py aps/acceptance/uninstall/{earlier-disk,cancel,closed,kept-after-reboot,again}.py) ;;
    ubuntu) checks=(aps/acceptance/uninstall/{install,cancel,closed,again}.py) ;;
    restore) checks=(aps/acceptance/uninstall/{install,cancel,closed,restore_kept,broken-database}.py) ;;
  esac
  for check in aps/acceptance/checks/15-wizard.py "${checks[@]}"; do
    case "$uninstall $check" in
      restore*/closed.py) # the file goes with the suite; the restore brings back the account of server.py's PERSON
        secret RESTORE_PASSWORD 'sudo cat /var/lib/aps-conecta/provisionador/first-passwords.json' '.["ana.rojas"].password'
        export RESTORE_PASSWORD
        stage="keep the suite's certificate"
        python3 aps/acceptance/uninstall/certificate.py # it goes with the suite too, and restore_kept.py puts it back
        stage="" ;;
      *restore_kept.py) new_secrets ;;
    esac
    check "$check"
    [ "${#failed[@]}" -eq 0 ] || { echo "failed: ${failed[*]}"; exit 1; }
  done
  if [ "$uninstall" = ubuntu ]; then
    export JOB=uninstall-again
    new_secrets
    stage="a link to the second installation's wizard" # again.py's own replaced the one that the one command printed
    aps/acceptance/one-command.sh "$CONSOLE" 'sudo python3 /opt/aps-conecta/gestion/provisionador/provisionador.py link'
    stage=""
    for check in aps/acceptance/checks/15-wizard.py aps/acceptance/uninstall/{install,earlier-disk,delete-all}.py; do
      check "$check"
      [ "${#failed[@]}" -eq 0 ] || { echo "failed: ${failed[*]}"; exit 1; }
    done
  fi
  other_program_answered
  echo "acceptance: the suite was removed, what was kept opens and the machine is as it was before it"
  exit 0
fi

if [ -n "$restore" ]; then
  within=60
  # The first server, installed to «Listo» and backed up to the runner, then thrown away.
  stage="install the first server and back it up"
  tree="$PWD"
  if [ -n "$older" ]; then
    : "${UPGRADE_CHANNEL:?the workflow names the run-only channel}"
    release_tree "$older"
    tree="$work/previous"
  fi
  one_command "${older:-$TAG}"
  if [ -n "$older" ]; then
    own_services
  fi
  failed=()
  for check in "$tree/aps/acceptance/checks/15-wizard.py" "$tree/aps/acceptance/restore/back-up.py" \
    ${older:+aps/acceptance/restore/older.py}; do
    check "$check"
    [ "${#failed[@]}" -eq 0 ] || { echo "failed: ${failed[*]}"; exit 1; }
  done
  # the secrets the later servers' checks need, read before the first server goes: they stay in this shell and
  # reach the checks in their environment, never in a file. restore/notes.py names the staff member.
  secret RESTORE_ENCRYPTION "$aio_config" '.secrets.BORGBACKUP_PASSWORD'
  secret RESTORE_PASSWORD 'sudo cat /var/lib/aps-conecta/provisionador/first-passwords.json' \
    ".[\"$(jq -r .user "$work/restore.json")\"].password"
  secret RESTORE_STAFF_PASSWORD 'sudo cat /var/lib/aps-conecta/provisionador/first-passwords.json' \
    ".[\"$RESTORE_STAFF\"].password"
  [ -n "$RESTORE_ENCRYPTION" ] && [ -n "$RESTORE_PASSWORD" ] && [ -n "$RESTORE_STAFF_PASSWORD" ] \
    || { echo "the first server's backup encryption password or first password is missing"; exit 1; }
  export RESTORE_ENCRYPTION RESTORE_PASSWORD RESTORE_STAFF RESTORE_STAFF_PASSWORD
  if [ -z "$older" ]; then
    stage="a fresh VM that restores over SSH"
    replace serial-over-ssh.log
    one_command "$TAG"
    check aps/acceptance/restore/over-ssh.py
    [ "${#failed[@]}" -eq 0 ] || { echo "failed: ${failed[*]}"; exit 1; }
  fi
  stage="a fresh VM in the first server's place"
  replace serial-restored.log
fi

stage="sample the VM's hardware use"
aps/acceptance/hardware.sh start "$work/hardware"
sampling=yes
stage="the one command"
echo "$(date +%s) one-command" > "$work/hardware/stages.txt"
if [ -n "$previous" ]; then
  # The previous release's own install on the fresh machine, driven to «Listo» by its own wizard checks.
  stage="install the previous release"
  echo "$(date +%s) install-previous" > "$work/hardware/stages.txt"
  release_tree "$previous"
  one_command "$previous"
  tested="$previous" # whose name service and certificate authority the server has
  if [[ "$previous" == v0.0.0-ci.* && "$TAG" != v0.0.0-ci.* ]]; then
    previous=v0.0.1 tested="$TAG"
    as_a_release "$previous"
  fi
  failed=()
  for check in "$work/previous"/aps/acceptance/checks/15-wizard.py "$work/previous"/aps/acceptance/checks/17-install.py; do
    check "$check" "$tested"
  done
  [ "${#failed[@]}" -eq 0 ] || { echo "failed: ${failed[*]}"; exit 1; }
  export KEPT="$work/kept.json"
  PYTHONPATH=aps/acceptance python3 -c 'import json, browser; print(json.dumps(browser.layout()))' > "$KEPT"
  stage="the upgrade through AIO's night"
  echo "$(date +%s) upgrade" >> "$work/hardware/stages.txt"
  export PREVIOUS="$previous" CANDIDATE_LOCK="$work/candidate-images.lock"
  PYTHONPATH=aps/acceptance python3 aps/acceptance/seed.py > "$SEEDED"
  bundle | tar -xzO images.lock > "$CANDIDATE_LOCK"
  follow_channel "$(installed_master)"
  candidate="$(grep -m 1 "^$master@sha256:" "$CANDIDATE_LOCK")"
  docker buildx imagetools create --tag "$master:$UPGRADE_CHANNEL" "$candidate"
  # Two nights with a backup destination that cannot be written, the first with updates paused: the suite comes back on
  # the images it ran (#409). The previous release's mastercontainer runs this tree's nightly job and notice for them;
  # its update, on the night after the destination is repaired, replaces both. The backup folder is the server's own and
  # Borg runs as root there, so its files are made immutable: taking write permission away would not stop it.
  for file in Containers/mastercontainer/daily-backup.sh:/daily-backup.sh \
    Containers/mastercontainer/suite-back.sh:/suite-back.sh \
    Containers/mastercontainer/release-before.sh:/release-before.sh \
    php/src/Cron/ChannelDigest.php:/var/www/docker-aio/php/src/Cron/ChannelDigest.php \
    php/src/Cron/BackupNotification.php:/var/www/docker-aio/php/src/Cron/BackupNotification.php; do
    "$MACHINE" "sudo docker exec -i nextcloud-aio-mastercontainer sh -c 'cat > ${file#*:}'" < "${file%:*}"
  done
  PYTHONPATH=aps/acceptance python3 -c 'import json, browser; print(json.dumps(browser.images()))' > "$IMAGES_BEFORE"
  destination=$(PYTHONPATH=aps/acceptance python3 -c 'import browser; print(browser.aio_config()["borg_backup_host_location"])')
  "$MACHINE" "sudo chattr -R +i '$destination'"
  failed=()
  for updates in automaticUpdatesAreNotEnabled ''; do
    set_updates "$updates"
    aps/acceptance/night.sh
    HELD_IMAGES="$IMAGES_BEFORE" UPDATES_PAUSED="$updates" check aps/acceptance/checks/18-upgrade.py
    [ "${#failed[@]}" -eq 0 ] || { echo "failed: ${failed[*]}"; exit 1; }
  done
  "$MACHINE" "sudo chattr -R -i '$destination'"
  # A good night with the channel's release marked as failed on the server (#421). Then the channel moves to a manifest of
  # its own, another release for the server though its images are the same: the next night takes it. Deleting the run-only
  # channel deletes that manifest alone, no release's image.
  PYTHONPATH=aps/acceptance python3 -c 'import sys, browser; browser.mark_failed(sys.argv[1])' "${candidate#*@}"
  aps/acceptance/night.sh
  HELD_IMAGES="$IMAGES_BEFORE" FAILED_MARK="${candidate#*@}" check aps/acceptance/checks/18-upgrade.py
  [ "${#failed[@]}" -eq 0 ] || { echo "failed: ${failed[*]}"; exit 1; }
  channel_names "$candidate"
  one_command "$TAG"
  aps/acceptance/night.sh begun
  check aps/acceptance/checks/18-upgrade.py
  check aps/acceptance/checks/21-store-apps.sh
  check aps/acceptance/checks/31-place-search.py
  check aps/acceptance/checks/93-server-setting.py
  check aps/acceptance/checks/94-nextcloud.py
  [ "${#failed[@]}" -eq 0 ] || { echo "failed: ${failed[*]}"; exit 1; }
  aps/acceptance/night.sh
  NIGHT_AFTER=yes check aps/acceptance/checks/18-upgrade.py
  [ "${#failed[@]}" -eq 0 ] || { echo "failed: ${failed[*]}"; exit 1; }
  stage=""
  echo "acceptance: the upgrade through AIO's night passed"
  exit 0
else
  # A stand-in for an AMD or Intel graphics card, which the suite gives its containers; the VM's kernel has no driver to
  # make one, so 95-reboot's reboot takes it away.
  [[ -n "$restore" || "${SHARE:-}" =~ ^(acceptance|way-back|strict-server)$ ]] || "$MACHINE" 'sudo mkdir /dev/dri && sudo mknod --mode=660 /dev/dri/renderD128 c 1 3 \
    && sudo chgrp render /dev/dri/renderD128'
  [[ -n "$restore" || "${SHARE:-}" = empty-server ]] || beside_another_program
  stage="the one command"
  one_command "$TAG"
  [ "${SHARE:-}" != strict-server ] || wizard_over_ssh
fi

stage=""
failed=()
list="$(share_of "${SHARE:-}")"
mapfile -t checks <<< "$list"
[ -z "$restore" ] \
  || checks=(aps/acceptance/restore/open-copies.py aps/acceptance/restore/restore-copy.py
    aps/acceptance/restore/restored.py)
for check in "${checks[@]}"; do
  name="$(basename "${check%.*}")"
  limit="$within"
  [ "$name" != 92-maintenance ] || limit=40
  [[ ! "$name ${SHARE:-}" =~ ^(17-install acceptance|install strict-server)$ ]] || limit=60
  # the mark of a release that failed, which 95-reboot finds and 92-maintenance leaves where both run
  [[ "$name ${SHARE:-}" != "95-reboot disks" ]] || PYTHONPATH=aps/acceptance python3 -c \
    'import browser; browser.mark_failed("sha256:" + "0" * 64)'
  within="$limit" check "$check"
  [ -z "$restore" ] || [ "${#failed[@]}" -eq 0 ] || break  # each of the restore's checks needs the one before
done
[ "${#failed[@]}" -eq 0 ] || { echo "failed: ${failed[*]}"; exit 1; }
if [ -n "$older" ]; then
  # A test build's mastercontainer follows `ci`, last night's build of main: the channel names this build's instead.
  stage="the restored server's next night"
  channel_names "$(installed_master)"
  set_updates '' # the copy's pause holds until an administrator ends it
  "$MACHINE" "sudo bash /opt/aps-conecta/gestion/bootstrap/mastercontainer.sh keep $UPGRADE_CHANNEL"
  aps/acceptance/night.sh
  stage=""
  check aps/acceptance/restore/next-night.py
  check aps/acceptance/checks/94-nextcloud.py
  [ "${#failed[@]}" -eq 0 ] || { echo "failed: ${failed[*]}"; exit 1; }
fi
[[ -z "$restore" && "${SHARE:-}" =~ ^(|way-back)$ ]] || other_program_answered
[[ -z "$restore" && "${SHARE:-}" =~ ^(|way-back)$ ]] || { echo "acceptance: every check passed"; exit 0; }

stage="go back from a release that fails"
"$MACHINE" 'sudo aps-conecta cerrar' # AIO's page, which 96-lost-card left open: no container of the suite's below
PYTHONPATH=aps/acceptance python3 aps/acceptance/seed.py > "$SEEDED"
# the mark 92-maintenance leaves would hold the night's update back if the channel could not be read
PYTHONPATH=aps/acceptance python3 -c 'import browser; browser.machine(
  f"sudo docker exec nextcloud-aio-mastercontainer rm -f {browser.FAILED_RELEASE}")'
candidate="$(installed_master)"
follow_channel "$candidate"
# The candidate made to fail its update: its Nextcloud is Watchtower's image, which the server has and which ends at
# once without Docker's socket. Its Entrance is the candidate's with another label, which only the server has, and the
# vendor's name out of it: the night removes an image of the suite's that no container has.
"$MACHINE" 'sudo bash -s' << 'ENTRANCE'
set -euo pipefail
docker create --name changed "$(docker inspect -f '{{.Image}}' nextcloud-aio-entrance)" > /dev/null
docker commit --change 'LABEL org.opencontainers.image.vendor=18-go-back' changed ghcr.io/aps-conecta/gestion-entrance:18-go-back
docker rm changed > /dev/null
ENTRANCE
docker build --quiet --provenance=false --tag "$master:$UPGRADE_CHANNEL" - << DOCKERFILE
FROM $candidate
LABEL org.opencontainers.image.version=18-go-back-falla
RUN php -r '\$f = "/var/www/docker-aio/php/containers.json"; \$all = json_decode(file_get_contents(\$f)); \
  \$by = array_column(\$all->aio_services_v1, null, "container_name"); \
  foreach (["image", "image_tag"] as \$k) \$by["nextcloud-aio-nextcloud"]->\$k = \$by["nextcloud-aio-watchtower"]->\$k; \
  file_put_contents(\$f, json_encode(\$all, JSON_UNESCAPED_SLASHES)); \
  \$f = "/var/www/docker-aio/community-containers/caddy/caddy.json"; \$all = json_decode(file_get_contents(\$f)); \
  \$by = array_column(\$all->aio_services_v1, null, "container_name"); \
  \$by["nextcloud-aio-entrance"]->image_tag = "18-go-back"; \
  file_put_contents(\$f, json_encode(\$all, JSON_UNESCAPED_SLASHES));'
DOCKERFILE
FAILED_MARK="$(pushed)"
export FAILED_MARK APPS_BEFORE="$work/apps-before.json"
PYTHONPATH=aps/acceptance python3 -c 'import json, browser; print(json.dumps(browser.images()))' > "$IMAGES_BEFORE"
PYTHONPATH=aps/acceptance python3 -c 'import browser; print(browser.occ("app:list --output=json"))' > "$APPS_BEFORE"
python3 -I aps/acceptance/neighbour.py during aps/acceptance/night.sh down
within=60 check aps/acceptance/checks/18-go-back.py
[ "${#failed[@]}" -eq 0 ] || { echo "failed: ${failed[*]}"; exit 1; }
entrance="sudo docker inspect --format '{{.Id}} {{.State.StartedAt}}' nextcloud-aio-entrance"
before="$("$MACHINE" "$entrance")"
aps/acceptance/night.sh
after="$("$MACHINE" "$entrance")"
[ "$before" = "$after" ] || { echo "a night that brings nothing new changed the Entrance: $before → $after"; exit 1; }
PREVIOUS="$TAG" HELD_IMAGES="$IMAGES_BEFORE" check aps/acceptance/checks/18-upgrade.py
[ "${#failed[@]}" -eq 0 ] || { echo "failed: ${failed[*]}"; exit 1; }
other_program_answered
stage=""
echo "acceptance: every check passed, and the server went back from a release that failed"
