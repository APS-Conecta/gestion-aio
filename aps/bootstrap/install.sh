#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# The bootstrap. The operator runs it as the one command:
#   curl -fsSL https://github.com/APS-Conecta/gestion-aio/releases/latest/download/install.sh | sudo bash
#
# The release pipeline fills RELEASE_TAG and BUNDLE_SHA256 (aps/release/package.sh); the committed copy
# refuses to run. Order: check the host without changing it; verify the bundle's checksum; install
# Docker Engine when missing; try the Entrance, which shares 443 and 80 with any other program that has them, and refuse
# the server where it does not work; unpack the bundle; start the mastercontainer as upstream's readme does,
# from the digest the bundle names; start the Provisionador and print the
# one-time link. A rerun before «Listo» goes on with that wizard, in this release when the install began with an older
# one, and prints a fresh link. After «Listo» updates are automatic: a rerun with a newer release starts AIO's normal update at
# once, the same one a night makes, and one with the same release or an older one prints the suite's address and the
# version it runs. A mastercontainer a power cut left the server without is started again first. Another AIO
# installation's mastercontainer, or the configuration volume one left behind without a bundle of ours, is refused
# before anything changes, and so is a server whose suite came before the Entrance. A new install that fails or is cut before it prints the link takes back what it did (undo).
# With `liberar` (… | sudo bash -s -- liberar) it only runs the installed server's `sudo aps-conecta liberar`, which frees
# the centre's name.
# At a terminal, on a server with the suite, it asks first «Actualizar / Desinstalar /
# Salir»; with `desinstalar` (… | sudo bash -s -- desinstalar) it goes straight there. Either way the uninstall's page
# (aps/uninstall) comes from this release's bundle and the installed suite stays as it is until somebody types the word
# there. While that page removes the suite, this command only gives another link to it.
# Everything runs inside main, so a truncated download never runs half a script.
# GESTION_DOWNLOAD_URL is the tamper test's seam: it serves the release assets from elsewhere, under the
# same verification.
set -euo pipefail

RELEASE_TAG=""
BUNDLE_SHA256=""

# The hardware minimum, set here alone: each floor is the suite's peak use in the clean-machine acceptance run, every
# component on, plus 25%, rounded up to a whole GiB, core or GB (peaks.txt in the run's acceptance-hardware artifact):
# memory and disk over the whole run; cores in the busiest minute after «Listo» (the stages after 17-install in
# peaks.txt), as the install takes every core it gets and only runs longer on fewer. A run counts only if it is green
# with no OOM kill and almost no full memory stall; otherwise raise MIN_MEMORY_GIB and
# measure again. Memory alone asks for more than its measure: 8 GiB is the owner's decision (2026-12-31, #778), for the
# place search every centre gets. Release run 41927261032 (4 cores, MemTotal 5.80 GiB) measured:
#   memory  4.50 GiB: 4.50 × 1.25 = 5.6, so 6 GiB by the rule.
#   cores   0.58 after «Listo», too thin a measure to go below the 2 the install keeps busy (1.97), so 2.
# A test build has a peaks.txt for each machine (its acceptance-hardware-* artifacts): the highest value counts.
# The disk floors are per role, as «Almacenamiento» places the staff's files and the backup (aps/provisionador/disks.py
# reads them here; the bundle carries this file for it): the one command checks the program's room on the system disk
# alone, and «Almacenamiento» the room of each disk it offers, the system disk's adding the program's. Release run
# 41927261032 measured 17.1 GB on the system disk with everything on it; test-build run 43099802107, with the staff's
# files on the second disk, measured:
#   program 16.5 GB on the system disk, before the place search. Its image, built at #782, takes 0.65 GB as Docker counts
#           it, and its database of 2026-12-27 0.99 GB, twice while it renews: (16.5 + 0.65 + 2 × 0.99) × 1.25 = 23.9, so
#           24 GB.
#   files   the install's own: the 0.1 GB the system disk held more with them (16.6 GB in test-build run 43039454247):
#           0.1 × 1.25 = 0.1, so 1 GB.
#   backup  AIO's first nightly backup: at most the 1.8 GB all the suite's volumes hold after an install (docker system
#           df, run 41907427126), and the 2 GB borg keeps free (additional_free_space,
#           Containers/borgbackup/backupscript.sh): (1.8 + 2) × 1.25 = 4.75, so 5 GB.
# Everything on the system disk thus needs 30 GB free at «Almacenamiento», after the 0.9 GB the one command used (the
# 15-wizard stage in both runs); about 31 GB before it.
# Talk recording and «IA» count the suite's own memory, not this minimum (aps/provisionador/steps/components.py).
# Memory is MemTotal rounded up to a whole GiB, here as in the Provisionador and the acceptance checks: the kernel keeps
# part of the memory for itself (an 8 GiB machine reports about 7.8 GiB, about 7.35 GiB when kdump reserves 512 MiB), so
# a machine passes when it reports more than the floor less 1 GiB, and a 7 GiB machine is refused.
MIN_MEMORY_GIB=8
MIN_CPUS=2
MIN_PROGRAM_GB=24
# shellcheck disable=SC2034 # aps/provisionador/disks.py reads it from this file
MIN_FILES_GB=1
# shellcheck disable=SC2034 # aps/provisionador/disks.py reads it from this file
MIN_BACKUP_GB=5

