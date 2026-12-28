# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# The thin Nextcloud image: upstream v14.4.3's Nextcloud image without AIO's one-click 100-user cap,
# with the Nextcloud release NEXTCLOUD_VERSION names in place of the one it holds,
# with AIO's notifications and admin section in Spanish, Nextcloud's maintenance window at night, an
# antivirus that deletes infected files, no Saturday update of every app, a second TaskProcessing worker beside
# AIO's own, a cron that leaves the tasks to the workers, our own and fork apps at the tags aps/pins.json pins, the
# theme's browser texts rebuilt once the apps are installed and updated, Nextcloud's default for
# allow_local_remote_servers, and no update of a store app at a start while the updates are paused.
# The cap is the block between upstream's "AIO one-click settings" markers in /entrypoint.sh and the
# one-click keys of the image's aio.config.php; the build fails if any of it is left. Its start no longer
# turns the support app back on, which the Suite app's theme step (aps/suite/lib/Steps/0012-theme.php) turns off.
# The first stage builds the Suite app's page (aps/suite/src) from its lockfile; the image takes its js folder alone.
FROM node:24.24.0-alpine@sha256:deb5d6677935319519001805859a80efb24b45a7e9e291f574809f3b938eba6f AS suite-page
WORKDIR /suite
ENV NODE_OPTIONS=--max-old-space-size=1024
COPY --from=suite package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY --from=suite vite.config.js ./
COPY --from=suite src src
RUN npm run build

FROM ghcr.io/nextcloud-releases/aio-nextcloud:20261029_150718@sha256:4e955a9bd3e34d66dd2cd7a30ad0c21559848fa3b9d6304b065c5a1253dbd2ac

# The Nextcloud version the suite ships, which the gates read here. It comes first, so every other step edits the new
# code, and only if its signature verifies with Nextcloud's release key, whose fingerprint upstream's Dockerfile pins
# too; the key, https://nextcloud.com/nextcloud.asc, is in the repo, so no build asks a key server.
ENV NEXTCLOUD_VERSION=34.0.7
COPY server-release.sh nextcloud.asc /tmp/
RUN set -eux; \
    /tmp/server-release.sh "$NEXTCLOUD_VERSION" /tmp/nextcloud.asc 28806A878AE423A28372792ED75899B9A724937A /usr/src/nextcloud; \
    chown -hR --from=root www-data:root /usr/src/nextcloud; \
    rm /tmp/server-release.sh /tmp/nextcloud.asc

RUN set -eux; \
    sed -i '/^# AIO one-click settings start/,/^# AIO one-click settings end/d' /entrypoint.sh; \
    sed -i '/one-click-instance/d' /usr/src/nextcloud/config/aio.config.php; \
    sed -i '/^php \/var\/www\/html\/occ app:enable support$/d' /entrypoint.sh; \
    if grep -n -e one-click-instance -e 'app:enable support' /entrypoint.sh \
        /usr/src/nextcloud/config/aio.config.php; then exit 1; fi

# Upstream's start updates every app from the store on Saturdays, an own or fork app too. Ours does not: the suite app
# updates the store's apps every night (aps/suite/lib/BackgroundJob/UpdateStoreApps.php). The build fails if any of
# upstream's block is left.
RUN set -eux; \
    sed -i '/^    # Performing update of all apps if daily backups are enabled, running and successful and if it is saturday$/,/^    fi$/d' /entrypoint.sh; \
    if grep -n -e 'date +%u' -e UPDATED_APPS /entrypoint.sh; then exit 1; fi; \
    bash -n /entrypoint.sh

# AIO's texts in this container in Spanish, naming «APS Conecta Gestión»: aio-texts.sed rewrites every /notify.sh
# call and hint in /entrypoint.sh and every heading and link of the AIO admin section; the build fails if any of
# those lines is left as upstream's.
COPY aio-texts.sed /tmp/
RUN set -eux; \
    admin=/usr/src/nextcloud/apps/nextcloud-aio/templates/admin.php; \
    { grep -e '/notify.sh "' -e 'CUSTOM_HINT="' /entrypoint.sh; grep -e '<h2>' -e '<a ' "$admin"; } > /tmp/upstream-lines; \
    sed -i -f /tmp/aio-texts.sed /entrypoint.sh "$admin"; \
    if grep -xFf /tmp/upstream-lines /entrypoint.sh "$admin"; then exit 1; fi; \
    rm /tmp/aio-texts.sed /tmp/upstream-lines

