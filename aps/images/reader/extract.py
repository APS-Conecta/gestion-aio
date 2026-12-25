# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file's text, page by page, for the reader's parser alone: the file is hostile until read. Ported from Buscador
Documental's worker (APS-Conecta/buscador-documental@42ea1af), whose limits these are.

read() answers the pages, each as (its name as a person finds it, or None; its lines), a line as (text, whether it is a
heading), and whether any was read with OCR. What it cannot read raises Unreadable with one of the reader's reasons.

A PDF page keeps its text layer when that reads as text; one that is a scan, or whose layer is noise, is drawn and read
with Tesseract, in Spanish, turned upright first."""

import re
import subprocess
import tempfile
import unicodedata
import zipfile
from pathlib import Path
from xml.etree.ElementTree import ParseError

import openpyxl
import pypdfium2
import pypdfium2.raw as pdfium
from defusedxml import DefusedXmlException, ElementTree
from PIL import Image, ImageOps, ImageSequence

MAX_PAGES = 1000
MAX_PIXELS = 50_000_000
MAX_CELLS = 1_000_000
MAX_ROWS = 1_048_576  # Excel's last: the empty rows before a far one are no cells
MAX_ZIP_BYTES = 1024**3
MAX_ZIP_ENTRIES = 10_000
MAX_ZIP_RATIO = 100
RATIO_FROM = 1024**2  # a small entry may compress this well honestly
MAX_XML_BYTES = 100 * 1024**2
MAX_XML_DEPTH = 100
PAGE_SECONDS = 240  # the longest Tesseract may take on a page
OCR_DPI = 300
OCR_PIXELS = 20_000_000  # an A3 page at OCR_DPI: a larger one is read smaller
SCAN_PIXELS = (
    1_000_000  # a page with an image this large is a scan, whatever text lies over it
)
OLE2 = bytes.fromhex("d0cf11e0a1b11ae1")
OFFICE = {".docx", ".xlsx", ".pptx"}
ZIPPED = OFFICE | {".odt", ".ods", ".odp"}
TEXT = {".txt", ".md"}
IMAGES = {".png", ".jpg", ".jpeg", ".tif", ".tiff"}
CELLS = ("table-cell", "covered-table-cell")
# What a document holds twice or no longer says: a text box's copy for old readers, comments and deleted text.
SKIPPED = ("Fallback", "annotation", "tracked-changes")
IMAGE_HEADS = (b"\x89PNG", b"\xff\xd8\xff", b"II*\x00", b"MM\x00*")
# Common words of Spanish and English: a text layer with none of them is noise.
COMMON = re.compile(
    r"\b(?:"
    r"de|la|el|en|y|a|los|que|del|las|por|con|una|para|es|se|un|al|lo|como|mas|o"
    r"|su|no|sus|este|esta|son|pero|ha|fue|si|ya|entre|sobre|sin|desde|muy|hay"
    r"|cada|tambien|segun|ser|han|tiene|hasta|donde|cuando|nos|le|les|me|mi|te|tu"
    r"|the|of|and|to|in|is|that|for|it|with|as|was|on|are|by|this|be|or|from|at"
    r"|have|not"
    r")\b"
)


class Unreadable(Exception):
    """The file cannot be read: one of the reader's reasons."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


class NeedsOcr(Exception):
    """More pages need OCR than the caller allows."""

    def __init__(self, needed, pages):
        super().__init__(needed)
        self.needed, self.pages = needed, pages


def read(path, name, ocr_pages=None, progress=lambda: None):
    """The pages of the file at `path`, and whether any was read with OCR. `ocr_pages` is the most pages to read that
    way, None for no limit; `progress` is called after each of them."""
    kind = Path(name).suffix.lower()
    with open(path, "rb") as file:
        head = file.read(16)
    if head.startswith(b"%PDF"):
        return pdf(path, ocr_pages, progress)
    if head.startswith(IMAGE_HEADS):
        return image(path, ocr_pages, progress)
    if head.startswith(b"PK\x03\x04"):
        return zipped(path), False
    if kind in TEXT:
        return text(Path(path).read_bytes(), kind == ".md"), False
    known = kind == ".pdf" or kind in ZIPPED | IMAGES
    raise Unreadable("damaged" if known else "unsupported")


