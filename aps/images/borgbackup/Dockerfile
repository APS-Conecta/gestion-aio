# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# The thin Borg image: upstream v14.4.3's borgbackup image, whose nightly backup skips the home of «IA»'s Recordings
# account, ia-grabaciones, where every Recording and Transcript lies (APS-Conecta/ia ADR 0005). Upstream's backup reads
# its excludes from /borg_excludes, which gains that home; the build fails unless upstream's backup still reads the
# file and the file ends with that home and upstream's last exclude intact.
FROM ghcr.io/nextcloud-releases/aio-borgbackup@sha256:2cdf173f937f14f27f59b5d51427598998b5d86048ad509b9aa0c15f069985c5

RUN set -eux; \
    grep -q ' create .*"/nextcloud_aio_volumes/" --exclude-from /borg_excludes; then$' /backupscript.sh; \
    [ -z "$(tail -c 1 /borg_excludes)" ] || echo >> /borg_excludes; \
    echo 'nextcloud_aio_volumes/nextcloud_aio_nextcloud_data/ia-grabaciones/' >> /borg_excludes; \
    tail -n 2 /borg_excludes > /tmp/last; \
    printf '%s\n' 'nextcloud_aio_volumes/nextcloud_aio_mastercontainer/data/id_borg*' \
        'nextcloud_aio_volumes/nextcloud_aio_nextcloud_data/ia-grabaciones/' | cmp - /tmp/last; \
    rm /tmp/last