REPO_URL=https://github.com/APS-Conecta/gestion-aio
INSTALL_DIR=/opt/aps-conecta/gestion
STATE=/var/lib/aps-conecta/provisionador/state.json  # the wizard's state
RECORD=/var/lib/aps-conecta/installed  # what this installer added to the server (CONTEXT.md, «Installed record»)
PAGE=/run/aps-uninstall  # the uninstall's page, while it is open (aps/uninstall/open.sh)
HALF_WAY=/var/lib/aps-uninstall  # an uninstall that is half way, with its own copy of its code (aps/uninstall/memory.py)
MASTERCONTAINER=ghcr.io/aps-conecta/gestion-mastercontainer
ENTRANCE=ghcr.io/aps-conecta/gestion-entrance
TRIAL=aps-conecta-entrance-trial  # the container that tries it, which goes when it ends
UNITS=/etc/systemd/system
INSTALLED=""  # the release the server runs
WORK_DIR=""

# What a new install makes, for the undo of one that fails: the suite's own, and what comes with Docker.
SUITE_PATHS=("$INSTALL_DIR" "$INSTALL_DIR.new" "${STATE%/*}" "${RECORD%/*}/ports" "${RECORD%/*}/ports.new"
  "$UNITS/aps-provisionador.service" "$UNITS/aps-model.service" /usr/local/sbin/aps-conecta)
SUITE_FOLDERS=("${INSTALL_DIR%/*}" "${RECORD%/*}")
DOCKER_FILES=(/etc/apt/sources.list.d/docker.sources /etc/apt/keyrings/docker.asc)
DOCKER_FOLDERS=(/var/lib/docker /etc/docker /var/lib/containerd /opt/containerd)
KEYRINGS=/etc/apt/keyrings
DOCKER_CARD=/sys/class/net/docker0  # the network card that Docker leaves behind when it goes
INSTALLING=""  # yes while a failure takes everything back: from a new install's first change until its link is printed
DOCKER_OURS=""  # yes once this run begins to install Docker
declare -A MADE=()  # each of those paths that was not on the server
declare -A COPIED=()  # each of those paths that was there, once WORK_DIR has its whole copy
declare -A BROUGHT=()  # the packages that apt brought with each command that this run added, a line each
declare -A UPGRADES=()  # each package that was there and that apt was to upgrade, with the version it had
KEEP_COPIES=""  # yes when the undo could not put a copy back: it stays in WORK_DIR
TRYING=""  # yes while something of the Entrance's trial may be on the server
unset IN_DOCKER  # what Docker held before the suite's first container (docker_holds); unset until it is asked

die() { printf '\nError: %s\n' "$*" >&2; exit 1; }
say() { printf '%s\n' "$*"; }

# Puts <name>=<added|present> in the record, whole or not at all if the power fails.
record() {
  local name="${1%%=*}"
  mkdir -p "${RECORD%/*}" \
    && ( umask 077; { grep -vs "^$name=" "$RECORD" || true; echo "$1"; } > "$RECORD.new" ) \
    && sync "$RECORD.new" && mv "$RECORD.new" "$RECORD"
}

forget() { [ ! -e "$RECORD" ] || sed -i "/^$1=/d" "$RECORD"; }

has_package() {
  case "$(dpkg-query -W -f '${db:Status-Status}' "$1" 2>/dev/null || true)" in
    "" | not-installed | config-files) return 1 ;;
  esac
}

# Adds a command the server lacks. It is recorded before apt-get brings it, with each package that apt-get's own simulation
# says the server lacks too, or a rerun after a power cut would find them and take them for the server's own; a failed
# apt-get takes back the line of each thing that it did not bring. BROUGHT has them for this run's own undo. Where apt-get
# would remove a package to bring it, another program may need that one, so nothing is installed.
apt_install() { # <command> <package>...
  local name=$1 simulated package old gone brought=""
  shift
  export DEBIAN_FRONTEND=noninteractive
  # in the simulation, a package that is only upgraded has its present version in brackets
  { apt-get -qq -o DPkg::Lock::Timeout=300 update \
      && simulated="$(apt-get -qq -s install -y --no-install-recommends "$@")" \
      && gone="$(awk '$1 == "Remv" {print $2}' <<< "$simulated")" \
      && { [ -z "$gone" ] || die "No se puede instalar ${name/#docker/Docker} en este servidor: habría que quitar paquetes que otro programa puede estar usando (${gone//$'\n'/, }). Si nada los usa, quítalos con «apt-get remove ${gone//$'\n'/ }» y vuelve a ejecutar el instalador."; } \
      && while read -r package old; do
           UPGRADES[$package]="${UPGRADES[$package]:-$old}"
         done < <(awk '$1 == "Inst" && $3 ~ /^\[/ {print $2, substr($3, 2, length($3) - 2)}' <<< "$simulated") \
      && brought="$(awk '$1 == "Inst" && $3 !~ /^\[/ {print $2}' <<< "$simulated")" \
      && BROUGHT[$name]="$brought" \
      && record "$name=added" \
      && for package in $brought; do record "$package=added"; done \
      && apt-get -qq -o DPkg::Lock::Timeout=300 install -y --no-install-recommends "$@"; } >/dev/null && return 0
  for package in $brought; do has_package "$package" || forget "$package"; done
  command -v "$name" >/dev/null 2>&1 || forget "$name"
  die "no se pudo instalar $* con apt-get. Revisa el mensaje anterior y vuelve a ejecutar el instalador."
}

# Each container, volume, network and image in Docker, a line each: what kind it is and its name.
docker_holds() {
  docker container ls --all --format 'container {{.Names}}' \
    && docker volume ls --format 'volume {{.Name}}' \
    && docker network ls --filter type=custom --format 'network {{.Name}}' \
    && docker image ls --format 'image {{.Repository}}:{{.Tag}}' \
    && docker image ls --digests --format 'image {{.Repository}}@{{.Digest}}'
}