def plain(lines):
    return [(line, False) for line in lines]


def text(data, markdown):
    # In this order on purpose: detectors guess wrong on short Spanish texts, and Windows-1252 takes nearly any byte.
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings = ("utf-16",)
    elif data.count(0) > len(data) // 100:
        raise Unreadable("damaged")
    else:
        encodings = ("utf-8-sig", "cp1252")
    for encoding in encodings:
        try:
            lines = [line.strip() for line in data.decode(encoding).splitlines()]
            break
        except UnicodeDecodeError:
            continue
    else:
        raise Unreadable("damaged")
    if not markdown:
        return [(None, plain(lines))]
    return [
        (
            None,
            [
                (line.lstrip("#").strip(" #"), True)
                if re.match(r"#{1,6} ", line)
                else (line, False)
                for line in lines
            ],
        )
    ]


# PDF and images


def pdf(path, ocr_pages, progress):
    try:
        document = pypdfium2.PdfDocument(path)
    except pypdfium2.PdfiumError as error:
        protected = pdfium.FPDF_GetLastError() == pdfium.FPDF_ERR_PASSWORD
        raise Unreadable("password" if protected else "damaged") from error
    with document:
        if len(document) > MAX_PAGES:
            raise Unreadable("too_large")
        layers = []
        try:
            for page in document:
                layers.append(layer(page))
                page.close()
            needed = layers.count(None)
            if ocr_pages is not None and needed > ocr_pages:
                raise NeedsOcr(needed, len(layers))
            for index, found in enumerate(layers):
                if found is None:
                    page = document[index]
                    width, height = page.get_size()
                    scale = min(
                        OCR_DPI / 72, (OCR_PIXELS / max(width * height, 1)) ** 0.5
                    )
                    layers[index] = ocr(
                        page.render(scale=scale, grayscale=True).to_pil()
                    )
                    page.close()
                    progress()
        except pypdfium2.PdfiumError as error:
            raise Unreadable("damaged") from error
    return [
        (f"Página {number}", plain(found.splitlines()))
        for number, found in enumerate(layers, 1)
    ], needed > 0


def layer(page):
    """The page's own text, or None when it has to be read with OCR."""
    scan = False
    for item in page.get_objects(filter=[pdfium.FPDF_PAGEOBJ_IMAGE], max_depth=8):
        width, height = item.get_px_size()
        scan = scan or width * height >= SCAN_PIXELS
    found = page.get_textpage().get_text_range()
    found = found.replace("\ufffe", "-\n")  # how PDFium marks a hyphen at a line's end
    marks = [c for c in found if not c.isspace()]
    if not marks and not scan and not any(page.get_objects(max_depth=1)):
        return ""  # a blank page
    return found if not scan and reads_as_text(found, marks) else None


def reads_as_text(found, marks):
    if len(marks) < 5:
        return False
    # Unmapped glyphs come out as replacement, private-use or control characters.
    noise = sum(
        unicodedata.category(c) in ("Co", "Cc", "Cn") or c == "\ufffd" for c in marks
    )
    letters = sum(c.isalpha() for c in marks)
    if noise > len(marks) * 0.02 or sum(c.isalnum() for c in marks) < len(marks) * 0.5:
        return False
    return letters < 30 or bool(COMMON.search(unaccented(found.lower())))


def unaccented(found):
    return "".join(
        c for c in unicodedata.normalize("NFD", found) if not unicodedata.combining(c)
    )


