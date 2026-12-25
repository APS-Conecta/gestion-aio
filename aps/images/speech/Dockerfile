# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# The Speech model image: speech.py serves NVIDIA's Parakeet TDT 0.6B v3 (transcribe.cpp) on the CPU. Every command
# runs in the fetch stage on the build machine, so one build makes linux/amd64 and linux/arm64 without emulation: the
# model's file is the same for both, and pip takes the target's wheels. The build fails unless the model's file and
# every wheel match their checksums.
FROM --platform=$BUILDPLATFORM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS fetch
ARG TARGETARCH
# The model's file from one commit of handy-computer's Hugging Face repository, which never changes as an asset can.
ADD --chmod=644 --checksum=sha256:5859f77944efcd8eafa23a6350731960b2b55b2203df51f319665c807d802cc7 \
    https://huggingface.co/handy-computer/parakeet-tdt-0.6b-v3-gguf/resolve/d8d8c32cb2017c57e5307767343e97870f8a7f53/parakeet-tdt-0.6b-v3-Q8_0.gguf \
    /opt/parakeet/
COPY requirements.txt /tmp/
RUN set -eux; \
    case "$TARGETARCH" in amd64) machine=x86_64 ;; arm64) machine=aarch64 ;; *) exit 1 ;; esac; \
    pip install --no-cache-dir --require-hashes --only-binary=:all: --target /opt/packages --python-version 3.13 \
        --implementation cp --platform "manylinux_2_28_$machine" --platform "manylinux2014_$machine" \
        -r /tmp/requirements.txt

FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
COPY --from=fetch /opt/packages /usr/local/lib/python3.13/site-packages
COPY --from=fetch /opt/parakeet /opt/parakeet
# The model's licence, CC-BY-4.0, with the credits it asks for, and the licences of the libraries PyAV's wheel bundles,
# which it does not carry. Every other part's are in its wheel's dist-info.
COPY MODEL-LICENSE /usr/share/doc/parakeet/
COPY PYAV-LICENSES /usr/share/doc/pyav/
COPY speech.py /opt/speech/
USER 65534:65534
EXPOSE 8000
ENTRYPOINT ["python3", "/opt/speech/speech.py"]
