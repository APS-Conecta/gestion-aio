# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# The thin Borg image: upstream v14.4.3's borgbackup image with three more folders that the backup skips and a restore
# leaves as they are on the server:
# - the home of «IA»'s Recordings account, ia-grabaciones, where every Recording and Transcript lies (APS-Conecta/ia ADR
#   0005), so a restore over the same server keeps the Recordings that wait for their Acta;
# - the mastercontainer's caddy-internal, the authority that signs AIO's page certificate on 8080, which the Provisionador
#   trusts (aps/provisionador/suite.py, AIO_AUTHORITY), so a restore keeps the new server's own, which its running page
#   serves, as upstream does for its caddy and certs;
# - the mastercontainer's release-before, which names the images this server keeps and the backup made with them
#   (Containers/mastercontainer/release-before.sh): the record of the night of the copy names images that are gone;
#   and which release failed on this server, so that a restore does not install it again.
# Each sits in the three places upstream keeps in sync: /borg_excludes, which the backup and a remote repository's
# restore read, and backupscript.sh's rsync and find lists.
# The build fails unless the backup and the restore still read /borg_excludes (create, extract and list), the file ends
# with upstream's last exclude and these three, and each list gains exactly its lines. test_restore.py restores with it.
FROM ghcr.io/nextcloud-releases/aio-borgbackup@sha256:2cdf173f937f14f27f59b5d51427598998b5d86048ad509b9aa0c15f069985c5

RUN set -eux; \
    grep -q ' create .*"/nextcloud_aio_volumes/" --exclude-from /borg_excludes; then$' /backupscript.sh; \
    [ "$(grep -c -e ' extract .* --exclude-from /borg_excludes ' -e ' list .* --exclude-from /borg_excludes ' /backupscript.sh)" = 2 ]; \
    [ -z "$(tail -c 1 /borg_excludes)" ] || echo >> /borg_excludes; \
    for folder in nextcloud_aio_nextcloud_data/ia-grabaciones nextcloud_aio_mastercontainer/caddy-internal nextcloud_aio_mastercontainer/release-before; do \
        printf 'nextcloud_aio_volumes/%s/\n' "$folder" >> /borg_excludes; \
        sed -i \
            -e 's|^\( *\)--exclude "nextcloud_aio_mastercontainer/caddy/\*\*" \\$|&\n\1--exclude "'"$folder"'/**" \\|' \
            -e 's|^\( *\)-o -path "nextcloud_aio_volumes/nextcloud_aio_mastercontainer/caddy/\*" \\$|&\n\1-o -path nextcloud_aio_volumes/'"$folder"' \\\n\1-o -path "nextcloud_aio_volumes/'"$folder"'/*" \\|' \
            /backupscript.sh; \
        [ "$(grep -c -e "--exclude \"$folder/\*\*\" \\\\$" /backupscript.sh)" = 1 ]; \
        [ "$(grep -c -e "-o -path nextcloud_aio_volumes/$folder \\\\$" /backupscript.sh)" = 1 ]; \
        [ "$(grep -c -e "-o -path \"nextcloud_aio_volumes/$folder/\*\" \\\\$" /backupscript.sh)" = 1 ]; \
    done; \
    tail -n 4 /borg_excludes > /tmp/last; \
    printf '%s\n' 'nextcloud_aio_volumes/nextcloud_aio_mastercontainer/data/id_borg*' \
        'nextcloud_aio_volumes/nextcloud_aio_nextcloud_data/ia-grabaciones/' \
        'nextcloud_aio_volumes/nextcloud_aio_mastercontainer/caddy-internal/' \
        'nextcloud_aio_volumes/nextcloud_aio_mastercontainer/release-before/' | cmp - /tmp/last; \
    rm /tmp/last; \
    bash -n /backupscript.sh
