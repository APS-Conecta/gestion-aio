# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Nextcloud trusts the CAs of AIO's own folder of trusted CAs, which AIO gives Talk: a test build's Let's Encrypt
staging roots, so server-side calls through the suite's name, Talk's signaling among them, verify its certificate as a
release's verify Let's Encrypt's. A release has none."""

NAME = "Certificados de confianza"
NEEDS = ("start",)


def run(context):
    context.suite.trust_cacerts()
