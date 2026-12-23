# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Word and Excel files from 97 to 2003, for the reader's parser. Ported from Findling's readers (`legacy_doc.py` and
`legacy_xls.py` in street1983nk/nextcloud-search@fdb6c1b, AGPL-3.0). Its checks on the container's chains are left
out: a file that never ends, or fills the memory, is ended by reader.py."""

import re
import struct

import olefile
import xlrd
from extract import MAX_CELLS, Unreadable, plain

# A Word piece of one byte a character is Latin-1 but for these ([MS-DOC] 2.9.73), which are Windows-1252's.
SPECIAL = {
    byte: bytes([byte]).decode("cp1252")
    for byte in (*range(0x82, 0x8D), *range(0x91, 0x9D), 0x9F)
}
# What Word's control characters say: line, page and cell ends and the unbreakable hyphen; the rest say nothing.
CONTROLS = dict.fromkeys(set(range(0x20)) - {0x09, 0x0A}) | str.maketrans(
    {"\r": "\n", "\x0b": " ", "\x0c": "\n", "\x07": "\t", "\x1e": "-"}
)


def read(path):
    """The pages of an old Office file, told by what it holds and not by its name."""
    try:
        with olefile.OleFileIO(path) as ole:
            if ole.exists("WordDocument"):
                return doc(ole)
            if not (ole.exists("Workbook") or ole.exists("Book")):
                raise Unreadable("unsupported")
        return xls(path)
    except (Unreadable, MemoryError):
        raise
    except Exception as error:  # both libraries raise whatever a damaged file leads to
        encrypted = str(error) == "Workbook is encrypted"
        raise Unreadable("password" if encrypted else "damaged") from error


def doc(ole):
    """The text of a Word file, whose pieces its piece table lists in order: footnotes and headers come last."""
    word = ole.openstream("WordDocument").read()
    ident, version = struct.unpack_from("<HH", word)
    (flags,) = struct.unpack_from("<H", word, 0x0A)
    if flags & 0x0100:
        raise Unreadable("password")
    if ident == 0xA5DC or version < 0x00C1:  # Word 95 and before
        raise Unreadable("unsupported")
    table = ole.openstream("1Table" if flags & 0x0200 else "0Table").read()
    start, size = struct.unpack_from("<II", word, 0x01A2)
    end = start + size
    while table[start] == 1:  # formats, which come before the pieces
        start += 3 + struct.unpack_from("<H", table, start + 1)[0]
    (length,) = struct.unpack_from("<I", table, start + 1)
    if table[start] != 2 or start + 5 + length > end:
        raise Unreadable("damaged")
    count = (length - 4) // 12
    ends = struct.unpack_from(f"<{count + 1}I", table, start + 5)
    if ends[-1] > len(word):  # pieces that say the same bytes many times over
        raise Unreadable("damaged")
    data = ole.openstream("Data").read() if ole.exists("Data") else b""
    rows, inside = tables(word, table, data)
    parts = []
    for index in range(count):
        at = start + 5 + 4 * (count + 1) + 8 * index + 2
        (place,) = struct.unpack_from("<I", table, at)
        chars = ends[index + 1] - ends[index]
        narrow = place & 0x40000000
        place &= 0x3FFFFFFF
        place, size = (place // 2, chars) if narrow else (place, 2 * chars)
        if chars < 0 or place + size > len(word):
            raise Unreadable("damaged")
        piece = word[place : place + size]
        if narrow:
            piece = piece.decode("latin-1").translate(SPECIAL)
        else:  # by halves of a pair, so that places in the text are places in the file
            piece = "".join(map(chr, struct.unpack(f"<{chars}H", piece)))

        def ending(mark, place=place, width=1 if narrow else 2):
            stop = place + width * mark.end()
            if stop in rows:
                return "\r"
            # A paragraph inside a cell does not end its row.
            return " " if stop in inside and mark[0] == "\r" else mark[0]

        parts.append(re.sub("[\r\x07]", ending, piece))
    found = visible("".join(parts)).translate(CONTROLS)
    found = found.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    return [(None, plain(found.split("\n")))]


def tables(word, table, data):
    """Where a table's rows end, and where the paragraphs inside one do, as places in `word`: the same character ends
    a cell and a row, and only the paragraph's properties tell them apart ([MS-DOC] 2.4.3)."""
    rows, inside = set(), set()
    start, size = struct.unpack_from("<II", word, 0x0102)
    count = max(0, (size - 4) // 8)
    numbers = table[start + 4 * (count + 1) :][: 4 * count]
    for (number,) in struct.iter_unpack("<I", numbers[: len(numbers) // 4 * 4]):
        page = word[512 * (number & 0x3FFFFF) :][:512]
        try:
            for stop, found in paragraphs(page, data):
                if found.get(0x2417):
                    rows.add(stop)
                elif found.get(0x2416):
                    inside.add(stop)
        except (
            IndexError,
            struct.error,
        ):  # a damaged page costs its rows, not the text
            continue
    return rows, inside


def paragraphs(page, data):
    """Each paragraph of a page of properties, as the place where it ends and its properties."""
    runs = page[511]
    for run in range(runs):
        (stop,) = struct.unpack_from("<I", page, 4 * (run + 1))
        at = 2 * page[4 * (runs + 1) + 13 * run]
        if at:
            length = 2 * page[at] - 1 if page[at] else 2 * page[at + 1]
            at += 1 if page[at] else 2
            yield stop, properties(page[at + 2 : at + length], data)


def properties(listed, data=b""):
    """A paragraph's properties of one byte, by their code, up to its table's measures, which come last."""
    found, at = {}, 0
    while at + 2 < len(listed):
        (code,) = struct.unpack_from("<H", listed, at)
        if code in (
            0x6645,
            0x6646,
        ):  # too many for the page, as a wide table's: they are in `data`
            (place,) = struct.unpack_from("<I", listed, at + 2)
            (length,) = struct.unpack_from("<H", data, place)
            return found | properties(data[place + 2 :][:length])
        if code == 0xD608:  # the one whose length takes two bytes
            break
        found[code] = listed[at + 2]
        at += 2 + (1, 1, 2, 4, 2, 2, 1 + listed[at + 2], 3)[code >> 13]
    return found


def visible(text):
    """The text without its fields' instructions: a link or a page number keeps its result alone."""
    kept, fields = (
        [],
        [],
    )  # a field is open, and True while it still says its instructions
    for part in re.split("([\x13-\x15])", text):
        if part == "\x13":
            fields.append(True)
        elif part == "\x14" and fields:
            fields[-1] = False
        elif part == "\x15" and fields:
            fields.pop()
        elif not any(fields):
            kept.append(part)
    return "".join(kept)


def xls(path):
    pages, cells = [], 0
    # Without ragged rows, one far cell would fill the memory with empty ones.
    with xlrd.open_workbook(path, on_demand=True, ragged_rows=True) as book:
        for index in range(book.nsheets):
            sheet, lines = book.sheet_by_index(index), []
            for row in range(sheet.nrows):
                cells += sheet.row_len(row)
                if cells > MAX_CELLS:
                    raise Unreadable("too_large")
                line = "\t".join(cell(c, book.datemode) for c in sheet.row(row))
                if line.strip():
                    lines.append(line.rstrip("\t"))
            pages.append((f"Hoja «{sheet.name}»", plain(lines)))
            book.unload_sheet(index)
    return pages


def cell(found, datemode):
    """The cell as an XLSX says it."""
    if found.ctype == xlrd.XL_CELL_DATE:
        try:
            date = xlrd.xldate_as_datetime(found.value, datemode)
            return str(date if found.value >= 1 else date.time())
        except (ValueError, OverflowError):  # a number no calendar has
            pass
    if found.ctype == xlrd.XL_CELL_BOOLEAN:
        return str(bool(found.value))
    if found.ctype == xlrd.XL_CELL_ERROR:
        return xlrd.error_text_from_code.get(found.value, "")
    return str(found.value).removesuffix(".0") if found.ctype != 1 else found.value
