#!/bin/sh
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# The Nextcloud container's worker for «Recursos Humanos»'s Record sheet rewrite: waits until the app is enabled (the
# worker refuses a job class that no enabled app provides), then becomes a background-job worker for that class alone,
# so a queued rewrite runs within a second. It stops after an hour and dinit starts it again.
until [ "$(php /var/www/html/occ config:app:get recursos_humanos enabled 2>/dev/null)" = yes ]; do
    sleep 30
done
exec php /var/www/html/occ background-job:worker --stop_after 1h 'OCA\RecursosHumanos\BackgroundJob\RecordSheetRewrite'