# The hour (UTC) Nextcloud's heavy daily jobs start, which upstream's entrypoint sets at every start; the jobs
# step (aps/suite/lib/Steps/0002-jobs.php) sets the same one, and aps/gates/maintenance_window.py holds them equal.
ENV NEXTCLOUD_MAINTENANCE_WINDOW=1

# The antivirus deletes what its background scan finds infected: upstream's start sets its infected-file action to
# only_log, and here to delete, as the Suite app's antivirus step (aps/suite/lib/Steps/0005-antivirus.php) sets it; the
# build fails if upstream's line is left.
RUN set -eux; \
    sed -i 's/\( files_antivirus av_infected_action --value=\)"only_log"$/\1"delete"/' /entrypoint.sh; \
    grep -q ' files_antivirus av_infected_action --value="delete"$' /entrypoint.sh; \
    if grep -n only_log /entrypoint.sh; then exit 1; fi

# Upstream's start writes allow_local_remote_servers at every start. Ours returns it to Nextcloud's default once per
# server, since a start's value cannot be told from an administrator's, and writes it no more: what an administrator
# sets afterwards is kept. The build fails if upstream's line is left.
RUN set -eux; \
    sed -i '/^php \/var\/www\/html\/occ config:system:set allow_local_remote_servers /c [ "$(php /var/www/html/occ config:app:get aps_suite default_remote_servers)" = yes ] || { php /var/www/html/occ config:system:delete allow_local_remote_servers \&\& php /var/www/html/occ config:app:set aps_suite default_remote_servers --value=yes; }' /entrypoint.sh; \
    grep -q 'config:system:delete allow_local_remote_servers' /entrypoint.sh; \
    if grep -n 'config:system:set allow_local_remote_servers' /entrypoint.sh; then exit 1; fi

# PHP as the suite must run it: no call arguments in an exception's trace, so a Model task that fails (Ollama
# stopped) logs no prompt, which keeps "no document text in any log" true (APS-Conecta/gestion-aio#167, the ticket's
# note of 2026-11-19). Upstream's image leaves PHP's default, Off; the setting is additive, so nothing of upstream's is
# edited.
RUN set -eux; \
    printf 'zend.exception_ignore_args = On\n' > /usr/local/etc/php/conf.d/zz-aps.ini

# Our own and fork apps ship in the image at the tags aps/pins.json pins, each proven at the build by aps/release/apps.py
# and passed as the named context `apps`. Every start puts each app's folder in Nextcloud's custom_apps in place of any
# copy there (AIO's store copy of a fork too), before the start's occ upgrade moves the ones already installed; the
# suite app's apps step (aps/suite/lib/Steps/0000-apps.php) enables them. The build fails without an app or if the start
# does not copy them.
COPY --from=apps . /usr/src/nextcloud/aps_apps
RUN set -eux; \
    [ -n "$(ls /usr/src/nextcloud/aps_apps)" ]; \
    sed -i 's|^# Remove the update skip file always$|for app in /usr/src/nextcloud/aps_apps/*; do rsync -rlD --delete "$app/" "/var/www/html/custom_apps/$(basename "$app")/"; done\n&|' /entrypoint.sh; \
    grep -qxF 'for app in /usr/src/nextcloud/aps_apps/*; do rsync -rlD --delete "$app/" "/var/www/html/custom_apps/$(basename "$app")/"; done' /entrypoint.sh

# Upstream's start updates some of the store's apps each time, whatever AIO's switch says: while an administrator has the
# updates paused it leaves them, as after a restore (its own SKIP_UPDATE). The build fails if the start does not ask.
COPY updates-on.sh /
RUN set -eux; \
    sed -i 's|^# Notify push$|bash /updates-on.sh \|\| SKIP_UPDATE=1\n&|' /entrypoint.sh; \
    asked="$(grep -n -x 'bash /updates-on.sh || SKIP_UPDATE=1' /entrypoint.sh | cut -d: -f1)"; \
    first="$(grep -n -m 1 -F '[ "$SKIP_UPDATE" != 1 ]' /entrypoint.sh | cut -d: -f1)"; \
    [ "$asked" -lt "$first" ]

