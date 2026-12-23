#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""AIO's page, opened as an administrator later opens it for backups (the suite's login link, then the
passphrase), says «APS Conecta Gestión» in Spanish: brand in the title and heading, Spanish text and
controls, the source-code link, and no «Nextcloud» in what it shows. Its colours are the brand token file's and it
serves Nunito Sans itself. Its backups go to the backup folder. Its settings route for the suite refuses a request
without AIO's token in a header."""

import os
import sys
from pathlib import Path

sys.path[:0] = [
    str(Path(__file__).resolve().parents[1]),
    str(Path(__file__).resolve().parents[2] / "provisionador"),
]
from browser import AIO_SECRETS, aio_certificate, aio_config, chromium, fonts
from steps.backups import BACKUP_FOLDER

import brand

aio = f"https://{os.environ['ADDRESS']}:8080"
evidence = Path(os.environ["EVIDENCE"])
# The token behind the suite's login link and the passphrase stay in memory: never printed.
config = aio_config()
certificate = aio_certificate()
violet = brand.tokens()["--aps-violet"]
# The page's primary colour.
BRANDED = """() => getComputedStyle(document.documentElement)
                     .getPropertyValue('--color-primary-element').trim().toLowerCase()"""


def check_page(page, name, texts):
    """The page is AIO's Spanish «APS Conecta Gestión» page and shows every text (buttons included)."""
    shown = (
        page.inner_text("body")
        + "\n"
        + "\n".join(
            page.eval_on_selector_all(
                "input[type=submit]",
                "inputs => inputs.filter(i => i.offsetParent).map(i => i.value)",
            )
        )
    )
    title, lang = page.title(), page.get_attribute("html", "lang")
    primary, loaded = page.evaluate(BRANDED), fonts(page)
    missing = [
        text for text in ["Código fuente (AGPL-3.0)", *texts] if text not in shown
    ]
    page.screenshot(
        path=evidence / f"{name}.png",
        mask=[page.locator(AIO_SECRETS)],
    )
    print(
        f"{name}: title {title!r}, lang {lang!r}, missing {missing}, shows Nextcloud: {'Nextcloud' in shown}, "
        f"primary {primary}, fonts {loaded}"
    )
    if (
        title != "APS Conecta Gestión AIO"
        or lang != "es-CL"
        or missing
        or "Nextcloud" in shown
    ):
        sys.exit(f"AIO's {name} page is not the Spanish «APS Conecta Gestión» one")
    if primary != violet or "Nunito Sans" not in loaded:
        sys.exit(
            f"AIO's {name} page does not take the brand token file's palette and serve Nunito Sans"
        )


with chromium(pinned=[certificate]) as browser:
    page = browser.new_page(viewport={"width": 1280, "height": 2400})
    try:
        page.goto(f"{aio}/api/auth/getlogin?token={config['AIO_TOKEN']}")
    except Exception:  # noqa: BLE001 its message would carry the token
        sys.exit("the suite's login link does not open AIO's login")
    check_page(
        page,
        "login",
        [
            "Inicio de sesión en APS Conecta Gestión AIO",
            "Inicia sesión con tu frase de contraseña",
            "Iniciar sesión",
        ],
    )
    # The suite's settings route takes AIO's token from a header alone: no token, a wrong one and the right one in the
    # URL are each refused with 401, though this page holds a session unblocked for the login form.
    settings = f"{aio}/api/aps/settings"
    for how, url, headers in (
        ("no token", settings, {}),
        ("a wrong token", settings, {"X-APS-Token": "wrong"}),
        ("the token in the URL", f"{settings}?token={config['AIO_TOKEN']}", {}),
    ):
        if (status := page.request.get(url, headers=headers).status) != 401:
            sys.exit(f"AIO's settings route answered {status}, not 401, to {how}")
    page.fill("#master-password", config["password"])
    page.click("input[type=submit]")
    page.wait_for_url("**/containers", timeout=60_000)
    page.wait_for_selector("h1")
    check_page(
        page,
        "containers",
        [
            "APS Conecta Gestión AIO v",
            "Cerrar sesión",
            "Contenedores",
            "Servidor de aplicaciones",
            "En ejecución",
            "Detener contenedores",
            "Copias de seguridad y restauración",
            "Crear copia de seguridad",
            f"se crearán en el siguiente directorio del servidor: {BACKUP_FOLDER}/borg",
        ],
    )
