# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# The address container: address.py on the standard library alone, which runs as root so only it reads the claim
# in its volume (the Provisionador writes that file root-only).
FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
COPY address.py /opt/address/
ENTRYPOINT ["python3", "-u", "/opt/address/address.py"]