def image(path, ocr_pages, progress):
    pages = []
    try:
        with Image.open(path) as file:
            # Only a TIFF's frames are pages: a phone's JPEG carries previews of the same photo.
            count = getattr(file, "n_frames", 1) if file.format == "TIFF" else 1
            if count > MAX_PAGES or file.width * file.height > MAX_PIXELS:
                raise Unreadable("too_large")
            if ocr_pages is not None and count > ocr_pages:
                raise NeedsOcr(count, count)
            for number, frame in enumerate(ImageSequence.Iterator(file), 1):
                if number > count:
                    break
                if frame.width * frame.height > MAX_PIXELS:
                    raise Unreadable("too_large")
                drawn = ocr(ImageOps.exif_transpose(on_paper(frame)))
                pages.append((f"Página {number}", plain(drawn.splitlines())))
                progress()
    except Image.DecompressionBombError as error:
        raise Unreadable("too_large") from error
    except (
        OSError,
        SyntaxError,
        ValueError,
    ) as error:  # what Pillow raises on a damaged image
        raise Unreadable("damaged") from error
    return pages, True


def on_paper(frame):
    """The image in greys, on white where it is transparent, no larger than OCR needs."""
    # A JPEG is decoded in greys from the start: a phone's photo is large.
    frame.draft("L", None)
    if frame.mode.startswith("I"):  # 16 bits a grey, which a plain conversion would cut
        frame = frame.convert("I").point(lambda grey: grey * (1 / 257))
    elif frame.has_transparency_data:
        shrink(frame)
        frame = frame.convert("RGBA")
        frame = Image.alpha_composite(Image.new("RGBA", frame.size, "white"), frame)
    page = frame.convert("L")
    page.info = frame.info
    page.info.pop("transparency", None)  # or the PNG that Tesseract reads keeps it
    shrink(page)
    return page


def shrink(image):
    smaller = (OCR_PIXELS / (image.width * image.height)) ** 0.5
    if smaller < 1:
        image.thumbnail((max(1, image.width * smaller), max(1, image.height * smaller)))


def ocr(page):
    """The text Tesseract reads on a drawn page, in Spanish; --psm 1 finds which way is up."""
    with tempfile.NamedTemporaryFile(suffix=".png") as drawn:
        page.save(drawn.name, "PNG", dpi=(OCR_DPI, OCR_DPI), compress_level=1)
        for mode in (
            "1",
            "3",
        ):  # a page with too little text to tell its direction fails the first
            try:
                run = subprocess.run(
                    ["tesseract", drawn.name, "stdout", "-l", "spa", "--psm", mode],
                    capture_output=True,
                    check=False,
                    timeout=PAGE_SECONDS,
                )
            except subprocess.TimeoutExpired as error:
                raise Unreadable("timeout") from error
            if run.returncode == 0:
                return run.stdout.decode("utf-8", "replace").replace("\f", "")
    raise Unreadable("damaged")


# Office and OpenDocument files


def check_zip(entries):
    """Refuses a ZIP that would expand to more than the reader takes."""
    size = sum(entry.file_size for entry in entries)
    if len(entries) > MAX_ZIP_ENTRIES or size > MAX_ZIP_BYTES:
        raise Unreadable("too_large")


def check_entry(entry):
    size = entry.file_size
    if size >= RATIO_FROM and size > MAX_ZIP_RATIO * max(entry.compress_size, 1):
        raise Unreadable("too_large")


def zipped(path):
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            check_zip(entries)
            for entry in entries:
                check_entry(entry)
            names = set(archive.namelist())
            for name in names:
                if re.fullmatch(
                    r"word/document\d*\.xml", name
                ):  # Word's web app adds a 2
                    return docx(archive, name)
            if "ppt/presentation.xml" in names:
                return pptx(archive)
            if "xl/workbook.xml" in names:
                if any(
                    entry.file_size > MAX_XML_BYTES
                    for entry in entries
                    if entry.filename.startswith("xl/")
                ):
                    raise Unreadable("too_large")
                return xlsx(path)
            if "mimetype" in names:
                return opendocument(archive)
    except (
        zipfile.BadZipFile,
        EOFError,
        OSError,
        KeyError,
        NotImplementedError,
    ) as error:
        raise Unreadable("damaged") from error
    raise Unreadable("unsupported")