# «Administración de la suite» (aps/suite) ships in the image as Nextcloud's apps/aps_suite, enabled at every start
# before browser-texts.php runs, and carries the Suite release's version, which the release build passes as
# SUITE_VERSION (aps/release/build-image.sh), and the pin file (aps/pins.json, which the release build puts beside this
# file), whose new Default apps its nightly job installs; the build fails without it or if the start does not enable the
# app.
ARG SUITE_VERSION
COPY --from=suite appinfo /usr/src/nextcloud/apps/aps_suite/appinfo
COPY --from=suite lib /usr/src/nextcloud/apps/aps_suite/lib
COPY pins.json /usr/src/nextcloud/apps/aps_suite/lib/
COPY --from=provisionador model.json /usr/src/nextcloud/apps/aps_suite/lib/
COPY --from=suite templates /usr/src/nextcloud/apps/aps_suite/templates
COPY --from=suite-page /suite/js /usr/src/nextcloud/apps/aps_suite/js
RUN set -eux; \
    [ -n "$SUITE_VERSION" ]; \
    sed -i "s|<version>0.0.0</version>|<version>$SUITE_VERSION</version>|" /usr/src/nextcloud/apps/aps_suite/appinfo/info.xml; \
    grep -qF "<version>$SUITE_VERSION</version>" /usr/src/nextcloud/apps/aps_suite/appinfo/info.xml; \
    sed -i 's|^# Remove the update skip file always$|rsync -rlD --delete /usr/src/nextcloud/apps/aps_suite/ /var/www/html/apps/aps_suite/\nphp /var/www/html/occ upgrade\nphp /var/www/html/occ app:enable aps_suite\n&|' /entrypoint.sh; \
    grep -qxF 'rsync -rlD --delete /usr/src/nextcloud/apps/aps_suite/ /var/www/html/apps/aps_suite/' /entrypoint.sh; \
    grep -qxF 'php /var/www/html/occ app:enable aps_suite' /entrypoint.sh
# Each start copies the pinned apps into custom_apps before the last occ upgrade, which upgrades the app a moved pin
# brought; the build fails unless the copy's line is above that line.
RUN set -eux; \
    copy="$(grep -n -F 'for app in /usr/src/nextcloud/aps_apps/*; do rsync' /entrypoint.sh | head -n 1 | cut -d: -f1)"; \
    upgrade="$(grep -n -x 'php /var/www/html/occ upgrade' /entrypoint.sh | tail -n 1 | cut -d: -f1)"; \
    [ "$copy" -lt "$upgrade" ]

# The APS Conecta theme ships in the image as aps/release/theme.py builds it, passed as the named context `theme`.
# Upstream's start fills an empty themes folder from the image and never touches one that is there (its
# upgrade.exclude). Every later start puts ours in place of the one a server holds, before any occ upgrade, whose theme
# step reads it: file by file, so the web server, which keeps running when Nextcloud's container alone restarts, always
# finds each of them, and never the two files the step writes with the establishment's name. browser-texts.php then
# builds its files in it again. The build fails if the start does not copy the theme.
COPY --from=theme . /usr/src/nextcloud/themes/apsconecta
RUN set -eux; \
    [ -f /usr/src/nextcloud/themes/apsconecta/core/css/server.css ]; \
    sed -i 's|^# Skip any update if Nextcloud was just restored$|if [ -d /var/www/html/themes ]; then rsync -rlD --delete --exclude /contrasena.html --exclude /core/css/site.css /usr/src/nextcloud/themes/apsconecta/ /var/www/html/themes/apsconecta/; fi\n&|' /entrypoint.sh; \
    grep -qxF 'if [ -d /var/www/html/themes ]; then rsync -rlD --delete --exclude /contrasena.html --exclude /core/css/site.css /usr/src/nextcloud/themes/apsconecta/ /var/www/html/themes/apsconecta/; fi' /entrypoint.sh

