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
import keep
import memory
import notes
import page
import review
import run

import brand

IDLE = (
    30 * 60
)  # seconds the page stays with nobody at it: an open page asks each minute (www/uninstall.js)


class Refused(Exception):
    """What the page is asked for and cannot do as the uninstall stands."""


NO_ROOM = (
    "No se pudo guardar en el disco del sistema lo que la desinstalación necesita para seguir después de un corte de luz. "
    "Libera espacio y vuelve a intentarlo."
)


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
        self.kept = keep.Kept()
        self.work = None  # the uninstall, once somebody started it (run.py)
        self.starting = threading.Lock()  # one start and one answer at a time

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
        """Ends the page once nobody had it open, nor asked for a link to it, for `IDLE` seconds: never while the
        uninstall runs, and that long after it is done even with somebody there."""
        while True:
            work = self.work
            if not work or work.status == run.STOPPED:
                last = max(self.asked, self.state.path.stat().st_mtime)
                last = max(last, work.ended) if work else last
            else:
                last = work.ended if work.status == run.DONE else time.time()
            if time.time() - last >= IDLE:
                break
            time.sleep(IDLE / 60)
        httpd.shutdown()

    def has_session(self, session):
        if found := super().has_session(session):
            self.asked = time.time()
        return found

    def get_state(self):
        """What the header shows, and the step a link opens: once the uninstall started, where it is."""
        step = "before"
        if self.work:
            step = "done" if self.work.status == run.DONE else "progress"
        return {"fingerprint": self.fingerprint, "motto": brand.MOTTO, "step": step}

    def leave(self):
        if self.work and self.work.status == run.RUNNING:
            raise Refused("La desinstalación está en curso.")
        self.closed = True
        return {"ok": True}

    def open_session(self, session, body):
        """An uninstall that was cut goes on once somebody opens its link."""
        answer = super().open_session(session, body)
        with self.starting:
            if answer[0] == 200 and not self.work and memory.there():
                self.work = run.Work(self.kept, self.marker(), memory.read())
                self.work.start()
        return answer

    def marker(self):
        return self.state.dir.parent / "removing"

    def start(self, body):
        """Starts the uninstall for whoever typed its word and that of each deletion."""
        with self.starting:
            if missing := review.missing(self.kept.delete, body):
                raise Refused(missing)
            if self.work and self.work.status != run.STOPPED:
                raise Refused("La desinstalación ya empezó.")
            work = run.Work(self.kept, self.marker())
            try:
                memory.begin(HERE.parent, work.held())
            except OSError as error:
                print(f"memory: {error!r}", file=sys.stderr)
                raise Refused(NO_ROOM) from error
            self.work = work
            work.start()
        return {"ok": True}

    def answer(self, body):
        """What the person says to the pause."""
        with self.starting:
            if not self.work or not self.work.answer(body.get("answer")):
                raise Refused("La desinstalación ya no espera esa respuesta.")
        return {"ok": True}

    def stop_backup(self):
        """Ends a last backup that hangs."""
        with self.starting:
            if not self.work or not self.work.stop_backup():
                raise Refused("Ya no hay una copia en curso.")
        return {"ok": True}

    def progress(self):
        if not self.work:
            raise Refused("La desinstalación no ha empezado.")
        return self.work.progress()

    def report(self):
        if not self.work or not self.work.report:
            raise Refused("La desinstalación no ha terminado.")
        return {**self.work.report, "file": notes.text(self.work.report)}

    ROUTES: ClassVar[dict] = {
        ("GET", "/api/state"): lambda self, _: self.get_state(),
        ("GET", "/api/before"): lambda self, _: before.facts(),
        ("GET", "/api/keep"): lambda self, _: self.kept.facts(),
        ("POST", "/api/keep"): lambda self, body: self.kept.choose(
            body.get("last"), body.get("delete")
        ),
        ("GET", "/api/review"): lambda self, _: review.facts(self.kept),
        ("POST", "/api/uninstall"): start,
        ("POST", "/api/answer"): answer,
        ("POST", "/api/stop-backup"): lambda self, _: self.stop_backup(),
        ("GET", "/api/progress"): lambda self, _: self.progress(),
        ("GET", "/api/report"): lambda self, _: self.report(),
        ("POST", "/api/leave"): lambda self, _: self.leave(),
    }

    def call(self, method, path, query, body):
        route = self.ROUTES.get((method, path))
        if not route:
            return 404, {"error": "Ruta desconocida."}
        try:
            return 200, route(self, body)
        except Refused as error:
            return 409, {"error": str(error)}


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
