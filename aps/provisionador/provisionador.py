#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Provisionador: the single web wizard that runs the install, opened through the one-time link.

  provisionador.py serve   serve the wizard over HTTPS (the systemd unit the bootstrap installs)
  provisionador.py link    print a fresh one-time link to the running wizard, its QR code, the SSH tunnel
                           recipe and the certificate's fingerprint (the bootstrap's last step, on every
                           run); once the wizard closed at «Listo», the suite's address instead
  provisionador.py publish publish the server's inside address at its claimed name (the host's timer of a
                           release up to v1.4.0, until its upgrade to this one ends)
  provisionador.py release free this machine's claimed name with the claim's own credential, once the
                           person at the terminal says yes; an install in progress waits (#214, #247)
  provisionador.py upgrade stop the suite and set every install step but an owned one to run again
                           (the bootstrap's upgrade of an installed server to this release; the
                           restarted Provisionador then resumes the install by itself)
  provisionador.py fit-model change «IA»'s Model when only a graphics card the server lost could hold it
                           (the host's unit, at each boot)

Its one public surface is the HTTP API under /api, which the page in www/ uses and the wizard-API tests
drive. The state lives in one JSON file on the server, so a reload, a restart or a rerun resumes it.
The link's secret and the sessions are stored only as SHA-256 hashes, and only `link` prints a secret,
to the operator's console. At «Listo», at a first install, the wizard hands over the Recovery sheet first, and only
then the passwords file, and closes: the link and every session stop working, and the Provisionador stops for good.
"""

import argparse
import base64
import contextlib
import fcntl
import hashlib
import hmac
import http.cookies
import json
import math
import os
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar
from urllib.parse import parse_qs

import apps
import copies
import disks
import recovery
import runner
import spreadsheet
import teams
import tunnel
from steps import backups as steps_backups
from steps import components, local_ai, passwords, people, start, storage
from suite import RemoteRefusal, Restored, Suite, Taken, Unreachable

import brand
import deis

HERE = Path(__file__).resolve().parent
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".woff2": "font/woff2",
}
# The page and what it loads, by name, with the brand token file and its fonts: no request path is ever joined to a
# directory.
STATIC = {
    f"/{p.name}": p
    for d in (HERE / "www", brand.FOLDER)
    for p in d.iterdir()
    if p.suffix in CONTENT_TYPES
}
STATIC["/"] = HERE / "www" / "index.html"
# connect-src: the browser-side check that this computer opens the suite at its name.
CSP = (
    "default-src 'self'; img-src 'self' data: https://tile.openstreetmap.org; "
    "connect-src 'self' https://*.gestion.apsconecta.cl; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
STATE_DIR = Path("/var/lib/aps-conecta/provisionador")
SERVICES = (
    HERE.parent / "services.json"
)  # the release's name service and ACME directory
VERSION = HERE.parent / "VERSION"  # the release's tag
PORT = (
    8081  # clear of AIO's 80, 8080 and 8443 and the suite's 443 (Talk's TURN included)
)
COOKIE = "__Host-session"
MAX_BODY = 1024 * 1024 * 4 // 3  # a people spreadsheet of about 8,000 people, in base64

NOT_JSON = "La solicitud no es JSON válido."
NO_SESSION = "Abre el enlace que mostró el comando de instalación."
LINK_REFUSED = (
    "Este enlace ya se usó o fue reemplazado. Para obtener uno nuevo, vuelve a ejecutar el "
    "comando de instalación en el servidor."
)
NO_CENTRE = "Elige primero el centro en «Centro»."
NO_TEAMS = (
    "Guarda primero los equipos en «Equipos»: la planilla trae sus cuentas de cargo."
)
IN_USE = (
    "La dirección {} ya está en uso por otra instalación. Si este establecimiento ya tenía una instalación, "
    "APS Conecta puede liberarla; después presiona «Reintentar»."
)
CENTRE_OF_COPY = (
    "El centro es el de la copia que se restauró, {}, y no puede cambiarse."
)
OLD_SERVER = "Antes de restaurar, confirma que el servidor anterior está apagado."
CENTRE_KEPT = "El centro ya no puede cambiarse: su dirección, {}, ya se obtuvo."
RESTORED_ELSEWHERE = (
    "En este servidor se restauró la instalación de {} desde una copia de seguridad. Vuelve a «Centro» y "
    "elige ese mismo centro."
)
NO_ADDRESS = "Obtén primero la dirección del centro en «Dirección»."
TEAMS_KEPT = "Los equipos ya no pueden cambiarse: se presionó «Instalar»."
DISK_GONE = "Ese disco ya no está en el servidor. Vuelve a abrir «Almacenamiento» para ver sus discos de ahora."
NOT_FOR_FILES = "Ese disco no puede guardar los archivos del personal: {}."
FILES_KEPT = (
    "El disco de los archivos del personal ya no puede cambiarse: se presionó «Instalar» o se restauró una copia "
    "en él."
)
NOT_A_DESTINATION = (
    "Indica dónde se guarda la copia de seguridad: la carpeta de copias de este servidor, un disco u otro "
    "computador."
)
NOT_FOR_BACKUP = "Ese lugar no puede guardar la copia de seguridad: {}."
BACKUP_KEPT = "Tras «Listo», el destino de la copia de seguridad se cambia en «Administración de la suite»."
STORAGE_BUSY = "Espera a que termine la instalación en curso para cambiar el destino de la copia de seguridad."
BACKUP_LINE = "«Almacenamiento»: cambia el destino de la copia de seguridad."
CHOOSE_BACKUP = (
    "Elige en «Almacenamiento» dónde se guarda la copia de seguridad diaria."
)
NIGHT_NOT_IN_COPY = (
    "La copia no dice si las actualizaciones automáticas estaban en pausa ni a qué hora era la ventana nocturna: este "
    f"servidor se actualizará solo, todos los días a las {steps_backups.BACKUP_TIME} UTC (02:00 o 03:00 en Chile "
    "continental). Después de instalar puedes cambiarlo en «Administración de la suite»."
)
NO_BACKUP_DISK = (
    "Ningún disco del servidor tiene espacio suficiente para la copia de seguridad. Libera espacio o "
    "conecta otro disco y vuelve a abrir «Almacenamiento»."
)
NO_FILES_DISK = (
    "Ningún disco del servidor tiene espacio suficiente para los archivos del personal. Libera espacio o "
    "conecta otro disco y vuelve a abrir «Almacenamiento»."
)
NOT_SPREADSHEET = (
    "Sube la planilla del personal como libro de Excel (.xlsx), con su hoja «Personal», o como CSV "
    "delimitado por «;»."
)
PEOPLE_KEPT = "La instalación terminó: el personal se administra ahora en «Cuentas», en APS Conecta Gestión."
NOT_LISTED = "Marca en la lista del personal a las personas que retirarás."
FIRST_ADMIN = (
    "{} es el primer administrador y no puede retirarse. Marca a otra persona como primer administrador "
    "en la planilla y súbela de nuevo."
)
PEOPLE_WRONG = (
    "La planilla del personal tiene errores. Corrígelos en «Equipos» y súbela de nuevo."
)
NO_PEOPLE = "Sube en «Equipos» la planilla del personal, con su primer administrador."
NOT_OFFERED = "Elige solo entre las aplicaciones opcionales que ofrece «Revisar»."
NOT_AI = "Indica si «IA» queda activada o desactivada."
NOT_A_MODEL = "Elige solo entre los modelos que «Revisar» ofrece para este servidor."
AI_BUSY = "Espera a que termine la instalación en curso para activar o desactivar «IA»."
AI_LINE = {True: "«IA»: se activa.", False: "«IA»: se desactiva."}
MODEL_LINE = "«IA»: cambia el modelo."
NOT_LISTO = "La hoja de recuperación y el archivo de contraseñas se entregan en «Listo», cuando la instalación terminó."
NO_SHEET = "Antes de cerrar el asistente, descarga la hoja de recuperación."
CLOSED = (
    "El asistente de instalación se cerró en «Listo»: APS Conecta Gestión está instalada en https://{}.\n"
    "El archivo de contraseñas quedó en este servidor, legible solo por root: {}"
)


def declared_teams(state):
    """The teams «Equipos» declares, as teams.py names them: the standard unidades alone until the operator saves
    its own."""
    return state["teams"] if "teams" in state else teams.declare([], [])


def teams_saved(state):
    """Whether the teams the planilla is made from are the operator's: saved on «Equipos», or kept by «Instalar»."""
    return "teams" in state or "install" in state


def plan(state):
    """The teams «Equipos» declared and, once the centre is chosen, what follows from them, named for its type: the
    cargo accounts, the groups by id, which name each person's cargo, the people the uploaded spreadsheet loads or its
    errors, and the usernames retired with «Retirar»; as «Equipos» and «Revisar» show them. A spreadsheet an earlier
    release took lacks the mark `one_holder`: a person it gave a cargo account's cargo keeps it until the next upload."""
    declared, centre, retired = (
        declared_teams(state),
        state.get("centre"),
        state.get("retired", []),
    )
    if not centre:
        return {
            "teams": declared,
            "cargo_accounts": [],
            "groups": {},
            "people": [],
            "errors": [],
            "retired": retired,
        }
    loaded, errors = spreadsheet.read(
        state.get("spreadsheet"),
        declared,
        centre["type"],
        retired,
        state.get("one_holder", False),
    )
    return {
        "teams": declared,
        "cargo_accounts": [
            {"user": account["user"], "name": account["name"]}
            for account in teams.cargo_accounts(declared, centre["type"])
        ],
        "groups": teams.groups(centre["type"], declared),
        "people": loaded,
        "errors": errors,
        "retired": retired,
    }


def declared(state):
    """The people as «Equipos» declares them: those the spreadsheet loads and the usernames retired."""
    return plan(state)["people"], state.get("retired", [])


def reopen(s, before):
    """After «Instalar», a change to the people reopens their step if it is green or running, so that «Reintentar»
    applies the change, and the install's log says so. A step yet to run finds the change itself once it applied the
    people as they were."""
    step = s.get("install", {}).get("steps", {}).get("people", {})
    if step.get("status") in ("green", "running") and declared(s) != before:
        runner.set_status(s["install"], "people", "failed", [people.CHANGED])


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def json_object(data):
    """`data` as a JSON object, or None when it is not one."""
    try:
        body = json.loads(data)
    except (ValueError, RecursionError):
        return None
    return body if isinstance(body, dict) else None


def known(session, hashes):
    return bool(session) and any(
        hmac.compare_digest(digest(session), h) for h in hashes
    )


def random_code():
    """256 random bits, URL-safe: the link's secret and the session cookie."""
    return base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode()


def fingerprint(pem):
    """A certificate's SHA-256 fingerprint, AA:BB:…, as browsers show it."""
    h = hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest().upper()
    return ":".join(h[i : i + 2] for i in range(0, len(h), 2))


def lan_ip():
    """The address other machines on the network reach this server by: the default route's source."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))  # TEST-NET-1: a route lookup, no packet is sent
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


class State:
    """The wizard's state: one JSON file, replaced whole under a lock that `serve` and `link` share."""

    def __init__(self, directory):
        self.dir = Path(directory)
        self.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(self.dir, 0o700)
        self.path = self.dir / "state.json"

    def read(self):
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}

    @contextlib.contextmanager
    def change(self):
        with open(self.dir / "state.lock", "w", encoding="utf-8") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            data = self.read()
            yield data
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8"
            )
            os.replace(tmp, self.path)


