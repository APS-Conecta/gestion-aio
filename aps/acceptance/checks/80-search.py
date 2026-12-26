#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Full-text search as staff use it: a person whose username has a dot, as cargo accounts' do, uploads a document
after the install, and Nextcloud's search finds it through full-text search by a word only its text holds. Vanilla's
index job indexes it; AIO's cron runs that job every 12 minutes, and the check runs it at once instead of waiting. The
person then searches that word from the top bar, and full-text search lists the document there. One staff account also puts
a PDF, a DOCX and an ODT in the protocols folder: another finds each by a word of its name with a capital, typed with it and without (#589), and by a word of its text, and
the first person, who is in no group of that folder, finds none (#282). The browser step waits on the search's state, its results section, and carries the page's console story, printed when it fails (#216)."""

import io
import json
import secrets
import sys
import time
import zipfile
from pathlib import Path
from urllib.parse import quote

sys.path[:0] = [
    str(Path(__file__).resolve().parents[1]),
    str(Path(__file__).resolve().parents[2] / "provisionador"),
]
import searches
import teams
from browser import (
    as_person,
    chromium,
    faults,
    occ,
    person,
    signed_in,
    suite_name,
)
from playwright.sync_api import expect

USER, FILE = "prueba.busqueda", "acta-de-busqueda.docx"
AUTHOR, READER = "prueba.autora", "prueba.colega"  # staff, who share a team folder
JOB = r"OCA\FullTextSearch\Cron\Index"  # vanilla's index job
PROVIDER = "fulltextsearch"  # full-text search's provider in Nextcloud's search
HEADING = f"unified-search-result-{PROVIDER}"  # the id of its results' heading in the top bar's search
DECLARATION = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
PARTS = {  # a DOCX's parts but its text
    "[Content_Types].xml": '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default '
    'Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/><Override '
    'PartName="/word/document.xml" ContentType="application/'
    'vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
    "_rels/.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship '
    'Id="rId1" Target="word/document.xml" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"/>'
    "</Relationships>",
}
TEXT = (
    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>{}'
    "</w:t></w:r></w:p></w:body></w:document>"
)
ODT = "application/vnd.oasis.opendocument.text"
ODT_TEXT = (
    '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
    'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" office:version="1.2"><office:body><office:text>'
    "<text:p>{}</text:p></office:text></office:body></office:document-content>"
)
ODT_MANIFEST = (
    '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.2">'
    f'<manifest:file-entry manifest:full-path="/" manifest:media-type="{ODT}"/><manifest:file-entry '
    'manifest:full-path="content.xml" manifest:media-type="text/xml"/></manifest:manifest>'
)


def packed(parts):
    """A document that is an archive of its parts, uncompressed, as an ODT's first one must be."""
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as document:
        for part, content in parts.items():
            document.writestr(part, content)
    return archive.getvalue()


def docx(text):
    """A DOCX of one paragraph."""
    parts = {**PARTS, "word/document.xml": TEXT.format(text)}
    return packed({part: DECLARATION + xml for part, xml in parts.items()})


def odt(text):
    """An ODT of one paragraph."""
    return packed(
        {
            "mimetype": ODT,
            "content.xml": DECLARATION + ODT_TEXT.format(text),
            "META-INF/manifest.xml": DECLARATION + ODT_MANIFEST,
        }
    )


def pdf(text):
    """A PDF of one line, in ASCII. It has no table of its objects, which its readers then make themselves."""
    line = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET"
    objects = (
        "<</Type/Catalog/Pages 2 0 R>>",
        "<</Type/Pages/Kids[3 0 R]/Count 1>>",
        "<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 5 0 R>>>>/Contents 4 0 R>>",
        f"<</Length {len(line)}>>stream\n{line}\nendstream",
        "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    )
    body = "".join(
        f"{number} 0 obj{thing}endobj\n" for number, thing in enumerate(objects, 1)
    )
    return f"%PDF-1.4\n{body}trailer<</Root 1 0 R>>\n%%EOF\n".encode()


def new_word():
    """A word in no other document's name or text."""
    return f"plenilunio{secrets.token_hex(3)}"


def upload(user, path, document):
    status, _ = as_person(
        user,
        passwords[user],
        "PUT",
        f"{suite}/remote.php/dav/files/{user}/{quote(path)}",
        document,
    )
    if status != 201:
        sys.exit(f"uploading {path} answered {status}")


def finds(user, word, file):
    """Whether full-text search finds `file` by `word` for `user`."""
    status, body = as_person(
        user,
        passwords[user],
        "GET",
        f"{suite}/ocs/v2.php/search/providers/{PROVIDER}/search?format=json&term={word}",
    )
    entries = json.loads(body)["ocs"]["data"]["entries"] if status == 200 else []
    print(
        f"{user} searching {word!r} was answered {status}: {[(e['title'], e['subline']) for e in entries]}"
    )
    if status != 200:
        return None
    return any(file in f"{e['title']} {e['subline']}" for e in entries)


suite = f"https://{suite_name()}"
passwords = {
    USER: person(USER, "Prueba Búsqueda"),
    AUTHOR: person(AUTHOR, "Prueba Autora", teams.STAFF),
    READER: person(READER, "Prueba Colega", teams.STAFF),
}
word = new_word()
upload(
    USER,
    FILE,
    docx(f"Acta de la reunión del sector: se revisó el {word} de la semana."),
)
shared = []  # each word of a team folder's document, in its name or in its text, with the document's name
for kind, document in {"pdf": pdf, "docx": docx, "odt": odt}.items():
    title, text = new_word().capitalize(), new_word()
    name = f"Protocolo {title} de prueba.{kind}"
    upload(AUTHOR, f"{teams.PROTOCOLS}/{name}", document(f"Se revisa el {text} hoy."))
    shared += [(title, name), (title.lower(), name), (text, name)]

jobs = json.loads(occ(f"background-job:list --class='{JOB}' --output=json"))
if not jobs:
    sys.exit(f"vanilla's index job {JOB} is not registered")
waiting = [(USER, word, FILE), *((READER, *found) for found in shared)]
deadline = time.monotonic() + 3 * 60
while True:
    occ(f"background-job:execute --force-execute {jobs[0]['id']}")
    waiting = [each for each in waiting if not finds(*each)]
    if not waiting:
        break
    if time.monotonic() > deadline:
        sys.exit(f"full-text search did not find within 3 minutes: {waiting}")
    time.sleep(15)
# The index holds each document: what the search does not show is what the person may not read.
if seen := [each for each in shared if finds(USER, *each) is not False]:
    sys.exit(f"{USER}, outside the folder, was not refused: {seen}")
with chromium() as browser:
    page = signed_in(browser, suite, USER, passwords[USER])
    console = faults(page)
    asked = {}  # each unified-search request the page sends: its start time, status and end time
    page.on("request", lambda request: searches.asked_request(asked, request))
    page.on("response", lambda response: searches.answered(asked, response))
    try:
        # Nextcloud 34 answers a word typed before its search window holds the providers and the contacts with no request
        # and an endless «Buscando …» (#404; fixed in 35, nextcloud/server@469a12a4c): the word waits for both.
        with (
            page.expect_response(
                lambda response: response.url.split("?")[0].endswith(
                    "/search/providers"
                )
            ),
            page.expect_response(
                lambda response: response.url.endswith("/contactsmenu/contacts")
            ),
        ):
            page.click(".unified-search-input__button")  # the top bar's search
        page.get_by_role("dialog").get_by_role("textbox").first.fill(word)
        # The search's state, not a clock (#151, #216, #223): the results section appears, or the failure says
        # whether a request got no answer (the search stalled) or every one answered (the section never rendered).
        try:
            expect(page.locator(f'[aria-labelledby="{HEADING}"]')).to_contain_text(
                FILE, timeout=90_000
            )
        except AssertionError as error:
            raise AssertionError(searches.verdict(asked)) from error
        expect(page.locator(f"#{HEADING}")).to_have_text("Búsqueda de texto completo")
    except AssertionError:
        print(
            f"the page's unified-search requests: {searches.report(asked)}",
            file=sys.stderr,
        )
        print(f"the page's console, as the search failed: {console}", file=sys.stderr)
        raise
    if console:
        print(f"the page's console, as the search passed: {console}", file=sys.stderr)
print(
    f"{USER} found {FILE}, uploaded after the install, by a word inside it, through the API and from the top bar; "
    f"{READER} found each document of the team folder by its name and by its text, and {USER} none"
)
