# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Estadística's settings for SOME: when the operator ticked the app, the step delegates its administration section to
the jefatura of SOME, so SOME configures the app without being a Nextcloud admin. It only adds: a delegation an
administrator gave another group stays. The app's team folder «REM» is `teams.APP_FOLDERS`'."""

from suite import delegated

from steps import apps

NAME = "Estadística para SOME"
NEEDS = ("suite_steps",)  # SOME's jefatura group holds the delegation
APP = "estadistica"
ADMINISTRATION = "OCA\\Estadistica\\Settings\\AdminSettings"
SOME = "role-jefe-some"
UNDELEGATED = "SOME no puede configurar Estadística. Presiona «Reintentar»; si vuelve a ocurrir, contacta a APS Conecta."


def run(context):
    if APP not in context.optional:
        return []
    if failed := apps.ensure(context, APP):
        return failed
    if not delegated(context.suite, ADMINISTRATION, SOME):  # adding it twice fails
        context.suite.occ("admin-delegation:add", ADMINISTRATION, SOME)
    return check(context)


def check(context):
    if APP not in context.optional or delegated(context.suite, ADMINISTRATION, SOME):
        return []
    return [UNDELEGATED]
