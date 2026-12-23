# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Any file, with those it holds, for the reader's parser: a ZIP's files and an email's attachments, one level deep.
After Findling's readers (`archive.py` and `mail.py` in street1983nk/nextcloud-search@fdb6c1b, AGPL-3.0).

read() answers the documents found, each as (its name inside the file, or None for the file itself; its pages), and
whether any was read with OCR. What the reader cannot read inside a file is left out; when nothing is left, the first
one's reason is the file's."""

import mimetypes
import re
import shutil
import tempfile
import unicodedata
import zipfile
from email import message_from_binary_file, policy
from html.parser import HTMLParser
from pathlib import Path

import extract
import legacy
from extract import OFFICE, OLE2, NeedsOcr, Unreadable, plain
from reader import MAX_BYTES

BLOCKS = {
    *("p", "div", "br", "tr", "li", "table", "blockquote", "hr"),
    *("h1", "h2", "h3", "h4", "h5", "h6"),
}


def read(path, name, ocr_pages=None, progress=lambda: None):
    kind = Path(name).suffix.lower()
    if kind == ".zip":
        documents, files = [], unzipped(path)
    elif kind == ".eml":
        body, files = mail(path)
        documents = [(None, body)]
    else:
        pages, scanned = single(path, name, ocr_pages, progress)
        return [(None, pages)], scanned
    scans, needed, first = {}, 0, None
    count = len(documents)
    with tempfile.TemporaryDirectory() as folder:
        for number, (inner, write) in enumerate(files):
            copy = Path(folder) / str(number)
            try:
                pages = held(copy, inner, 0, progress, write)
                count += len(pages)
                documents.append((inner, pages))
                copy.unlink()
            except NeedsOcr as more:  # read once the whole file is known to be allowed
                needed += more.needed
                count += more.pages
                scans[len(documents)] = copy
                documents.append((inner, []))
            except Unreadable as error:
                first = first or error.reason
                copy.unlink()
            if count > extract.MAX_PAGES:
                raise Unreadable("too_large")
            progress()
        if ocr_pages is not None and needed > ocr_pages:
            raise NeedsOcr(needed, count)
        for index, copy in scans.items():
            inner = documents[index][0]
            try:
                documents[index] = inner, held(copy, inner, None, progress)
            except Unreadable as error:
                first = first or error.reason
    if first and not any(pages for _, pages in documents):
        raise Unreadable(first)
    return documents, bool(scans)


def held(copy, name, ocr_pages, progress, write=None):
    """The pages of a file inside another. One that breaks a library costs itself, not those beside it."""
    try:
        if write:
            with open(copy, "wb") as file:
                write(file)
        return single(copy, name, ocr_pages, progress)[0]
    except (NeedsOcr, Unreadable):
        raise
    except MemoryError as error:
        raise Unreadable("too_large") from error
    except Exception as error:
        raise Unreadable("damaged") from error


def single(path, name, ocr_pages, progress):
    """The pages of one file, without those it holds, and whether any was read with OCR."""
    kind = Path(name).suffix.lower()
    if kind == ".eml":
        return mail(path)[0], False
    with open(path, "rb") as file:
        old = file.read(len(OLE2)) == OLE2
    if old and kind not in OFFICE:
        return legacy.read(path), False
    return extract.read(path, name, ocr_pages, progress)


def shown(name):
    """A name from inside a file, without what would hide or turn part of it."""
    name = unicodedata.normalize("NFC", name)
    return "".join(c for c in name if c.isprintable())[-255:]


def unzipped(path):
    """The ZIP's files, each as its name and what writes its bytes to a file."""
    try:
        archive = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError, ValueError, NotImplementedError) as error:
        raise Unreadable("damaged") from error
    with archive:
        extract.check_zip(archive.infolist())
        for entry in archive.infolist():
            # macOS adds a copy of each file's properties under this folder.
            if entry.is_dir() or entry.filename.startswith("__MACOSX/"):
                continue
            yield (
                shown(zip_name(entry)),
                lambda file, entry=entry: expand(archive, entry, file),
            )