def certificate(directory, host):
    """The wizard's temporary self-signed certificate, naming the address the link uses. It is made on
    the first start and kept, so a browser that accepted it still trusts the wizard after a restart.
    Returns the server's TLS context and the certificate's fingerprint."""
    crt, key = directory / "tls.crt", directory / "tls.key"
    if not (crt.exists() and key.exists()):
        names = dict.fromkeys(["127.0.0.1", lan_ip() if host == "0.0.0.0" else host])
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "ec",
                "-pkeyopt",
                "ec_paramgen_curve:P-256",
                "-nodes",
                "-days",
                "365",
                "-subj",
                "/O=APS Conecta/CN=APS Conecta Gestion",
                "-addext",
                "subjectAltName=" + ",".join(f"IP:{n}" for n in names),
                "-keyout",
                str(key),
                "-out",
                str(crt),
            ],
            check=True,
            capture_output=True,
        )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(crt, key)
    return context, fingerprint(crt.read_text(encoding="ascii"))


def stored_files(state):
    """The files disk the operator chose on «Almacenamiento», by its id, or None."""
    return state.get("storage", {}).get("files")


def stored(state):
    """What the operator chose on «Almacenamiento»: the files disk, by its id, and the backup destination, each None
    until chosen."""
    return stored_files(state), state.get("storage", {}).get("backups")


def restore_begun(state):
    """Whether a restore began to overwrite this server and has not ended well."""
    restore = state.get("restore", {})
    return bool(restore.get("begun")) and restore["status"] != "done"


def upgrading(state):
    """Whether the install under way is the one command's upgrade of an installed server."""
    return bool(state.get("install", {}).get("upgrade"))


def copied_night(state):
    """`Suite.night` as the restored copy had it, None without one; an upgrade finds this server's own."""
    return None if upgrading(state) else state.get("restore", {}).get("night")


def model_known(suite, state):
    """The tag of the Model picked on «Revisar» while it is still to be written; otherwise of the one in use, which an
    admin may have switched on «IA»'s page too, or the last one known while the suite does not answer. None before
    any."""
    if "install" in state and not state["install"].get("repick"):
        with contextlib.suppress(Unreachable):
            return local_ai.in_use(suite) or state.get("model")
    return state.get("model")


def sheet_pending(state):
    """Whether «Listo» still waits for the Recovery sheet's download, as the run that reached it recorded."""
    return state.get("sheet_pending", False)


