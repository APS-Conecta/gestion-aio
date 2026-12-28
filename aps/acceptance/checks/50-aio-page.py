#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""AIO's page, opened as an administrator later opens it for backups (the button on Nextcloud's administration overview,
then the passphrase, in a browser that trusts the suite's roots alone and holds its HSTS rule), says «APS Conecta
Gestión» in Spanish: brand in the title and heading, Spanish text and controls, the source-code link, and no
«Nextcloud» in what it shows. Its colours are the brand token file's and it serves Nunito Sans itself. Its backups go to
the backup folder. Its settings route for the suite is not served on that page's port; on AIO's private door it answers
the token in a header and refuses a request without it, and refuses every change but the ones it knows. It reads there
what the server noted of its updates: a time it went back to the release before, and an update that has not ended."""

import json
import os
import sys
from pathlib import Path

sys.path[:0] = [
    str(Path(__file__).resolve().parents[1]),
    str(Path(__file__).resolve().parents[2] / "provisionador"),
]
from browser import (
    AIO_SECRETS,
    aio_config,
    aio_file,
    chromium,
    fonts,
    machine,
    signed_in,
    stored_ports,
    suite_name,
)
from steps.backups import BACKUP_FOLDER

import brand

suite = f"https://{suite_name()}"
aio = f"https://{os.environ['ADDRESS']}:{stored_ports()['aio']}"
PRIVATE_DOOR = "http://nextcloud-aio-mastercontainer:8081/api/aps/settings"  # on AIO's Docker network only
# What the server notes of its updates: the folder of Containers/mastercontainer/release-before.sh.
NOTED = "/mnt/docker-aio-config/release-before"
evidence = Path(os.environ["EVIDENCE"])
# The token behind the button, the administrator's password and the passphrase stay in memory: never printed.
config = aio_config()
violet = brand.tokens()["--aps-violet"]
# The page's primary colour.
BRANDED = """() => getComputedStyle(document.documentElement)
                     .getPropertyValue('--color-primary-element').trim().toLowerCase()"""


def asked(token, change):
    """The status AIO's private door answers Nextcloud's container with when it posts `change` with `token`."""
    quoted = change.replace("\\", "\\\\").replace('"', '\\"')
    return machine(
        f"sudo docker exec --interactive nextcloud-aio-nextcloud curl --silent --config - --output /dev/null "
        f"--write-out '%{{http_code}}' {PRIVATE_DOOR}",
        f'header = "X-APS-Token: {token}"\ndata = "{quoted}"\n',
    )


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


with chromium() as browser:
    admin = signed_in(browser, suite, "admin", config["secrets"]["NEXTCLOUD_PASSWORD"])
    admin.goto(f"{suite}/settings/admin/overview")
    try:
        with admin.expect_popup() as opened:
            admin.click("#allinone a.button")
        page = opened.value
        page.set_viewport_size({"width": 1280, "height": 2400})
        page.wait_for_selector("#master-password")
    except Exception:  # noqa: BLE001 its message would carry the token
        sys.exit("the button on the administration overview does not open AIO's login")
    check_page(
        page,
        "login",
        [
            "Inicio de sesión en APS Conecta Gestión AIO",
            "Inicia sesión con tu frase de contraseña",
            "Iniciar sesión",
        ],
    )
    # The settings route is not served on AIO's published port, even to its token, nor under a path that only looks like it.
    # The requests skip certificate checks: they prove the route is absent, and nothing trusts AIO's internal CA.
    outside = browser.new_context(ignore_https_errors=True).request
    for path in ("/api/aps/settings", "//x/api/aps/settings", "/api/aps/backup-destination"):  # fmt: skip
        served = outside.get(
            f"{aio}{path}", headers={"X-APS-Token": config["AIO_TOKEN"]}
        )
        if "daily_backup_time" in served.text() or (
            path.startswith("/api") and served.status != 404
        ):
            sys.exit(
                f"AIO's published port answered {served.status} on {path}, a route of its private door"
            )
    # Inside Nextcloud's container, AIO's private door takes the token from a header alone: it answers the right one
    # 200, and refuses no token, a wrong one and the right one in the URL with 401.
    for how, path, header, want in (
        ("the token", "", config["AIO_TOKEN"], 200),
        ("no token", "", "", 401),
        ("a wrong token", "", "wrong", 401),
        ("the token in the URL", f"?token={config['AIO_TOKEN']}", "", 401),
    ):
        status = machine(
            f"sudo docker exec --interactive nextcloud-aio-nextcloud curl --silent --config - --output /dev/null "
            f"--write-out '%{{http_code}}' {PRIVATE_DOOR}{path}",
            f'header = "X-APS-Token: {header}"\n',
        )
        if status != str(want):
            sys.exit(f"AIO's private door answered {status}, not {want}, to {how}")
    # A change it does not know, or a value of another kind, changes nothing; none is taken without the token.
    held = aio_file("daily_backup_time")
    for header, change, want in (
        (config["AIO_TOKEN"], '{"borg_remote_repo":"ssh://otro/copias"}', 400),
        (config["AIO_TOKEN"], '{"automatic_updates":false,"apache_port":"1"}', 400),
        (config["AIO_TOKEN"], '{"automatic_updates":"no"}', 400),
        (config["AIO_TOKEN"], '{"daily_backup_time":"24:00"}', 400),
        (config["AIO_TOKEN"], '{"daily_backup_time":"04:00\\n"}', 400),
        (config["AIO_TOKEN"], '{"daily_backup_time":4}', 400),
        (config["AIO_TOKEN"], "", 400),
        ("wrong", '{"automatic_updates":false}', 401),
    ):
        status = asked(header, change)
        if status != str(want) or aio_file("daily_backup_time") != held:
            sys.exit(f"AIO's private door answered {status}, not {want}, to {change!r}")
    # While a night runs, which its lock file says, the ventana nocturna does not move.
    lock = "/mnt/docker-aio-config/data/daily_backup_running"
    master = "sudo docker exec --interactive nextcloud-aio-mastercontainer"
    machine(f"{master} touch {lock}")
    try:
        status = asked(config["AIO_TOKEN"], '{"daily_backup_time":"18:00"}')
    finally:
        machine(f"{master} rm {lock}")
    if status != "400" or aio_file("daily_backup_time") != held:
        sys.exit(f"while a night ran, AIO's private door answered {status} to a move")
    # What the server noted of its updates, in made-up files; its own folder waits aside and comes back whatever happens.
    machine(f"{master} sh -c '[ ! -e {NOTED} ] || mv {NOTED} {NOTED}.aside'")
    try:
        machine(f"{master} mkdir {NOTED}")
        for name, text in (
            ("history", "1798090260 v1.6.0 v1.5.0 20261224_050000-nextcloud-aio\n"),
            ("held-back", "1798176960\n"),
            (
                "record",
                "release=v1.5.0\nbackup=20261224_053000-nextcloud-aio\nupdating=yes\n",
            ),
        ):
            machine(f"{master} tee {NOTED}/{name}", text)
        read = json.loads(
            machine(
                f"sudo docker exec --interactive nextcloud-aio-nextcloud curl --silent --config - {PRIVATE_DOOR}",
                f'header = "X-APS-Token: {config["AIO_TOKEN"]}"\n',
            )
        )
        noted = (read["went_back"], read["held_back"], read["unfinished_update"])
        if noted != (
            [{"at": 1798090260, "from": "v1.6.0", "to": "v1.5.0"}],
            [1798176960],
            1798090200,  # 2026-12-24 05:30 UTC, the backup's time
        ):
            sys.exit(f"AIO's private door read the server's notes as {noted}")
    finally:
        machine(
            f"{master} sh -c 'rm -rf {NOTED}; [ ! -e {NOTED}.aside ] || mv {NOTED}.aside {NOTED}'"
        )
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
