# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# The thin Caddy image: upstream's community Caddy (szaimen/aio-caddy, which community-containers/caddy runs)
# with the acmedns DNS module, so the name service's credential gets the certificate through the DNS challenge
# and no port has to be open. Only the DNS-provider part of upstream's settings changes.
FROM ghcr.io/szaimen/aio-caddy:v4@sha256:2ad8fd52342834a82e03105887057673e30502910d0af48e60a5d748a536ba9a AS upstream

# Upstream's caddy rebuilt with acmedns added: the build fails unless its modules, packages and versions are
# exactly upstream's plus dns.providers.acmedns.
FROM caddy:2.11.7-builder-alpine@sha256:95a5e7e2692b5eb9545aadc5b90a39f6f509bee59c9508a493f83ee902eaef63 AS builder
COPY --from=upstream /usr/local/bin/caddy /upstream/caddy
RUN set -eux; \
    xcaddy build --output /usr/bin/caddy \
        --with github.com/porech/caddy-maxmind-geolocation@v1.0.3 \
        --with github.com/mholt/caddy-l4@v0.1.1 \
        --with github.com/caddy-dns/desec@v1.1.0 \
        --with github.com/caddy-dns/acmedns@v0.7.0; \
    /upstream/caddy list-modules --packages --versions | grep '^[a-z]' > /upstream/modules; \
    /usr/bin/caddy list-modules --packages --versions | grep '^[a-z]' > /modules; \
    grep '^dns\.providers\.acmedns ' /modules; \
    grep -v '^dns\.providers\.acmedns ' /modules | diff /upstream/modules -

# dns-provider.sed turns upstream's deSEC block in /start.sh into acmedns; the build fails if any deSEC line is left.
FROM upstream
COPY --from=builder /usr/bin/caddy /usr/local/bin/caddy
# Upstream carries the calls on 443 to Talk, which only a server whose Talk still has that port asks for.
# The maintenance page and the brand it reads: the release workflow copies aps/brand's token file and fonts beside
# this Dockerfile first. maintenance.sed gives the suite's block in /Caddyfile its handle_errors, and entrance.sed the
# socket in the volume that only this container and the Entrance share.
# The page reads the night's state, which the mastercontainer leaves in /data (Containers/mastercontainer/suite-back.sh);
# waiting.sh answers with the page while upstream's /start.sh waits for Nextcloud. The uninstall's state
# (aps/uninstall/front.py) is in the container's memory, which no backup holds and any restart empties.
COPY dns-provider.sed entrance.sed maintenance.sed waiting.sed /tmp/
COPY waiting.sh /waiting.sh
COPY --chown=33:33 maintenance.html /maintenance/index.html
COPY --chown=33:33 tokens.css fraunces.woff2 nunito-sans.woff2 /maintenance/
USER root
RUN set -eux; \
    sed -i -f /tmp/dns-provider.sed /start.sh; \
    if grep -in desec /start.sh; then exit 1; fi; \
    grep -q 'dns acmedns' /start.sh; \
    grep -qF 'dir {$ACME_CA:' /start.sh; \
    sed -i 's/^if \[ -n "$(dig A +short nextcloud-aio-talk)" \]/if [ "${TALK_PORT:-443}" = 443 ] \&\& [ -n "$(dig A +short nextcloud-aio-talk)" ]/' /start.sh; \
    grep -q '^if \[ "${TALK_PORT:-443}" = 443 \] && .*nextcloud-aio-talk' /start.sh; \
    install -d -o 33 -g 33 /entrance; \
    sed -i -f /tmp/entrance.sed /Caddyfile; \
    grep -c '/entrance/suite.sock\|proxy_protocol {\|^            tls$' /Caddyfile | grep -qx 3; \
    sed -i -f /tmp/maintenance.sed /Caddyfile; \
    grep -q 'handle_errors' /Caddyfile; \
    ln -s /data/aps-night.json /maintenance/aps-night.json; \
    ln -s /dev/shm/aps-closed.json /maintenance/aps-closed.json; \
    sed -f /tmp/waiting.sed /Caddyfile > /waiting.Caddyfile; \
    grep -qF 'tls {$CERTIFICATE}.crt {$CERTIFICATE}.key' /waiting.Caddyfile; \
    grep -qxF '    error 502' /waiting.Caddyfile; \
    NC_DOMAIN=suite.example APACHE_PORT=11000 CERTIFICATE=/certificate caddy adapt --config /waiting.Caddyfile > /dev/null; \
    sed -i '/^while ! nc -z nextcloud-aio-nextcloud 9001; do$/i bash /waiting.sh' /start.sh; \
    grep -q '^bash /waiting.sh$' /start.sh; \
    rm /tmp/dns-provider.sed /tmp/entrance.sed /tmp/maintenance.sed /tmp/waiting.sed
USER www-data
