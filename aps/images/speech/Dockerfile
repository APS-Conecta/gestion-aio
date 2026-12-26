# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# The Speech model image: speech.py serves Parakeet Ultra (transcribe.cpp) on the processor or on a graphics card of any
# brand. The model's file and the wheels are fetched on the build machine, and the build fails unless each matches its
# checksum; Debian's packages are installed on the target, so arm64 needs an emulator or an arm64 builder.
FROM --platform=$BUILDPLATFORM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS fetch
ARG TARGETARCH
# The model's file from one commit of handy-computer's Hugging Face repository, which never changes as an asset can.
ADD --chmod=644 --checksum=sha256:007a59761e9258779f189df396b50d12b83bb5b79e66df4b955c230d2f2a0a59 \
    https://huggingface.co/handy-computer/parakeet-ultra-gguf/resolve/a1539be1b849ea7463b88343e5277b373d0c4ea9/parakeet-ultra-Q8_0.gguf \
    /opt/parakeet/
COPY requirements.txt /tmp/
RUN set -eux; \
    case "$TARGETARCH" in amd64) machine=x86_64 ;; arm64) machine=aarch64 ;; *) exit 1 ;; esac; \
    pip install --no-cache-dir --require-hashes --only-binary=:all: --target /opt/packages --python-version 3.13 \
        --implementation cp --platform "manylinux_2_28_$machine" --platform "manylinux2014_$machine" \
        -r /tmp/requirements.txt

FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
# Vulkan with Mesa's free drivers, for AMD's and Intel's cards. NVIDIA's driver is the server's own: the NVIDIA Container
# Toolkit mounts its Vulkan part because of the variable, and it opens libEGL and libXext.
RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends libegl1 libvulkan1 libxext6 mesa-vulkan-drivers; \
    rm -rf /var/lib/apt/lists/*
ENV NVIDIA_DRIVER_CAPABILITIES=graphics
COPY --from=fetch /opt/packages /usr/local/lib/python3.13/site-packages
COPY --from=fetch /opt/parakeet /opt/parakeet
# The model's licence, CC-BY-4.0, with the credits it asks for, and the licences of the libraries PyAV's wheel bundles,
# which it does not carry. Every other part's are in its wheel's dist-info.
COPY MODEL-LICENSE /usr/share/doc/parakeet/
COPY PYAV-LICENSES /usr/share/doc/pyav/
# The recordings of the check at start, each with its credit and licence beside it.
COPY fixtures/chilean-exercise.wav fixtures/chilean-exercise.wav.license \
    fixtures/chilean-question.wav fixtures/chilean-question.wav.license speech.py /opt/speech/
USER 65534:65534
EXPOSE 8000
ENTRYPOINT ["python3", "/opt/speech/speech.py"]
