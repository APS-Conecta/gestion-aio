#!/bin/bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# A container that AIO gave the server's graphics card does not start once the card, or its driver, is gone, and Docker
# tries only once at boot, before it answers anybody. AIO then makes the suite's containers again, without the card
# (DockerActionManager::StartContainer).
# shellcheck source=Containers/mastercontainer/suite-back.sh
source /suite-back.sh # CRON, NIGHT_LOCK and take_suite

# a mastercontainer just made is no boot: the wizard or AIO's night made it, and starts the suite, or a boot that gives
# «IA» a new card did, with the suite up (aps/provisionador/steps/local_ai.py)
[ -e /made ] || { touch /made; exit 0; }
# who held it may have made the containers again, and then none is left to mend
take_suite wait "el arranque del servidor" || exit 0
docker ps --all --quiet --filter name=nextcloud-aio- --filter status=created --filter status=exited \
  | xargs -r docker inspect --format \
    '{{if .State.Error}}{{range .HostConfig.DeviceRequests}}{{.Driver}} {{end}}{{range .HostConfig.Devices}}{{.PathOnHost}} {{end}}{{end}}' \
  | grep -qwE 'nvidia|/dev/dri' || exit 0
echo "A container could not start with the server's graphics card. Starting the suite again without it..."
su-exec www-data php "$CRON/StopContainers.php"
# a night cut short waits for Apache, which waits for Nextcloud: once stopped, it goes on and starts the suite itself
[ -f "$NIGHT_LOCK" ] || su-exec www-data php "$CRON/StartContainers.php"