# That image as the release pins it.
pinned() { grep -m 1 "^$1@sha256:" "$WORK_DIR/bundle/images.lock"; } # <image>

# Runs bootstrap/entrance_trial.py in the Entrance's image, with the powers that AIO gives the Entrance.
in_entrance() { # [--rm] [clear]
  local flags=()
  if [ "${1:-}" = --rm ]; then flags=(--rm); shift; fi
  docker run --name "$TRIAL" --network host --cap-add NET_ADMIN --cap-add NET_RAW --volume "$WORK_DIR/bundle:/bundle:ro" \
    "${flags[@]}" --entrypoint python3 "$(pinned "$ENTRANCE")" -u /bundle/bootstrap/entrance_trial.py "$@"
}

# Before the suite's downloads: whether its Entrance works here and leaves any other program's answers as they were. What
# it needs to know it tries, and reads no rule of the server's firewall. On success its image alone stays, which AIO then
# runs; on a failure undo takes all back.
try_entrance() {
  local held
  docker pull --quiet "$(pinned "$ENTRANCE")" >/dev/null \
    || die "no se pudo descargar la puerta de entrada de la suite. Revisa la conexión a internet y vuelve a ejecutar el instalador."
  docker container rm --force "$TRIAL" >/dev/null 2>&1 || true  # a power cut's
  TRYING=yes
  held="$(in_entrance 2> "$WORK_DIR/trial.log")" || {
    logger --tag aps-conecta --file "$WORK_DIR/trial.log" || true  # for APS: what the kernel and the Entrance said
    die "No se puede instalar aquí: ${held:-la prueba de la puerta de entrada de la suite no terminó}."
  }
  docker container rm "$TRIAL" >/dev/null
  TRYING=""
  # shellcheck disable=SC2086 # a word for each port
  [ -z "$held" ] || tell_shared $held
}

# Who has that port: a container by its name, a program by its own, or nothing where the server does not tell.
holder() { # <port>
  local name
  name="$(docker container ls --filter "publish=$1/tcp" --format '{{.Names}}')"
  if [ -n "$name" ]; then
    echo "${name%%$'\n'*}"
    return
  fi
  name="$(ss -Hltnp "sport = :$1" 2>/dev/null \
    | sed -nE '/ (127\.|\[::1\])[^ ]*:'"$1"' /d; s/.* users:\(\("([[:alnum:]][[:alnum:] ._-]*)".*/\1/p')" || true
  name="${name%%$'\n'*}"
  case "$name" in
    docker-proxy | dockerd | systemd) ;;  # they hold it for somebody else
    *) echo "${name^}" ;;
  esac
}

# The one line about the other program, with the ports that it has.
tell_shared() { # <port> [<port>]
  local first second="" name
  first="$(holder "$1")"
  [ -z "${2:-}" ] || second="$(holder "$2")"
  if [ -n "${2:-}" ] && [ "$first" != "$second" ]; then
    say "Este servidor ya usa el puerto $1 con ${first:-otro programa} y el $2 con ${second:-otro programa}. La suite los comparte y ambos siguen igual."
    return
  fi
  name="${first:-ese programa}"
  if [ -n "${2:-}" ]; then
    say "Este servidor ya usa los puertos $1 y $2 con ${first:-otro programa}. La suite los comparte y $name sigue igual."
  else
    say "Este servidor ya usa el puerto $1 con ${first:-otro programa}. La suite lo comparte y $name sigue igual."
  fi
}

# Before the install makes any of these: MADE gets those that are not here.
note_new() { # <path>...
  local path
  for path in "$@"; do [ -e "$path" ] || [ -L "$path" ] || MADE[$path]=yes; done
}

# The same, and what is here, a file, a folder or a link, gets a copy. A link then goes, or the install would write in
# what it names. Only for an install that would be undone: nothing else puts them back.
note() { # <path>...
  local path
  [ -n "$INSTALLING" ] || return 0
  note_new "$@"
  for path in "$@"; do
    [ -z "${MADE[$path]:-}" ] || continue
    cp -a --parents "$path" "$WORK_DIR"
    COPIED[$path]=yes
    [ ! -L "$path" ] || rm "$path"
  done
}

# Removes those of these that this install made, and puts back what was here.
put_back() { # <path>...
  local path
  for path in "$@"; do
    [ -n "${MADE[$path]:-}${COPIED[$path]:-}" ] || continue
    rm -rf --one-file-system "$path" || LEFT+=("$path")
    if [ -n "${COPIED[$path]:-}" ] && ! cp -aT "$WORK_DIR$path" "$path"; then
      KEEP_COPIES=yes
      LEFT+=("$path: lo que había ahí está en $WORK_DIR$path")
    fi
  done
}

# Removes those of these folders that this install made, unless somebody put something in them.
drop_folders() { # <path>...
  local path
  for path in "$@"; do
    [ -z "${MADE[$path]:-}" ] || [ ! -e "$path" ] || rmdir "$path" 2>/dev/null || LEFT+=("$path")
  done
}