# An update that is stopped half way leaves no app off (apps-after-cut.sh): each app's state is noted before the update
# turns it off, the next start turns them on, one that updates nothing (skip.update, as after a restore) too, and the
# note goes once they are. The build fails if any edit is missing.
COPY apps-after-cut.sh /
RUN set -eux; \
    sed -i \
        -e 's|^# Skip any update if Nextcloud was just restored$|source /apps-after-cut.sh\nif [ -f "$NEXTCLOUD_DATA_DIR/skip.update" ] \|\| ! version_greater "$image_version" "$installed_version"; then turn_on_apps_before; fi\n&|' \
        -e 's|"$(php /var/www/html/occ config:app:get "$app" enabled)"|"$(enabled_before "$app")"|' \
        -e 's|^ *# Apply optimization$|rm -f "$APPS_BEFORE"\n&|' /entrypoint.sh; \
    [ "$(grep -c -x -e 'source /apps-after-cut.sh' -e 'if \[ -f "$NEXTCLOUD_DATA_DIR/skip.update" \] || ! version_greater "$image_version" "$installed_version"; then turn_on_apps_before; fi' \
        -e ' *if APPSTORAGE\[$app\]="$(enabled_before "$app")"; then' -e 'rm -f "$APPS_BEFORE"' /entrypoint.sh)" = 4 ]

# The release's notes, staff's «Novedades» and administrators' (aps/release/novedades.sh builds the file), travel in the
# suite app, so a server shows them with no download.
COPY novedades.md /usr/src/nextcloud/apps/aps_suite/novedades.md

# browser-texts.php (its header says what it builds) runs once upstream's start installed and updated the apps; the
# build fails unless it follows the start's last app install or update.
COPY browser-texts.php /
RUN set -eux; \
    sed -i 's|^# Remove the update skip file always$|php /browser-texts.php\n&|' /entrypoint.sh; \
    last="$(grep -e 'occ app:update' -e 'occ app:install' -e '^php /browser-texts.php$' /entrypoint.sh | tail -n 1)"; \
    [ "$last" = 'php /browser-texts.php' ]

# The suite runs a second TaskProcessing worker beside AIO's own, which takes the Speech model's tasks alone
# (core:audio2text, spec APS-Conecta/ia#53: «Escriba Virtual»'s live pieces never wait behind a long Acta or Review),
# so the Model's requests — every other task type — are claimed by AIO's own single worker and reach Ollama one at a
# time (#232: with two workers taking them, a queued request's 900 s limit covered its wait behind the first). The
# service file is AIO's own worker's (Containers/nextcloud/dinit.d/taskprocessing-worker) with the speech task types
# added to its command, and the build fails unless ours stays exactly that; the CMD, upstream's own with the second
# worker after AIO's, starts both.
COPY taskprocessing-worker-2 /etc/dinit.d/
RUN set -eux; \
    sed 's/^\(command = .*\)$/\1 --taskTypes core:audio2text/' /etc/dinit.d/taskprocessing-worker \
        > /tmp/taskprocessing-worker-2; \
    cmp /tmp/taskprocessing-worker-2 /etc/dinit.d/taskprocessing-worker-2

# AIO's cron leaves the tasks to those workers (#258): each run of cron.php takes the job classes cron-jobs.php names,
# every one but TaskProcessing's SynchronousBackgroundJob, which claimed a queued Model task while AIO's worker ran
# another. The build fails unless /cron.sh runs cron.php with them.
COPY cron-jobs.php /
RUN set -eux; \
    sed -i 's|^\(    php -f /var/www/html/cron.php\) &$|\1 $(php /cron-jobs.php) \&|' /cron.sh; \
    grep -qxF '    php -f /var/www/html/cron.php $(php /cron-jobs.php) &' /cron.sh
# «Recursos Humanos»'s Record sheet shows a change within a minute (APS-Conecta/recursos-humanos#1): a third service
# runs a background-job worker for its RecordSheetRewrite job alone, since cron.php runs every 5 minutes, and a worker
# for every job class would claim the Model's TaskProcessing task (#258). The script waits for the app, which the
# operator may tick later.
COPY record-sheet-worker.sh /
COPY record-sheet-worker /etc/dinit.d/
CMD ["dinit", "--system", "--container", "php-fpm", "cron", "taskprocessing-worker", "taskprocessing-worker-2", "record-sheet-worker", "run-exec-commands", "is-nextcloud-online"]
