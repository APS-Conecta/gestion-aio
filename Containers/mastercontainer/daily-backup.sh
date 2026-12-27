#!/bin/bash

if [ "$AIO_LOG_LEVEL" = 'debug' ]; then
    set -x
fi

echo "Daily backup script has started"

# shellcheck source=Containers/mastercontainer/suite-back.sh
source /suite-back.sh # APS: how the suite comes back after the night, and what the maintenance page says meanwhile
# shellcheck source=Containers/mastercontainer/release-before.sh
source /release-before.sh # APS: the release and the backup from before the update

# Check if initial configuration has been done, otherwise this script should do nothing.
CONFIG_FILE=/mnt/docker-aio-config/data/configuration.json
if ! [ -f "$CONFIG_FILE" ] || (! grep -q "wasStartButtonClicked.*1" "$CONFIG_FILE" && ! grep -q "wasStartButtonClicked.*true" "$CONFIG_FILE"); then
    echo "Initial configuration via AIO interface not done yet. Exiting..."
    exit 0
fi

# Exit early if the backup container is currently running a restore
if docker ps --format "{{.Names}}" | grep -q "^nextcloud-aio-borgbackup$"; then
    if grep -q '"backup-mode".*"restore"' "$CONFIG_FILE"; then
        echo "Backup container is running in restore mode. Exiting to not interrupt the restore..."
        rm -f "/mnt/docker-aio-config/data/daily_backup_running"
        exit 0
    fi
fi

# Daily backup and backup check cannot be run at the same time
if [ "$DAILY_BACKUP" = 1 ] && [ "$CHECK_BACKUP" = 1 ]; then
    echo "Daily backup and backup check cannot be run at the same time. Exiting..."
    exit 1
fi

# Delete all active sessions and create a lock file
# But don't kick out the user if the mastercontainer was just updated since we block the interface either way with the lock file
if [ "$LOCK_FILE_PRESENT" = 0 ] || ! [ -f "/mnt/docker-aio-config/data/daily_backup_running" ]; then
    find "/mnt/docker-aio-config/session/" -mindepth 1 -delete
fi
# APS: the mastercontainer's update, which follows a good backup, recreates the mastercontainer, and the new one runs
# this script again: the lock file, written within the hour, says tonight's backup is made
BACKED_UP=0
if [ "$LOCK_FILE_PRESENT" = 1 ] && [ -n "$(find "/mnt/docker-aio-config/data/" -name daily_backup_running -mmin -60)" ] \
    && grep -qx backed-up "/mnt/docker-aio-config/data/daily_backup_running"; then
    BACKED_UP=1
fi
# APS: and it says whether the night restarted the suite already, which it does once
RESTARTED=''
if [ "$LOCK_FILE_PRESENT" = 1 ] && grep -qsx restarted "/mnt/docker-aio-config/data/daily_backup_running"; then
    RESTARTED=1
fi
su-exec www-data touch "/mnt/docker-aio-config/data/daily_backup_running"
if [ "$BACKED_UP" != 1 ]; then
    echo "${RESTARTED:+restarted}" > "/mnt/docker-aio-config/data/daily_backup_running"
fi

# APS: each wait for a suite that does not answer ends after an hour, so that the backups go on. While Nextcloud updates
# itself it ends after six: an update cut halfway leaves the apps off, or a Nextcloud that does not start again
WAITS=120
hour_over() { # <container>: whether this wait for it, 30 seconds each, is one too many
    WAITS=$((WAITS - 1))
    [ "$WAITS" -lt 0 ] || return 1
    [ "$WAITS" -lt -600 ] || ! nextcloud_updates || return 1
    echo "$1 did not answer in time. Going on without it..."
}

# Check if apache is running/stopped, watchtower is stopped and backupcontainer is stopped
LOCAL_APACHE_PORT="$(docker inspect nextcloud-aio-apache --format "{{.Config.Env}}" | grep -o 'APACHE_PORT=[0-9]\+' | grep -o '[0-9]\+' | head -1)"
if [ -z "$LOCAL_APACHE_PORT" ]; then
    echo "APACHE_PORT is not set which is not expected..."
else
    # Connect mastercontainer to nextcloud-aio network to make sure that nextcloud-aio-apache is reachable
    # Prevent issues like https://github.com/nextcloud/all-in-one/discussions/5222
    docker network connect nextcloud-aio nextcloud-aio-mastercontainer &>/dev/null

    # Wait for apache to start
    while docker ps --format "{{.Names}}" | grep -q "^nextcloud-aio-apache$" && ! nc -z nextcloud-aio-apache "$LOCAL_APACHE_PORT" && ! hour_over nextcloud-aio-apache; do
        echo "Waiting for apache to become available"
        sleep 30
    done