# Leaves the server as it was before this install, which failed or was cut: it removes what this run made or added, by
# its name, and what was here before stays, whatever its name. What cannot go stays and is told, Docker too once it has
# something that is not the suite's. The uninstall does the same with more care (aps/uninstall/added.py), but in Python,
# which this server may lack; what asks apt is its own packages.sh.
undo() {
  local name package thing now ours="" stays="" rest packages=()
  LEFT=()
  trap '' INT TERM HUP PIPE
  set +e
  printf '\nDeshaciendo la instalación...\n' >&2
  for name in aps-provisionador aps-model; do
    [ -z "${MADE[$UNITS/$name.service]:-}" ] || systemctl disable --now "$name.service" >/dev/null 2>&1
  done
  if [ -n "$TRYING" ]; then  # one that is killed leaves its rules in the kernel
    { docker stop -t 30 "$TRIAL"; docker container rm --force "$TRIAL"; } >/dev/null 2>&1
    in_entrance --rm clear >/dev/null 2>&1 \
      || LEFT+=("Las reglas de red de la prueba, hasta que el servidor se reinicie")
  fi
  if [ -v IN_DOCKER ]; then
    for thing in "container $TRIAL" "container nextcloud-aio-mastercontainer" "network nextcloud-aio" \
        "volume nextcloud_aio_mastercontainer" "volume nextcloud_aio_caddy" \
        "image $MASTERCONTAINER:stable" "image $MASTERCONTAINER:ci" \
        "image $(pinned "$MASTERCONTAINER")" "image $(pinned "$ENTRANCE")"; do
      ! grep -qxF "$thing" <<< "$IN_DOCKER" || continue
      ours+="$thing"$'\n'
      case "$thing" in
        container*) docker container rm --force --volumes "${thing#* }" ;;
        *) docker "${thing%% *}" rm "${thing#* }" ;;
      esac >/dev/null 2>&1
    done
    if now="$(docker_holds 2>/dev/null)"; then
      while read -r thing; do
        stays="${stays:-ya tiene algo más, ${thing#* }}"
        ! grep -qxF "$thing" <<< "$ours" || LEFT+=("${thing#* }, en Docker")
      done < <(grep -vxF -f <(echo "$IN_DOCKER") <<< "$now" | sort -u)
    else
      stays="no responde"
      LEFT+=("Lo que la suite creó en Docker")
    fi
  fi
  put_back "${SUITE_PATHS[@]}"
  systemctl daemon-reload >/dev/null 2>&1

  if [ -n "$DOCKER_OURS" ]; then
    # another program may use containerd without Docker
    if [ -z "$stays" ] && grep -qx containerd.io <<< "${BROUGHT[docker]:-}"; then
      thing="$(grep -m 1 -vxE 'moby|moby_history|plugins\.moby' < <(ctr namespaces ls --quiet 2>/dev/null))"
      stays="${thing:+ya tiene algo más, $thing}"
    fi
    if [ -n "$stays" ]; then
      LEFT+=("Docker: $stays")
      unset "BROUGHT[docker]"
    fi
  fi
  for name in "${!BROUGHT[@]}"; do
    for package in ${BROUGHT[$name]}; do ! has_package "$package" || packages+=("$package"); done
  done
  [ "${#packages[@]}" -eq 0 ] || bash "$WORK_DIR/bundle/uninstall/packages.sh" purge "${packages[@]}" >&2
  for name in "${!BROUGHT[@]}"; do
    rest=""
    for package in ${BROUGHT[$name]}; do
      if has_package "$package"; then rest=yes; LEFT+=("$package"); else forget "$package"; fi
    done
    [ -n "$rest" ] || forget "$name"
  done
  for package in "${!UPGRADES[@]}"; do
    # a line for each architecture that has it
    grep -qxF -- "${UPGRADES[$package]}" <<< "$(dpkg-query -W -f '${Version}\n' "$package" 2>/dev/null)" \
      || LEFT+=("$package: apt-get lo actualizó")
  done
  if [ -n "$DOCKER_OURS" ] && [ -z "$stays" ] && ! has_package docker-ce; then
    put_back "${DOCKER_FILES[@]}" "${DOCKER_FOLDERS[@]}"
    drop_folders "$KEYRINGS"
    [ -z "${MADE[$DOCKER_CARD]:-}" ] || [ ! -e "$DOCKER_CARD" ] || ip link delete docker0 2>/dev/null \
      || LEFT+=("La tarjeta de red docker0")
    # not once somebody has added an account to it
    [ -z "${MADE[docker group]:-}" ] || ! thing="$(getent group docker)" \
      || { [[ "$thing" == *: ]] && groupdel docker 2>/dev/null; } || LEFT+=("El grupo docker")
  fi
  # what stays keeps its line, for the uninstall of a later install
  grep -qs '=added$' "$RECORD" || rm -f "$RECORD" "$RECORD.new"
  drop_folders "${SUITE_FOLDERS[@]}"
  if [ "${#LEFT[@]}" -eq 0 ]; then
    echo "El servidor quedó como estaba." >&2
  else
    printf 'Esto sigue en el servidor; lo demás quedó como estaba:\n' >&2
    printf '  - %s\n' "${LEFT[@]}" >&2
  fi
}

finish() {
  local code=$?
  [ -z "$INSTALLING" ] || undo
  [ -n "$KEEP_COPIES" ] || rm -rf "$WORK_DIR"
  exit "$code"
}

# From here on, and until the link is printed, a failure takes the install back, and so does Ctrl-C or a closed session.
begin_install() {
  INSTALLING=yes
  trap 'die "la instalación se interrumpió."' INT TERM HUP PIPE
}

# Whether a release of ours was installed here, or began to be: its bundle or its wizard's state is there.
held_a_release() {
  [ -f "$INSTALL_DIR/VERSION" ] || [ -f "$STATE" ]
}

# Whether the server's release came before the Entrance, which this one can neither update nor go back to: its bundle pins
# none. A server that lost its bundle, or part of it in a cut (unpack), has the stored ports of a later one.
before_entrance() { # <the mastercontainer's image, or empty>
  if [ -f "$INSTALL_DIR/images.lock" ]; then
    if grep -q "^$ENTRANCE@sha256:" "$INSTALL_DIR/images.lock"; then return 1; fi
  elif [ -f "${RECORD%/*}/ports" ]; then
    return 1
  else
    [ -n "$1" ] || held_a_release
  fi
}