def zip_name(entry):
    if entry.flag_bits & 0x800:  # it says it is UTF-8
        return entry.filename
    try:
        raw = entry.filename.encode("cp437")
    except UnicodeEncodeError:  # it had a second name, in Unicode, which Python took
        return entry.filename
    try:
        return raw.decode("utf-8")  # macOS, which does not say so
    except UnicodeDecodeError:
        return raw.decode("cp850")  # Windows in Spanish


def expand(archive, entry, file):
    if entry.flag_bits & 1:
        raise Unreadable("password")
    extract.check_entry(entry)
    if entry.file_size > MAX_BYTES:
        raise Unreadable("too_large")
    with archive.open(entry) as part:
        shutil.copyfileobj(part, file)


# Email


def mail(path):
    """The email's one page, and its attachments, each as its name and what writes its bytes to a file."""
    with open(path, "rb") as file:
        message = message_from_binary_file(file, policy=policy.default)
    subject, sender = header(message, "subject"), header(message, "from")
    if not (subject or sender or message["date"]):
        raise Unreadable("damaged")
    # The date as people write it here: 05-03-2026.
    date = getattr(message["date"], "datetime", None)
    date = date.strftime("%d-%m-%Y %H:%M") if date else message["date"]
    lines = [
        f"{label}: {value}"
        for label, value in (("Asunto", subject), ("Fecha", date), ("De", sender))
        if value
    ]
    files = []
    lines += walk(message, files).splitlines()
    return [("Correo", plain(lines))], files


def header(message, name):
    raw = next((v for k, v in message.raw_items() if k.lower() == name), "")
    if raw.isascii():
        return str(message[name] or "")
    # Written without the encoding a header asks for.
    return " ".join(decoded(raw.encode("utf-8", "surrogateescape")).split())


def walk(part, files, related=False):
    """The text the part shows, in order; what it attaches goes to `files`."""
    kind = part.get_content_type()
    if part.get_content_maintype() == "multipart":
        related = related or kind == "multipart/related"
        shows = [walk(child, files, related) for child in part.iter_parts()]
        if kind == "multipart/alternative":  # the same text twice, the plain one first
            return next((text for text in shows if text.strip()), "")
        return "\n".join(shows)
    name = shown(part.get_filename() or "")
    if kind == "message/rfc822":
        name = f"{name.removesuffix('.eml') or 'Correo adjunto'}.eml"
        files.append((name, lambda file: file.write(part.get_payload(0).as_bytes())))
    elif not name and kind in ("text/plain", "text/html"):
        return written(part)
    elif not (related and kind.startswith("image/") and part["content-id"]):
        # An image the text shows is left out: nearly always a signature's logo, which would cost OCR.
        name = name or f"Adjunto{mimetypes.guess_extension(kind) or ''}"
        files.append(
            (name, lambda file: file.write(part.get_payload(decode=True) or b""))
        )
    return ""


def written(part):
    data = part.get_payload(decode=True) or b""
    text = decoded(data, part.get_content_charset())
    if part.get_content_type() != "text/html":
        return text
    page = Html()
    page.feed(text)
    page.close()
    return "".join(page.parts)


def decoded(data, charset=None):
    """The text in the encoding it says; in UTF-8 or Windows-1252 when it says none, a wrong one or one programs put
    whatever they wrote."""
    if charset in ("iso-8859-1", "latin1", "us-ascii", "ascii"):
        charset = None
    for encoding in (charset or "utf-8", "utf-8"):
        try:
            return data.decode(encoding)
        except (LookupError, UnicodeDecodeError):
            continue
    return data.decode("cp1252", "replace")


class Html(HTMLParser):
    """The text of an HTML body, a line for each block."""

    def __init__(self):
        super().__init__()
        self.parts, self.hidden = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "title"):
            self.hidden += 1
        elif tag in BLOCKS:
            self.parts.append("\n")
        elif tag in ("td", "th"):
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "title"):
            self.hidden = max(0, self.hidden - 1)
        elif tag in BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(re.sub(r"\s+", " ", data))
