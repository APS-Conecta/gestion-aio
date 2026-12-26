# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# shellcheck shell=bash
# The mark of a restore, in /backupscript.sh (Dockerfile): it comes before whatever tells when accounts were last used,
# which is of the copy before. Nextcloud's own user removes it.
close_to_staff() {
    local folder=/nextcloud_aio_volumes/nextcloud_aio_nextcloud_data/aps-accounts-review
    mkdir -p "$folder" && touch "$folder/pending" && rm -f "$folder/last-used.json" && chown -R 33:0 "$folder"
}

