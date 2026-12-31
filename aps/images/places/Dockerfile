# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# The place search (docs/adr/0011-*): Photon, and places.py, which starts it, renews its database and answers 503 while
# there is none. The same image prepares a database: «prepare», with the dump's rows on its input. Photon is Apache-2.0;
# its licences and notices are inside its jar.
# No program keeps its setuid bit: AIO starts a container without «no new privileges».
FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends openjdk-21-jre-headless; \
    rm -rf /var/lib/apt/lists/*; \
    find / -xdev -type f -perm /6000 -exec chmod a-s {} +; \
    install -d -o 65534 -g 65534 -m 700 /data
ADD --chmod=644 --checksum=sha256:a89707c0045e4807b2a1180e132e68e108d998709f48b6c94b98a6e281f571a5 \
    https://github.com/komoot/photon/releases/download/1.3.0/photon-1.3.0.jar /opt/photon.jar
COPY places.py /opt/places/
USER 65534:65534
VOLUME /data
EXPOSE 2322
ENTRYPOINT ["python3", "-B", "/opt/places/places.py"]
