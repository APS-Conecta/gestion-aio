# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A page of this server behind the One-time link, over HTTPS with a certificate of its own: what the Provisionador's
wizard and the uninstall's page (aps/uninstall/uninstall.py) have in common. Each is a `Page` with its files, its texts
and its routes under /api; the link's secret and the sessions are stored only as SHA-256 hashes, and only `print_link`
prints a secret, to the operator's console."""

import base64
import contextlib
import errno
import fcntl
import hashlib
import hmac
import http.cookies
import json
import os
import shutil
import socket
import ssl
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import ports
import tunnel

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".woff2": "font/woff2",
}
MAX_BODY = 1024 * 1024 * 4 // 3  # a people spreadsheet of about 8,000 people, in base64

NOT_JSON = "La solicitud no es JSON válido."


def static(*folders):
    """The page's files by the path each is served at: no request path is ever joined to a directory."""
    return {
        f"/{p.name}": p
        for folder in folders
        for p in folder.iterdir()
        if p.suffix in CONTENT_TYPES
    }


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
    """The page's state: one JSON file, replaced whole under a lock that `serve` and `link` share."""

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
    """The page's temporary self-signed certificate, naming the address the link uses. It is made on
    the first start and kept, so a browser that accepted it still trusts the page after a restart.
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


class Page:
    """What `Server` serves: a subclass gives its files, texts and cookie, and `call`, its routes under /api."""

    STATIC, CSP, COOKIE, NO_SESSION, LINK_REFUSED = {}, "", "", "", ""

    def __init__(self, state_dir):
        self.state = State(state_dir)
        self.fingerprint = None
        self.closed = False  # set by the answer that closes the page

    def bind(self, address):
        """Bind the page, make its certificate and record where it answers, for `print_link`: at `address`, or on the port
        the installer chose (ports.py), and on a free one while something else has that."""
        address = address or ("0.0.0.0", ports.of("page"))
        try:
            httpd = Server(address, Handler)
        except OSError as error:
            if error.errno != errno.EADDRINUSE:
                raise
            httpd = Server((address[0], 0), Handler)
        httpd.app = self
        host, port = httpd.server_address[:2]
        httpd.tls, self.fingerprint = certificate(self.state.dir, host)
        with self.state.change() as s:
            s["server"] = {"host": host, "port": port, "fingerprint": self.fingerprint}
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
                return 401, {"error": self.LINK_REFUSED}, None
            new_session = random_code()
            s["sessions"] = s.get("sessions", []) + [digest(new_session)]
        return 200, {"ok": True}, new_session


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
            status, answer = 401, {"error": app.NO_SESSION}
        else:
            status, answer = app.call(method, path, query, body)
        cookie = (
            f"{app.COOKIE}={new_session}; Path=/; Secure; HttpOnly; SameSite=Strict"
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
        name = self.server.app.COOKIE
        return cookie[name].value if name in cookie else None

    def read_body(self):
        """The whole body, so a refused request leaves the connection in step for the next one."""
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 < length <= MAX_BODY:
            raise ValueError("body size")
        return self.rfile.read(length)

    def send_static(self, path):
        file = self.server.app.STATIC.get(path)
        if file is None:
            return self.send_json(404, {"error": "No encontrado."})
        self.send(
            200,
            CONTENT_TYPES[file.suffix],
            file.read_bytes(),
            {"Content-Security-Policy": self.server.app.CSP},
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


def running_server(state, silent, timeout=60):
    """The record of the page that answers now, waiting for it to start; `silent` is what to say when it does not."""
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
            raise SystemExit(silent)
        time.sleep(0.5)


def print_link(state, program, command, silent):
    """A fresh One-time link to the page that answers, on the console: `program` is what the browser's warning is
    about, `command` what prints another link, and `silent` what to say when the page does not answer."""
    server = running_server(state, silent)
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
        f"El navegador advertirá que la conexión no es privada: {program} usa un certificado propio"
    )
    print("y temporal. Continúa solo si la huella SHA-256 del certificado es:\n")
    print(f"    {server['fingerprint']}\n")
    print(
        f"El enlace sirve una sola vez. Para obtener uno nuevo, vuelve a ejecutar {command}."
    )