class Provisionador:
    def __init__(self, state_dir, register, suite):
        self.state = State(state_dir)
        self.register = deis.Register(register)
        self.slugs = deis.slugs(self.register.every)
        self.suite = suite
        self.fingerprint = None
        self.install_lock = threading.Lock()
        # held while the wizard looks at copies or restores one
        self.copies_lock = threading.Lock()
        self.worker = None  # the install running in the background, if any
        self.closed = False  # set by the answer that closes the wizard

    def server(self, address=("0.0.0.0", PORT)):
        """Bind the wizard, make its certificate and record where it answers, for `link`."""
        httpd = Server(address, Handler)
        httpd.app = self
        host, port = httpd.server_address[:2]
        httpd.tls, self.fingerprint = certificate(self.state.dir, host)
        with self.state.change() as s:
            s["server"] = {"host": host, "port": port, "fingerprint": self.fingerprint}
            if install := s.get("install"):
                runner.match_steps(install)
            if s.get("restore", {}).get("status") == "running":
                s["restore"].update(status="failed", reason=copies.CUT)
        if not s.get("address"):
            # What a look at copies or a restore the Provisionador did not finish left; «Dirección» asks again.
            with contextlib.suppress(Unreachable, OSError):
                self.suite.close_copies_view()
        if install and runner.unfinished(install):
            runner.log(self.state, runner.RESUMED)
            self.run_install(
                {
                    name
                    for name, step in install["steps"].items()
                    if step["status"] == "running"
                }
            )
        return httpd

    def has_session(self, session):
        return known(session, self.state.read().get("sessions", []))

    def open_session(self, session, body):
        """POST /api/session {"link": <the link's secret>}: a link that matches is spent, whoever opens
        it. A browser that already has a session keeps it; otherwise the link opens a new one. Returns
        the new session, if any."""
        code = body.get("link")
        with self.state.change() as s:
            matches = (
                isinstance(code, str)
                and s.get("link")
                and hmac.compare_digest(digest(code), s["link"])
            )
            if matches:
                s["link"] = None
            if known(session, s.get("sessions", [])):
                return 200, {"ok": True}, None
            if not matches:
                return 401, {"error": LINK_REFUSED}, None
            new_session = random_code()
            s["sessions"] = s.get("sessions", []) + [digest(new_session)]
        return 200, {"ok": True}, new_session

    def name(self, code):
        """The establishment's name: its slug from the slug table under the name service's suffix."""
        return f"{self.slugs[code]}.{self.suite.suffix}"

    def address(self, state):
        """The centre's name and whether it is claimed."""
        claimed, centre = state.get("address"), state.get("centre")
        if claimed:
            return {**claimed, "claimed": True}
        return centre and {"name": self.name(centre["code"]), "claimed": False}

    def shown(self, state):
        """The plan as «Equipos» and «Revisar» show it, with whether its teams are saved, which the planilla waits for,
        and the people a corrected spreadsheet drops though the install made their account, by username and name:
        «Reintentar» retires them."""
        found, centre = plan(state), state.get("centre")
        made = (
            people.made(self.state.dir, declared_teams(state), centre["type"])
            if centre
            else {}
        )
        listed = {person["user"] for person in found["people"]}
        return {
            **found,
            "teams_saved": teams_saved(state),
            "dropped": [
                {"user": user, "name": name}
                for user, name in made.items()
                if found["people"] and user not in listed
            ],
        }

    def used(self, state, tag):
        """The tag that the fit rule takes as the Model in use, which the step keeps: before «Instalar» the restored
        copy's, None without one, whatever the operator picks; after it, `tag`."""
        return tag if "install" in state else state.get("restore", {}).get("model")

    def to_install(self, state, tag):
        """The Model of the list «IA» would install with this tag picked, or the preselected one."""
        return local_ai.chosen(
            self.suite.hardware(), self.suite.gpu(), tag, self.used(state, tag)
        )

    def marked(self, busy, state):
        """The tag of the Model «Revisar» marks: the one in use once «Instalar» was pressed, also one it does not
        offer, and before it the operator's pick, the restored copy's or the preselected one. While the install runs,
        the last one known."""
        tag = state.get("model") if busy else model_known(self.suite, state)
        if tag and "install" in state:
            return tag
        return self.to_install(state, tag)["model"]

    def ai(self, busy, state):
        """«IA» as «Revisar» shows it: whether it is on, the GPU the suite port found, whether this server reaches
        «IA»'s minimum and, when it does not, why — the row cannot be turned on — and, on a server that does reach
        it, whether the Speech model will run and why, all before «Instalar» — and the Models the fit rule allows,
        each with its name and download size and, with a GPU, every one but E2B with the note that it is untested on
        one, and the Model in use when it is none of them, with no download size:
        the one `marked` answers is marked, so the Operator can pick another fitting one; while an upgrade runs on a
        server between the suite's own floor and the minimum «IA» needs, why the upgrade keeps the engine as it is and
        installs no app — the summary's line under the choice."""
        hardware = self.suite.hardware()
        gpu = self.suite.gpu()
        shown = {
            "chosen": bool(state.get("ai")),
            "gpu": local_ai.FOUND[local_ai.vendor(gpu)],
            "fits": local_ai.fits(hardware),
        }
        if shown["fits"]:
            wanted = local_ai.speech_on(hardware["memory_gib"])
            shown["speech"] = {
                "on": wanted,
                "reason": (
                    local_ai.SPEECH_YES
                    if wanted
                    else local_ai.SPEECH_NO.format(
                        hardware["memory_gib"], local_ai.SPEECH_MEMORY_GIB
                    )
                ),
            }
            marked = self.marked(busy, state)
            shown["models"] = [
                {
                    "model": model["model"],
                    "name": model["name"],
                    "download_gb": model["download_gb"],
                    "picked": model["model"] == marked,
                }
                | ({"note": local_ai.UNTESTED} if gpu and model != local_ai.E2B else {})
                for model in local_ai.fitting(
                    hardware, gpu, used=self.used(state, marked)
                )
            ]
            if not any(model["picked"] for model in shown["models"]):
                shown["models"].append(
                    {
                        "model": marked,
                        "name": marked,
                        "download_gb": None,
                        "picked": True,
                    }
                )
        else:
            shown["reason"] = local_ai.TOO_SMALL
        if (
            shown["chosen"]
            and upgrading(state)
            and local_ai.SUITE_MEMORY_GIB
            < hardware["memory_gib"]
            < local_ai.MINIMUM_SERVER_GIB
        ):
            shown["note"] = local_ai.BELOW.format(
                hardware["memory_gib"], local_ai.MINIMUM_SERVER_GIB
            )
        return shown

    def get_state(self, query, body):
        busy, state = self.snapshot()
        return 200, {
            "fingerprint": self.fingerprint,
            "motto": brand.MOTTO,
            "centre": state.get("centre"),
            "address": self.address(state),
            "restore": self.restore_shown(state),
            "components": list(components.chosen(self.suite.hardware()).values()),
            "apps": [
                app["name"] for app in apps.MANIFEST if app["id"] not in apps.OPTIONAL
            ],
            "optional_apps": [
                {
                    "id": app["id"],
                    "name": app["name"],
                    "summary": app["summary"],
                    "chosen": app["id"] in state.get("optional", ()),
                }
                for app in apps.MANIFEST
                if app["id"] in apps.OPTIONAL
            ],
            "ai": self.ai(busy, state),
            **self.shown(state),
            "install": self.progress(busy, state),
        }

    def get_register(self, query, body):
        return 200, self.register.facets()

    def get_establishments(self, query, body):
        """GET /api/establishments?region=&comuna=&type=&name=: the register rows matching every filter — the
        register's test establishments among them on a test build, whose «Centro» lists them for the dev sandbox's
        operator to pick (#214); a release's never does."""
        filters = {
            k: v[0]
            for k, v in parse_qs(query).items()
            if k in ("region", "comuna", "type", "name")
        }
        return 200, self.register.search(**filters, tests=self.suite.test_build)

    def post_centre(self, query, body):
        """POST /api/centre {"code", "point"?}: the establishment, at its official point or where the
        operator moved it."""
        code = body.get("code")
        row = self.register.by_code.get(code) if isinstance(code, str) else None
        if row is None:
            return 404, {"error": "Ese establecimiento no está en el registro DEIS."}
        moved = body.get("point")
        point = None if moved is None else deis.point(moved)
        if moved is not None and point is None:
            return 400, {
                "error": "El punto del mapa debe tener una latitud entre -90 y 90 y una longitud "
                "entre -180 y 180."
            }
        centre = deis.centre(row, point)
        claimed = self.suite.claimed()
        if claimed and claimed["code"] != code:
            return 409, {"error": CENTRE_KEPT.format(claimed["name"])}
        with self.state.change() as s:
            if runner.restored(s) and s["centre"]["code"] != code:
                return 409, {"error": CENTRE_OF_COPY.format(s["centre"]["name"])}
            s["centre"] = centre
        return 200, {"centre": centre}

    def post_address(self, query, body):
        """POST /api/address: claim the centre's name through the suite port, which reuses a claim that succeeded
        before and takes back a restored server's own name, and publish the server's inside address. The name comes from the slug table; nothing is asked."""
        with self.state.change() as s:
            centre = s.get("centre")
            if centre is None:
                return 409, {"error": NO_CENTRE}
            if not s.get("address"):
                if self.copies_lock.locked():
                    return 409, {"error": copies.BUSY}
                self.suite.close_copies_view()
                name = self.name(centre["code"])
                try:
                    claimed = self.suite.claim(centre["code"], name)
                except Taken:
                    return 409, {"error": IN_USE.format(name)}
                except Restored as restored:
                    return 409, {"error": RESTORED_ELSEWHERE.format(restored.name)}
                self.suite.publish(lan_ip())
                s["address"] = {"name": claimed}
        return 200, {"address": self.address(self.state.read())}

    def get_copies(self, query, body):
        """GET /api/copies, «Restaurar una copia»: where the copies may be, each disk of the server besides the system
        disk, with why it cannot be read when it cannot, and the backup folder of a server like this one; and `files`,
        each disk with why it may not hold the staff's files."""
        listed = self.suite.disks()
        return 200, {
            "disks": [
                {**disk, "reasons": {"copies": disks.reasons(disk)["backups"]}}
                for disk in listed
                if not disk["system"]
            ],
            "files": [
                {**disk, "reasons": {"files": disks.reasons(disk)["files"]}}
                for disk in listed
            ],
            "folder": steps_backups.BACKUP_FOLDER,
        }

    def post_copies(self, query, body):
        """POST /api/copies {"place": {"disk": id} | {"folder": path} | {"ssh": {host, port, user, folder}}, "key": the
        copies' key}: the copies there, newest first, each with its time and the bytes it takes restored, and the suite
        they are of: its address and, when the register has its DEIS code, its establishment. The copies' key is kept
        nowhere: it goes to Borg and to AIO's own test, and AIO forgets it before the answer. Another computer is
        reached with AIO's own key, which is made first when AIO has none; its refusal carries that key's public half,
        as POST /api/storage's does."""

        def look(place, key):
            opened = copies.opened(self.suite, *place, key)
            row = self.register.by_code.get(opened.pop("code"))
            del opened["version"], opened["release"]  # no copy is chosen yet
            return 200, {**opened, "centre": row and deis.establishment(row)}

        return self.at_copies(body, look)

    def at_copies(self, body, act):
        """What `act` answers with the request's place, as the suite port takes it, and key: one look or restore at a
        time, and only before the server has an address of its own. A 202 goes on in the background, and that work gives
        the copies back."""
        place, key = body.get("place"), body.get("key")
        if not isinstance(place, dict) or place.keys() not in (
            {"disk"},
            {"folder"},
            {"ssh"},
        ):
            return 400, {"error": copies.NO_PLACE}
        [(kind, where)] = place.items()
        if kind == "ssh":
            try:
                where = steps_backups.remote(where)
            except ValueError as refused:
                return 400, {"error": str(refused)}
        if not isinstance(where, str) or kind == "folder" and not where.startswith("/"):
            return 400, {"error": copies.NO_PLACE}
        if not (isinstance(key, str) and key.strip()):
            return 400, {"error": copies.NO_KEY}
        if not self.copies_lock.acquire(blocking=False):
            return 409, {"error": copies.BUSY}
        status = None
        try:
            with self.state.change() as s:  # once an address being claimed is stored
                if s.get("address") or "install" in s:
                    return 409, {"error": copies.STARTED}
            folders = ("",)
            if kind == "disk":
                where = next(
                    (disk for disk in self.suite.disks() if disk["id"] == where), None
                )
                if where is None:
                    return 400, {"error": copies.DISK_GONE}
                if reason := disks.reasons(where)["backups"]:
                    return 400, {"error": copies.UNFIT.format(reason)}
                folders = (steps_backups.COPIES, steps_backups.BACKUP_FOLDER[1:])
            elif kind == "ssh":
                public = self.suite.ssh_key()
            status, answer = act((where, folders), key.strip())
            return status, answer
        except copies.Unopened as why:
            return 400, {"error": str(why)}
        except RemoteRefusal as why:
            return 400, {"error": str(why), "key": public}
        except (Unreachable, OSError) as error:
            print(f"copies: {error}", file=sys.stderr)
            return 503, {"error": copies.NOT_OPENED}
        finally:
            if status != 202:
                self.copies_lock.release()

    def restore_shown(self, state):
        """The restore as the page shows it, None before any: its status, running, failed or done, why it failed, the
        copy's time, once it began to overwrite this server the files disk a repeat keeps, and the notice of a copy
        without a night."""
        restore = state.get("restore")
        told = runner.restored(state) and not (upgrading(state) or copied_night(state))
        return restore and {
            "status": restore["status"],
            "reason": restore.get("reason"),
            "time": restore["time"],
            "files": restore["files"] if restore["begun"] else None,
            "notice": NIGHT_NOT_IN_COPY if told else None,
        }

    def post_restore(self, query, body):
        """POST /api/restore {"place", "key": as POST /api/copies takes them, "archive": the copy's, "files": the files
        disk's id, "lost": true, the operator's word that everything after the copy goes, "old_server_off": true, their
        word that the old server is off, whose nightly backup writes to the same copies}: AIO restores the copy in the
        background, and GET /api/state follows it. Nothing begins unless the files disk is the server's, may hold the
        files, has room for the copy and is not on the drive that holds the copies; nor for copies whose address this
        wizard's name service would not give back, or a copy whose Nextcloud this release cannot carry on or that a newer
        release made. A restore that was cut is asked again the same way, on the disk it began to write."""
        if body.get("lost") is not True:
            return 400, {"error": copies.CONFIRM_LOST}
        if body.get("old_server_off") is not True:
            return 400, {"error": OLD_SERVER}
        archive, chosen = body.get("archive"), body.get("files")

        def begin(place, key):
            listed = self.suite.disks()
            by_id = {disk["id"]: disk for disk in listed}
            before = self.state.read().get("restore", {})
            begun = before.get("begun", False)
            if begun and before["files"] not in by_id:
                raise copies.Unopened(copies.KEPT_DISK_GONE)
            if not isinstance(chosen, str):
                raise copies.Unopened(copies.FILES_DISK)
            files = by_id.get(chosen)
            if files is None:
                raise copies.Unopened(copies.FILES_DISK_GONE)
            if reason := disks.reasons(files)["files"]:
                raise copies.Unopened(NOT_FOR_FILES.format(reason))
            where, _ = place
            held = (
                where["drive"]
                if isinstance(where, dict)
                else None
                if copies.elsewhere(where)
                else disks.holder(listed, os.path.realpath(where))
            )
            if held == files["drive"]:
                raise copies.Unopened(copies.SAME_DRIVE)
            if begun and before["files"] != chosen:
                raise copies.Unopened(
                    copies.KEEP_DISK.format(storage.disk_name(by_id[before["files"]]))
                )
            named = isinstance(archive, str) and copies.NAME.fullmatch(archive)
            opened = copies.opened(self.suite, *place, key, archive if named else "")
            copy = next((c for c in opened["copies"] if c["archive"] == archive), None)
            if copy is None:
                raise copies.Unopened(copies.NOT_LISTED)
            own = VERSION.read_text(encoding="utf-8").strip()
            copies.carried_on(opened["version"], opened["release"], own)
            row = self.register.by_code.get(opened["code"])
            if row is None or self.name(opened["code"]) != opened["address"]:
                raise copies.Unopened(copies.NOT_OURS.format(opened["address"]))
            if copy["size"] is None:
                raise copies.Unopened(copies.NO_SIZE)
            # What a cut restore wrote is written over: a repeat has the room the first had.
            free = (
                before["free"]
                if begun
                else {disk["id"]: disk["free"] for disk in listed}
            )
            if not disks.room_for(
                [{**disk, "free": free.get(disk["id"], 0)} for disk in listed],
                chosen,
                copy["size"],
            ):
                raise copies.Unopened(
                    copies.NO_ROOM.format(
                        math.ceil(copy["size"] / 10**9),
                        disks.FLOORS["program"] // 10**9,
                    )
                )
            with self.state.change() as s:
                s["restore"] = {
                    "status": "running",
                    "time": copy["time"],
                    "files": chosen,
                    "free": free,
                    "begun": begun,
                }
                started = self.restore_shown(s)
            threading.Thread(
                target=self.run_restore,
                args=(place, key, archive, files, deis.centre(row, None)),
                daemon=True,
            ).start()
            return 202, {"restore": started}

        return self.at_copies(body, begin)

    def run_restore(self, place, key, archive, files, centre):
        """The restore `post_restore` checked, in the background: the files disk mounted for good, then AIO's own
        restore. The wizard then has the copy's centre, the files disk, whether its suite ran «IA» and with which
        Model, and its night."""

        def begin():
            with self.state.change() as s:
                s["restore"]["begun"] = True
            if folder:
                self.suite.place_files(folder)

        try:
            folder = (
                None
                if files["system"]
                else f"{storage.kept_mounted(self.suite, files)}/{storage.FOLDER}"
            )
            if not self.state.read()["restore"]["begun"] and (
                self.suite.files_held() or folder and self.suite.carries_files(folder)
            ):
                raise copies.Unopened(copies.FILES_THERE)
            containers, night = copies.restore(self.suite, *place, key, archive, begin)
            model = local_ai.own_tag(self.suite.copied_model())
            with self.state.change() as s:
                s["restore"].update(status="done", model=model, night=night)
                s["model"] = model
                s["centre"] = centre
                s["storage"] = {"files": files["id"]}
                s["ai"] = "ollama" in containers and local_ai.fits(
                    self.suite.hardware()
                )
        except (copies.Unopened, RemoteRefusal) as why:
            with self.state.change() as s:
                s["restore"].update(status="failed", reason=str(why))
        except Exception:  # noqa: BLE001 whatever stops it, the operator gets a reason and may repeat it
            traceback.print_exc()
            with self.state.change() as s:
                reason = copies.CUT if s["restore"]["begun"] else copies.NOT_OPENED
                s["restore"].update(status="failed", reason=reason)
        finally:
            self.copies_lock.release()

    def get_storage(self, query, body):
        """GET /api/storage, «Almacenamiento»: the server's disks as the suite port reads them now, each with what it
        may hold or why it can't, the files disk and the backup destination. It is its own answer, not GET
        /api/state's, which the progress polls: reading the free space of a disk that isn't mounted mounts it read-only
        for a moment."""
        state = self.state.read()
        return 200, self.storage(self.suite.disks(), *stored(state), state)

    def ai_room(self, state):
        """The room «IA» takes on the system disk, in bytes: the chosen Model's download — the one the row
        marks before «Instalar» —, the embedding model's where it may run and the engine's images, or 0 while the choice
        is off. The disk check counts it beside the program floor."""
        if not state.get("ai"):
            return 0
        return local_ai.room(
            self.suite.hardware(),
            self.suite.gpu(),
            self.to_install(state, state.get("model")),
        )

    def storage(self, listed, files, backups, state):
        """GET /api/storage's answer, with AIO's public key for remote backups when the backup goes to another
        computer. During an upgrade the backup destination is the one AIO holds, {"kept": destination}, for after
        «Listo» «Administración de la suite» owns it: «Almacenamiento» shows it locked."""
        held = steps_backups.held_destination(self.suite, upgrading(state))
        found = disks.shown(
            listed,
            files,
            {"kept": held} if held else backups,
            "install" in state,
            self.ai_room(state),
            runner.restored(state),
        )
        return {
            **found,
            "backups_locked": upgrading(state),
            "ssh_key": self.suite.ssh_key()
            if "ssh" in (found["backups"] or {})
            else None,
        }

    def post_storage(self, query, body):
        """POST /api/storage {"files": id, "backups": {"disk": id} | {"folder": true} | {"ssh": {host, port, user,
        folder}}}, either or both: the files disk and the backup destination, each where «Almacenamiento» offers it
        beside the other. The files disk stays once «Instalar» was pressed or a copy was restored on it: the one stored,
        or the system disk on a server installed before «Almacenamiento». Another computer is tested at once, with AIO's
        key, which is made first when AIO has none; a refusal carries its public half. The backup destination may change
        until «Listo», though not while the steps run nor during an upgrade, when «Administración de la suite» owns
        it; a change after «Instalar» runs «Almacenamiento» and «Copias de seguridad» again, then the end-of-install
        check. The answer is GET's, from the same reading of the disks."""
        backups = body.get("backups")
        if (
            "backups" in body
            and backups != {"folder": True}
            and not (
                isinstance(backups, dict)
                and len(backups) == 1
                and (isinstance(backups.get("disk"), str) or "ssh" in backups)
            )
        ):
            return 400, {"error": NOT_A_DESTINATION}
        if "backups" in body and upgrading(self.state.read()):
            # during an upgrade «Administración de la suite» owns the destination, as after «Listo»
            return 409, {"error": BACKUP_KEPT}
        if "ssh" in (backups or {}):
            try:
                repo = steps_backups.remote(backups["ssh"])
            except ValueError as refused:
                return 400, {"error": str(refused)}
            key = self.suite.ssh_key()
            try:
                self.suite.reachable(repo)
            except Unreachable as failure:
                return 400, {"error": str(failure), "key": key}
        listed = self.suite.disks()
        with self.install_lock:
            busy, state = self.snapshot()
            installed, (files, held) = "install" in state, stored(state)
            files, backups = body.get("files", files), body.get("backups", held)
            found = disks.shown(
                listed,
                files,
                backups,
                installed,
                self.ai_room(state),
                runner.restored(state),
            )
            by_id = {disk["id"]: disk for disk in found["disks"]}
            chosen = [("files", files, NOT_FOR_FILES)] if "files" in body else []
            place = (
                None
                if "ssh" in (backups or {})
                else (backups or {}).get("disk")
                or next(disk["id"] for disk in found["disks"] if disk["system"])
            )
            if "backups" in body and place:
                chosen.append(("backups", place, NOT_FOR_BACKUP))
            for part, disk_id, refused in chosen:
                if disk_id not in by_id:
                    return 400, {"error": DISK_GONE}
                if not by_id[disk_id][part]:
                    return 400, {
                        "error": refused.format(by_id[disk_id]["reasons"][part])
                    }
            moved = installed and backups != held
            if (
                moved and place and by_id[place]["free"] < disks.FLOORS["backup"]
            ):  # the floors are off once installed,
                return 400, {
                    "error": NOT_FOR_BACKUP.format(disks.NO_ROOM)
                }  # but a new disk needs a backup's room
            if (
                found["files_locked"]
                and "files" in body
                and files
                != disks.shown(listed, stored_files(state), held, True)["files"]
            ):
                return 409, {"error": FILES_KEPT}
            if moved and state["install"].get("listo"):
                return 409, {"error": BACKUP_KEPT}
            if moved and busy:
                return 409, {"error": STORAGE_BUSY}
            with self.state.change() as s:
                s["storage"] = {
                    **s.get("storage", {}),
                    "files": files,
                    "backups": backups,
                }
                if moved:
                    runner.reopen(s["install"], "storage", "backups")
                    s["install"]["listo"] = False
                    runner.add_line(s["install"], BACKUP_LINE)
            if moved:
                self.run_install()
        return 200, self.storage(listed, files, backups, state)

    def post_teams(self, query, body):
        """POST /api/teams {"sectors": [names], "programs": [names], "unidades": [names]}: the team each name
        becomes, with its folder, and the cargo accounts they bring once the centre is chosen; the unidades are the
        standard five while the request leaves them out, and a unidad name that clashes with a reserved name, a
        sector or another unidad is refused, as is a program whose jefe.programa-<program> a sector or unidad also holds.
        «Revisar» and «Instalar» follow the last ones posted; once «Instalar» was pressed they stay."""
        try:
            declared = teams.declare(
                body.get("sectors", []), body.get("programs", []), body.get("unidades")
            )
        except ValueError as refusal:
            return 400, {"error": str(refusal)}
        with self.install_lock, self.state.change() as s:
            if s.get("install"):
                return 409, {"error": TEAMS_KEPT}
            s["teams"] = declared
            s["unidades_editable"] = True  # its unidades are the operator's, even none
            return 200, self.shown(s)

    def get_spreadsheet(self, query, body):
        """GET /api/spreadsheet: the blank people workbook, built for the centre's type once it is chosen and for the
        teams once «Equipos» is saved, for the operator to fill in: its file name and its bytes, base64."""
        state = self.state.read()
        centre = state.get("centre")
        if centre is None:
            return 409, {"error": NO_CENTRE}
        if not teams_saved(state):
            return 409, {"error": NO_TEAMS}
        workbook = spreadsheet.template(centre["type"], declared_teams(state))
        return 200, {
            "file": spreadsheet.FILE,
            "content": base64.b64encode(workbook).decode(),
        }

    def post_people(self, query, body):
        """POST /api/people {"file": its name, "content": its bytes, base64}: the people spreadsheet, as Excel or CSV,
        kept as its rows.
        The plan then lists the people it loads or each of its errors, and reads it again whenever the teams change;
        «Instalar» and «Reintentar» wait for one that loads people. From «Instalar» on, a corrected one updates the
        people already loaded once «Reintentar» applies it; at «Listo» it stays."""
        try:
            uploaded = spreadsheet.rows(
                base64.b64decode(body.get("content"), validate=True)
            )
        except (TypeError, ValueError):
            return 400, {"error": NOT_SPREADSHEET}
        with self.install_lock, self.state.change() as s:
            if s.get("install", {}).get("listo"):
                return 409, {"error": PEOPLE_KEPT}
            before = declared(s)
            s["spreadsheet"] = uploaded
            s["one_holder"] = True
            reopen(s, before)
            return 200, self.shown(s)

    def post_retire(self, query, body):
        """POST /api/retire {"users": [usernames]}, «Retirar» once confirmed: each of these people the list shows keeps
        their account, files and shares, disabled and in no managed group, whatever spreadsheet follows; from
        «Instalar» on, «Reintentar» applies it. The first administrator is not retired; at «Listo» nobody is."""
        users = body.get("users")
        with self.install_lock, self.state.change() as s:
            if s.get("install", {}).get("listo"):
                return 409, {"error": PEOPLE_KEPT}
            listed = {person["user"]: person for person in plan(s)["people"]}
            if not (
                isinstance(users, list)
                and users
                and all(isinstance(user, str) and user in listed for user in users)
            ):
                return 400, {"error": NOT_LISTED}
            if admin := [
                listed[user]["name"] for user in users if listed[user]["admin"]
            ]:
                return 409, {"error": FIRST_ADMIN.format(admin[0])}
            before = declared(s)
            s["retired"] = sorted({*s.get("retired", []), *users})
            reopen(s, before)
            return 200, self.shown(s)

    def snapshot(self):
        """Whether the install runs, then the state, in that order: an install that ends between the two readings
        has recorded how it ended, so a poll never answers «failed» for an install reaching «Listo»."""
        return self.worker is not None and self.worker.is_alive(), self.state.read()

    def progress(self, busy, state):
        """None before «Instalar»; otherwise each step, the install's log, and, once AIO runs only our components, each
        container as AIO reports it, a component's under its «Revisar» name. «done» means «Listo». A reading of the
        containers that fails says why, and the next one asks again."""
        install = state.get("install")
        if not install:
            return None
        running = busy or runner.unfinished(install)
        answer = {
            "status": "done"
            if install.get("listo")
            else "installing"
            if running
            else "failed",
            "steps": runner.progress(install),
            "log": install.get("log", []),
            "sheet_pending": sheet_pending(state),
        }
        if install["steps"].get("components", {}).get("status") == "green":
            try:
                answer["containers"] = [
                    {"name": components.named(c), "state": c["state"]}
                    for c in self.suite.containers()
                ]
            except Unreachable as outage:
                answer.update(containers=[], error=str(outage))
        return answer

    def run_install(self, interrupted=()):
        """The install's steps, in the background, with what they need to know."""
        state = self.state.read()
        loaded, retired = declared(state)
        files, backups = stored(state)
        context = SimpleNamespace(
            suite=self.suite,
            centre=state["centre"],
            name=state["address"]["name"],
            inside=lan_ip(),
            folder=self.state.dir,
            interrupted=frozenset(interrupted),
            optional=frozenset(state.get("optional", ())),
            ai=bool(state.get("ai")),
            model=state.get("model"),
            repick=state.get("install", {}).get("repick", False),
            teams=declared_teams(state),
            people=loaded,
            retired=retired,
            declared=lambda: declared(self.state.read()),
            upgrade=upgrading(state),
            restored=runner.restored(state),
            night=copied_night(state),
            files=files,
            backups=backups,
            log=lambda text: runner.log(self.state, text),
        )

        def adopt(declared, optional):
            """The teams and the optional apps of the restored copy, from here on this server's own."""
            with self.state.change() as s:
                s["teams"], s["unidades_editable"] = declared, True
                s["optional"] = sorted({*s.get("optional", ()), *optional})
                context.teams, context.optional = declared, frozenset(s["optional"])

        context.adopt = adopt
        self.worker = threading.Thread(
            target=runner.run, args=(self.state, context), daemon=True
        )
        self.worker.start()

    def post_install(self, query, body):
        """POST /api/install {"optional": [ids]}, «Instalar» and «Reintentar»: the steps not
        green yet run in the background and GET /api/state shows their progress. The optional apps ticked on «Revisar»
        are those of the first «Instalar», which keeps the files disk «Revisar» showed and waits for one with room. Both
        wait for a spreadsheet that loads people, but on a restored server, whose people are the copy's. While the steps
        run, or at «Listo», pressing it again starts nothing more."""
        optional = body.get("optional", [])
        if not (
            isinstance(optional, list)
            and all(isinstance(app, str) and app in apps.OPTIONAL for app in optional)
        ):
            return 400, {"error": NOT_OFFERED}
        with self.install_lock:
            busy, state = self.snapshot()
            if not state.get("address"):
                return 409, {"error": NO_ADDRESS}
            if not runner.restored(state) and not plan(state)["people"]:
                return 409, {
                    "error": PEOPLE_WRONG if plan(state)["errors"] else NO_PEOPLE
                }
            first = not state.get("install")
            if first:
                found = disks.shown(
                    self.suite.disks(),
                    *stored(state),
                    ai=self.ai_room(state),
                    restored=runner.restored(state),
                )
                if not found["files"]:
                    return 409, {"error": NO_FILES_DISK}
                if not found["backups"]:
                    may_hold = any(disk["backups"] for disk in found["disks"])
                    return 409, {"error": CHOOSE_BACKUP if may_hold else NO_BACKUP_DISK}
            if not (busy or state.get("install", {}).get("listo")):
                if first:
                    with self.state.change() as s:
                        s["optional"] = sorted(set(optional))
                        s["storage"] = {
                            "files": found["files"],
                            "backups": found["backups"],
                        }
                runner.begin(self.state)
                copied = state.get("restore", {}).get("model")
                if first and runner.restored(state) and state.get("model") != copied:
                    # The operator's pick takes the place of the copy's Model.
                    with self.state.change() as s:
                        s["install"]["repick"] = True
                self.run_install()
        return 202, {"install": self.progress(*self.snapshot())}

    def post_ai(self, query, body):
        """POST /api/ai {"on": true|false} and/or {"model": tag}, «IA» on «Revisar», off by default: the choice
        and the Model pick are kept. A server below «IA»'s minimum refuses to turn it on, with the reason; turning
        it off always works. A Model the fit rule does not offer this server is refused, with the reason. Once
        «Instalar» was pressed, a change runs the «IA» step, the account groups' step, the Suite app's steps and
        every step that is not green again, then the end-of-install check, and «Listo» follows once it is clean: a pick
        that moves is the Model the step installs; a change of the choice alone keeps the Model the connector holds, while
        the fit rule allows it. While the install runs, nothing changes."""
        on, model = body.get("on"), body.get("model")
        if "on" in body and not isinstance(on, bool):
            return 400, {"error": NOT_AI}
        if "on" not in body and "model" not in body:
            return 400, {"error": NOT_AI}
        with self.install_lock:
            busy, state = self.snapshot()
            if busy:
                return 409, {"error": AI_BUSY}
            hardware, marked = self.suite.hardware(), self.marked(busy, state)
            if on and not state.get("ai") and not local_ai.fits(hardware):
                return 409, {"error": local_ai.TOO_SMALL}
            if "model" in body and (
                not isinstance(model, str)
                or model
                not in {
                    found["model"]
                    for found in local_ai.fitting(
                        hardware, self.suite.gpu(), used=self.used(state, marked)
                    )
                }
            ):
                return 400, {"error": NOT_A_MODEL}
            turned = "on" in body and bool(state.get("ai")) != on
            moved = "model" in body and model != marked
            changed = (turned or moved) and "install" in state
            with self.state.change() as s:
                if "on" in body:
                    s["ai"] = on
                if "model" in body:
                    s["model"] = model
                if changed:
                    # «IA» makes its accounts, so their group follows it, and «Inicio» shows it.
                    runner.reopen(
                        s["install"], "local_ai", "account_groups", "suite_steps_again"
                    )
                    if moved:  # the step writes the new pick, not the Model the connector holds
                        s["install"]["repick"] = True
                    s["install"]["listo"] = False
                    runner.add_line(s["install"], AI_LINE[on] if turned else MODEL_LINE)
            if changed:
                self.run_install()
        busy, state = self.snapshot()
        return 200, {
            "ai": self.ai(busy, state),
            "install": self.progress(busy, state),
        }

    def post_sheet(self, query, body):
        """POST /api/sheet, at «Listo»: the Recovery sheet, which the page hands to the operator as a download. Its key
        travels only in this answer."""
        state = self.state.read()
        if not state.get("install", {}).get("listo"):
            return 409, {"error": NOT_LISTO}
        sheet = recovery.text(state["address"]["name"], stored(state)[1], self.suite)
        with self.state.change() as s:
            s["sheet_pending"] = False
        return 200, {"sheet": sheet, "file": recovery.FILE}

    def post_close(self, query, body):
        """POST /api/close, at «Listo» once the Recovery sheet was downloaded (an upgrade does not ask for it): the
        passwords file, whose copy stays on the server. The wizard then closes: the link and every session stop working
        and the Provisionador stops."""
        with self.state.change() as s:
            if not s.get("install", {}).get("listo"):
                return 409, {"error": NOT_LISTO}
            if sheet_pending(s):
                return 409, {"error": NO_SHEET}
            kept = (self.state.dir / passwords.FILE).read_text(encoding="utf-8")
            s.update(link=None, sessions=[], closed=True)
        self.closed = True
        return 200, {"passwords": kept, "file": passwords.FILE}

    ROUTES: ClassVar[dict] = {
        ("GET", "/api/state"): get_state,
        ("GET", "/api/register"): get_register,
        ("GET", "/api/establishments"): get_establishments,
        ("POST", "/api/centre"): post_centre,
        ("POST", "/api/address"): post_address,
        ("GET", "/api/copies"): get_copies,
        ("POST", "/api/copies"): post_copies,
        ("POST", "/api/restore"): post_restore,
        ("GET", "/api/storage"): get_storage,
        ("POST", "/api/storage"): post_storage,
        ("POST", "/api/teams"): post_teams,
        ("GET", "/api/spreadsheet"): get_spreadsheet,
        ("POST", "/api/people"): post_people,
        ("POST", "/api/retire"): post_retire,
        ("POST", "/api/install"): post_install,
        ("POST", "/api/ai"): post_ai,
        ("POST", "/api/sheet"): post_sheet,
        ("POST", "/api/close"): post_close,
    }

    def call(self, method, path, query, body):
        """The route's answer; an outage of the suite's services is answered in Spanish, and the state stays as it
        was. While a restore runs nothing else changes, and one that was cut is repeated before anything else."""
        route = self.ROUTES.get((method, path))
        if route is None:
            return 404, {"error": "Ruta desconocida."}
        if method == "POST":
            state = self.state.read()
            if state.get("restore", {}).get("status") == "running":
                return 409, {"error": copies.RESTORING}
            if restore_begun(state) and path not in ("/api/copies", "/api/restore"):
                return 409, {"error": copies.UNFINISHED}
        try:
            return route(self, query, body)
        except Unreachable as outage:
            return 503, {"error": str(outage)}


