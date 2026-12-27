# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# The Entrance beside Caddy, Talk on 3478, and the Entrance kept through AIO's night as the Caddy front is.
ARG BASE
FROM ${BASE}
COPY caddy.json /var/www/docker-aio/community-containers/caddy/caddy.json
RUN f=/var/www/docker-aio/php/src/Docker/DockerActionManager.php; \
    sed -i "s/if (\$container->identifier === 'nextcloud-aio-caddy'$/if (in_array(\$container->identifier, ['nextcloud-aio-caddy', 'nextcloud-aio-entrance'], true)/" "$f" \
    && grep -q "nextcloud-aio-entrance" "$f" && php -l "$f"
