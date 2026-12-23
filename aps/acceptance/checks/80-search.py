#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Full-text search as staff use it: a person whose username has a dot, as cargo accounts' do, uploads a document
after the install, and Nextcloud's search finds it through full-text search by a word only its text holds. Vanilla's
index job indexes it; AIO's cron runs that job every 12 minutes, and the check runs it at once instead of waiting. The
person then searches that word from the top bar, and full-text search lists the document there. The browser step waits on the search's state, its results section, and carries the page's console story, printed when it fails (#216)."""

import io
import json
import secrets
import sys
import time
import zipfile
from pathlib import Path

sys.path[:0] = [
    str(Path(__file__).resolve().parents[1]),
    str(Path(__file__).resolve().parents[2] / "provisionador"),
]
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


def docx(text):
    """A DOCX of one paragraph."""
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as document:
        for part, xml in {**PARTS, "word/document.xml": TEXT.format(text)}.items():
            document.writestr(part, DECLARATION + xml)
    return packed.getvalue()


def answered(asked, response):
    """Record the status and time to answer of a unified-search request."""
    if response.request in asked:
        asked[response.request][1:] = [response.status, time.monotonic()]


def report(asked):
    """Each unified-search request with its status and time to answer, or «no answer»."""
    return [
        f"{request.url.split('/search/providers/')[1].split('?')[0]}: "
        + (f"{status} in {end - start:.1f} s" if status else "no answer")
        for request, (start, status, end) in asked.items()
    ] or ["no request sent"]


def verdict(asked):
    """Why the results section did not show: the search stalled, or every request answered."""
    if asked and all(status for _, status, _ in asked.values()):
        return "the results section never rendered"
    return "the search stalled"


suite = f"https://{suite_name()}"
password = person(USER, "Prueba Búsqueda")
word = (
    f"plenilunio{secrets.token_hex(3)}"  # in no other document, nor in the file's name
)
status, _ = as_person(
    USER,
    password,
    "PUT",
    f"{suite}/remote.php/dav/files/{USER}/{FILE}",
    docx(f"Acta de la reunión del sector: se revisó el {word} de la semana."),
)
if status != 201:
    sys.exit(f"uploading {FILE} answered {status}")

jobs = json.loads(occ(f"background-job:list --class='{JOB}' --output=json"))
if not jobs:
    sys.exit(f"vanilla's index job {JOB} is not registered")
search = (
    f"{suite}/ocs/v2.php/search/providers/{PROVIDER}/search?format=json&term={word}"
)
deadline = time.monotonic() + 3 * 60
while True:
    occ(f"background-job:execute --force-execute {jobs[0]['id']}")
    status, body = as_person(USER, password, "GET", search)
    entries = json.loads(body)["ocs"]["data"]["entries"] if status == 200 else []
    print(
        f"searching {word!r} answered {status}: {[(e['title'], e['subline']) for e in entries]}"
    )
    if any(FILE in f"{e['title']} {e['subline']}" for e in entries):
        break
    if time.monotonic() > deadline:
        sys.exit(
            f"full-text search did not find {FILE} by a word inside it within 3 minutes"
        )
    time.sleep(15)
with chromium() as browser:
    page = signed_in(browser, suite, USER, password)
    console = faults(page)
    asked = {}  # each unified-search request the page sends: its start time, status and end time
    page.on(
        "request",
        lambda request: (
            "/search/providers/" in request.url
            and asked.setdefault(request, [time.monotonic(), None, None])
        ),
    )
    page.on("response", lambda response: answered(asked, response))
    try:
        page.click(".unified-search-input__button")  # the top bar's search
        page.get_by_role("dialog").get_by_role("textbox").first.fill(word)
        # The search's state, not a clock (#151, #216, #223): the results section appears, or the failure says
        # whether a request got no answer (the search stalled) or every one answered (the section never rendered).
        try:
            expect(page.locator(f'[aria-labelledby="{HEADING}"]')).to_contain_text(
                FILE, timeout=90_000
            )
        except AssertionError:
            raise AssertionError(verdict(asked)) from None
        expect(page.locator(f"#{HEADING}")).to_have_text("Búsqueda de texto completo")
    except AssertionError:
        print(f"the page's unified-search requests: {report(asked)}", file=sys.stderr)
        print(f"the page's console, as the search failed: {console}", file=sys.stderr)
        raise
    if console:
        print(f"the page's console, as the search passed: {console}", file=sys.stderr)
print(
    f"{USER} found {FILE}, uploaded after the install, by a word inside it, through the API and from the top bar"
)