class Server(ThreadingHTTPServer):
    daemon_threads = True
    app = None
    tls = None

    def finish_request(self, request, client_address):
        request.settimeout(30)
        try:
            with self.tls.wrap_socket(request, server_side=True) as conn:
                super().finish_request(conn, client_address)
        except OSError:
            pass  # a refused certificate or a dropped connection: nothing for the operator


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 30
    server_version = "Provisionador"
    sys_version = ""

    def log_message(self, format, *args):
        pass  # no request lines: the journal carries no link and no session

    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")

    def dispatch(self, method):
        app = self.server.app
        path, _, query = self.path.partition("?")
        if method == "GET" and not path.startswith("/api/"):
            return self.send_static(path)
        body = {}
        if method == "POST":
            try:
                data = self.read_body()
            except ValueError:
                self.close_connection = (
                    True  # an unread body must not be taken for the next request
                )
                return self.send_json(400, {"error": NOT_JSON})
            if self.headers.get_content_type() != "application/json":
                # Only JSON: another origin (AIO's pages on this host share the cookie) would need a
                # preflight, and none is ever approved.
                return self.send_json(
                    415, {"error": "La solicitud debe enviarse en formato JSON."}
                )
            body = json_object(data)
            if body is None:
                return self.send_json(400, {"error": NOT_JSON})
        session, new_session = self.session(), None
        if (method, path) == ("POST", "/api/session"):
            status, answer, new_session = app.open_session(session, body)
        elif not app.has_session(session):
            status, answer = 401, {"error": NO_SESSION}
        else:
            status, answer = app.call(method, path, query, body)
        cookie = (
            f"{COOKIE}={new_session}; Path=/; Secure; HttpOnly; SameSite=Strict"
            if new_session
            else None
        )
        self.send_json(status, answer, cookie)
        if app.closed:
            threading.Thread(
                target=self.server.shutdown, daemon=True
            ).start()  # the closing answer is sent

    def session(self):
        try:
            cookie = http.cookies.SimpleCookie(self.headers.get("Cookie", ""))
        except http.cookies.CookieError:
            return None
        return cookie[COOKIE].value if COOKIE in cookie else None

    def read_body(self):
        """The whole body, so a refused request leaves the connection in step for the next one."""
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 < length <= MAX_BODY:
            raise ValueError("body size")
        return self.rfile.read(length)

    def send_static(self, path):
        file = STATIC.get(path)
        if file is None:
            return self.send_json(404, {"error": "No encontrado."})
        self.send(
            200,
            CONTENT_TYPES[file.suffix],
            file.read_bytes(),
            {"Content-Security-Policy": CSP},
        )

    def send_json(self, status, answer, cookie=None):
        data = (json.dumps(answer, ensure_ascii=False) + "\n").encode()
        headers = {"Cache-Control": "no-store"}
        if cookie:
            headers["Set-Cookie"] = cookie
        self.send(status, "application/json; charset=utf-8", data, headers)

    def send(self, status, content_type, data, headers):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)


