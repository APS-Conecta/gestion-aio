#!/bin/bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# The release the server ran before the night's update, with the backup made with it: what a server needs to go back to
# both without internet. daily-backup.sh sources it and notes them after each good backup, before anything is replaced,
# and cron.sh, to end an update between nights:
#   release=<the mastercontainer's version>
#   backup=<the backup's name in the repository>
#   updating=yes  from here until the suite answers after a night that ran the update, or, on other images than these,
#                 between nights or before a later night's backup
#   image=<container> <the image as the container names it> <image id>   one per container of the suite
# Beside it, the release that failed on this server, which the night does not install again: its mastercontainer image's
# digest in the registry (sha256:…), one per line when the image has several. The repair command writes it when it goes
# back to the release before (aps/command/go-back.sh); the night only reads it, and removes it once the channel names a
# newer release. And the history, a line for each time the server went back, which outlives the suite's data:
#   <seconds since 1970> <the failed release> <the release before> <its backup's name> <the safety copy's name, if made>
# And the nights whose update waited because the backup failed: the seconds since 1970 of each, the last 50 alone.
# And the last night, for the suite app's check after it: the seconds since 1970 of its end and what its update left
# (update_left), nothing when it had none: updates paused, or held back.
# And who else has 443 and 80 of this server, as it said at the install and in the last night, for the suite app: a line
# for each port, with who has it, if the server tells its name (aps/provisionador/others.py).
# A backup does not carry this folder and a restore leaves it (aps/images/borgbackup/Dockerfile).
RECORD=/mnt/docker-aio-config/release-before/record
FAILED=/mnt/docker-aio-config/release-before/failed
HISTORY=/mnt/docker-aio-config/release-before/history
HELD_BACK=/mnt/docker-aio-config/release-before/held-back
NIGHT=/mnt/docker-aio-config/release-before/night
OTHERS=/mnt/docker-aio-config/release-before/others
CONFIGURATION=/mnt/docker-aio-config/data/configuration.json
KEPT_CONFIGURATION=/mnt/docker-aio-config/release-before/configuration.json # AIO's, while the command goes back
ARCHIVES=/mnt/docker-aio-config/data/backup_archives.list # Borg's own list, oldest first (Containers/borgbackup/start.sh)
KEPT="release-before" # the tag that keeps an image, in its own repository, where its digest finds it too
HOLDER="aps-conecta-$KEPT" # never started: Watchtower removes the mastercontainer's old image unless a container has it
VENDOR=org.opencontainers.image.vendor
ROOM_GB=5 # AIO's own low-space threshold (php/src/Cron/CheckFreeDiskSpace.php)

write_whole() { # <file>: the lines on stdin, or nothing at all
  mkdir -p "${1%/*}" && cat > "$1.new" && sync "$1.new" && mv "$1.new" "$1" && sync "${1%/*}"
}
write_record() { write_whole "$RECORD"; }
note_history() { # <line>, once
  grep -qsxF "$1" "$HISTORY" || { cat "$HISTORY" 2> /dev/null; echo "$1"; } | write_whole "$HISTORY"
}
note_held_back() {
  { tail -n 49 "$HELD_BACK" 2> /dev/null; date +%s; } | write_whole "$HELD_BACK"
}
note_night() { # <what its update left>
  echo "$(date +%s) $1" | write_whole "$NIGHT"
}
note_others() { # what cannot be asked now stays as it was
  local others
  if others="$(timeout 100 /aps/on-server.sh ../provisionador/others.py < /dev/null)"; then
    write_whole "$OTHERS" <<< "$others"
  else
    echo "The server did not say who else has 443 and 80."
  fi
}
recorded() { sed -n "s/^$1=//p" "$RECORD" 2> /dev/null; }

suite_images() { # the image= lines of the containers there are, stopped or not
  docker ps --all --filter 'name=^nextcloud-aio-' --format '{{.Names}}' | sort \
    | xargs -r docker container inspect --format 'image={{slice .Name 1}} {{.Config.Image}} {{.Image}}'
}
updated_last() { # of the image= lines on stdin, those of containers whose image changes with the suite's own update alone
  grep '^image=' | grep -vE '^image=nextcloud-aio-(mastercontainer|borgbackup|watchtower|domaincheck) '
}
on_recorded_images() { [ "$(suite_images | updated_last)" = "$(updated_last < "$RECORD")" ]; }

keep_image() { # <the image as its container names it> <image id>
  local repository="${1%%@*}"
  [[ "${repository##*/}" != *:* ]] || repository="${repository%:*}"
  docker tag "$2" "$repository:$KEPT-$(cut -c 8-19 <<< "$2")"
}