fi
# APS: lost-card.sh, after a boot, the repair command, AIO's page and the installer stop and start the suite too: the
# night goes on when they are done, and they leave the suite to it; no night while the command goes back to the release
# before. Ahead of the next two waits: the page leaves the suite once its container has started, and the night waits for
# that one too
if ! take_suite wait "$NIGHTLY"; then
    echo "The server is going back to the release before its last update. Exiting..."
    rm -f "/mnt/docker-aio-config/data/daily_backup_running"
    exit 0
fi
while docker ps --format "{{.Names}}" | grep -q "^nextcloud-aio-watchtower$"; do
    echo "Waiting for watchtower to stop"
    sleep 30
done
while docker ps --format "{{.Names}}" | grep -q "^nextcloud-aio-borgbackup$"; do
    echo "Waiting for borgbackup to stop"
    sleep 30
done

# APS: the night that goes on in a new mastercontainer began when the first one said
if [ "$CHECK_BACKUP" != 1 ] && { [ "$BACKED_UP" != 1 ] || [ ! -f "$NIGHT_STATE" ]; }; then
    tell_page night
fi

# APS: no update to a release that failed on this server (release-before.sh): the suite comes back on the images it ran before, and Nextcloud
# updates its apps as on any night
export UPDATE_HELD_BACK=''
if [ "$AUTOMATIC_UPDATES" = 1 ] && failed_release_next; then
    echo "The channel names the release that failed on this server, or cannot be read: tonight's update is held back."
    UPDATE_HELD_BACK="failed-release"
    AUTOMATIC_UPDATES=0
    START_CONTAINERS=1
fi

# Execute the backup itself and some related tasks (also stops the containers)
export BACKUP_FAILED=''
if [ "$DAILY_BACKUP" = 1 ] && [ "$BACKED_UP" != 1 ]; then
    end_update_when_back # APS
    make_room # APS
    echo "Creating daily backup..."
    SUITE_STOPPED=1 # APS
    su-exec www-data php /var/www/docker-aio/php/src/Cron/CreateBackup.php || { BACKUP_FAILED=1; SUITE_STOPPED=''; }
    if ! docker ps --format "{{.Names}}" | grep -q "^nextcloud-aio-borgbackup$"; then
        echo "Something seems to be wrong: the borg container should be started at this step."
    fi
    while docker ps --format "{{.Names}}" | grep -q "^nextcloud-aio-borgbackup$"; do
        echo "Waiting for backup container to stop"
        sleep 30
    done
    if [ "$(docker inspect nextcloud-aio-borgbackup --format "{{.State.ExitCode}}")" != 0 ]; then
        BACKUP_FAILED=1
    fi
    if [ -z "$BACKUP_FAILED" ]; then
        note_release || echo "The release before tonight's update could not be noted."
        echo backed-up >> "/mnt/docker-aio-config/data/daily_backup_running"
    fi
    # APS: the backup stopped the suite, by the switches it ran with; it starts by the ones chosen in its administration.
    # A step that failed may have left a container running, which no later stop would reach with its switch off
    { [ -n "$SUITE_STOPPED" ] && su-exec www-data php /var/www/docker-aio/php/src/Cron/ApplyComponents.php; } \
        || echo "The components chosen could not be turned on or off tonight: they wait for the next night."
fi

# APS: no update without tonight's good backup: the suite comes back on the images it ran before, the mastercontainer's
# own included. Without the lock file Nextcloud starts with its apps' updates off.
if [ -n "$BACKUP_FAILED" ] && { [ "$AUTOMATIC_UPDATES" = 1 ] || [ -n "$UPDATE_HELD_BACK" ]; }; then
    echo "The backup failed: tonight's update is held back."
    UPDATE_HELD_BACK="${UPDATE_HELD_BACK:-1}"
    AUTOMATIC_UPDATES=0
    START_CONTAINERS=1
    rm -f "/mnt/docker-aio-config/data/daily_backup_running"
fi

# Update the mastercontainer
if [ "$AUTOMATIC_UPDATES" = 1 ]; then
    echo "Starting mastercontainer update..." 
    echo "(The script might get exited due to that. In order to update all the other containers correctly, you need to run this script with the same settings a second time.)"
    su-exec www-data php /var/www/docker-aio/php/src/Cron/UpdateMastercontainer.php
fi

# Wait for watchtower to stop
if [ "$AUTOMATIC_UPDATES" = 1 ]; then
    if ! docker ps --format "{{.Names}}" | grep -q "^nextcloud-aio-watchtower$"; then
        echo "Something seems to be wrong: Watchtower should be started at this step."
    fi
    while docker ps --format "{{.Names}}" | grep -q "^nextcloud-aio-watchtower$"; do
        echo "Waiting for watchtower to stop"
        sleep 30
    done
    UPDATE_LEFT="$(update_left)" # APS
fi

