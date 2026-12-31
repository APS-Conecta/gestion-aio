# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The acceptance run's one way to open a browser: Chromium through Playwright, which trusts the suite's roots alone: in
a test build Let's Encrypt's staging roots, which its certificate comes from, added to its context; in a release the
system's real roots, as Let's Encrypt's production service issues it. The context adds trust only for those and for
the certificates a check pins after verifying them itself: the wizard's, by the fingerprint the one command printed,
and that of AIO's own page, read from the machine. No check ignores certificate errors. A check that calls gets fake media
devices: Chromium's fake camera and a microphone that plays a steady tone.

Checks import it after `sys.path.insert(0, <aps/acceptance>)`.

It also gives what checks read on the machine (AIO's configuration, the suite's name, the Provisionador's state and
files, and the first password the passwords file lists for an account), makes staff accounts, signs a person in at the
suite's login page and sends a staff member's own requests to Nextcloud, trusting the suite's roots alone. It hears a
page's console errors, uncaught exceptions and content-security-policy violations, reads the fonts a page loaded, reads
what the front's page says while the suite is down (`front_says`), opens the custom menu. On «Equipos» it fills the
people workbook the wizard offers and uploads a people spreadsheet, as the operator does.
"""

import base64
import contextlib
import hashlib
import io
import json
import math
import os
import posixpath
import re
import ssl
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import wave
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree

from playwright.sync_api import Error, expect, sync_playwright

STAGING_ROOTS = Path(__file__).with_name("letsencrypt-staging-roots.pem")
# A test build (v0.0.0-ci.*, aps/release/package.sh) uses the name service's CI deployment and Let's Encrypt's staging
# service, whose roots alone the checks trust; a release's candidate, production's, whose roots the system holds.
TEST_BUILD = os.environ["TAG"].startswith("v0.0.0-ci.")
ROOTS = STAGING_ROOTS if TEST_BUILD else None  # None: the system's roots
AIO_DATA = "/mnt/docker-aio-config/data"  # in AIO's mastercontainer: its configuration and its other files
# AIO's backup as its nightly job makes it, then the suite started again.
NIGHT = "sudo docker exec --env DAILY_BACKUP=1 --env START_CONTAINERS=1 nextcloud-aio-mastercontainer /daily-backup.sh"
LABEL = "org.opencontainers.image.vendor=Nextcloud"  # which AIO's image prune and the night find the suite's images by
NEXTCLOUD = "sudo docker exec --interactive --user www-data nextcloud-aio-nextcloud"  # runs in Nextcloud's container
HOME_APP = "intravox"  # IntraVox, whose «Inicio» every login lands on
MENU_LOGO = "apps/side_menu/img/logo-horizontal.svg"  # in the theme folder: the custom menu's logo
PROVISIONADOR_DATA = "/var/lib/aps-conecta/provisionador"  # on the machine: the Provisionador's state and its files
STORED = "Antes de retirarse.txt"  # 17-install has the retired person store it first, the username as its text
# The people 17-install uploads on «Equipos», each with a cargo and some in a sector or unidad; 47-people checks them but
# the one retired.
PEOPLE = (
    (
        "ana.rojas",
        "Ana María",
        "Rojas Núñez",
        "ana.rojas@example.org",
        "Enfermera/o",
        "",
        "sí",
    ),
    (
        "pedro.munoz",
        "Pedro",
        "Muñoz Tapia",
        "pedro.munoz@example.org",
        "medico general / de familia",
        "sector norte",
        "no",
    ),
    (
        "luis.vera",
        "Luis",
        "Vera Soto",
        "luis.vera@example.org",
        "TENS – Procedimientos / Vacunatorio",
        "Sector Norte",
        "no",
    ),
    (
        "rosa.diaz",
        "Rosa",
        "Díaz Fuentes",
        "rosa.diaz@example.org",
        "Secretario/a de Dirección",
        "",
        "no",
    ),
    (
        "marta.soto",
        "Marta",
        "Soto Lagos",
        "marta.soto@example.org",
        "TENS – Farmacia / PNAC",
        "Farmacia",
        "no",
    ),
)
# On AIO's page: its passphrase, as its first-run page shows it, and the passwords AIO shows, or the operator types in
# its restore form; every screenshot of the page masks them.
AIO_SECRETS = "#initial-password, #initial-nextcloud-password, #borg-backup-password, input[name=borg_restore_password]"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
# The fixed viewport of the checks' evidence screenshots.
SHOT_VIEWPORT = {"width": 1280, "height": 900}
# Fake media devices, granted to every page (the headless browser refuses them otherwise), whose sound and video a
# page plays without a click.
FAKE_MEDIA = (
    "--use-fake-device-for-media-stream",
    "--use-fake-ui-for-media-stream",
    "--autoplay-policy=no-user-gesture-required",
)

# Reports each content-security-policy violation on the console, where `faults` hears it.
VIOLATIONS = """document.addEventListener('securitypolicyviolation',
  e => console.error(`securitypolicyviolation: ${e.violatedDirective} blocked ${e.blockedURI}`))"""
# The font families a page loaded once its fonts are ready, quotes stripped.
FONTS = """() => document.fonts.ready.then(fonts => [...fonts].filter(f => f.status === 'loaded')
                                                        .map(f => f.family.replaceAll('"', '')))"""


def machine(command, stdin=""):
    """What one command line run on the machine as the operator printed; it fails the check if it fails."""
    run = subprocess.run(
        [os.environ["MACHINE"], command],
        input=stdin,
        capture_output=True,
        text=True,
        check=False,
    )
    if run.returncode:
        sys.exit(f"on the machine, {command!r} failed:\n{run.stderr}")
    return run.stdout


def hardware():
    """The machine's CPU cores and memory, the memory in GiB rounded up as the bootstrap rounds it."""
    cpus, memory = machine("nproc; awk '/^MemTotal:/ {print $2}' /proc/meminfo").split()
    return {"cpus": int(cpus), "memory_gib": (int(memory) + 1048575) // 1048576}


def fingerprint(pem):
    h = hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest().upper()
    return ":".join(h[i : i + 2] for i in range(0, len(h), 2))


def verified(host, port, printed):
    """The certificate the server presents, if its SHA-256 fingerprint is the printed one, as the operator
    compares it before trusting the wizard."""
    pem = ssl.get_server_certificate((host, port))
    if fingerprint(pem) != printed:
        sys.exit(
            f"{host}:{port} presents the certificate {fingerprint(pem)}, not the printed {printed}"
        )
    return pem


def wizard_link(output):
    """The one-time link and the fingerprint in what the one command (or the wizard's `link`) printed through
    one-command.sh, which masked the link's secret in the CI log. The same console carries the SSH tunnel recipe
    with the link's localhost form (#211)."""
    links = re.findall(r"https://\S+#[\w-]+", output)
    lan = [link for link in links if urlsplit(link).hostname != "localhost"]
    printed = re.findall(r"(?:[0-9A-F]{2}:){31}[0-9A-F]{2}", output)
    if not (lan and printed):
        sys.exit("no one-time link and certificate fingerprint were printed")
    url = urlsplit(lan[-1])
    recipe = f"ssh -L {url.port}:localhost:{url.port} <usuario>@<servidor>"
    if (
        recipe not in output
        or f"https://localhost:{url.port}/#{url.fragment}" not in links
    ):
        sys.exit("the SSH tunnel recipe was not printed beside the one-time link")
    return lan[-1], printed[-1]


def aio_file(name):
    """One of AIO's files on the machine, as its mastercontainer holds it."""
    return machine(
        f"sudo docker exec nextcloud-aio-mastercontainer cat {AIO_DATA}/{name}"
    )


def backup_archives():
    """The names of the suite's archives in the backup, in the order of AIO's archive list, which it writes after each
    borg run with a line "<date>_<time>-nextcloud-aio,<when>" per suite archive."""
    return [
        line.split(",")[0]
        for line in aio_file("backup_archives.list").splitlines()
        if "-nextcloud-aio," in line
    ]


def aio_certificate(address):
    """One of the machine's own certificates, as it serves it to itself at `address`, for a check to pin."""
    return machine(
        f"openssl s_client -connect {address} -noservername < /dev/null 2> /dev/null | openssl x509"
    )


def aio_config():
    """AIO's configuration on the machine, with its passphrase and secrets, which a check keeps in memory, unprinted."""
    return json.loads(aio_file("configuration.json"))


def occ(command, stdin=""):
    """What Nextcloud's command line printed for `command`, its arguments as one shell command line."""
    return machine(f"{NEXTCLOUD} php occ --no-ansi {command}", stdin)


def server_setting(key):
    """The system setting `key` as Nextcloud holds it, or None when nothing holds it: Nextcloud's default."""
    return json.loads(occ("config:list system"))["system"].get(key)


def files_folder():
    """The folder AIO keeps the staff's files in: the mastercontainer's NEXTCLOUD_DATADIR, None for AIO's own volume."""
    env = machine(
        "sudo docker container inspect --format '{{range .Config.Env}}{{println .}}{{end}}' "
        "nextcloud-aio-mastercontainer"
    ).splitlines()
    return next(
        (
            line.split("=", 1)[1]
            for line in env
            if line.startswith("NEXTCLOUD_DATADIR=")
        ),
        None,
    )


def data_folder():
    """AIO's data folder, the staff's files folder, with the disk and the mount point that hold it."""
    folder = (
        files_folder()
        or machine(
            "sudo docker volume inspect --format '{{.Mountpoint}}' "
            "nextcloud_aio_nextcloud_data"
        ).strip()
    )
    return folder, machine(
        f"sudo findmnt --noheadings --output SOURCE,TARGET --target {folder}"
    ).split()


def layout():
    """Where the suite keeps its data, which an upgrade keeps: AIO's data folder with the disk and the mount point that
    hold it, and AIO's backup destination, its folder on the machine or its remote repository."""
    folder, held = data_folder()
    config = aio_config()
    return {
        "files": [folder, *held],
        "backup": config["borg_backup_host_location"] or config["borg_remote_repo"],
    }


def images():
    """Each running container's name and image, sorted, which a night without a backup keeps."""
    return machine(
        "sudo docker ps -q | xargs sudo docker inspect -f '{{.Name}} {{.Image}}' | sort"
    ).splitlines()


def closed_in(container):
    """What Docker says of the container, which runs on a digest the release pins in images.lock, with a read-only root,
    a memory cap and no capability; it fails the check otherwise."""
    found = json.loads(machine(f"sudo docker inspect {container}"))[0]
    image, host = found["Config"]["Image"], found["HostConfig"]
    if image not in machine("cat /opt/aps-conecta/gestion/images.lock").splitlines():
        sys.exit(f"{container} runs {image}, which images.lock does not pin")
    if not host["ReadonlyRootfs"] or not host["Memory"]:
        sys.exit(f"{container} runs with a writable root or without a memory cap")
    status = machine(f"sudo docker exec {container} cat /proc/1/status").split()
    held = {status[status.index(f"{kind}:") + 1] for kind in ("CapPrm", "CapEff")}
    if held != {"0" * 16}:
        sys.exit(f"{container} runs with capabilities: {held}")
    return found


def release_before(version):
    """What the server remembers after a good night (Containers/mastercontainer/release-before.sh), as the image id of
    each container then: the release `version` with the newest backup. The server has each of those images, and of the
    suite's images only those and the ones a container has."""
    read = f"sudo docker exec --workdir {AIO_DATA} nextcloud-aio-mastercontainer"
    kept = machine(f"{read} cat ../release-before/record")
    lines = [line.split("=", 1) for line in kept.splitlines()]
    values = dict(line for line in lines if line[0] != "image")
    newest = machine(f"{read} tail -n 1 backup_archives.list").split(",")[0]
    if (values["release"], values["backup"]) != (version, newest):
        sys.exit(f"the server remembers {values}, not {version} with {newest}")
    images = {
        name: image
        for name, _, image in (value.split() for key, value in lines if key == "image")
    }
    machine(f"sudo docker image inspect {' '.join(images.values())} > /dev/null")
    in_use = machine(
        "sudo docker ps -aq | xargs sudo docker inspect -f '{{.Image}}'"
    ).split()
    held = machine(f"sudo docker image ls -q --no-trunc --filter label={LABEL}")
    if left := set(held.split()) - set(in_use) - set(images.values()):
        sys.exit(f"the server has images of neither {version} nor its suite: {left}")
    return images


# In AIO's mastercontainer: the release that failed on this server (Containers/mastercontainer/release-before.sh).
FAILED_RELEASE = "/mnt/docker-aio-config/release-before/failed"


def mark_failed(digest):
    """Marks the release with that mastercontainer digest as failed on the server, as going back from it does."""
    machine(
        "sudo docker exec --interactive nextcloud-aio-mastercontainer "
        f"sh -c 'mkdir -p {posixpath.dirname(FAILED_RELEASE)} && cat > {FAILED_RELEASE}'",
        f"{digest}\n",
    )


def failed_mark():
    """The digest of the release marked as failed on the server, "" with none."""
    return machine(
        f"sudo docker exec nextcloud-aio-mastercontainer sh -c 'cat {FAILED_RELEASE} 2> /dev/null || true'"
    ).strip()


def suite_name():
    """The suite's name, which «Dirección» claimed: AIO's domain."""
    name = aio_config().get("domain")
    if not name:
        sys.exit("the suite has no name: «Dirección» claimed none")
    return name


def provisionador_file(name):
    """One of the Provisionador's files on the machine, which root alone reads."""
    return machine(f"sudo cat {PROVISIONADOR_DATA}/{name}")


def stored_ports():
    """The ports that the installer chose on the machine, by name (CONTEXT.md, «Stored ports»)."""
    lines = machine("sudo cat /var/lib/aps-conecta/ports").split()
    return {name: int(port) for name, port in (line.split("=") for line in lines)}


def provisionador_state():
    """The Provisionador's state on the machine: what the operator chose in the wizard."""
    return json.loads(provisionador_file("state.json"))


SHEET = "/root/hoja-de-recuperacion.html"  # on the machine: the Recovery sheet 17-install keeps for 95-reboot


def first_password(passwords, user):
    """The first password the passwords file's text lists for `user`, or None; a check keeps it in memory, unprinted
    (run.sh masks it)."""
    listed = re.search(
        rf"\n  Usuario: {re.escape(user)}\n  Contraseña: (\S+)\n", passwords
    )
    return listed[1] if listed else None


def person(user, display_name, *groups):
    """A new staff account, made with occ with the run's test password (run.sh masks it), on stdin only, and added to
    `groups`; its password."""
    password = os.environ["TEST_PASSWORD"]
    machine(
        # occ says a refusal on its standard output, and a failed command shows its standard error.
        f"{NEXTCLOUD} sh -c 'read -r OC_PASS && export OC_PASS && "
        f'php occ user:add --password-from-env --display-name "{display_name}" {user} >&2\'',
        stdin=f"{password}\n",
    )
    for group in groups:
        occ(f"group:adduser {group} {user}")
    return password


def tls():
    """TLS as a staff member's own client verifies the suite: trusting the suite's roots alone."""
    context = ssl.create_default_context(cafile=ROOTS)
    # TLS 1.2 at the least, the floor of the suite's Caddy, said here for CodeQL's py/insecure-protocol.
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    return context


def as_person(user, password, method, url, body=None, headers=None):
    """The status and body Nextcloud answers at `url` to a request the person's own client makes with their password,
    over TLS that trusts the suite's roots alone."""
    login = base64.b64encode(f"{user}:{password}".encode()).decode()
    request = urllib.request.Request(
        url,
        body,
        {
            "Authorization": f"Basic {login}",
            "OCS-APIRequest": "true",
            **(headers or {}),
        },
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=120, context=tls()) as answer:
            return answer.status, answer.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def as_person_when_up(user, password, method, url, body, deadline, waiting=None):
    """What `as_person` answers once the suite answers at `url` with its certificate: a connection that fails is tried
    again every 10 seconds until `deadline` (time.monotonic()), each failure shown first to `waiting`, which may fail the
    check with its own reason."""
    while True:
        try:
            return as_person(user, password, method, url, body)
        except OSError as error:
            if waiting:
                waiting(error)
            if time.monotonic() > deadline:
                sys.exit(f"{url} does not answer with its certificate: {error}")
            time.sleep(10)


def as_person_once_served(user, password, method, url, body, deadline):
    """What `as_person_when_up` answers once Nextcloud answers behind the suite's front: a 5xx, as while its containers
    start, is asked again every 10 seconds, and is what this returns after `deadline` (time.monotonic())."""
    while True:
        status, answer = as_person_when_up(user, password, method, url, body, deadline)
        if status < 500 or time.monotonic() > deadline:
            return status, answer
        time.sleep(10)


def node_id(user, password, url):
    """The id of a file or folder at `url` in the person's Files, as their client reads it with PROPFIND, Depth 0;
    «IA»'s Review and a Bulletin's Source name one by it."""
    query = (
        b'<?xml version="1.0"?><d:propfind xmlns:d="DAV:" xmlns:oc="http://owncloud.org/ns">'
        b"<d:prop><oc:fileid/></d:prop></d:propfind>"
    )
    status, body = as_person(user, password, "PROPFIND", url, query, {"Depth": "0"})
    listed = (
        re.search(r"<oc:fileid>(\d+)</oc:fileid>", body.decode("utf-8", "replace"))
        if status == 207
        else None
    )
    if not listed:
        sys.exit(f"reading the id of {url} answered {status} with no file id")
    return int(listed[1])


def spki(pem):
    """The SHA-256 of the certificate's public key, base64, as Chromium pins it."""
    key = subprocess.run(
        ["openssl", "x509", "-pubkey", "-noout"],
        input=pem,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    der = subprocess.run(
        ["openssl", "pkey", "-pubin", "-outform", "DER"],
        input=key.encode(),
        capture_output=True,
        check=True,
    ).stdout
    return base64.b64encode(hashlib.sha256(der).digest()).decode()


def tone(path):
    """Five seconds of a 440 Hz tone, which the fake microphone plays in a loop."""
    with wave.open(str(path), "wb") as out:
        out.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
        out.writeframes(
            b"".join(
                struct.pack(
                    "<h", round(12000 * math.sin(2 * math.pi * 440 * n / 48000))
                )
                for n in range(5 * 48000)
            )
        )
    return path


@contextlib.contextmanager
def chromium(pinned=(), args=(), media=False):
    """A Chromium browser trusting the suite's roots (in its own NSS database) and the pinned PEM certificates; with
    `media`, its camera and microphone are the fake ones."""
    with tempfile.TemporaryDirectory() as home, sync_playwright() as playwright:
        nssdb = Path(home, ".pki", "nssdb")
        nssdb.mkdir(parents=True)
        subprocess.run(
            ["certutil", "-N", "-d", f"sql:{nssdb}", "--empty-password"], check=True
        )
        added = ROOTS.read_text() if ROOTS else ""
        roots = re.findall(
            r"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----\n",
            added,
            re.DOTALL,
        )
        for n, root in enumerate(roots):
            subprocess.run(
                [
                    "certutil",
                    "-A",
                    "-d",
                    f"sql:{nssdb}",
                    "-n",
                    f"staging-{n}",
                    "-t",
                    "C,,",
                    "-a",
                ],
                input=root,
                text=True,
                check=True,
            )
        pins = (
            [
                f"--ignore-certificate-errors-spki-list={','.join(spki(pem) for pem in pinned)}"
            ]
            if pinned
            else []
        )
        fake = (
            [
                *FAKE_MEDIA,
                f"--use-file-for-fake-audio-capture={tone(Path(home, 'tone.wav'))}",
            ]
            if media
            else []
        )
        browser = playwright.chromium.launch(
            env={**os.environ, "HOME": home}, args=[*pins, *fake, *args]
        )
        try:
            yield browser
        finally:
            browser.close()


def faults(page):
    """The page's console errors, uncaught exceptions and content-security-policy violations from its next load on: a
    list that fills in as they happen, which a check expects to stay empty."""
    found = []
    page.add_init_script(VIOLATIONS)
    page.on(
        "console",
        lambda message: message.type == "error" and found.append(message.text),
    )
    page.on("pageerror", lambda error: found.append(str(error)))
    return found


def fonts(page):
    """The font families the page loaded, once its fonts are ready."""
    return page.evaluate(FONTS)


def front_says(browser, suite, shot=None, hours=0, timeout=None, look=None):
    """What a person who opens the suite's address reads on the front's page, their browser's clock `hours` ahead of
    ours; "" when the suite answers, or the page does not open within `timeout` ms. `look` gets the open page and its
    text, and `shot` is the file of its screenshot."""
    context = browser.new_context(
        locale="es-CL", timezone_id="America/Santiago", viewport=SHOT_VIEWPORT
    )
    try:
        page = context.new_page()
        page.clock.install(time=datetime.now() + timedelta(hours=hours))
        if "x-aps-maintenance" not in page.goto(suite, timeout=timeout).headers:
            return ""
        page.wait_for_selector("main:visible")
        text = page.inner_text("body")
        if look:
            look(page, text)
        if shot:
            page.screenshot(path=shot)
        return text
    except Error:  # the suite came back while the page opened, or the front stopped or started again
        return ""
    finally:
        context.close()


def log_in(page, suite, user, password):
    """Sign `user` in on the suite's login page, as staff do; it fails the check unless the page then leaves /login."""
    page.goto(f"{suite}/login")
    page.fill("#user", user)
    page.fill("#password", password)
    page.click("[data-login-form-submit]")
    page.wait_for_url(lambda url: "/login" not in url, timeout=60_000)


def entrance_told():
    """What «Administración de la suite» says of the Entrance, as its page asks for it: who shares the ports, and a
    failure since the administrator's last visit, which this one is."""
    code, text = as_person(
        "admin",
        aio_config()["secrets"]["NEXTCLOUD_PASSWORD"],
        "GET",
        f"https://{suite_name()}/ocs/v2.php/apps/aps_suite/api/v1/entrance?format=json",
        headers={"OCS-APIRequest": "true"},
    )
    if code != 200:
        sys.exit(f"«Administración de la suite» on the Entrance: HTTP {code}")
    told = json.loads(text)["ocs"]["data"]
    return told["shares"], told["stopped"]


def signed_in(browser, suite, user, password):
    """A page in Spanish at SHOT_VIEWPORT, `user` signed in on it at the suite's login page."""
    page = browser.new_page(locale="es-CL", viewport=SHOT_VIEWPORT)
    log_in(page, suite, user, password)
    return page


def custom_menu(page):
    """The custom menu, opened from the top bar as staff open it."""
    page.locator("#header .cm-opener").click()
    return page.locator("#side-menu")


def people_workbook(page):
    """On «Equipos», the workbook «Descargar la planilla» gives, with PEOPLE typed into «Personal» below its grey rows,
    as a spreadsheet program saves them: inline strings, a blank cell left out."""
    import spreadsheet  # aps/provisionador's, on the path of every check that loads people

    with page.expect_download() as download:
        page.click("#people-template")
    if download.value.suggested_filename != spreadsheet.FILE:
        sys.exit(
            f"«Descargar la planilla» gave {download.value.suggested_filename}, not {spreadsheet.FILE}"
        )
    with zipfile.ZipFile(download.value.path()) as package:
        parts = {item.filename: package.read(item) for item in package.infolist()}
    sheet = next(
        sheet
        for sheet in ElementTree.fromstring(parts["xl/workbook.xml"]).iterfind(
            "{*}sheets/{*}sheet"
        )
        if sheet.get("name") == spreadsheet.PERSONAL
    )
    link = next(value for key, value in sheet.attrib.items() if key.endswith("}id"))
    links = ElementTree.fromstring(parts["xl/_rels/workbook.xml.rels"])
    part = posixpath.join(
        "xl", next(r.get("Target") for r in links if r.get("Id") == link)
    )
    root = ElementTree.fromstring(parts[part])
    table = root.find("{*}sheetData")
    namespace = table.tag.removesuffix("sheetData")
    for number, values in enumerate(PEOPLE, int(table[-1].get("r")) + 1):
        row = ElementTree.SubElement(table, f"{namespace}row", r=str(number))
        for column, value in zip("ABCDEFG", values):
            if value:
                cell = ElementTree.SubElement(
                    row, f"{namespace}c", r=f"{column}{number}", t="inlineStr"
                )
                ElementTree.SubElement(
                    ElementTree.SubElement(cell, f"{namespace}is"), f"{namespace}t"
                ).text = value
    parts[part] = ElementTree.tostring(root, encoding="utf-8")
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as package:
        for name, content in parts.items():
            package.writestr(name, content)
    return out.getvalue()


def upload_people(page, file, kind, data, people):
    """`data`, a people spreadsheet named `file` of media type `kind`, uploaded on «Equipos» with «Subir la planilla
    completa»; it fails the check unless «Equipos» then loads `people`, as spreadsheet.py reads them, and lists them."""
    with page.expect_response("**/api/people") as answer:
        page.set_input_files(
            "#people-file", files=[{"name": file, "mimeType": kind, "buffer": data}]
        )
    loaded = answer.value.json()
    if answer.value.status != 200 or loaded["errors"] or loaded["people"] != people:
        sys.exit(
            f"«Equipos» did not load the people of {file}: {loaded.get('errors') or loaded.get('error')}"
        )
    expect(page.locator("#people li strong")).to_have_text(
        [person["name"] for person in people]
    )