# Whether the suite is installed: the wizard closed at «Listo».
reached_listo() { grep -qs '"closed": true' "$STATE"; }

# Whether the first release is later than the second. A test build is later than every release.
later() {
  [ "$1" != "$2" ] \
    && [ "$(printf '%s\n' "$1" "$2" | sed 's/^v0\.0\.0-/v9999-/' | sort -V | tail -n 1)" = "${1/#v0.0.0-/v9999-}" ]
}

# Why a new install stops where Docker holds that.
another_aio() { # <what>
  echo "Docker conserva $1 de una instalación anterior de Nextcloud All-in-One, que el instalador no toca; elimínalo, o usa otro servidor, antes de volver a ejecutar el instalador"
}

has_terminal() { { : < /dev/tty > /dev/tty; } 2>/dev/null; }

# At the terminal, as the script itself comes on the standard input: it returns to update, and leaves on «Salir» and when
# the terminal goes.
menu() { # <the mastercontainer's image, or empty>
  local answer
  printf '\n%s\n\n' "APS Conecta Gestión ${INSTALLED:+$INSTALLED }está instalada en este servidor." \
    > /dev/tty
  printf '  %s\n' "1  Actualizar" "2  Desinstalar" "3  Salir" > /dev/tty
  while :; do
    printf '\nElige una opción [1]: ' > /dev/tty
    read -r answer < /dev/tty || answer=3
    case "$answer" in
      "" | 1) return 0 ;;
      2) uninstall "$1" ;;
      3) say "No se cambió nada."; exit 0 ;;
      *) say "Escribe 1, 2 o 3." > /dev/tty ;;
    esac
  done
}

# Opens the uninstall's page and leaves: the questions are answered there.
uninstall() { # <the mastercontainer's image, or empty>
  case "$1" in
    "$MASTERCONTAINER":*) ;;
    "") held_a_release || die "no hay nada que desinstalar: este servidor no tiene APS Conecta Gestión. No se modificó nada." ;;
    *) die "este servidor tiene otra instalación de Nextcloud All-in-One (imagen $1), que este comando no toca. No se modificó nada." ;;
  esac
  has_terminal || die "la desinstalación se pide en un terminal del servidor. No se modificó nada."
  fetch_and_verify
  open_bundle
  bash "$WORK_DIR/bundle/uninstall/open.sh"
  exit
}

check_host() {
  local gaps=() arch memory_gib cpus disk_dir disk_gb system
  arch="$(uname -m)"
  [ "$arch" = x86_64 ] || gaps+=("la arquitectura del procesador es $arch; se requiere x86_64")
  memory_gib=$(( ($(awk '/^MemTotal:/ {print $2}' /proc/meminfo) + 1048575) / 1048576 ))
  [ "$memory_gib" -ge "$MIN_MEMORY_GIB" ] \
    || gaps+=("tiene $memory_gib GiB de memoria; se requieren al menos $MIN_MEMORY_GIB GiB")
  cpus="$(nproc)"
  [ "$cpus" -ge "$MIN_CPUS" ] || gaps+=("tiene $cpus núcleo(s) de CPU; se requieren al menos $MIN_CPUS")
  disk_dir=/var/lib/docker
  [ -d "$disk_dir" ] || disk_dir=/var/lib
  disk_gb="$(df --output=avail -B 1 "$disk_dir" | awk 'NR == 2 {print int($1 / 1e9)}')"
  [ "${disk_gb:-0}" -ge "$MIN_PROGRAM_GB" ] \
    || gaps+=("tiene ${disk_gb:-0} GB libres en $disk_dir; se requieren al menos $MIN_PROGRAM_GB GB")
  if ! command -v docker >/dev/null 2>&1 && [ -z "$(docker_repo)" ]; then
    # shellcheck source=/dev/null
    system="$(. "${OS_RELEASE:-/etc/os-release}" && echo "${PRETTY_NAME:-otro sistema}")"
    gaps+=("Docker no está instalado y el instalador solo lo instala en Ubuntu, Debian o un sistema basado en ellos (este servidor tiene $system)")
  fi
  # A new mastercontainer would take the configuration in that volume as its own.
  if command -v docker >/dev/null 2>&1 && docker volume inspect nextcloud_aio_mastercontainer >/dev/null 2>&1; then
    gaps+=("$(another_aio "el volumen nextcloud_aio_mastercontainer")")
  fi
  [ "${#gaps[@]}" -eq 0 ] && return 0
  printf '\nEste servidor no cumple los requisitos de APS Conecta Gestión. No se modificó nada.\n' >&2
  printf '  - %s\n' "${gaps[@]}" >&2
  exit 1
}

fetch_and_verify() {
  local url="${GESTION_DOWNLOAD_URL:-$REPO_URL/releases/download/$RELEASE_TAG}" bundle="gestion-aio-$RELEASE_TAG.tar.gz"
  WORK_DIR="$(mktemp -d)"
  trap finish EXIT
  say "Descargando y verificando APS Conecta Gestión $RELEASE_TAG..."
  curl -fsSL --retry 3 -o "$WORK_DIR/$bundle" "$url/$bundle" \
    || die "no se pudo descargar $url/$bundle. Revisa la conexión a internet del servidor y vuelve a ejecutar el instalador."
  [ "$(sha256sum "$WORK_DIR/$bundle" | cut -d ' ' -f 1)" = "$BUNDLE_SHA256" ] \
    || die "el paquete descargado no coincide con su suma de verificación. No se instaló nada; vuelve a ejecutar el instalador."
}

