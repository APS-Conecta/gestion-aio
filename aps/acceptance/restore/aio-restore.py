#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The restore run's second server (run.sh restore), once open-copies looked at the copies in the wizard, as the manual's «Restaurar una copia
de seguridad» has the operator restore before the wizard reaches «Dirección». AIO's page shows a new passphrase, which
signs in. «Restaurar una instancia anterior de AIO desde una copia de seguridad» takes the first server's repository on
the runner and its encryption password; their test fails until the runner authorizes the new AIO key the page shows,
then passes. The archive is restored, then restored a second time, as the page asks of a backup with community
containers (Caddy's). The suite's containers stay stopped, for AIO closes its login once Apache runs and «Instalar»
signs in there: the wizard starts them. The check records where AIO then keeps the restored staff's files: its own
volume, on the system disk."""

import os
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "aps" / "acceptance"), str(REPO / "aps" / "provisionador")]
import notes
from browser import (
    AIO_SECRETS,
    aio_certificate,
    chromium,
    data_folder,
    files_folder,
    machine,
)
from playwright.sync_api import expect
from wizard import authorize

AIO = f"https://{os.environ['ADDRESS']}:8080"
BORG = (
    "nextcloud-aio-borgbackup"  # AIO's backup container, which tests and restores too
)
SEND, TEST, RESTORE = (
    "Enviar la ubicación y la contraseña de cifrado",
    "Probar la ruta y la contraseña de cifrado",
    "Restaurar la copia de seguridad seleccionada",
)


def last_run():
    """How AIO's backup container last ran: "<running> <finished at> <exit code>", "" before it ever existed."""
    return machine(
        "sudo docker inspect --format '{{.State.Running}} {{.State.FinishedAt}} {{.State.ExitCode}}' "
        f"{BORG} 2> /dev/null || true"
    ).strip()


class AioRestore:
    """AIO's page on the new server, signed in with the passphrase its first-run page showed."""

    def __init__(self, page, passphrase):
        self.page, self.passphrase = page, passphrase

    def shown(self):
        """What the containers page shows, signed in again if it asks."""
        self.page.goto(f"{AIO}/containers")
        if self.page.locator("#master-password").is_visible():
            self.page.fill("#master-password", self.passphrase)
            self.page.click("input[type=submit]")
            self.page.wait_for_url("**/containers", timeout=60_000)
        return self.page.inner_text("body")

    def send(self, notes_kept):
        """The first server's repository and encryption password, sent in the restore form."""
        self.page.fill("input[name=borg_restore_remote_repo]", notes_kept["repository"])
        self.page.fill(
            "input[name=borg_restore_password]", os.environ["RESTORE_ENCRYPTION"]
        )
        self.press(SEND, 2)
        self.shown()
        expect(self.page.locator(f"input[type=submit][value='{TEST}']")).to_be_visible()

    def press(self, button, within):
        """The page's `button` pressed, waited on for `within` minutes: AIO's form script sends its form in the
        background and then reloads the page itself (php/public/forms.js)."""
        with self.page.expect_navigation(timeout=within * 60_000):
            self.page.click(f"input[type=submit][value='{button}']")

    def press_borg(self, button, within):
        """The page's `button`, which runs AIO's backup container, pressed with its confirmation accepted and waited on
        until the container ends; what the page then shows."""
        before = last_run()
        self.press(button, within)
        deadline = time.monotonic() + within * 60
        while True:
            now = last_run()
            if (
                now not in ("", before)
                and now.startswith("false")
                and " 0001-" not in now
            ):
                return self.shown()
            if time.monotonic() > deadline:
                sys.exit(f"«{button}» did not end within {within} minutes: {now}")
            time.sleep(10)

    def screenshot(self, name):
        self.page.screenshot(
            path=evidence / name, mask=[self.page.locator(AIO_SECRETS)]
        )


kept = notes.read()
evidence = Path(os.environ["EVIDENCE"])
with chromium(pinned=[aio_certificate()]) as browser:
    page = browser.new_page(viewport={"width": 1280, "height": 2400})
    page.on("dialog", lambda dialog: dialog.accept())  # the page's «¿Está seguro…?»
    page.goto(AIO)
    expect(
        page.get_by_text(
            "Anota la frase de contraseña para acceder a la interfaz de AIO y no la pierdas."
        )
    ).to_be_visible()
    aio = AioRestore(
        page, page.inner_text("#initial-password").strip()
    )  # in memory only; run.sh masks it
    aio.screenshot("frase.png")
    aio.shown()
    expect(
        page.get_by_role(
            "heading",
            name="Restaurar una instancia anterior de AIO desde una copia de seguridad",
        )
    ).to_be_visible()

    aio.send(kept)
    if "¡Falló la última prueba!" not in aio.press_borg(
        TEST, 15
    ):  # the first test also pulls AIO's borg image
        sys.exit("the test passed before the runner authorized the new AIO key")
    aio.screenshot("restaurar-clave.png")
    authorize(
        page.locator("p", has_text="Puede que aún debas autorizar esta clave pública")
        .locator("strong")
        .inner_text()
        .strip()
    )
    aio.send(kept)
    if "¡La última prueba fue exitosa!" not in aio.press_borg(TEST, 10):
        sys.exit("the test of the repository and its encryption password failed")
    print(
        f"the test of {kept['repository']} failed until the runner authorized the new AIO key, then passed"
    )

    for turn in ("primera", "segunda"):
        more = page.locator(
            "summary", has_text="Haz clic aquí para mostrar todas las opciones"
        )
        if (
            more.is_visible()
        ):  # once restored, the page lists its backup's options under it
            more.click()
        expect(page.locator("#selected_restore_time option")).to_have_count(
            1
        )  # the first server's one archive
        aio.screenshot(f"restaurar-{turn}.png")
        if "¡La última restauración fue exitosa!" not in aio.press_borg(RESTORE, 30):
            sys.exit(f"the {turn} restore of {kept['archive']} failed")
        print(f"restored {kept['archive']} ({turn} vez)")
    expect(page.locator("input[type=submit][value^='Iniciar']")).to_be_visible()
    aio.screenshot("restaurado.png")

folder, (disk, point) = data_folder()
print(
    f"AIO keeps the restored staff's files in {folder}, on {disk} at {point}, with the suite's containers stopped"
)
if files_folder() is not None or point != "/":
    sys.exit(
        "the restore did not put the staff's files in AIO's own volume on the system disk"
    )
