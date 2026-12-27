# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# Upstream's /Caddyfile, its suite block given the maintenance page: when the suite's reverse proxy fails (AIO's night
# has stopped the suite behind this Caddy), the page in /maintenance answers with the error's status and the header
# the page's script reads to tell it from the suite's own answer. Its stylesheet and fonts are served from there too, with
# status 200: a browser ignores a stylesheet that comes with an error. While the uninstall has the front say that the suite
# was closed (aps/uninstall/front.py), its state answers in place of the night's.
/^    reverse_proxy nextcloud-aio-apache:{\$APACHE_PORT}$/a\
\
    handle_errors {\
        root * /maintenance\
        @closed {\
            path /aps-night.json\
            file /aps-closed.json\
        }\
        rewrite @closed /aps-closed.json\
        @page not file\
        rewrite @page /index.html\
        header Cache-Control no-store\
        header X-Aps-Maintenance 1\
        @brand path *.css *.woff2\
        file_server @brand {\
            status 200\
        }\
        file_server\
    }