# The verified bundle, for what runs from it before the server gets it.
open_bundle() {
  mkdir "$WORK_DIR/bundle"
  tar -xzf "$WORK_DIR/gestion-aio-$RELEASE_TAG.tar.gz" -C "$WORK_DIR/bundle"
}

# Docker's packages for this system, as "<distribution> <suite>", or nothing when Docker publishes none for it: any
# Ubuntu- or Debian-based system takes the Ubuntu or Debian release it is built on, as a derivative's own codename (Linux
# Mint's, LMDE's…) has no packages. A derivative that names neither has its Debian release in /etc/debian_version.
docker_repo() (
  # shellcheck source=/dev/null
  . "${OS_RELEASE:-/etc/os-release}"
  if [ -n "${UBUNTU_CODENAME:-}" ]; then
    echo "ubuntu $UBUNTU_CODENAME"
  elif [ -n "${DEBIAN_CODENAME:-}" ]; then
    echo "debian $DEBIAN_CODENAME"
  elif [ "${ID:-}" = debian ] && [ -n "${VERSION_CODENAME:-}" ]; then
    echo "debian $VERSION_CODENAME"
  elif [ -r "${DEBIAN_VERSION:-/etc/debian_version}" ]; then
    case "$(cut -d . -f 1 "${DEBIAN_VERSION:-/etc/debian_version}")" in
      11) echo "debian bullseye" ;;
      12) echo "debian bookworm" ;;
      13) echo "debian trixie" ;;
    esac
  fi
)

install_docker() {
  local distribution suite
  read -r distribution suite <<< "$(docker_repo)"
  say "Instalando Docker Engine desde los paquetes oficiales de Docker..."
  DOCKER_OURS=yes  # first, as note takes links away
  note_new "${DOCKER_FOLDERS[@]}" "$KEYRINGS" "$DOCKER_CARD"
  note "${DOCKER_FILES[@]}"
  getent group docker >/dev/null || MADE["docker group"]=yes
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL --retry 3 -o /etc/apt/keyrings/docker.asc "https://download.docker.com/linux/$distribution/gpg" \
    || die "no se pudo descargar la clave de los paquetes de Docker. Revisa la conexión a internet del servidor."
  chmod a+r /etc/apt/keyrings/docker.asc
  printf 'Types: deb\nURIs: https://download.docker.com/linux/%s\nSuites: %s\nComponents: stable\nSigned-By: /etc/apt/keyrings/docker.asc\n' \
    "$distribution" "$suite" > /etc/apt/sources.list.d/docker.sources
  apt_install docker docker-ce docker-ce-cli containerd.io
}

unpack() {
  rm -rf "$INSTALL_DIR.new"
  mkdir -p "$INSTALL_DIR.new"
  tar -xzf "$WORK_DIR/gestion-aio-$RELEASE_TAG.tar.gz" -C "$INSTALL_DIR.new"
  rm -rf "$INSTALL_DIR"
  mv "$INSTALL_DIR.new" "$INSTALL_DIR"
}

# This release's bundle, unless the server holds it.
get_bundle() {
  [ "$(cat "$INSTALL_DIR/VERSION" 2>/dev/null || true)" != "$RELEASE_TAG" ] || return 0
  fetch_and_verify
  unpack
}

# The mastercontainer starts through the unpacked bundle's start (bootstrap/mastercontainer.sh), which the Provisionador
# also runs when the staff's files move to another disk: `fresh` on a clean machine, `keep` once it was installed.
start_mastercontainer() {
  bash "$INSTALL_DIR/bootstrap/mastercontainer.sh" "$1" || exit 1
  say "APS Conecta Gestión $RELEASE_TAG está en marcha."
}

# The rerun replaces or restarts the mastercontainer, so it begins only while nobody else stops or starts the suite, and
# nobody else can (Containers/mastercontainer/suite-back.sh) until this script ends or that mastercontainer goes. The
# night's lock file is there before the night has the suite. A server on its way back to the release before
# stays out of an update whole, whichever mastercontainer a cut left it.
take_suite() {
  local said again="vuelve a ejecutar el instalador. No se modificó nada."
  AIO_DATA="$(docker volume inspect -f '{{.Mountpoint}}' nextcloud_aio_mastercontainer 2>/dev/null || true)/data"
  [ ! -f "${AIO_DATA%/data}/release-before/going-back" ] \
    || die "este servidor está volviendo a la versión anterior. Termina primero con «sudo aps-conecta». Después, $again"
  [ -z "$(docker ps -q --filter 'name=^nextcloud-aio-(borgbackup|watchtower)$' 2>/dev/null || true)" ] \
    || die "hay una copia de seguridad, una restauración o una actualización en curso. Espera a que termine y $again"
  coproc TURN { docker exec --interactive --user www-data nextcloud-aio-mastercontainer bash -c \
    '[ ! -f /mnt/docker-aio-config/data/daily_backup_running ] \
      || { echo "Hay otra tarea en curso: la copia de seguridad y la actualización nocturnas."; exit; }
    source /suite-back.sh && take_suite now "el instalador" || exit
    ! update_under_way || { echo "La suite se está actualizando."; exit; }
    echo held && exec cat' 2>/dev/null || true
    echo held  # no mastercontainer that runs
    cat >/dev/null; }
  read -r said <&"${TURN[0]}"
  [ "$said" = held ] || die "$said Espera a que termine y $again"
}