# Removes the suite's images that no container has and the record does not name. AIO's own prune leaves them all where
# Docker keeps its images in containerd: there an image pulled by its digest is not a dangling one.
drop_images() {
  local needed unused
  needed="$(docker ps --all --quiet | xargs -r docker container inspect --format '{{.Image}}')" && [ -n "$needed" ] || return 0
  needed+=$'\n'"$(recorded image | sed 's/.* //')"
  unused="$({
    docker image ls --no-trunc --quiet --filter "label=$VENDOR=Nextcloud"
    docker image ls --no-trunc --format '{{.ID}} {{.Tag}}' | sed -n "s/ $KEPT-.*//p"
  } | sort -u | grep -vxF "$needed")"
  [ -z "$unused" ] || xargs docker image rm --force <<< "$unused"
}

# After tonight's good backup. When it cannot, the record it has stays true: its images stay too.
note_release() {
  local backup images release name reference id unfinished updating="$AUTOMATIC_UPDATES"
  backup="$(tail -n 1 "$ARCHIVES")"
  backup="${backup%%,*}"
  images="$(suite_images)"
  id="$(sed -n 's/^image=nextcloud-aio-mastercontainer .* //p' <<< "$images")"
  [[ "$backup" == *-nextcloud-aio ]] && [ -n "$id" ] || return 1
  release="$(docker image inspect --format '{{index .Config.Labels "org.opencontainers.image.version"}}' "$id")"
  unfinished="$(recorded updating)"
  if [ -n "$unfinished" ]; then
    # The mastercontainer may be the new release's already. A suite on the recorded images still ran that release, and
    # tonight's backup is the one to go back to. Any other may have data that release cannot read: the way back stays the
    # backup from before the update, while there is one.
    if on_recorded_images; then
      updating=1 # with tonight's update paused too
      release="$(recorded release)"
      images="$(grep '^image=' "$RECORD")"
    elif grep -qF "$(recorded backup)," "$ARCHIVES"; then
      echo "The last update did not end: the record keeps the release and the backup from before it."
      return 0
    fi
  fi
  while read -r name reference id; do
    keep_image "$reference" "$id" || return 1
    if [ "$name" = image=nextcloud-aio-mastercontainer ]; then
      docker rm --force "$HOLDER" &> /dev/null
      docker create --pull never --name "$HOLDER" "$id" > /dev/null || return 1
    fi
  done <<< "$images"
  {
    printf 'release=%s\nbackup=%s\n' "$release" "$backup"
    [ "$updating" != 1 ] || echo updating=yes
    echo "$images"
  } | write_record || return 1
  # after an unfinished update, the new release's images are here already, and internet may not be
  [ -n "$unfinished" ] || drop_images
}

# Into the caller's `id` and `channel`: the image the mastercontainer runs, and the digest the registry has for its channel.
read_channel() {
  local image
  read -r image id <<< "$(docker container inspect --format '{{.Config.Image}} {{.Image}}' nextcloud-aio-mastercontainer)"
  channel="$(timeout 60 su-exec www-data php "$CRON/ChannelDigest.php" "${image%:*}" "${image##*:}")"
}
runs_channel() { docker image inspect --format '{{.RepoDigests}}' "$id" | grep -qF "@$channel"; }

# What the mastercontainer's update left: `current`, `behind` a newer release the channel names, whose image could not be
# downloaded, or `unread`, when the registry does not say what the channel names.
update_left() {
  local id channel
  if ! read_channel; then echo unread; elif runs_channel; then echo current; else echo behind; fi
}

# Whether tonight's update would install the release that failed here, as it may when the channel cannot be read. The
# channel never moves back (ADR 0007), so any other release it names is newer, and the mark goes; but not when it names
# the one this server runs, which updates nothing.
failed_release_next() {
  local id channel
  [ -e "$FAILED" ] || return 1
  read_channel || return 0
  ! grep -qxF "$channel" "$FAILED" || return 0
  runs_channel || rm -f "$FAILED"
  return 1
}

update_ended() { # the suite answers after its update
  [ -z "$(recorded updating)" ] || sed '/^updating=/d' "$RECORD" | write_record
}
# A suite the last update left down, and which answers by now on that update's images, has ended it.
end_update_when_back() {
  if [ -n "$(recorded updating)" ] && ! on_recorded_images && read_suite && suite_answers; then update_ended; fi
}

# Before the backup: with little room on the system disk the release before goes, or no backup would be good again.
make_room() {
  [ "$(df -Pk "${ARCHIVES%/*}" | awk 'NR == 2 {print int($4 / 1048576)}')" -lt "$ROOM_GB" ] || return 0
  echo "Less than $ROOM_GB GB free: removing the images the suite does not need..."
  if [ -z "$(recorded updating)" ]; then
    rm -f "$RECORD"
    docker rm --force "$HOLDER" &> /dev/null
  fi
  drop_images
}
