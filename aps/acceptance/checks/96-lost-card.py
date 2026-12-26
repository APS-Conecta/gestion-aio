#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""AIO's page on a server that lost its graphics card, as 95-reboot leaves it: it says that the suite runs without the
card. 93-open-page reads the same page while the server has it."""

import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]
from browser import aio_config, chromium, suite_name

from command import enter, open_page

SAYS = "La suite funciona sin la tarjeta gráfica del servidor"

with chromium() as browser:
    page = browser.new_page(locale="es-CL")
    enter(page, open_page()[suite_name()], aio_config()["password"])
    if SAYS not in page.content():
        sys.exit(f"without its graphics card, AIO's page does not say «{SAYS}»")
print(f"without its graphics card, AIO's page says «{SAYS}»")
