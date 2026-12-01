# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# The Speech model image: speech.py serves NVIDIA's Parakeet TDT 0.6B v3 (int8, sherpa-onnx) on the CPU. Every command
# runs in the fetch stage on the build machine, so one build makes linux/amd64 and linux/arm64 without emulation: the
# model's files are the same for both, and pip takes the target's wheels. The build fails unless the model's archive
# matches its checksum and every wheel matches its hash in requirements.txt.
FROM --platform=$BUILDPLATFORM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS fetch
ARG TARGETARCH
ADD --checksum=sha256:1495e91b59d7fc53ddca91f3431758ec99f8fa253fdb0e1e851be0f72b14b0f9 \
    https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8.tar.bz2 \
    /tmp/parakeet.tar.bz2
COPY requirements.txt /tmp/
RUN set -eux; \
    python3 -I -c 'import sys, tarfile; archive = tarfile.open(sys.argv[1]); \
        archive.extractall("/tmp", [archive.getmember("sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8/" + name) for name in sys.argv[2:]], filter="data")' \
        /tmp/parakeet.tar.bz2 encoder.int8.onnx decoder.int8.onnx joiner.int8.onnx tokens.txt; \
    mv /tmp/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8 /opt/parakeet; \
    case "$TARGETARCH" in amd64) machine=x86_64 ;; arm64) machine=aarch64 ;; *) exit 1 ;; esac; \
    pip install --no-cache-dir --require-hashes --only-binary=:all: --target /opt/packages --python-version 3.13 \
        --implementation cp --platform "manylinux_2_28_$machine" --platform "manylinux2014_$machine" \
        -r /tmp/requirements.txt

FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
COPY --from=fetch /opt/packages /usr/local/lib/python3.13/site-packages
COPY --from=fetch /opt/parakeet /opt/parakeet
# The model's licence, CC-BY-4.0, with the credit to NVIDIA it asks for.
COPY MODEL-LICENSE /usr/share/doc/parakeet/
COPY speech.py /opt/speech/
USER 65534:65534
EXPOSE 8000
ENTRYPOINT ["python3", "/opt/speech/speech.py"]