def running_server(state, timeout=60):
    """The record of the wizard that answers now, waiting for it to start."""
    deadline = time.monotonic() + timeout
    while True:
        server = state.read().get("server")
        if server:
            host = "127.0.0.1" if server["host"] == "0.0.0.0" else server["host"]
            try:
                ssl.get_server_certificate((host, server["port"]), timeout=5)
                return state.read()[
                    "server"
                ]  # read again: the record of the server that answered
            except OSError:
                pass
        if time.monotonic() > deadline:
            raise SystemExit(
                "El Provisionador no responde. Revisa su registro con: journalctl -u aps-provisionador"
            )
        time.sleep(0.5)


def closed(state):
    """Once the wizard closed at «Listo», what the console says instead of a link."""
    data = state.read()
    return data.get("closed") and CLOSED.format(
        data["address"]["name"], state.dir / passwords.FILE
    )


def print_link(state_dir):
    state = State(state_dir)
    if done := closed(state):
        print(done)
        return
    server = running_server(state)
    code = random_code()
    with state.change() as s:
        s["link"] = digest(code)
    host = lan_ip() if server["host"] == "0.0.0.0" else server["host"]
    url = f"https://{host}:{server['port']}/#{code}"
    print(
        "Abre este enlace en un computador o teléfono conectado a la red del establecimiento:\n"
    )
    print(f"    {url}\n", flush=True)
    if shutil.which("qrencode"):
        subprocess.run(
            ["qrencode", "-t", "ANSIUTF8", "-m", "2"], input=url.encode(), check=False
        )
    print()
    print(tunnel.recipe(server["port"], f"/#{code}"))
    print(
        "El navegador advertirá que la conexión no es privada: el Provisionador usa un certificado propio"
    )
    print("y temporal. Continúa solo si la huella SHA-256 del certificado es:\n")
    print(f"    {server['fingerprint']}\n")
    print(
        "El enlace sirve una sola vez. Para obtener uno nuevo, vuelve a ejecutar el comando de instalación."
    )