# An install that did not reach «Listo» goes on in this release: the bundle and the mastercontainer move to it, and the
# Provisionador that starts next carries the wizard on.
move_install() {
  take_suite
  say "Retomando la instalación de APS Conecta Gestión $RELEASE_TAG donde quedó..."
  get_bundle
  start_mastercontainer keep
  systemctl stop aps-provisionador.service >/dev/null 2>&1 || true  # this release's code must be the one that resumes
}

# AIO's normal update, at once: the night's lock file has the mastercontainer's nightly job start a night as soon as it
# starts (Containers/mastercontainer/cron.sh): the backup, the update and the suite's start. The file is made while this
# script has the suite and only that night removes it, so nobody else gets in between, and a power cut leaves the night to
# the server's next start. A night a cut left half way keeps its own file, which says how far it went. Where the cut left no
# mastercontainer, this release's starts.
update_suite() { # <the mastercontainer's image, or empty>
  local night made="" automatic=yes
  take_suite
  night="$AIO_DATA/daily_backup_running"
  { [ -s "$AIO_DATA/daily_backup_time" ] \
      && [ "$(sed -n 2p "$AIO_DATA/daily_backup_time")" != automaticUpdatesAreNotEnabled ]; } || automatic=no
  [ -z "$1" ] || [ "$automatic" = yes ] \
    || die "las actualizaciones automáticas de este servidor están pausadas, o su copia de seguridad diaria está apagada. Quita la pausa en «Administración de la suite» y vuelve a ejecutar el instalador. No se modificó nada."
  get_bundle
  systemctl stop aps-provisionador.service >/dev/null 2>&1 || true
  if [ "$automatic" = yes ] && [ ! -e "$night" ]; then
    made="$night"
    touch "$night"
    chown --reference="$AIO_DATA" "$night"
  fi
  ( if [ -z "$1" ]; then
      start_mastercontainer keep
    else
      docker restart nextcloud-aio-mastercontainer >/dev/null \
        || die "no se pudo reiniciar el contenedor maestro. Revisa el mensaje anterior y vuelve a ejecutar el instalador."
    fi ) || { [ -z "$made" ] || rm -f "$made"; exit 1; }
  [ "$automatic" = no ] \
    || say "Comenzó la actualización de APS Conecta Gestión${INSTALLED:+ $INSTALLED} a la versión vigente: primero se hace la copia de seguridad, y la suite vuelve sola cuando termina. Mientras tanto no estará disponible. Si la versión de este instalador se publicó hace menos de un día, puede llegar recién en una actualización nocturna siguiente."
}

# The Provisionador is a systemd service on the host, with the host's Python: no third image of ours.
# What the Provisionador needs on the host, installed when missing.
need_provisionador_tools() {
  local missing=() c
  for c in python3 openssl qrencode; do command -v "$c" >/dev/null 2>&1 || missing+=("$c"); done
  if [ "${#missing[@]}" -gt 0 ]; then
    command -v apt-get >/dev/null 2>&1 \
      || die "instala ${missing[*]} con el gestor de paquetes de este sistema y vuelve a ejecutar el instalador."
    for c in "${missing[@]}"; do apt_install "$c" "$c"; done
  fi
}

# An uninstall's page left open has the wizard's port, and takes with it the packages that it runs on (uninstall/open.sh).
end_uninstalls_page() { systemctl stop aps-uninstall.service >/dev/null 2>&1 || true; }

# Which ports this server's suite gets (provisionador/ports.py), before its first container and with no page of ours up,
# so what holds a port is another program's. A server that already runs the suite keeps its own.
choose_ports() {
  need_provisionador_tools
  systemctl stop aps-provisionador.service >/dev/null 2>&1 || true
  python3 "$INSTALL_DIR/provisionador/ports.py" \
    || die "no se pudieron elegir los puertos de la suite. Revisa el mensaje anterior y vuelve a ejecutar el instalador."
}

