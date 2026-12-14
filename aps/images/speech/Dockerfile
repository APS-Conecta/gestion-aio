# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# The Speech model image: speech.py serves NVIDIA's Parakeet TDT 0.6B v3 (int8, sherpa-onnx) on the CPU. Every command
# runs in the fetch stage on the build machine, so one build makes linux/amd64 and linux/arm64 without emulation: the
# model's files are the same for both, and pip takes the target's wheels. The build fails unless each of the model's
# files matches its checksum and every wheel matches its hash in requirements.txt.
FROM --platform=$BUILDPLATFORM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS fetch
ARG TARGETARCH
# The model's files from one commit of sherpa-onnx's export on Hugging Face, which never changes as a release asset can.
ARG PARAKEET=https://huggingface.co/csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8/resolve/ed5d745623472f97cfc2e6c2916ee248798fc5a8
ADD --chmod=644 --checksum=sha256:1afbe69c1ffdabee94755f42e4daf1d93549131a3da11356bda84fcef0f2c479 \
    ${PARAKEET}/encoder.int8.onnx /opt/parakeet/
ADD --chmod=644 --checksum=sha256:0222a86147299d4dee90edf95b6d13827edb42ad8b7c9cf0b2582f030937c0b5 \
    ${PARAKEET}/decoder.int8.onnx /opt/parakeet/
ADD --chmod=644 --checksum=sha256:cbd02f3696e9944970111fb439d9c3fd365a80374565f13f2b9c7007d253fc98 \
    ${PARAKEET}/joiner.int8.onnx /opt/parakeet/
ADD --chmod=644 --checksum=sha256:d58544679ea4bc6ac563d1f545eb7d474bd6cfa467f0a6e2c1dc1c7d37e3c35d \
    ${PARAKEET}/tokens.txt /opt/parakeet/
COPY requirements.txt /tmp/
RUN set -eux; \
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