def publish(suite):
    """Publish the inside address the server reports at the claimed name; nothing before the claim."""
    try:
        suite.publish(lan_ip())
    except Unreachable as outage:
        print(outage, file=sys.stderr)
        return 1
    return 0


def says_yes(question):
    """Whether the person at the terminal answers «s»; None without a terminal. The terminal itself is asked, so what a
    pipe feeds the one command is never taken for an answer."""
    try:
        with (
            open("/dev/tty", encoding="utf-8", errors="replace") as typed,
            open("/dev/tty", "w", encoding="utf-8") as shown,
        ):
            print(question, end=" ", file=shown, flush=True)
            return typed.readline().strip() == "s"
    except OSError:
        return None


def release(state, suite):
    """Free this machine's claimed name with the claim's own credential (#214), once the person at the terminal says yes
    to what stops working (#247): the name service drops the name's records and the claim, and the stored claim goes.
    Nothing skips the question; Suite.free is what frees without asking. The wizard's install, if running, is left alone
    and the operator is told to wait, and an outage of the name service keeps the claim."""
    install = state.read().get("install")
    if install and runner.unfinished(install):
        print(
            "La instalación está en curso. Espera a que termine antes de liberar el nombre."
        )
        return 1
    claim = suite.claimed()
    if claim is None:
        print("Esta máquina no tiene un nombre reclamado.")
        return 0
    yes = says_yes(
        f"¿Liberar el nombre {claim['name']}? La dirección dejará de responder y su certificado no se renovará. (s/N)"
    )
    if yes is None:
        print(
            "No se liberó el nombre: hay que confirmarlo en una terminal. Ábrela en el servidor y ejecuta: "
            "sudo aps-conecta liberar"
        )
        return 1
    if not yes:
        print("No se liberó el nombre.")
        return 1
    try:
        suite.free()
    except Unreachable as outage:
        print(outage, file=sys.stderr)
        return 1
    print(f"Se liberó el nombre de {claim['name']}.")
    return 0


