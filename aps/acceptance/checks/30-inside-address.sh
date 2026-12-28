#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# The name's address record holds the server's inside address and follows a change: the address container is
# running, the host has no address timer, and the claim's credential is in no log of the containers that hold it.
# Restarted here, the container publishes the new address through the name service at
# once, and apsconecta.cl's own nameserver answers it. Stopped, «Vista general» warns an administrator. From inside the suite's containers, HTTPS to the name reaches
# the suite even while the host drops what its containers send it.
set -euo pipefail
name="$("$MACHINE" 'sudo docker exec nextcloud-aio-mastercontainer cat /mnt/docker-aio-config/data/configuration.json' | jq -r '.domain // empty')"
[ -n "$name" ] || { echo "the suite has no name: «Dirección» claimed none" >&2; exit 1; }
moved=192.168.77.11
ns="$(dig +short NS apsconecta.cl | head -n 1)"
record() { # <address>: the zone's nameserver answers it for the name within two minutes
  local answer
  for _ in $(seq 24); do
    answer="$(dig +short A "$name" "@$ns")"
    [ "$answer" = "$1" ] && { echo "$name holds $1"; return 0; }
    sleep 5
  done
  echo "$name holds ${answer:-nothing}, not $1" >&2
  return 1
}
update() { "$MACHINE" 'sudo docker restart nextcloud-aio-address > /dev/null'; }

"$MACHINE" sudo bash -s << 'CONTAINER'
set -euo pipefail
[ "$(docker inspect --format '{{.State.Running}}' nextcloud-aio-address)" = true ] \
  || { echo "the address container is not running" >&2; exit 1; }
if systemctl list-unit-files --no-legend 'aps-address.*' | grep -q .; then
  echo "the host still has an address timer" >&2
  exit 1
fi
password="$(python3 -c 'import json; print(json.load(open("/var/lib/aps-conecta/name-service.json"))["password"])')"
for container in address caddy mastercontainer; do
  # the whole log read, for a grep that stops at a match fails the pipe
  if docker logs "nextcloud-aio-$container" 2>&1 | grep -Ff <(printf '%s\n' "$password") > /dev/null; then
    echo "the $container container logged the claim's credential" >&2
    exit 1
  fi
done
echo "the address container runs, the host has no address timer, and the claim's credential is in no log"
CONTAINER
record "$ADDRESS"
# shellcheck disable=SC2016 # expands on the machine
"$MACHINE" sudo bash -s "$ADDRESS" "$moved" << 'MOVE'
set -euo pipefail
route="$(ip -4 route show default | sed -n 1p)"
echo "$route" > /run/aps-default-route
dev="$(awk '{for (i = 1; i < NF; i++) if ($i == "dev") print $(i + 1)}' <<< "$route")"
ip address add "$2/24" dev "$dev"
# shellcheck disable=SC2086 # the route's words
ip route replace ${route/ src $1/} src "$2"
MOVE
update
record "$moved"
# shellcheck disable=SC2016 # expands on the machine
"$MACHINE" sudo bash -s "$moved" << 'BACK'
set -euo pipefail
route="$(cat /run/aps-default-route)"
dev="$(awk '{for (i = 1; i < NF; i++) if ($i == "dev") print $(i + 1)}' <<< "$route")"
# shellcheck disable=SC2086 # the route's words
ip route replace $route
ip address del "$1/24" dev "$dev"
rm /run/aps-default-route
BACK
update
record "$ADDRESS"
"$MACHINE" 'sudo docker stop nextcloud-aio-address > /dev/null'
# setupchecks fails when any of Nextcloud's own checks warns
told="$("$MACHINE" 'sudo docker exec --user www-data nextcloud-aio-nextcloud php occ setupchecks --output=json || true' \
  | jq -r '.system["OCA\\ApsSuite\\SetupChecks\\Address"] | .severity + ": " + .description')"
"$MACHINE" 'sudo docker start nextcloud-aio-address > /dev/null'
[[ "$told" == "warning: "* ]] || { echo "«Vista general» says of a stopped address container: $told" >&2; exit 1; }
echo "with the address container stopped, «Vista general» gives a $told"

# A test build's certificate verifies against the staging roots, handed to Nextcloud's container here; a release's
# against the container's own system roots.
roots=()
if [[ "$TAG" == v0.0.0-ci.* ]]; then
  "$MACHINE" "sudo docker exec -i nextcloud-aio-nextcloud sh -c 'cat > /tmp/letsencrypt-staging-roots.pem'" \
    < aps/acceptance/letsencrypt-staging-roots.pem
  roots=(--cacert /tmp/letsencrypt-staging-roots.pem)
fi
# shellcheck disable=SC2016 # expands on the machine
"$MACHINE" sudo bash -s "$ADDRESS" "$name" "${roots[@]}" << 'DROP'
set -euo pipefail
rule=(PREROUTING -i aps-suite -m addrtype --dst-type LOCAL -j DROP)
iptables -t raw -I "${rule[@]}"
trap 'iptables -t raw -D "${rule[@]}"' EXIT
if docker exec nextcloud-aio-nextcloud curl --silent --insecure --max-time 10 --output /dev/null "https://$1/"; then
  echo "the host still answers its containers at $1" >&2
  exit 1
fi
echo "the host drops what its containers send it; from inside Nextcloud, https://$2/status.php answers:"
docker exec nextcloud-aio-nextcloud curl --fail --silent --show-error --max-time 20 "${@:3}" "https://$2/status.php"
DROP