start_provisionador() {
  end_uninstalls_page
  need_provisionador_tools
  cat > /etc/systemd/system/aps-provisionador.service <<EOF
[Unit]
Description=APS Conecta Gestión: Provisionador
After=network-online.target
Wants=network-online.target

[Service]
ExecStart=/usr/bin/python3 $INSTALL_DIR/provisionador/provisionador.py serve
Restart=on-failure

[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  systemctl enable --now aps-provisionador.service >/dev/null 2>&1 \
    || die "no se pudo iniciar el Provisionador. Revisa su registro con: journalctl -u aps-provisionador"
}

# At each boot, «IA» changes a Model that only a graphics card the server lost could hold. Not started here: the
# install's own «IA» step chooses the Model.
enable_model_check() {
  cat > /etc/systemd/system/aps-model.service <<EOF
[Unit]
Description=APS Conecta Gestión: al iniciar el servidor, deja a «IA» con un modelo que puede correr
After=network-online.target docker.service
Wants=network-online.target

[Service]
ExecStart=/usr/bin/python3 $INSTALL_DIR/provisionador/provisionador.py fit-model
Restart=on-failure
RestartSec=60

[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  systemctl enable aps-model.service >/dev/null 2>&1 \
    || die "no se pudo activar la revisión del modelo de «IA» al iniciar el servidor. Revisa: systemctl status aps-model"
}

# «sudo aps-conecta», the repair command: the launcher alone stays on the server; what it runs ships in the
# mastercontainer's image.
install_command() {
  install -m 0755 "$INSTALL_DIR/command/launcher.sh" /usr/local/sbin/aps-conecta
}

# The link carries the wizard's secret: it goes to this console only.
print_link() {
  say ""
  python3 "$INSTALL_DIR/provisionador/provisionador.py" link
}

# What a rerun on an installed server says.
print_installed() {
  print_link
  say "Versión instalada: ${INSTALLED:-$RELEASE_TAG}. Las actualizaciones son automáticas."
}

main() {
  local image="" volume=no held
  [ "$(id -u)" -eq 0 ] \
    || die "ejecuta el instalador como administrador: curl -fsSL $REPO_URL/releases/latest/download/install.sh | sudo bash"
  if [ -z "$RELEASE_TAG" ] || [ -z "$BUNDLE_SHA256" ]; then
    die "este archivo es la copia del repositorio y no trae la suma del paquete. Usa el instalador publicado en $REPO_URL/releases"
  fi
  # an uninstall under way goes on, whatever is asked, and its open page gives another link: also with the suite gone
  if [ -e "$PAGE/removing" ] || { [ "${1:-}" = desinstalar ] && [ -e "$PAGE/uninstall/open.sh" ]; }; then
    exec bash "$PAGE/uninstall/open.sh"
  fi
  # one that was cut goes on too; «Listo» open is one that is done, and the suite may be installed anew
  if [ -d "$HALF_WAY" ] && { [ ! -e "$HALF_WAY/last" ] || [ ! -e "$PAGE" ]; }; then
    exec bash "$HALF_WAY/uninstall/open.sh"
  fi
  if command -v docker >/dev/null 2>&1; then
    # its image names the release it runs: a night updates the server and leaves the bundle as it was
    read -r image INSTALLED <<< "$(docker container inspect \
      -f '{{.Config.Image}} {{index .Config.Labels "org.opencontainers.image.version"}}' nextcloud-aio-mastercontainer 2>/dev/null || true)"
    if [ -z "$image" ] && held_a_release \
        && docker volume inspect nextcloud_aio_mastercontainer >/dev/null 2>&1; then
      volume=yes
      INSTALLED="$(docker image inspect -f '{{index .Config.Labels "org.opencontainers.image.version"}}' "$MASTERCONTAINER:stable" 2>/dev/null || true)"
    fi
  fi
  [ -n "$INSTALLED" ] || INSTALLED="$(cat "$INSTALL_DIR/VERSION" 2>/dev/null || true)"
  if [ "${1:-}" = desinstalar ]; then uninstall "$image"; fi
  case "$image" in
    "" | "$MASTERCONTAINER":*) ;;
    *) die "este servidor ya tiene otra instalación de Nextcloud All-in-One (imagen $image), que el instalador no toca. Elimínala, o usa otro servidor, antes de volver a ejecutar el instalador. No se modificó nada." ;;
  esac
  if before_entrance "$image"; then
    die "este servidor tiene APS Conecta Gestión${INSTALLED:+ $INSTALLED}, que esta versión no puede actualizar. Para tener la versión vigente, instálala en otro servidor. No se modificó nada."
  fi
  if [ "${1:-}" = liberar ]; then
    [ -f "$INSTALL_DIR/command/launcher.sh" ] || die "este servidor no tiene los archivos de APS Conecta Gestión, que «liberar» necesita. Si tiene la suite, ejecuta antes el instalador sin «liberar», que los repone:
  curl -fsSL $REPO_URL/releases/latest/download/install.sh | sudo bash
No se modificó nada."
    exec bash "$INSTALL_DIR/command/launcher.sh" liberar
  fi
  if { [ -n "$image" ] || held_a_release; } && has_terminal; then menu "$image"; fi
  if [ -n "$image" ] || [ "$volume" = yes ]; then
    if later "${INSTALLED:-$RELEASE_TAG}" "$RELEASE_TAG"; then
      if [ -z "$image" ] || [ ! -f "$INSTALL_DIR/provisionador/provisionador.py" ]; then
        die "este servidor tiene APS Conecta Gestión $INSTALLED, una versión más nueva que $RELEASE_TAG. Usa el instalador de la versión vigente:
  curl -fsSL $REPO_URL/releases/latest/download/install.sh | sudo bash
No se modificó nada."
      fi
      if reached_listo; then print_installed; else print_link; fi
      return
    fi
    if [ -z "$image" ] || [ "$INSTALLED" != "$RELEASE_TAG" ]; then
      if reached_listo; then
        update_suite "$image"
        enable_model_check
        install_command
        print_link
        return
      fi
      move_install
    elif [ ! -f "$INSTALL_DIR/provisionador/provisionador.py" ]; then
      fetch_and_verify
      unpack
    fi
  else
    check_host
    held_a_release || begin_install
    fetch_and_verify
    open_bundle
    end_uninstalls_page  # before Docker's packages are recorded, for it may share some with them
    note_new "${SUITE_FOLDERS[@]}"
    note "${SUITE_PATHS[@]}"
    if ! command -v docker >/dev/null 2>&1; then
      install_docker
    elif ! grep -qs '^docker=' "$RECORD"; then
      record docker=present
    fi
    held="$(docker_holds)" \
      || die "Docker no responde en este servidor. Revisa: systemctl status docker. Después, vuelve a ejecutar el instalador."
    IN_DOCKER="$held"
    # without its command, check_host could not ask Docker
    if [ -n "$INSTALLING" ]; then
      ! grep -qx "volume nextcloud_aio_mastercontainer" <<< "$held" \
        || die "$(another_aio "el volumen nextcloud_aio_mastercontainer")."
      ! grep -qx "container nextcloud-aio-mastercontainer" <<< "$held" \
        || die "$(another_aio "el contenedor nextcloud-aio-mastercontainer")."
    fi
    try_entrance
    unpack
    choose_ports
    start_mastercontainer fresh
  fi
  start_provisionador
  enable_model_check
  install_command
  if reached_listo; then print_installed; else print_link; fi
  INSTALLING=""
}

main "$@"