def local(tag):
    return tag.rsplit("}", 1)[-1]


def attribute(element, name):
    return next((v for k, v in element.attrib.items() if local(k) == name), None)


def events(archive, name):
    """The part's XML events as (whether the element starts, its name, the element), under the size and depth limits,
    with no entities and without what stands inside SKIPPED."""
    if archive.getinfo(name).file_size > MAX_XML_BYTES:
        raise Unreadable("too_large")
    depth = skipped = 0
    try:
        # zipfile stops at the declared size, so the check above holds whatever the entry really expands to.
        with archive.open(name) as part:
            for event, element in ElementTree.iterparse(part, events=("start", "end")):
                depth += 1 if event == "start" else -1
                if depth > MAX_XML_DEPTH:
                    raise Unreadable("damaged")
                tag = local(element.tag)
                if tag in SKIPPED:
                    skipped += 1 if event == "start" else -1
                elif not skipped:
                    yield event == "start", tag, element
    except (DefusedXmlException, ParseError) as error:
        raise Unreadable("damaged") from error


def heading_styles(archive):
    """The ids of the document's heading styles: Word translates the ids («Ttulo1») and keeps the names in English."""
    if "word/styles.xml" not in archive.namelist():
        return set()
    found, style = set(), None
    for start, tag, element in events(archive, "word/styles.xml"):
        if start and tag == "style":
            style = attribute(element, "styleId")
        elif (
            start
            and tag == "name"
            and re.fullmatch(r"(?i)heading \d|title", attribute(element, "val") or "")
        ):
            found.add(style)
    return found


def docx(archive, main):
    """Paragraphs, and table rows with their cells tab-joined, each where it stands; a table inside a cell or a text box
    inside a paragraph is read in place."""
    styles = heading_styles(archive)
    sinks, rows, cells, paragraphs = [[]], [], [], []
    for start, tag, element in events(archive, main):
        if start:
            if tag == "p":
                if (
                    paragraphs
                ):  # a text box's: its words stand apart from those around it
                    paragraphs[-1][0].append(" ")
                paragraphs.append([[], False])
            elif tag == "tr":
                rows.append([])
            elif tag == "tc":
                cells.append([])
                sinks.append(cells[-1])
            elif tag == "pStyle" and paragraphs:
                paragraphs[-1][1] = attribute(element, "val") in styles
        else:
            if tag == "t" and paragraphs:
                paragraphs[-1][0].append(element.text or "")
            elif tag in ("tab", "br", "cr") and paragraphs:
                paragraphs[-1][0].append(" ")
            elif tag == "noBreakHyphen" and paragraphs:
                paragraphs[-1][0].append("-")
            elif tag == "p" and paragraphs:
                parts, heading = paragraphs.pop()
                if found := "".join(parts).strip():
                    sinks[-1].append((found, heading))
            elif tag == "tc" and cells:
                sinks.pop()
                cell = " ".join(found for found, _ in cells.pop())
                if rows:
                    rows[-1].append(cell.replace("\t", " "))
            elif tag == "tr" and rows:
                sinks[-1].append(("\t".join(rows.pop()), False))
            element.clear()
    return [(None, sinks[0])]


def pptx(archive):
    """The slides in the order they are shown, which their file names need not follow."""
    targets = {
        attribute(element, "Id"): attribute(element, "Target")
        for start, tag, element in events(archive, "ppt/_rels/presentation.xml.rels")
        if start and tag == "Relationship"
    }
    slides = [
        targets.get(
            element.get(
                "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
            )
        )
        for start, tag, element in events(archive, "ppt/presentation.xml")
        if start and tag == "sldId"
    ]
    if len(slides) > MAX_PAGES:
        raise Unreadable("too_large")
    pages = []
    for number, target in enumerate(slides, 1):
        lines, parts = [], []
        part = f"ppt/{target}" if not str(target).startswith("/") else target[1:]
        for start, tag, element in events(archive, part):
            if start:
                continue
            if tag == "t":
                parts.append(element.text or "")
            elif tag == "br":
                parts.append(" ")
            elif tag == "p":
                lines.append("".join(parts))
                parts = []
            element.clear()
        pages.append((f"Diapositiva {number}", plain(lines)))
    return pages