# Update container images to reduce downtime later on
if [ "$AUTOMATIC_UPDATES" = 1 ]; then
    echo "Updating container images..."
    su-exec www-data php /var/www/docker-aio/php/src/Cron/PullContainerImages.php
fi

# Stop containers if required
# APS: the backup, which stops them, was the old mastercontainer's: a Caddy whose image changed is still up. Once the
# night started the suite, a mastercontainer that starts again leaves it running
# shellcheck disable=SC2235
if [ "$CHECK_BACKUP" != 1 ] && ([ "$DAILY_BACKUP" != 1 ] || [ "$STOP_CONTAINERS" = 1 ] || { [ "$BACKED_UP" = 1 ] && ! grep -qsx started "$NIGHT_LOCK"; }); then
    echo "Stopping containers..."
    su-exec www-data php /var/www/docker-aio/php/src/Cron/StopContainers.php
fi

# Execute backup check
if [ "$CHECK_BACKUP" = 1 ]; then
    echo "Starting backup check..."
    su-exec www-data php /var/www/docker-aio/php/src/Cron/CheckBackup.php
fi

# APS: up to v1.4.0 a timer of the server updated the store's apps, which the suite app does in the release this night
# starts: the timer goes first, with its run that waits for the suite, so no night has two updates or none. The one
# command (aps/bootstrap/install.sh) removes it as well
remove_apps_timer() {
    docker run --rm --pull never --no-healthcheck --network none --privileged --pid host --entrypoint nsenter \
        "$(docker container inspect --format "{{.Image}}" nextcloud-aio-mastercontainer)" -t 1 -m -- sh -c \
        'systemctl disable --now aps-apps.timer; systemctl stop aps-apps.service; rm -f /etc/systemd/system/aps-apps.service /etc/systemd/system/aps-apps.timer; systemctl daemon-reload' \
        &>/dev/null || echo "The server's timer for the store's apps could not be removed."
}

# Start and/or update containers
start_containers() {
    if [ "$AUTOMATIC_UPDATES" = 1 ]; then
        remove_apps_timer # APS
        echo "Starting and updating containers..."
        su-exec www-data php /var/www/docker-aio/php/src/Cron/StartAndUpdateContainers.php
    else
        echo "Starting containers without updating them..."
        # APS: a mastercontainer that is already newer than the suite names images this server does not have yet
        su-exec www-data php /var/www/docker-aio/php/src/Cron/StartContainers.php \
            || { UPDATE_HELD_BACK=''; su-exec www-data php /var/www/docker-aio/php/src/Cron/StartAndUpdateContainers.php; }
    fi
}
# APS: the suite is asked until it answers, and restarted once when it does not
SUITE_DOWN=''
if [ "$AUTOMATIC_UPDATES" = 1 ] || [ "$START_CONTAINERS" = 1 ]; then
    [ ! -f "$NIGHT_LOCK" ] || echo started >> "$NIGHT_LOCK"
    start_containers
    [ "$UPDATE_HELD_BACK" != 1 ] || note_held_back # APS
    if ! bring_back; then
        SUITE_DOWN=1
    elif [ "$AUTOMATIC_UPDATES" = 1 ]; then
        update_ended
    fi
elif [ "$CHECK_BACKUP" != 1 ]; then
    clear_page
fi

# APS: the suite app checks the suite once it reads that a night ended
[ "$DAILY_BACKUP" != 1 ] || note_night "${UPDATE_LEFT:-}"

# Delete the lock file
rm -f "/mnt/docker-aio-config/data/daily_backup_running"
flock -u 8 # APS: the night starts nothing more, so the repair command may (take_suite)

# Send backup notification
# shellcheck disable=SC2235
if [ "$DAILY_BACKUP" = 1 ] && ([ "$AUTOMATIC_UPDATES" = 1 ] || [ "$START_CONTAINERS" = 1 ]); then
    # Wait for the nextcloud container to start and send if the backup was successful
    if ! docker ps --format "{{.Names}}" | grep -q "^nextcloud-aio-nextcloud$"; then
        echo "Something seems to be wrong: Nextcloud should be started at this step."
    else
        WAITS=120
        while [ -z "$SUITE_DOWN" ] && docker ps --format "{{.Names}}" | grep -q "^nextcloud-aio-nextcloud$" && ! nc -z nextcloud-aio-nextcloud 9000 && ! hour_over nextcloud-aio-nextcloud; do
            echo "Waiting for the Nextcloud container to start"
            sleep 30
            if [ "$(docker inspect nextcloud-aio-nextcloud --format "{{.State.Restarting}}")" = "true" ]; then
                echo "Nextcloud container restarting. Skipping this check!"
                break
            fi
        done
    fi
    echo "Sending backup notification..."
    su-exec www-data php /var/www/docker-aio/php/src/Cron/BackupNotification.php
fi

echo "Daily backup script has finished"