def fit_model(suite, retry=60):
    """At the server's boot, «IA» is left with a Model this server can run (steps/local_ai.py): asked again every
    `retry` seconds, with no limit, while the suite starts, is down or has no internet for a download."""
    context = SimpleNamespace(
        suite=suite, log=lambda text: print(text, flush=True), told=False
    )
    while True:
        try:
            local_ai.fit_model(context)
            return 0
        except Unreachable as outage:
            print(outage, file=sys.stderr)
            time.sleep(retry)


def upgrade(suite, state, version):
    """The one command's upgrade of an installed server (install.sh calls it once the new release's bundle and
    mastercontainer are in place): the suite's containers stop, for AIO's page lets its forms be posted again only
    while they do not run, and every install step but an owned one is set to run again, so the Provisionador the
    bootstrap restarts resumes the install by itself and «Listo» follows as at the first install. So does an upgrade
    that finds an unfinished one, whichever steps that one left green, for the stop takes down what they started. A
    first install still under way, or a wizard not yet closed at «Listo», needs no reconcile: the resumed
    Provisionador carries it on as it is, with its start again when this release adds a container the running suite
    lacks, as only a start of the stopped suite creates one. Either way, a people spreadsheet kept as its text, as
    earlier releases kept it, is kept as its rows, an empty one as none; and a team list saved before «Equipos» made the unidades editable,
    which holds none, gains the standard unidades those releases gave every server, once: every save since, and this
    upgrade, mark the state `unidades_editable`, and a marked list is the operator's, even with no unidad. Returns
    None; a failure of the suite's services raises."""
    with state.change() as s:
        if isinstance(text := s.get("spreadsheet"), str):
            if text:
                s["spreadsheet"] = spreadsheet.rows(text.encode())
            else:
                s.pop("spreadsheet")
        if (
            "teams" in s
            and "unidades_editable" not in s
            and all(team["kind"] != "unidad" for team in s["teams"])
        ):
            s["teams"] += teams.declare([], [])
        s["unidades_editable"] = True
    data = state.read()
    install = data.get("install", {})
    # Closed at «Listo», or an unfinished upgrade.
    if not (data.get("closed") if install.get("listo") else install.get("upgrade")):
        # An install still under way: the resumed Provisionador carries it on.
        if install and start.lacking(start.states(suite)):
            with state.change() as s:
                runner.reopen(s["install"], "start")
                s["install"]["listo"] = False
        return
    model = model_known(suite, data)  # «Revisar» marks it while the suite is stopped
    suite.stop()
    with state.change() as s:
        s["model"] = model
        runner.set_upgrade(s["install"], version)
        s.pop("closed", None)
        s.pop("link", None)
    return


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "command",
        choices=("serve", "link", "publish", "release", "upgrade", "fit-model"),
    )
    parser.add_argument(
        "--state",
        type=Path,
        default=STATE_DIR,
        help="state directory (default: %(default)s)",
    )
    args = parser.parse_args(argv)
    if args.command == "link":
        print_link(args.state)
        return 0
    if args.command == "publish":
        return publish(Suite(SERVICES))
    if args.command == "release":
        return release(State(args.state), Suite(SERVICES))
    if args.command == "fit-model":
        return fit_model(Suite(SERVICES))
    if args.command == "upgrade":
        version = VERSION.read_text(encoding="utf-8").strip()
        upgrade(Suite(SERVICES), State(args.state), version)
        return 0
    if done := closed(State(args.state)):
        print(done)
        return 0
    httpd = Provisionador(
        args.state, deis.newest(HERE.parent / "deis"), Suite(SERVICES)
    ).server()
    httpd.serve_forever()
    httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