def xlsx(path):
    pages, cells = [], 0
    with open(
        path, "rb"
    ) as file:  # openpyxl reads a name's extension, and ours has none
        try:
            book = openpyxl.load_workbook(file, read_only=True, data_only=True)
            for sheet in book.worksheets:
                lines = []
                sheet.reset_dimensions()  # some programs write them wrong, and rows would be lost
                for number, row in enumerate(sheet.iter_rows(values_only=True), 1):
                    cells += len(row)
                    if cells > MAX_CELLS or number > MAX_ROWS:
                        raise Unreadable("too_large")
                    line = "\t".join("" if v is None else str(v) for v in row)
                    if line.strip():
                        lines.append(line.rstrip("\t"))
                pages.append((f"Hoja «{sheet.title}»", plain(lines)))
        except Unreadable:
            raise
        except (
            Exception
        ) as error:  # openpyxl raises whatever a damaged workbook leads it to
            raise Unreadable("damaged") from error
    return pages


def opendocument(archive):
    """An ODT's text, an ODS's sheets or an ODP's slides."""
    if "META-INF/manifest.xml" in archive.namelist() and any(
        tag == "encryption-data"
        for _, tag, _ in events(archive, "META-INF/manifest.xml")
    ):
        raise Unreadable("password")
    if "content.xml" not in archive.namelist():
        raise Unreadable("unsupported")
    pages, lines = [], []  # `lines` is the text, the sheet or the slide being read
    rows, cells = [], []  # those open now: a cell can hold a table
    slide = count = 0
    for start, tag, element in events(archive, "content.xml"):
        if start:
            if tag == "spreadsheet":
                slide = None
            elif tag == "table" and slide is None and not rows:
                lines = []
                pages.append((f"Hoja «{attribute(element, 'name')}»", lines))
            elif tag == "page" and slide is not None:
                slide += 1
                lines = []
                pages.append((f"Diapositiva {slide}", lines))
            elif tag == "table-row":
                rows.append([])
            elif tag in CELLS and rows:
                cells.append([])
            if len(pages) > MAX_PAGES:
                raise Unreadable("too_large")
            continue
        sink = cells[-1] if cells else lines
        if tag in ("p", "h"):
            if found := opendocument_text(element).strip():
                sink.append((found, tag == "h"))
            element.clear()
        elif tag in CELLS and cells:
            found = " ".join(line for line, _ in cells.pop()).replace("\t", " ")
            # A run of equal cells is written once: the columns after it move unless it is unfolded.
            times = max(1, int(attribute(element, "number-columns-repeated") or 1))
            rows[-1].append((found, times))
        elif tag == "table-row" and rows:
            row = rows.pop()
            while row and not row[-1][0]:  # the empty cells out to the sheet's edge
                row.pop()
            if row:
                times = max(1, int(attribute(element, "number-rows-repeated") or 1))
                count += times * sum(repeated for _, repeated in row)
                if count > MAX_CELLS:
                    raise Unreadable("too_large")
                line = "\t".join(found for found, n in row for _ in range(n))
                sink = cells[-1] if cells else lines
                sink.extend([(line, False)] * times)
            element.clear()
    return pages or [(None, lines)]


def opendocument_text(element):
    parts = [element.text or ""]
    for child in element:
        tag = local(child.tag)
        if tag in ("tab", "line-break", "s", "frame"):
            parts.append(" ")
        elif tag not in SKIPPED:
            parts.append(opendocument_text(child))
        parts.append(child.tail or "")
    return "".join(parts)
