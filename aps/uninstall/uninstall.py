#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The uninstall's page, served by the server itself, outside Docker, over the One-time link as the Provisionador is.

  uninstall.py serve   serve the page until somebody leaves it, or nobody has it open for half an hour (open.sh)
  uninstall.py link    print a fresh One-time link to the running page

Each step of the page has files of its own: <step>.py answers its routes, www/<step>.html is its text and www/<step>.js
fills it in.
"""

import argparse
import errno
import sys
import threading
import time
from pathlib import Path
from typing import ClassVar

HERE = Path(__file__).resolve().parent
PROVISIONADOR = HERE.parent / "provisionador"
sys.path[:0] = [str(HERE), str(PROVISIONADOR)]

import before
import page

import brand

IDLE = (
    30 * 60
)  # seconds the page stays with nobody at it: an open page asks each minute (www/uninstall.js)


class Uninstall(page.Page):
    STATIC: ClassVar[dict] = {
        **page.static(PROVISIONADOR / "www", brand.FOLDER, HERE / "www"),
        "/": HERE / "www" / "index.html",
    }
    CSP = "default-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    COOKIE = "__Host-uninstall"  # a wizard open on this server keeps its own
    NO_SESSION = "Abre el enlace que mostró el comando."
    LINK_REFUSED = (
        "Este enlace ya se usó o fue reemplazado. Para obtener uno nuevo, vuelve a ejecutar el comando en el "
        "servidor."
    )

    def __init__(self, state_dir):
        super().__init__(state_dir)
        self.asked = time.time()

    def server(self, address=("0.0.0.0", page.PORT)):
        """The page, bound to the wizard's port or, while a wizard has it, to a free one."""
        try:
            httpd = self.bind(address)
        except OSError as error:
            if error.errno != errno.EADDRINUSE:
                raise
            httpd = self.bind((address[0], 0))
        threading.Thread(target=self.close_unused, args=(httpd,), daemon=True).start()
        return httpd

    def close_unused(self, httpd):
        """Ends the page once nobody had it open, nor asked for a link to it, for `IDLE` seconds."""
        while time.time() - max(self.asked, self.state.path.stat().st_mtime) < IDLE:
            time.sleep(IDLE / 60)
        httpd.shutdown()

    def has_session(self, session):
        if found := super().has_session(session):
            self.asked = time.time()
        return found

    def get_state(self):
        return {"fingerprint": self.fingerprint, "motto": brand.MOTTO}

    def leave(self):
        self.closed = True
        return {"ok": True}

    ROUTES: ClassVar[dict] = {
        ("GET", "/api/state"): get_state,
        ("GET", "/api/before"): lambda self: before.facts(),
        ("POST", "/api/leave"): leave,
    }

    def call(self, method, path, query, body):
        route = self.ROUTES.get((method, path))
        return (200, route(self)) if route else (404, {"error": "Ruta desconocida."})


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("command", choices=("serve", "link"))
    parser.add_argument("--state", type=Path, default=HERE.parent / "state")
    args = parser.parse_args()
    if args.command == "link":
        page.print_link(
            page.State(args.state),
            "esta página",
            "el comando",
            "La página no responde. Revisa su registro con: journalctl -u aps-uninstall",
        )
        return
    with Uninstall(args.state).server() as httpd:
        httpd.serve_forever()


if __name__ == "__main__":
    main()
