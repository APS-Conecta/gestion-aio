#!/bin/bash

if [ "$AIO_LOG_LEVEL" = 'debug' ]; then
    set -x
fi

# shellcheck source=Containers/mastercontainer/suite-back.sh
source /suite-back.sh # APS: the maintenance page's state
# shellcheck source=Containers/mastercontainer/release-before.sh
source /release-before.sh # APS: the update that has not ended

while true; do
    if [ -f "/mnt/docker-aio-config/data/daily_backup_time" ]; then
        set -x
        BACKUP_TIME="$(head -1 "/mnt/docker-aio-config/data/daily_backup_time")"
        export BACKUP_TIME
        export DAILY_BACKUP=1
        if [ "$(sed -n '3p' "/mnt/docker-aio-config/data/daily_backup_time")" != 'successNotificationsAreNotEnabled' ]; then
            export SEND_SUCCESS_NOTIFICATIONS=1
        else
            export SEND_SUCCESS_NOTIFICATIONS=0
        fi
        if [ "$AIO_LOG_LEVEL" != 'debug' ]; then
            set +x
        fi
        if [ -f "/mnt/docker-aio-config/data/daily_backup_running" ]; then
            export LOCK_FILE_PRESENT=1
        else
            export LOCK_FILE_PRESENT=0
        fi
    else
        export BACKUP_TIME="04:00"
        export DAILY_BACKUP=0
        export LOCK_FILE_PRESENT=0
    fi

    # Allow to continue directly if e.g. the mastercontainer was updated. Otherwise wait for the next execution
    if [ "$LOCK_FILE_PRESENT" = 0 ]; then
        while [ "$(date +%H:%M)" != "$BACKUP_TIME" ]; do 
            clear_page_when_back # APS: somebody repaired the suite since the night
            [ -f "$NIGHT_LOCK" ] || end_update_when_back # APS
            sleep 30
        done
    fi

    if [ "$DAILY_BACKUP" = 1 ]; then
        # APS: read now, not a day ahead: updates paused or resumed in the day are so tonight. Without the file, which
        # goes when the daily backup is turned off, AIO's automatic updates are off
        if [ -s "/mnt/docker-aio-config/data/daily_backup_time" ] && [ "$(sed -n '2p' "/mnt/docker-aio-config/data/daily_backup_time")" != 'automaticUpdatesAreNotEnabled' ]; then
            export AUTOMATIC_UPDATES=1
        else
            export AUTOMATIC_UPDATES=0
            export START_CONTAINERS=1
        fi
        bash /daily-backup.sh
    fi

    # Make sure to delete the lock file always
    rm -f "/mnt/docker-aio-config/data/daily_backup_running"

    # Check for updates and send notification if yes on saturdays
    # APS: neither notice offers the release that failed on this server; the night's says it was skipped
    if [ "$(date +%u)" = 6 ] && ! failed_release_next; then
        su-exec www-data php /var/www/docker-aio/php/src/Cron/UpdateNotification.php
    fi

    # Check if AIO is outdated
    failed_release_next || su-exec www-data php /var/www/docker-aio/php/src/Cron/OutdatedNotification.php

    # Remove sessions older than 24h
    find "/mnt/docker-aio-config/session/" -mindepth 1 -mmin +1440 -delete

    # Remove nextcloud-aio-domaincheck container
    if su-exec www-data docker ps --format "{{.Names}}" --filter "status=exited" | grep -q "^nextcloud-aio-domaincheck$"; then
        su-exec www-data docker container remove nextcloud-aio-domaincheck
    fi

    # Remove dangling images (support both deprecated label-schema and OCI standard vendor label)
    su-exec www-data docker image prune --filter "label=org.label-schema.vendor=Nextcloud" --force
    su-exec www-data docker image prune --filter "label=org.opencontainers.image.vendor=Nextcloud" --force

    # Check for available free space
    su-exec www-data php /var/www/docker-aio/php/src/Cron/CheckFreeDiskSpace.php

    # Remove mastercontainer from default bridge network
    if su-exec www-data docker inspect nextcloud-aio-mastercontainer  --format "{{.NetworkSettings.Networks}}" | grep -q "bridge"; then
        su-exec www-data docker network disconnect bridge nextcloud-aio-mastercontainer
    fi

    # Wait 60s so that the whole loop will not be executed again
    sleep 60
done
