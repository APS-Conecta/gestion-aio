# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# The reader image: one file in, its passages out (reader.py). It runs as the supervisor, or as the parser with
# `parser` as its command. pip takes the target's wheels on the build machine and fails unless each matches its hash
# in requirements.txt; Debian's Tesseract is installed on the target, so arm64 needs an emulator or an arm64 builder.
FROM --platform=$BUILDPLATFORM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS fetch
ARG TARGETARCH
COPY requirements.txt /tmp/
RUN set -eux; \
    case "$TARGETARCH" in amd64) machine=x86_64 ;; arm64) machine=aarch64 ;; *) exit 1 ;; esac; \
    pip install --no-cache-dir --require-hashes --only-binary=:all: --target /opt/packages --python-version 3.13 \
        --implementation cp --platform "manylinux_2_28_$machine" --platform "manylinux2014_$machine" \
        -r /tmp/requirements.txt

FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-spa; \
    rm -rf /var/lib/apt/lists/*; \
    install -d -o 65534 -g 65534 -m 700 /work
COPY --from=fetch /opt/packages /usr/local/lib/python3.13/site-packages
COPY THIRD-PARTY-NOTICES.md /usr/share/doc/reader/
COPY extract.py inside.py legacy.py parse.py reader.py split.py /opt/reader/
USER 65534:65534
VOLUME /work
EXPOSE 8000
ENTRYPOINT ["python3", "-B", "/opt/reader/reader.py"]
CMD ["supervisor"]
