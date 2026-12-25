#!/bin/bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# A container that AIO gave the server's graphics card does not start once the card, or its driver, is gone, and Docker
# tries only once at boot, before it answers anybody. AIO then makes the suite's containers again, without the card
# (DockerActionManager::StartContainer).
CRON=/var/www/docker-aio/php/src/Cron
NIGHT=/mnt/docker-aio-config/data/daily_backup_running

# a mastercontainer just made is no boot: the wizard or AIO's night made it, and starts the suite
[ -e /made ] || { touch /made; exit 0; }
docker ps --all --quiet --filter name=nextcloud-aio- --filter status=created --filter status=exited \
  | xargs -r docker inspect --format \
    '{{if .State.Error}}{{range .HostConfig.DeviceRequests}}{{.Driver}} {{end}}{{range .HostConfig.Devices}}{{.PathOnHost}} {{end}}{{end}}' \
  | grep -qwE 'nvidia|/dev/dri' || exit 0
echo "A container could not start with the server's graphics card. Starting the suite again without it..."
su-exec www-data php "$CRON/StopContainers.php"
# a night cut short waits for Apache, which waits for Nextcloud: once stopped, it goes on and starts the suite itself
[ -f "$NIGHT" ] || su-exec www-data php "$CRON/StartContainers.php"
